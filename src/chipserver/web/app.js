// chipserver web player: browse, search, play through the server's own streams.
// Talks to the Subsonic API (/rest) with the session cookie set by /web/login.

import { ModPlayer, supported as modSupported } from "./modplayer.js";
import * as bigscreen from "./bigscreen.js";

const $ = (sel, el = document) => el.querySelector(sel);

// Build DOM without innerHTML: titles and names come from files and are never trusted as markup.
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}

const fmtTime = (s) => {
  s = Math.max(0, Math.floor(s || 0));
  const hh = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, "0");
  return hh ? `${hh}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
};
const enc = encodeURIComponent;

// ---- API ----------------------------------------------------------------------------------

class ApiError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

function restUrl(method, params = {}) {
  const q = new URLSearchParams({ v: "1.16.1", c: "chipserver-web", f: "json" });
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v)) v.forEach((x) => q.append(k, x));
    else if (v != null) q.set(k, v);
  }
  return `rest/${method}?${q}`;
}

async function api(method, params) {
  const r = await fetch(restUrl(method, params), { credentials: "same-origin" });
  const body = (await r.json())["subsonic-response"];
  if (body.status !== "ok") {
    if (body.error.code === 10 || body.error.code === 40) showLogin();
    throw new ApiError(body.error.code, body.error.message);
  }
  return body;
}

const coverUrl = (id, size = 300) => restUrl("getCoverArt", { id, size });
const AUDIO = (() => {
  const probe = document.createElement("audio");
  return probe.canPlayType('audio/ogg; codecs="opus"') ? "opus" : "mp3";
})();

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 4000);
}

// ---- sign in ------------------------------------------------------------------------------

function showLogin() {
  $("#app").hidden = true;
  $("#login").hidden = false;
  player.stop();
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = new URLSearchParams(new FormData(e.target));
  const r = await fetch("web/login", { method: "POST", body, credentials: "same-origin" });
  if (!r.ok) {
    $("#login-error").textContent = (await r.json()).error || "Sign-in failed";
    return;
  }
  e.target.reset();
  $("#login-error").textContent = "";
  start();
});

$("#logout").addEventListener("click", async () => {
  await fetch("web/logout", { method: "POST", credentials: "same-origin" });
  showLogin();
});

// ---- pieces of pages ----------------------------------------------------------------------

function albumTile(a) {
  return h("a", { class: "tile", href: `#/album/${enc(a.id)}` },
    h("img", { src: coverUrl(a.coverArt, 300), alt: "", loading: "lazy" }),
    h("span", { class: "tile-title" }, a.name),
    h("span", { class: "tile-sub" }, a.artist));
}

function artistLink(s) {
  return s.artistId ? h("a", { href: `#/artist/${enc(s.artistId)}` }, s.artist) : s.artist;
}

function starButton(item, kind) {
  const b = h("button", { class: "star" + (item.starred ? " on" : ""), type: "button",
    title: item.starred ? "Unstar" : "Star", "aria-pressed": item.starred ? "true" : "false" }, item.starred ? "★" : "☆");
  b.addEventListener("click", async (e) => {
    e.stopPropagation();
    const on = !b.classList.contains("on");
    const key = kind === "album" ? "albumId" : kind === "artist" ? "artistId" : "id";
    await api(on ? "star" : "unstar", { [key]: item.id });
    item.starred = on ? new Date().toISOString() : undefined;
    b.classList.toggle("on", on);
    b.textContent = on ? "★" : "☆";
    b.title = on ? "Unstar" : "Star";
    b.setAttribute("aria-pressed", String(on));
  });
  return b;
}

const DOWNLOADS = [["", "Original file"], ["opus", "Opus"], ["mp3", "MP3"], ["flac", "FLAC"], ["wav", "WAV"]];

function downloadMenu(song) {
  const menu = h("details", { class: "dl" },
    h("summary", { title: "Download as…", "aria-label": "Download as…" }, "⤓"),
    h("div", { class: "dl-menu" }, DOWNLOADS.map(([fmt, label]) =>
      h("a", { href: restUrl("download", { id: song.id, format: fmt || undefined }), download: "" },
        fmt ? label : `${label} (.${song.suffix})`))));
  menu.addEventListener("click", (e) => e.stopPropagation());
  return menu;
}

