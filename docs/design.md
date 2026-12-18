# chiptune-server: design note

A small Subsonic/OpenSubsonic server for tracker modules and chiptunes. It plays the original
files, rendering audio only when a client asks for it, so nothing is pre-rendered in bulk.

## Stack

- **Python 3.12+** with the standard library for the core: `sqlite3` for the catalog, `ctypes`
  bindings to **libopenmpt** and **libgme**, and plain header parsers for SID, MIDI, YM, SC68 and
  AHX. No compiled extension modules, so the container needs only the distro packages.
- **ffmpeg** (built with libopenmpt, libopus, libmp3lame) does the rendering and encoding.
- **Starlette and uvicorn** (added in milestone 2) serve the HTTP API and, later, the web UI.
  Nothing heavier: no ORM, no task queue, no JS build step on the server. Form posts are parsed
  by hand, so python-multipart isn't needed.

The plan allowed Python or Go. Python wins here because ctypes reaches the C libraries with no
build step, and the slow part is NFS reads, not the language. With 16 threads (hashlib and
ctypes release the GIL), a scan reads about 80 MB/s from the NAS.

## Sources and how they're shown

| source (config name) | kind | what clients see |
|---|---|---|
| `keygen` → `Archival/chiptunes` | keygen | Artist = cracking group (folder; for `!Others`, the name before " - " in the file name). Album = "&lt;Group&gt; – Keygen Music" for groups with 3 or more tunes; smaller groups share "&lt;Folder&gt; – small groups" albums. Title = file name minus the group prefix, keeping kg/crk/trn/intro. `Freedoom/midi` → artist Freedoom, album "Freedoom – MIDI". |
| `modcollection` → `Archival/modCollection` | collection | Title = module title, else the file name. Artist = the module's artist field, else a composer found in the comment or sample names, else "Unknown Artist". Artists are grouped by handle ("Purple Motion/FC", "4-mat of Anarchy" → Purple Motion, 4-mat), with trailing years and "'s works" removed and one spelling per artist. Artists with 3 or more tunes get an album "&lt;Artist&gt; – Modules". Unknown and smaller ones are grouped per top-level letter folder and split into albums of at most 250 by title: "modCollection – S 08 (sad–sat)". |
| `keygen-renders` → `chiptunes/` | renders | Not shown on their own. Matched to keygen files by group folder + file name. They supply durations and playback for formats nothing here can synthesize yet (V2M, AdLib, YM, SC68…). |

Every source is opened read-only; the scanner only lists, stats and reads files.

