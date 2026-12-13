# chiptune-server: design note

A small Subsonic/OpenSubsonic server for tracker modules and chiptunes. It plays the original
files, rendering audio only when a client asks for it, so nothing is pre-rendered in bulk.

## Stack

- **Python 3.12+** with the standard library for the core: `sqlite3` for the catalog, `ctypes`
  bindings to **libopenmpt** and **libgme**, and plain header parsers for SID, MIDI, YM, SC68 and
  AHX. No compiled extension modules, so the container needs only the distro packages.
- **ffmpeg** (built with libopenmpt, libopus, libmp3lame) does the rendering and encoding.
- **Milestone 2 adds two small dependencies:** Starlette and uvicorn, for the HTTP API and the
  web UI. Nothing heavier (no ORM, no task queue, no JS build step on the server).

The plan allowed Python or Go. Python wins here because ctypes reaches the C libraries with no
build step, and the slow part is NFS reads, not the language. With 16 threads (hashlib and
ctypes release the GIL), a scan reads about 80 MB/s from the NAS.

## Sources and how they're shown

| source (config name) | kind | what clients see |
|---|---|---|
| `keygen` → `Archival/chiptunes` | keygen | Artist = cracking group (folder; for `!Others`, the name before " - " in the file name). Album = "&lt;Group&gt; – Keygen Music". Title = file name minus the group prefix, keeping kg/crk/trn/intro. `Freedoom/midi` → artist Freedoom, album "Freedoom – MIDI". |
| `modcollection` → `Archival/modCollection` | collection | Title = module title, else the file name. Artist = the module's artist field, else a composer found in the comment or sample names, else "Unknown Artist". Known artists get an album "&lt;Artist&gt; – Modules"; unknown ones are grouped per top-level letter folder ("modCollection – A"). |
| `keygen-renders` → `chiptunes/` | renders | Not shown on their own. Matched to keygen files by group folder + file name. They supply durations and playback for formats nothing here can synthesize yet (V2M, AdLib, YM, SC68…). |

Every source is opened read-only; the scanner only lists, stats and reads files.

**Composer.** For keygen tunes the artist is the group, as decided; the real composer, when the
module names one, is kept in `composer` (OpenSubsonic's `displayComposer` / `contributors`). The
heuristic prefers "composed/tracked/music by X", ignores "ripped/extracted/sampled/played by X"
(rippers and covers), drops stopwords, and joins sample names so a phrase can span them.

**Duplicates.** Files are MD5-hashed, and copies of one file get `dup_of`. Keygen copies win (they
carry the group), then playable ones, then the shortest path. The API hides duplicates.

**IDs.** Track ids are a hash of source name + relative path + subsong, so they survive rescans
and database rebuilds; clients' playlists and stars keep working. Album and artist ids hash their
names. Don't rename a source in the config after the first scan.

## Catalog (SQLite, `data/catalog.db`)

- `files`: one row per file with the raw facts the decoders report (format, tracker, title,
  artist, message, sample/instrument names, channels, subsongs, duration, MD5, size/mtime).
  Rescans skip files whose size and mtime are unchanged.
- `tracks`: derived from `files` by `chipserver classify` (seconds, no file reads). It holds
  the shown title/artist/album/composer, duration (never 0; 180 s estimated when unknown,
  flagged `duration_known=0`), how it will play (`playback`), the matching render, and `dup_of`.

Changing the presentation rules means re-running `classify`, not rescanning.

## Playback per format (milestones 3–4)

| playback | formats | how |
|---|---|---|
| openmpt | mod xm it s3m mptm mtm med 669 dbm mdl mo3 fc13/14 sfx … (68 extensions) | ffmpeg `-f libopenmpt` (subsong option), encode |
| gme | nsf spc vgm gbs hes kss ay sap | libgme → PCM → ffmpeg encode |
| sid | sid | `sidplayfp` CLI (or a small libsidplayfp shim) → WAV → encode |
| midi | mid | FluidSynth + a GM soundfont (size and choice to decide) |
| direct | mp3/ogg/wav inside the sources | served as is, or transcoded on request |
| render | v2m, hsc, rad, d00, amd, bp, ym, sc68, ahx (keygen) | the matching Winamp render |
| none | ahx/hvl in modCollection (867), a few others | hidden from the API until a decoder exists (HivelyTracker replayer is small C) |

**Streaming.** `stream` always returns audio, even for `format=raw`: SOFA King asks for
`format=raw` and Feishin plays in a browser, and neither can decode a module. The original file
stays available through `download`. The default output is Opus (Ogg); MP3 is used when the client
asks or `maxBitRate` needs it. A render is written to the cache whole (about 140× realtime, so a
3-minute tune takes about 1–2 s), then served with `Content-Length` and `Range`, which gives clients
seeking. `timeOffset` maps to ffmpeg `-ss`. The cache is LRU, capped by size, under `data/cache/`.

**Web player.** Modules play in the browser through libopenmpt's WebAssembly build (chiptune3.js
style, an AudioWorklet), which costs no server CPU. Everything else uses the server's stream.
Big-screen mode: Gamepad API, large focusable tiles, D-pad moves focus, A plays, B goes back,
shoulder buttons skip.

## What SOFA King calls (checked in `hylianux/sofa-king`, `subsonic.js`)

- POST `application/x-www-form-urlencoded` to `/rest/<method>` (GET only for servers marked
  `get`, after a POST ping fails); token auth (`t`, `s`), `v=1.16.1`, `c=SOFAKing`, `f=json`.
- `ping` (reads `type`, `serverVersion`), `getMusicFolders`, `search3` (albums, artists and
  songs separately, with `musicFolderId`), `getArtist`, `getAlbum`, `getAlbumList2` (`newest`,
  `random`), `getCoverArt` (`size`, `Accept: image/*`), `stream` (`format=raw`, forwards
  `Range`), `scrobble` (`submission`, `time`).
- Default port guess is 4533 (Navidrome's). This server will listen on 4533 by default too, so
  entering a bare host name works.

Feishin's Subsonic adapter also uses (from memory; to verify against its source in milestone 2) `getArtists`, `getIndexes`, `getAlbumList2` (all types), `getSong`,
`getRandomSongs`, `getStarred2`, `getPlaylists`, `getGenres`, `getOpenSubsonicExtensions`, and
`getLyricsBySongId`. Milestone 2 covers SOFA King's list in full and Feishin's browse and play
paths; stars and playlists come later, or as harmless empty answers.

## Open decisions (the user's call)

- Deployment target (Docker on the Proxmox host, or something else) and where the sources are
  mounted read-only there. Scanning next to the ZFS pool will be much faster than over NFS.
- Auth: one user from the config (Subsonic token auth needs the plain password server-side), or
  open on the LAN.
- MIDI soundfont, and whether 867 AHX/HVL modules justify building the Hively replayer.
- Optional later: The Mod Archive lookup by MD5 (needs an API key the user registers).