function songTable(songs, { showAlbum = true, showArtist = true } = {}) {
  const rows = songs.map((s, i) => {
    const tr = h("tr", { class: "song", dataset: { id: s.id }, tabindex: "0" },
      h("td", { class: "num" }, i + 1),
      h("td", { class: "title" }, s.title),
      showArtist && h("td", {}, artistLink(s)),
      showAlbum && h("td", {}, h("a", { href: `#/album/${enc(s.albumId)}` }, s.album)),
      h("td", { class: "fmt" }, h("span", { class: "badge" }, s.suffix)),
      h("td", { class: "dur" }, fmtTime(s.duration)),
      h("td", { class: "acts" }, starButton(s, "song"), downloadMenu(s)));
    const play = () => player.playList(songs, i);
    tr.addEventListener("dblclick", play);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter") play(); });
    tr.querySelector(".title").addEventListener("click", play);
    return tr;
  });
  return h("table", { class: "songs" },
    h("thead", {}, h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Title"),
      showArtist && h("th", {}, "Artist"), showAlbum && h("th", {}, "Album"),
      h("th", {}, "Format"), h("th", { class: "dur" }, "Length"), h("th", {}))),
    h("tbody", {}, rows));
}

function section(title, ...kids) {
  return h("section", { class: "section" }, h("h2", {}, title), ...kids);
}

// A grid of album tiles with a "More" button that fetches the next page.
function pagedAlbums(fetchPage, pageSize = 60) {
  const grid = h("div", { class: "grid" });
  const more = h("button", { class: "more", type: "button" }, "More");
  let offset = 0;
  async function load() {
    more.disabled = true;
    const albums = await fetchPage(offset, pageSize);
    grid.append(...albums.map(albumTile));
    offset += albums.length;
    more.hidden = albums.length < pageSize;
    more.disabled = false;
  }
  more.addEventListener("click", load);
  load();
  return h("div", {}, grid, more);
}

const albumList = (type, extra = {}) => (offset, size) =>
  api("getAlbumList2", { type, size, offset, ...extra }).then((r) => r.albumList2.album || []);

// ---- pages --------------------------------------------------------------------------------