**Composer.** For keygen tunes the artist is the group, as decided; the real composer, when the
module names one, is kept in `composer` (OpenSubsonic's `displayComposer` / `contributors`). The
heuristic prefers "composed/tracked/music by X", ignores "ripped/extracted/sampled/played by X"
(rippers and covers) and tool credits ("Pro-Wizard … written by Gryzor"), drops stopwords,
and joins sample names so a phrase can span them.

**Duplicates.** Files are MD5-hashed, and copies of one file get `dup_of`. Keygen copies win (they
carry the group), then playable ones, then the shortest path. The API hides duplicates.

**IDs.** Track ids are a hash of source name + relative path + subsong, so they survive rescans
and database rebuilds; clients' playlists and stars keep working. Album and artist ids hash their
names. Don't rename a source in the config after the first scan. The split "Unknown Artist"
albums are named by title range, so their ids can change when tracks are added; stars on
those albums may be lost, but song stars never are.

## Catalog (SQLite, `data/catalog.db`)

- `files`: one row per file with the raw facts the decoders report (format, tracker, title,
  artist, message, sample/instrument names, channels, subsongs, duration, MD5, size/mtime).
  Rescans skip files whose size and mtime are unchanged.
- `tracks`: derived from `files` by `chipserver classify` (seconds, no file reads). It holds
  the shown title/artist/album/composer, duration (never 0; 180 s estimated when unknown,
  flagged `duration_known=0`), how it will play (`playback`), the matching render, and `dup_of`.

Changing the presentation rules means re-running `classify`, not rescanning.

## Playback per format (milestone 3)

| playback | formats | how |
|---|---|---|
| openmpt | mod xm it s3m mptm mtm med 669 dbm mdl mo3 fc13/14 sfx … (68 extensions) | ffmpeg `-f libopenmpt` (subsong option) |
| xmp | modules libopenmpt refuses: old MED (2-3), packed Amiga modules (NoisePacker, The Player 4.x, …) | `python -m chipserver.pcm xmp` (libxmp via ctypes, amplification 1, volume 75: about libopenmpt's loudness) → raw PCM → ffmpeg. The scanner tries libxmp only after libopenmpt fails |
| gme | nsf spc vgm gbs hes kss ay sap | `python -m chipserver.pcm gme` (libgme via ctypes) → raw PCM → ffmpeg |
| sid | sid | `native/sidpcm` (a 100-line libsidplayfp program, builds against 2.x and 3.x) → raw PCM → ffmpeg; no ROMs, so RSID tunes fail |
| hvl | ahx, hvl | `native/hvlpcm`: the HivelyTracker replayer (bundled in `native/hivelytracker/`, unmodified, BSD-3-Clause) → raw PCM → ffmpeg. The scanner runs `hvlpcm --info` for the title, subsongs and where each subsong ends |
| sc68 | sc68 | `native/sc68pcm`: libsc68 3.0.0 (bundled in `native/sc68/`, GPL-3, built with a plain Makefile; see its README) → raw PCM → ffmpeg. 119 of the 120 keygen SC68 files are Amiga (Paula) music, one is YM-2149. The scanner reads the header, asks `sc68pcm --info`, and renders 15 s to catch files libsc68 plays as silence; those fall back to a recording only if the recording has sound |
| adplug | hsc amd rad d00 a2m cmf dro … (AdLib / OPL FM) | `native/adlibpcm`: AdPlug with the Nuked OPL3 emulator (bundled) → raw PCM → ffmpeg; `--info` gives each subsong's length |
| asap | the SAPs libgme can't read (digitized "Digimusic" tunes), cmc mpt rmt tmc … | `native/asappcm`: ASAP (bundled) → 44.1 kHz PCM → ffmpeg |
| v2m | v2m | `native/v2mpcm`: V2 Redux (bundled), each song rendered with the engine of the demo it came from → 44.1 kHz PCM → ffmpeg |
| uade | bp and 200-odd Amiga formats only their own replayers play; also tried on any file nothing else read | `native/uadepcm`: libuade, running the original replay code in `uadecore` (UADE's emulated Amiga, next to it) with UADE's data in `uade-data/` → raw PCM → ffmpeg |
| midi | mid | FluidSynth fast render (`-F -`, file audio driver: no sound device opened) with a GM soundfont (FluidR3) |
| direct | mp3/ogg/wav inside the sources | sent as is for `format=raw`, else transcoded |
| render | ym, and any file whose player isn't built | the matching Winamp recording |
| (unwrapped) | modules inside a zip, an Amiga packer (XPK, PowerPacker, …), an LHA archive or a Mac AppleSingle envelope | see "Wrapped files" below; then played like any module |
| none | 7 modules: damaged beyond repair (mozartsonatenr1, dng_slot), formats nothing here reads (mystical_ninja ×2 "MMF1", c_u_t), and a music program (musicci, "double_run" by Florist of WizzCat); 1 SC68 (MemView 1.0 intro_1: silent in libsc68 and in its Winamp recording) | hidden from the API |

**Recordings or emulation.** Where a Winamp recording exists, `[render] prefer_recordings`
says which kinds play it instead of our emulation. Default `["midi"]`: keygens played MIDI through
Windows' GS synth, which a recording captures and FluidSynth doesn't. SID, gme, AHX/HVL and SC68
are emulated, so the 34 GB of recordings are needed only for the formats in the `render` row.

**Lengths.** Durations come from the file (modules, MIDI, gme files that state one). A gme
file without one is emulated at scan time until libgme reports the end (tunes that stop); a
tune still playing after 10 minutes loops. Otherwise the matching recording's length is used,
else 180 s. Emulated tunes play for that length; a guessed length fades out over the last 8 s.
A looping gme/SID tune whose only length is a recording over 10 minutes (Winamp left running;
one NSF recording is 38 minutes) plays 5 minutes with a fade instead.

**Default songs.** NSF and SAP files name the song a player starts with (NSF header byte 7, SAP
`DEFSONG`); libgme numbers from the first song, so the scanner records the default and plays
that one. One keygen NSF's tune is song 39.

**Streaming and the cache (milestone 3).** `stream` always returns audio, even for `format=raw`
(neither client can decode a module); `download` gives the original file, or with
`format=opus|mp3|flac|wav` a rendered one named "Artist - Title.ext".
- The first request for a (track, format, bitrate) starts a render job. ffmpeg's output is
  written to `data/cache/<key>.part` and streamed to the client as it grows, so playback starts
  within about 0.1–0.5 s. Concurrent requests share the job; it finishes even if the client leaves.
- Finished renders are served as files: `Content-Length`, `Range` (206), which is what seeking
  needs. A Range request that arrives mid-render waits for the render (a few seconds).
- FLAC and WAV need a seekable output for correct headers, so they're rendered whole first.
- `timeOffset` cuts from the cached render, or renders from that point if there's none.
- The cache key covers the track, the file's mtime, the decoder route, format, bitrate and a
  render version, so changed files or settings never serve stale audio. Least recently played
  renders are removed past `cache_max_mb` (default 5 GB); `max_renders` (8) caps concurrent jobs.
- Speeds measured here: modules 50× realtime, SPC 50×, NSF 60×, MIDI 20–35×, SID 7–10×.

**Web player (milestone 4).** A single page at `/` (`src/chipserver/web/`: plain HTML, CSS and
ES modules, no build step). The only third-party code is libopenmpt's WebAssembly build.
- Sign-in: `POST /web/login` checks the password and sets an HttpOnly, SameSite=Strict cookie
  (HMAC-signed with `data/web-secret`; the signature covers the password, so changing it ends
  sessions; 30 days). `/rest` accepts the cookie when a request has no `u`, so the page uses the
  same API as every client and the password never appears in URLs. `GET /web/me`, `POST /web/logout`.
- Pages: home (recently added, most played, recently played, random), tunes, folders, artists
  by letter, artist (its tunes, sortable and filterable), systems, system, starred, playlists,
  search. No album pages: most of this music has no real albums, so the page shows the artist and
  the system instead (albums still exist for Subsonic apps; old `#/album/…` links go to the
  artist). Artist and tune stars. Text from files is only ever inserted as text.
- Modules play in the browser (no server CPU): `GET /web/play/{id}` says how the server would
  play a track; when that is libopenmpt, the page downloads the original file and renders it with
  libopenmpt 0.8.10 compiled to WebAssembly (`web/vendor/libopenmpt/`, unmodified official
  build, BSD-3-Clause). `modplayer.js` renders about a second ahead (100×+ realtime) and posts
  stereo chunks to an AudioWorklet (`mod-worklet.js`); a fast limiter catches peaks above full
  scale. Seeking is instant. libopenmpt 0.8 also reads fc13/fc14, which Debian's 0.7 can't.
  The emscripten script doesn't export its heap, so the page instantiates the wasm itself
  (`instantiateWasm`) and keeps the memory. A setting in the queue panel turns this off.
- Everything else (SID, gme, MIDI, recordings), and modules when the above fails, plays the
  server's stream (Opus, or MP3 where the browser lacks Opus): the same audio Feishin and SOFA
  King get, filling the same cache. Seeking inside a render the browser can reach uses Range;
  beyond that it asks again with `timeOffset`.
- The queue, Media Session (media keys, lock screen), keyboard: Space, Shift+←/→, `/` for search.
- "Download as…" on every tune: the original file, or Opus/MP3/FLAC/WAV from `download`.

**Big-screen mode (milestone 5).** The same page, for a TV (`web/bigscreen.js`). Turned on by
the "Big screen" button, `?big` in the URL, or the first press on a game controller; remembered
in the browser. Larger type and tiles, a strong focus ring, a hint strip, download menus hidden.
A "Playing" page shows the current tune large with its controls; the player bar title opens it.

| controller (standard mapping) | keyboard / TV remote | does |
|---|---|---|
| D-pad, left stick | arrows | move focus |
| A | Enter | select / play |
| B | Escape, Backspace | back: closes a menu or the queue, else the previous page (never leaves the player) |
| X, Start | Space | play / pause |
| Y | Q | queue |
| LB / RB | Shift+← / → | previous / next tune |
| LT / RT | [ / ] | seek −10 / +10 s |
| View (Select) | | big-screen mode on/off |

- Focus moves spatially: the nearest element in that direction, with a penalty for sideways
  distance, staying inside the current area (page, header, player bar, queue) until its edge.
  Coming back to a page puts focus on the element it was on.
- The controller is polled every 16 ms with a timer rather than animation frames, which the
  browser throttles when it isn't drawing the page; held directions repeat after 380 ms.
- Arrow keys are taken over only in big-screen mode.
- Browsers start audio only after a user gesture on the page. Whether a controller press counts
  depends on the browser; if the first tune doesn't start, one click or key press on the page
  fixes it for the session.

## What SOFA King calls (checked in `hylianux/sofa-king`, `subsonic.js`)

- POST `application/x-www-form-urlencoded` to `/rest/<method>` (GET only for servers marked
  `get`, after a POST ping fails); token auth (`t`, `s`), `v=1.16.1`, `c=SOFAKing`, `f=json`.
- `ping` (reads `type`, `serverVersion`), `getMusicFolders`, `search3` (albums, artists and
  songs separately, with `musicFolderId`), `getArtist`, `getAlbum`, `getAlbumList2` (`newest`,
  `random`), `getCoverArt` (`size`, `Accept: image/*`), `stream` (`format=raw`, forwards
  `Range`), `scrobble` (`submission`, `time`).
- Default port guess is 4533 (Navidrome's). This server will listen on 4533 by default too, so
  entering a bare host name works.

## What Feishin calls (checked in `jeffvli/feishin`, `src/renderer/api/subsonic/`)

- Login is `getUser` (reads `adminRole`), token auth, `v=1.13.0`, GET.
- If `ping` says `openSubsonic`, it reads `getOpenSubsonicExtensions` and uses `formPost`,
  `songLyrics`, `transcoding` (transcode decision) and `indexBasedQueue` when offered.
- Artist list: `getArtists`, all at once, then sorts and pages in the client. Song list:
  `search3` with an empty query, paged 500 at a time, and probed with `count=1` jumps to count.
  Albums: `getAlbumList2` (all types) and `search3`. Also `getAlbum`, `getArtist`, `getSong`,
  `getSongsByGenre`, `getStarred` (v1), `getGenres`, `getRandomSongs`, `getTopSongs`,
  `getSimilarSongs(2)`, `getArtistInfo2`, `getMusicDirectory`/`getIndexes` (folder view),
  `scrobble`, `star`/`unstar`, playlists, play queue, radio.
- Streams: a plain `stream.view?id=…` URL with the credentials. With mpv it adds no format;
  with the web player it may add `format`/`maxBitRate`.

## The API as built (milestone 2)

- `/rest/<method>` and `/rest/<method>.view`, GET or url-encoded POST; JSON (`f=json`), JSONP or
  XML (the default). Token (`t`+`s`), plain or `enc:` password; API keys answer error 42.
- Users: made in the web player (the first admin on first run, the rest on Admin → Users), plus
  any `[[user]]` in the config or `CHIPSERVER_USER`/`CHIPSERVER_PASSWORD`; open mode accepts
  anyone (trusted LAN only).
- Music folders = the non-render sources, numbered from 1 in config order.
- Genre = the system a tune's format came from (`systems.py`): Amiga, PC (DOS), PC (Windows),
  PC (AdLib FM), Atari ST, Atari 8-bit, Commodore 64, NES, SNES, General MIDI, … The web
  player's Systems page lists them with their formats.
- Album list types: alphabetical, newest (file dates), random, starred, byGenre, and frequent /
  recent (from scrobbles). byYear and highest answer empty: modules carry no years or ratings.
- Stars and play counts are kept per user in the catalog database, apart from the scanned data.
- **Lyrics = liner notes.** `getLyricsBySongId` (OpenSubsonic `songLyrics`) returns the module's
  comment and its sample/instrument names, which is where tracker musicians wrote their greets
  and credits. Feishin shows it in its lyrics pane.
- Cover art: a generated pixel sprite per album or artist id (PNG, no image library).
- Playlists (milestone 3): create, get, update (rename, comment, public, add, remove by index),
  delete; per owner, public ones visible to all.
- Not implemented yet (empty answers or a clear error): play queue, radio, podcasts, shares,
  ratings, the transcode-decision extension.
- Speed on the full catalog (164k visible songs, 21.7k artists): most calls take 2–80 ms;
  `getArtists` takes 0.5 s (cached until the next classify); paging all songs is an index walk.

**Format sampler.** `chipserver sampler` counts every extension in the sources, picks one playable
track per (extension, playback route) and saves it as a public "Format sampler" playlist; the
report goes to `data/format-sampler.md`. A quick way to hear that every format plays.

## Open decisions (the user's call)

- Deployment: both a Docker image and a bare-metal/LXC install (decided 2026-12-13; see
  `deploy/README.md`). Which host runs it, and the read-only mount paths there, are still open.
- Auth: decided 2026-12-17: no admin in the config by default. First run asks for the admin in
  the web player (setup code needed from other computers); settings live in the web player too
  (`data/settings.json`), with the config file optional and winning where it sets something.
- MIDI soundfont: FluidR3 GM for now (Debian's fluid-soundfont-gm, 140 MB).
- Optional later: The Mod Archive lookup by MD5 (needs an API key the user registers).

## Wrapped files

Some files in the module collection are not modules on the outside: zip archives renamed to the
module's name, Amiga modules packed with XPK (NUKE, DUKE), an LHA archive, a module still in the
AppleSingle envelope a Mac copy left around it, and one MP3 named `.mod`. The players of the day
opened these directly (XPK through xpkmaster.library, zipped modules in ModPlug Player or XMPlay),
so chipserver does the same:

- When no decoder takes a file, the scanner checks for audio with a module's name (ID3, RIFF/WAVE,
  OggS, fLaC: probed and played as that audio), then `unwrap.unwrap()` peels up to three layers:
  zip and AppleSingle/AppleDouble in Python, everything else through `native/depack` (bundled
  ancient for Amiga and other packers, bundled lhasa for LHA). The inner file is written to
  `data/unwrapped/<md5>/<inner name>` and probed like any file; `files.extra.wrapped` records the
  layers and the inner name.
- Streaming uses that copy (remade from the source file if the cache was cleared). The source
  file is never changed, and a raw download still sends it as it is on disk. The web player plays
  these through the server, since its in-browser libopenmpt fetches the raw download.
- All 11 wrapped files play; `defekt40.mod` unpacks to a "The Player 4.1A" module, which libxmp
  plays.

## Repaired files

Five modules in the collection were damaged in ways that could be undone; the repaired files
replaced the originals in the source folder (with the user's go-ahead), and the originals are kept
in `data/originals/` in the same folder layout. Each repair was checked by structure (pattern data
parses exactly, sizes add up) and by rendering:

- `c/cola.s3m` (the Mod Archive's copy is damaged the same way): some 0x00 bytes had become 0x82;
  fixed the title, pattern count, flags, reserved bytes, channel 1 and two instrument fields.
- `w/wandering_wolves.xm`: 9 stray leading bytes, three wrong pattern sizes, and 11 empty cells
  missing from the end of pattern 6.
- `b/braind.mod`: a Mac→DOS text conversion had added 0x0a after every 0x0d (554 times).
- `d/debol97-msx3.mod`: the "M.K." signature was overwritten.
- `j/jazztry.mod` (and its duplicate `jazztry_1.mod`): song length and order list zeroed; the order
  is now pattern 0, pattern 1 (the original order is lost).

## Companion files

StarTrekker 1.2/1.3 saved its "AM" synth instruments in a second file, `<module>.nt`, which starts
with "ST1.2 ModuleINFO" / "ST1.3 ModuleINFO" (the Mod Archive renames it `<name>_nt.mod`).
libopenmpt doesn't read these ("external instruments are currently not supported"); libxmp does,
when the companion sits next to the module as `<module>.nt` and the module is loaded from a path.

- The scanner records a companion as decoder `companion` (`extra.companion_of`, and whether it
  holds any AM instrument); classify gives it no track, so it isn't counted as unplayable.
- A module with a companion next to it is probed and played by libxmp from a pair of copies in
  `data/companions/<md5>/` (`module.mod`, `module.mod.nt`), remade when either source file is newer;
  `files.extra.companion` names the companion. A new or changed companion makes the scanner re-read
  its module. Raw downloads still send the module as it is on disk.
- The collection has one: `d/dylandog-m_nt.mod`, an empty template (no AM blocks) for
  `d/dylandog-m.mod`, which sounds the same either way.

## Library management in the web player

- Admins add and remove music folders on the **Library** page: a folder picker over the server's
  file system (`/web/admin/browse`, admin only, read-only listing), a name and a kind. New folders
  go in `data/sources.json` (a file of its own, so adding a folder never waits on a scan that's
  writing the catalog) and `config.load` appends them after the config file's
  `[[source]]` blocks, so the CLI (`chipserver scan`) sees them too. Overlapping folders are refused.
  Removing a folder deletes its catalog rows (never files) and rebuilds tracks.
- Scans started there (`/web/admin/scan`) run in a worker thread, one folder at a time; asking
  for more while one runs queues them (a folder already waiting isn't queued twice), and tunes are
  re-sorted after each folder so its tunes appear right away. Progress: listing, reading n of m,
  organizing, and what's queued. Subsonic's `getScanStatus` sees the same scan. The scanner
  commits every second, so other writes (stars, play counts) never wait long.
- **Tunes** (`/web/tracks`: paged, sorted by title, artist, date added, length or format, filtered by
  text, format and folder) and **Folders** (`/web/folder`: the source's directory tree, built once per
  classify and cached) exist because most of this music isn't organized in albums: collections like
  Modland, the Mod Archive or HVSC sort by composer (and format) with one file per tune, so the
  synthetic albums (keygen groups, artist or folder buckets) are kept for Subsonic clients but the
  web player's home page lists tunes instead.

## Users and rights

- `users.py`: config-file users (always valid, edited only in the file) plus web users in the
  catalog's `users` table with four rights (dl_original, dl_rendered, public_playlists, admin) and
  a `session_key` that's part of every session signature (a new password signs other browsers out).
  The last admin can't be demoted or deleted.
- Every request carries a `Who` (a `str` subclass: the user name, plus the account and whether an
  app password was used), so existing code that treats the user as a name keeps working.
- Enforced: `download` (original vs rendered), `/web/play` (playing a module in the browser fetches
  the original, so without that right it streams from the server), public playlists, admin-only
  endpoints. App passwords: `star`, `unstar`, `setRating`, `savePlayQueue` and playlist changes are
  refused (code 50); `scrobble` is allowed so plays count. App passwords don't open the web player.
- Passwords and app passwords are stored as given, because Subsonic's token login needs them.
- SSO (`api/accounts.py`): OpenID Connect code flow with PKCE, state and nonce; the ID token comes
  from the token endpoint over TLS and its issuer, audience, expiry and nonce are checked (no
  signature check, as Core 1.0 §3.1.3.7 allows for tokens received that way). Groups come from the
  ID token or userinfo. The session cookie stays SameSite=Strict, so the callback answers with a
  page that moves on to `/` (a cross-site redirect wouldn't carry the cookie).
- No standard library JWT/OIDC dependency is needed; everything is urllib + json.

## Cover art

Only pictures embedded in audio files (ID3 APIC, FLAC/Vorbis pictures, MP4 covr: anything ffprobe
reports as an attached picture). Modules and chiptune formats have none, so their songs and albums
carry no `coverArt` and clients show their own placeholder.