const pages = {
  async home() {
    const view = h("div", {},
      h("div", { class: "page-head" }, h("h1", {}, "Home"),
        h("button", { type: "button", onclick: playRandom }, "Play 50 random tunes")));
    for (const [title, type] of [["Recently added", "newest"], ["Most played", "frequent"],
                                 ["Recently played", "recent"], ["Random albums", "random"]]) {
      const albums = (await api("getAlbumList2", { type, size: 12 })).albumList2.album || [];
      if (albums.length) {
        view.append(section(title, h("div", { class: "grid" }, albums.map(albumTile)),
          h("a", { class: "see-all", href: `#/albums/${type}` }, "See all")));
      }
    }
    return view;
  },

  async albums(type) {
    const titles = { newest: "Recently added", frequent: "Most played", recent: "Recently played",
      random: "Random albums", alphabeticalByName: "Albums A–Z", starred: "Starred albums" };
    return h("div", {}, h("h1", {}, titles[type] || "Albums"), pagedAlbums(albumList(type)));
  },

  async artists(letter) {
    const idx = (await api("getArtists")).artists.index || [];
    letter = letter || idx[0]?.name;
    const bar = h("nav", { class: "letters" }, idx.map((i) =>
      h("a", { href: `#/artists/${enc(i.name)}`, class: i.name === letter ? "on" : "" }, i.name)));
    const group = idx.find((i) => i.name === letter);
    const list = h("ul", { class: "artist-list" }, (group?.artist || []).map((a) =>
      h("li", {}, h("a", { href: `#/artist/${enc(a.id)}` }, a.name), h("span", { class: "count" }, a.albumCount))));
    return h("div", {}, h("h1", {}, "Artists"), bar, list);
  },

  async artist(id) {
    const a = (await api("getArtist", { id })).artist;
    return h("div", {},
      h("div", { class: "page-head" }, h("h1", {}, a.name), starButton(a, "artist")),
      h("div", { class: "grid" }, (a.album || []).map(albumTile)));
  },

  async album(id) {
    const a = (await api("getAlbum", { id })).album;
    const songs = a.song || [];
    return h("div", {},
      h("div", { class: "album-head" },
        h("img", { class: "album-cover", src: coverUrl(a.coverArt, 400), alt: "" }),
        h("div", {},
          h("p", { class: "kicker" }, a.genre || "Album"),
          h("h1", {}, a.name),
          h("p", {}, a.artistId ? h("a", { href: `#/artist/${enc(a.artistId)}` }, a.artist) : a.artist,
            ` · ${songs.length} tunes · ${fmtTime(a.duration)}`),
          h("div", { class: "buttons" },
            h("button", { type: "button", onclick: () => player.playList(songs, 0) }, "Play"),
            h("button", { type: "button", onclick: () => player.playList(shuffle([...songs]), 0) }, "Shuffle"),
            h("button", { type: "button", onclick: () => player.enqueue(songs) }, "Add to queue"),
            starButton(a, "album")))),
      songTable(songs, { showAlbum: false, showArtist: songs.some((s) => s.artist !== a.artist) }));
  },

  async genres() {
    const genres = ((await api("getGenres")).genres.genre || []).sort((x, y) => y.songCount - x.songCount);
    return h("div", {}, h("h1", {}, "Genres"),
      h("ul", { class: "genre-list" }, genres.map((g) =>
        h("li", {}, h("a", { href: `#/genre/${enc(g.value)}` }, g.value),
          h("span", { class: "count" }, `${g.songCount} tunes · ${g.albumCount} albums`)))));
  },

  async genre(name) {
    return h("div", {}, h("div", { class: "page-head" }, h("h1", {}, name),
      h("button", { type: "button", onclick: async () => {
        const songs = (await api("getRandomSongs", { size: 50, genre: name })).randomSongs.song || [];
        player.playList(songs, 0);
      } }, "Play 50 random")),
      pagedAlbums(albumList("byGenre", { genre: name })));
  },

  async starred() {
    const s = (await api("getStarred2")).starred2;
    const view = h("div", {}, h("h1", {}, "Starred"));
    if (s.artist?.length) view.append(section("Artists", h("ul", { class: "artist-list" }, s.artist.map((a) =>
      h("li", {}, h("a", { href: `#/artist/${enc(a.id)}` }, a.name))))));
    if (s.album?.length) view.append(section("Albums", h("div", { class: "grid" }, s.album.map(albumTile))));
    if (s.song?.length) view.append(section("Tunes", songTable(s.song)));
    if (!s.artist?.length && !s.album?.length && !s.song?.length) view.append(h("p", { class: "empty" }, "Nothing starred yet. Use ☆ on a tune, album or artist."));
    return view;
  },

  async playlists() {
    const pls = (await api("getPlaylists")).playlists.playlist || [];
    return h("div", {}, h("h1", {}, "Playlists"),
      pls.length ? h("ul", { class: "genre-list" }, pls.map((p) =>
        h("li", {}, h("a", { href: `#/playlist/${enc(p.id)}` }, p.name),
          h("span", { class: "count" }, `${p.songCount} tunes · ${fmtTime(p.duration)} · ${p.owner}`))))
        : h("p", { class: "empty" }, "No playlists. `chipserver sampler` makes a Format sampler playlist."));
  },

  async playlist(id) {
    const p = (await api("getPlaylist", { id })).playlist;
    const songs = p.entry || [];
    return h("div", {},
      h("div", { class: "page-head" }, h("h1", {}, p.name),
        h("button", { type: "button", onclick: () => player.playList(songs, 0) }, "Play")),
      p.comment ? h("p", { class: "sub" }, p.comment) : null,
      songTable(songs));
  },

  async now() {
    const s = player.song;
    if (!s) {
      return h("div", { class: "now" }, h("div", {},
        h("h1", {}, "Nothing playing"),
        h("div", { class: "buttons" }, h("button", { type: "button", onclick: playRandom, dataset: { autofocus: "" } }, "Play 50 random tunes"))));
    }
    return h("div", { class: "now" },
      h("img", { class: "now-cover", src: coverUrl(s.coverArt, 600), alt: "" }),
      h("div", { class: "now-info" },
        h("p", { class: "kicker" }, `${s.genre || s.suffix} · ${s.suffix} · ${player.engine === "mod" ? "in browser" : "server"}`),
        h("h1", {}, s.title),
        h("p", { class: "now-artist" }, artistLink(s), " · ", h("a", { href: `#/album/${enc(s.albumId)}` }, s.album)),
        h("div", { class: "now-progress" }, h("span", { id: "now-pos" }, fmtTime(player.position())),
          h("div", { class: "bar" }, h("div", { id: "now-bar" })), h("span", {}, fmtTime(s.duration))),
        h("div", { class: "buttons now-buttons" },
          h("button", { type: "button", id: "now-play", onclick: () => player.toggle(), dataset: { autofocus: "" } },
            player.paused ? "▶ Play" : "⏸ Pause"),
          h("button", { type: "button", onclick: () => player.prev() }, "⏮ Previous"),
          h("button", { type: "button", onclick: () => player.next() }, "Next ⏭"),
          h("button", { type: "button", onclick: () => toggleQueue() }, "Queue"),
          starButton(s, "song")),
        player.index + 1 < player.queue.length
          ? h("p", { class: "sub" }, `Next: ${player.queue[player.index + 1].title} – ${player.queue[player.index + 1].artist}`) : null));
  },

  async search(query) {
    $("#search").value = query;
    const r = (await api("search3", { query, artistCount: 20, albumCount: 30, songCount: 100 })).searchResult3;
    const view = h("div", {}, h("h1", {}, `Search: ${query}`));
    if (r.artist?.length) view.append(section("Artists", h("ul", { class: "artist-list" }, r.artist.map((a) =>
      h("li", {}, h("a", { href: `#/artist/${enc(a.id)}` }, a.name), h("span", { class: "count" }, a.albumCount))))));
    if (r.album?.length) view.append(section("Albums", h("div", { class: "grid" }, r.album.map(albumTile))));
    if (r.song?.length) view.append(section("Tunes", songTable(r.song)));
    if (!r.artist?.length && !r.album?.length && !r.song?.length) view.append(h("p", { class: "empty" }, "Nothing found."));
    return view;
  },
};

function shuffle(a) {
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

async function playRandom() {
  const songs = (await api("getRandomSongs", { size: 50 })).randomSongs.song || [];
  player.playList(songs, 0);
}

// ---- router -------------------------------------------------------------------------------

// in big-screen mode, coming back to a page puts focus back where it was
const lastFocus = new Map();      // hash -> href or data-id of the focused element
let currentHash = null;
function focusKey(el) {
  return el?.dataset?.id ? `[data-id="${CSS.escape(el.dataset.id)}"]`
    : el?.getAttribute?.("href") ? `[href="${CSS.escape(el.getAttribute("href"))}"]` : null;
}

let routeToken = 0;
async function route() {
  if (currentHash !== null && $("#view").contains(document.activeElement)) {
    const key = focusKey(document.activeElement);
    if (key) lastFocus.set(currentHash, key);
  }
  currentHash = location.hash;
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  const [name, ...args] = parts;
  const page = pages[name || "home"];
  const token = ++routeToken;
  const view = $("#view");
  for (const a of document.querySelectorAll(".nav a")) {
    a.classList.toggle("on", a.getAttribute("href") === `#/${name || ""}`);
  }
  if (!page) { view.replaceChildren(h("p", { class: "empty" }, "Page not found.")); return; }
  view.setAttribute("aria-busy", "true");
  try {
    const el = await page(...args);
    if (token !== routeToken) return;     // a newer navigation won
    view.replaceChildren(el);
    view.scrollTop = 0;
    view.focus({ preventScroll: true });
    if (big?.isBig()) {
      const back = lastFocus.has(location.hash) && view.querySelector(lastFocus.get(location.hash));
      const af = back || view.querySelector("[data-autofocus]");
      if (af) { af.focus({ preventScroll: true }); af.scrollIntoView({ block: "center" }); } else big.move("down");
    }
  } catch (e) {
    if (token === routeToken && !(e instanceof ApiError && (e.code === 10 || e.code === 40))) {
      view.replaceChildren(h("p", { class: "empty" }, `Couldn't load this page: ${e.message}`));
    }
  } finally {
    view.removeAttribute("aria-busy");
  }
}
// Back (controller B, Escape): close what's open, else go back within the player, never off it.
let navDepth = 0, goingBack = false;
window.addEventListener("hashchange", () => {
  if (goingBack) { goingBack = false; navDepth = Math.max(0, navDepth - 1); } else navDepth++;
  route();
});

function back() {
  const menu = document.querySelector("details.dl[open]");
  if (menu) { menu.removeAttribute("open"); menu.querySelector("summary").focus(); return; }
  if (!$("#queue").hidden) { toggleQueue(); return; }
  if (navDepth > 0) { goingBack = true; history.back(); }
  else if (location.hash && location.hash !== "#/") location.hash = "#/";
}

function toggleQueue() {
  const q = $("#queue");
  q.hidden = !q.hidden;
  if (!q.hidden && big?.isBig()) (q.querySelector("li.on .q-play") || q.querySelector(".q-play") || $("#queue-clear")).focus();
  else if (q.hidden && q.contains(document.activeElement)) big?.move("down");
}

let big = null;

$("#search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("#search").value.trim();
  if (q) location.hash = `#/search/${enc(q)}`;
});

// ---- player -------------------------------------------------------------------------------
// Two engines. Modules (whatever the server would render with libopenmpt) play in the browser
// with libopenmpt's WebAssembly build: the page fetches the original file and renders it here,
// with no server CPU and instant seeking. Everything else, or modules when that fails or is
// turned off, plays the server's stream in an <audio> element.
// The stream: the server sends a render while it is being made (no length yet, so the browser
// can't seek in it); once rendered, it serves the file with Range. Seeking to a part the browser
// can't reach asks the server again with timeOffset. Positions are offset + audio.currentTime.

const audio = $("#audio");
const mods = new ModPlayer();
const BROWSER_MODS = "browserMods";
const useBrowserMods = () => modSupported && localStorage.getItem(BROWSER_MODS) !== "0";
const playInfo = new Map();      // track id -> /web/play answer

async function howToPlay(id) {
  if (!playInfo.has(id)) {
    const r = await fetch(`web/play/${enc(id)}`, { credentials: "same-origin" });
    playInfo.set(id, r.ok ? await r.json() : { engine: "server" });
  }
  return playInfo.get(id);
}

const player = {
  queue: [], index: -1, offset: 0, scrobbled: false, seeking: false, engine: "audio", token: 0,

  get song() { return this.queue[this.index]; },

  playList(songs, i) {
    this.queue = [...songs];
    this.load(i);
    renderQueue();
  },

  enqueue(songs) {
    const wasEmpty = !this.queue.length;
    this.queue.push(...songs);
    renderQueue();
    toast(`Added ${songs.length} to the queue`);
    if (wasEmpty) this.load(0);
  },

  async load(i, offset = 0, { paused = false } = {}) {
    if (i < 0 || i >= this.queue.length) return;
    const token = ++this.token;
    this.index = i;
    this.scrobbled = offset > 0;
    const s = this.song;
    showNowPlaying(s);
    renderQueue();
    if (!offset) api("scrobble", { id: s.id, submission: "false" }).catch(() => {});
    if (useBrowserMods()) {
      try {
        const info = await howToPlay(s.id);
        if (token !== this.token) return;
        if (info.engine === "openmpt") {
          const r = await fetch(restUrl("download", { id: s.id }), { credentials: "same-origin" });
          if (!r.ok) throw new Error(`download: HTTP ${r.status}`);
          const bytes = await r.arrayBuffer();
          if (token !== this.token) return;
          this.stopAudio();
          await mods.load(bytes, info.subsong, offset);
          if (token !== this.token) return;
          this.engine = "mod";
          this.offset = 0;
          if (!paused) await mods.play();
          setPlaying(!paused);
          showEngine();
          return;
        }
      } catch (e) {
        if (token !== this.token) return;
        console.warn("in-browser playback failed, using the server stream:", e);
      }
    }
    mods.stop();
    this.engine = "audio";
    this.offset = offset;
    audio.src = restUrl("stream", { id: s.id, format: AUDIO, timeOffset: offset || undefined });
    if (!paused) audio.play().catch(() => {});
    showEngine();
  },

  get paused() { return this.engine === "mod" ? mods.paused : audio.paused; },

  play() {
    if (this.engine === "mod") mods.play().then(() => setPlaying(true));
    else audio.play().catch(() => {});
  },
  pause() {
    if (this.engine === "mod") { mods.pause(); setPlaying(false); }
    else audio.pause();
  },
  toggle() {
    if (!this.song) { playRandom(); return; }
    this.paused ? this.play() : this.pause();
  },
  next() { if (this.index + 1 < this.queue.length) this.load(this.index + 1); },
  prev() {
    if (this.position() > 3 || this.index === 0) this.seek(0);
    else this.load(this.index - 1);
  },
  stopAudio() { if (audio.getAttribute("src")) { audio.removeAttribute("src"); audio.load(); } },
  stop() { this.token++; this.stopAudio(); mods.stop(); setPlaying(false); },

  position() { return this.engine === "mod" ? mods.position() : this.offset + (audio.currentTime || 0); },
  duration() { return this.song ? this.song.duration : 0; },

  seek(t) {
    if (!this.song) return;
    t = Math.max(0, Math.min(t, this.duration() - 0.5));
    if (this.engine === "mod") { mods.seek(t); onTime(); return; }
    const local = t - this.offset;
    for (let r = 0; r < audio.seekable.length; r++) {
      if (local >= audio.seekable.start(r) && local <= audio.seekable.end(r)) {
        audio.currentTime = local;
        return;
      }
    }
    this.load(this.index, t, { paused: audio.paused });
  },
};

function setPlaying(on) {
  const np = $("#now-play");
  if (np) np.textContent = on ? "⏸ Pause" : "▶ Play";
  $("#play").textContent = on ? "⏸" : "▶";
  $("#play").setAttribute("aria-label", on ? "Pause" : "Play");
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = on ? "playing" : "paused";
}

function showEngine() {
  const s = player.song;
  if (!s) return;
  const where = player.engine === "mod" ? "in browser" : "server";
  $("#np-artist").textContent = `${s.artist} · ${s.suffix} · ${where}`;
  $("#np-artist").title = player.engine === "mod"
    ? "Rendered in this browser with libopenmpt (WebAssembly)" : "Rendered by the server";
}

function showNowPlaying(s) {
  const cover = $("#np-cover");
  cover.src = coverUrl(s.coverArt, 120);
  cover.hidden = false;
  const title = $("#np-title"), artist = $("#np-artist");
  title.textContent = s.title;
  title.href = "#/now";
  artist.textContent = `${s.artist} · ${s.suffix}`;
  artist.href = s.artistId ? `#/artist/${enc(s.artistId)}` : "#/";
  $("#t-total").textContent = fmtTime(s.duration);
  $("#seek").max = s.duration;
  $("#seek").value = 0;
  $("#t-now").textContent = fmtTime(0);
  document.title = `${s.title} – ${s.artist} · chipserver`;
  if ("mediaSession" in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({ title: s.title, artist: s.artist, album: s.album,
      artwork: [{ src: new URL(coverUrl(s.coverArt, 512), location.href).href, sizes: "512x512", type: "image/png" }] });
  }
  for (const tr of document.querySelectorAll("tr.song")) tr.classList.toggle("playing", tr.dataset.id === s.id);
  if (location.hash === "#/now") route();
}

function renderQueue() {
  const list = $("#queue-list");
  list.replaceChildren(...player.queue.map((s, i) => {
    const li = h("li", { class: i === player.index ? "on" : "" },
      h("button", { type: "button", class: "q-play", onclick: () => player.load(i) },
        h("span", { class: "q-title" }, s.title), h("span", { class: "q-sub" }, `${s.artist} · ${fmtTime(s.duration)}`)),
      h("button", { type: "button", class: "q-remove", title: "Remove", "aria-label": `Remove ${s.title}`, onclick: () => {
        player.queue.splice(i, 1);
        if (i < player.index) player.index--;
        else if (i === player.index) { player.index--; player.next(); }
        renderQueue();
      } }, "✕"));
    return li;
  }));
}

function onTime() {
  if (!player.song) return;
  const pos = player.position();
  if (!player.seeking) $("#seek").value = pos;
  $("#t-now").textContent = fmtTime(pos);
  const d = player.duration();
  const bar = $("#now-bar");
  if (bar) { bar.style.width = `${d ? Math.min(100, (pos / d) * 100) : 0}%`; $("#now-pos").textContent = fmtTime(pos); }
  if (!player.scrobbled && d && (pos > d / 2 || pos > 240)) {
    player.scrobbled = true;
    api("scrobble", { id: player.song.id, submission: "true" }).catch(() => {});
  }
}

audio.addEventListener("timeupdate", () => { if (player.engine === "audio") onTime(); });
setInterval(() => { if (player.engine === "mod" && !mods.paused) onTime(); }, 250);
audio.addEventListener("ended", () => player.next());
mods.onended = () => player.next();
audio.addEventListener("play", () => setPlaying(true));
audio.addEventListener("pause", () => { if (player.engine === "audio") setPlaying(false); });
audio.addEventListener("error", () => {
  if (!player.song || !audio.getAttribute("src")) return;   // stopped on purpose
  toast(`Couldn't play "${player.song.title}"; skipping`);
  setTimeout(() => player.next(), 1500);
});

const seek = $("#seek");
seek.addEventListener("input", () => { player.seeking = true; $("#t-now").textContent = fmtTime(seek.value); });
seek.addEventListener("change", () => { player.seeking = false; player.seek(Number(seek.value)); });

const volume = $("#volume");
volume.value = localStorage.getItem("volume") ?? 0.8;
const applyVolume = () => { audio.volume = volume.value; mods.setVolume(volume.value); };
applyVolume();
volume.addEventListener("input", () => { applyVolume(); localStorage.setItem("volume", volume.value); });

const modToggle = $("#browser-mods");
modToggle.checked = useBrowserMods();
modToggle.disabled = !modSupported;
modToggle.addEventListener("change", () => {
  localStorage.setItem(BROWSER_MODS, modToggle.checked ? "1" : "0");
  if (player.song) player.load(player.index, player.position(), { paused: player.paused });
});

$("#play").addEventListener("click", () => player.toggle());
$("#next").addEventListener("click", () => player.next());
$("#prev").addEventListener("click", () => player.prev());
$("#queue-toggle").addEventListener("click", () => toggleQueue());
$("#queue-clear").addEventListener("click", () => {
  player.queue = player.song ? [player.song] : [];
  player.index = player.queue.length ? 0 : -1;
  renderQueue();
});

if ("mediaSession" in navigator) {
  navigator.mediaSession.setActionHandler("play", () => player.play());
  navigator.mediaSession.setActionHandler("pause", () => player.pause());
  navigator.mediaSession.setActionHandler("nexttrack", () => player.next());
  navigator.mediaSession.setActionHandler("previoustrack", () => player.prev());
}

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === " " && !e.target.closest("button, a, summary, tr")) { e.preventDefault(); player.toggle(); }
  else if (e.key === "ArrowRight" && e.shiftKey) player.next();
  else if (e.key === "ArrowLeft" && e.shiftKey) player.prev();
  else if (e.key === "/") { e.preventDefault(); $("#search").focus(); }
});

big = bigscreen.setup({ player, toggleQueue, back });

// for debugging in the console
window.chipserver = { player, mods, api, big };

// ---- start --------------------------------------------------------------------------------

async function start() {
  const r = await fetch("web/me", { credentials: "same-origin" });
  if (!r.ok || !(await r.json()).user) { showLogin(); return; }
  $("#login").hidden = true;
  $("#app").hidden = false;
  route();
}
start();
