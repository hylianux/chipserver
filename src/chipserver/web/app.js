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

async function webJson(path, params = {}, body) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== "") q.set(k, v);
  const r = await fetch(`web/${path}${q.size ? `?${q}` : ""}`, body === undefined ? { credentials: "same-origin" }
    : { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (r.status === 401) { showLogin(); throw new ApiError(10, "Not signed in"); }
  let data;
  try { data = await r.json(); } catch { throw new Error(`The server answered with an error (HTTP ${r.status})`); }
  if (!r.ok || data.error) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
let me = { admin: false };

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
  const sso = me?.sso_provider, local = me?.local_login !== false;
  $("#sso-button").hidden = !sso;
  if (sso) $("#sso-button").textContent = `Sign in with ${sso.name}`;
  for (const el of $("#login-form").querySelectorAll("label, #login-submit")) el.hidden = !local;
  $("#show-password").hidden = local;
}
$("#show-password").addEventListener("click", () => {
  for (const el of $("#login-form").querySelectorAll("label, #login-submit")) el.hidden = false;
  $("#show-password").hidden = true;
});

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

// ---- first run: create the admin ----------------------------------------------------------

function showSetup() {
  $("#app").hidden = true;
  $("#login").hidden = true;
  $("#setup").hidden = false;
  $("#setup-code-label").hidden = !me.setup_needs_code;
  $("#setup-form [name=code]").required = !!me.setup_needs_code;
  $("#setup-form [name=name]").focus();
}

$("#setup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  if (f.password !== f.confirm) { $("#setup-error").textContent = "The passwords don't match"; return; }
  const r = await fetch("web/setup", { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(f) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { $("#setup-error").textContent = d.error || `Setup failed (HTTP ${r.status})`; return; }
  e.target.reset();
  $("#setup").hidden = true;
  location.hash = "#/admin/library";      // next: add music
  start();
});

// the account menu: closes on a choice, a click elsewhere, or Escape (see back())
document.addEventListener("click", (e) => {
  const m = $("#user-menu");
  if (m.open && (!m.contains(e.target) || e.target.closest(".user-menu-panel a, .user-menu-panel button"))) m.open = false;
});

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const open = document.querySelector("details.dl[open], details.user-menu[open]");
  if (open) { e.preventDefault(); open.open = false; open.querySelector("summary").focus(); }
});

$("#logout").addEventListener("click", async () => {
  await fetch("web/logout", { method: "POST", credentials: "same-origin" });
  showLogin();
});

// ---- pieces of pages ----------------------------------------------------------------------

function albumTile(a) {
  return h("a", { class: "tile", href: `#/album/${enc(a.id)}` },
    a.coverArt ? h("img", { src: coverUrl(a.coverArt, 300), alt: "", loading: "lazy" })
      : h("div", { class: "tile-art", "aria-hidden": "true" }, h("span", {}, a.genre || ""), h("b", {}, `${a.songCount} tunes`)),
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

function downloadLinks(song) {
  return DOWNLOADS.filter(([fmt]) => (fmt ? me.dl_rendered : me.dl_original) !== false).map(([fmt, label]) =>
    h("a", { href: restUrl("download", { id: song.id, format: fmt || undefined }), download: "",
      title: fmt ? `Rendered to ${label}` : "The tracker file itself, as it is on disk" },
      fmt ? `Rendered ${label}` : `${label} (.${song.suffix})`));
}

function downloadMenu(song, { up = false, label = "⤓" } = {}) {
  if (me.dl_original === false && me.dl_rendered === false) return null;
  const menu = h("details", { class: "dl" + (up ? " up" : "") },
    h("summary", { title: "Download: the original file, or rendered audio", "aria-label": "Download" }, label),
    h("div", { class: "dl-menu" }, downloadLinks(song)));
  menu.addEventListener("click", (e) => e.stopPropagation());
  return menu;
}

function songRows(songs, { showAlbum = true, showArtist = true, start = 0, all = songs } = {}) {
  return songs.map((s, j) => {
    const i = start + j;
    const tr = h("tr", { class: "song" + (player.song?.id === s.id ? " playing" : ""), dataset: { id: s.id }, tabindex: "0" },
      h("td", { class: "num" }, i + 1),
      h("td", { class: "title" }, s.title),
      showArtist && h("td", {}, artistLink(s)),
      showAlbum && h("td", {}, h("a", { href: `#/album/${enc(s.albumId)}` }, s.album)),
      h("td", { class: "fmt" }, h("span", { class: "badge" }, s.suffix)),
      h("td", { class: "dur" }, fmtTime(s.duration)),
      h("td", { class: "acts" }, starButton(s, "song"), downloadMenu(s)));
    const play = () => player.playList(all, i);
    tr.addEventListener("dblclick", play);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter") play(); });
    tr.querySelector(".title").addEventListener("click", play);
    return tr;
  });
}

function songTable(songs, opts = {}) {
  const { showAlbum = true, showArtist = true } = opts;
  const rows = songRows(songs, opts);
  return h("table", { class: "songs" },
    h("thead", {}, h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Title"),
      showArtist && h("th", {}, "Artist"), showAlbum && h("th", {}, "Album"),
      h("th", {}, "Format"), h("th", { class: "dur" }, "Length"), h("th", {}))),
    h("tbody", {}, rows));
}

// The tune list with search, sort and filters (Tunes page, and one system or format).
async function tuneBrowser({ heading, sort = "title", fixed = {}, above = [] }) {
  const f = await webJson("filters");
  const state = { sort, q: "", format: "", source: "", ...fixed };
  const opt = (value, label, cur) => h("option", { value, selected: value === cur }, label);
  const head = h("h1", {}, heading);
  const count = h("span", { class: "sub" });
  const body = h("tbody");
  const more = h("button", { class: "more", type: "button" }, "More");
  const list = [];
  let total = 0, token = 0;
  async function load(reset) {
    const my = reset ? ++token : token;
    if (reset) { list.length = 0; body.replaceChildren(); }
    more.disabled = true;
    const r = await webJson("tracks", { ...state, offset: list.length, size: 100 });
    if (my !== token) return;
    total = r.total;
    const start = list.length;
    list.push(...r.song);
    body.append(...songRows(r.song, { start, all: list }));
    count.textContent = `${total.toLocaleString()} tunes`;
    more.hidden = list.length >= total;
    more.disabled = false;
  }
  let typing;
  const search = h("input", { type: "search", placeholder: "Filter by title, artist, file name…", "aria-label": "Filter tunes",
    oninput: (e) => { clearTimeout(typing); typing = setTimeout(() => { state.q = e.target.value.trim(); load(true); }, 250); } });
  const sel = (key, options, label) => h("select", { "aria-label": label,
    onchange: (e) => { state[key] = e.target.value; load(true); } }, options);
  const bar = h("div", { class: "filters" }, search,
    sel("sort", [opt("title", "Title A–Z", sort), opt("artist", "Artist", sort), opt("added", "Recently added", sort),
                 opt("length", "Longest", sort), opt("format", "Format", sort),
                 fixed.system ? null : opt("system", "System", sort)], "Sort by"),
    fixed.system ? null : sel("format", [opt("", "All formats", ""), ...f.formats.map((x) => opt(x.name, `${x.name} (${x.count.toLocaleString()})`, ""))], "Format"),
    f.sources.length > 1 ? sel("source", [opt("", "All folders", ""), ...f.sources.map((x) => opt(x.name, x.label, ""))], "Folder") : null,
    h("button", { type: "button", onclick: () => player.playList(list, 0) }, "Play these"),
    h("button", { type: "button", onclick: () => player.playList(shuffle([...list]), 0) }, "Shuffle these"));
  more.addEventListener("click", () => load(false));
  await load(true);
  return h("div", {}, ...above, h("div", { class: "page-head" }, head, count), bar,
    h("table", { class: "songs" },
      h("thead", {}, h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Title"), h("th", {}, "Artist"),
        h("th", {}, "Album"), h("th", {}, "Format"), h("th", { class: "dur" }, "Length"), h("th", {}))),
      body), more);
}

function fmtHours(secs) {
  const hrs = secs / 3600;
  return hrs >= 10 ? `${Math.round(hrs).toLocaleString()} hours` : hrs >= 1 ? `${hrs.toFixed(1)} hours` : `${Math.round(secs / 60)} minutes`;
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
    const f = await webJson("filters");
    const view = h("div", {}, h("div", { class: "page-head" }, h("h1", {}, "Home"),
      f.total ? h("button", { type: "button", onclick: playRandom, dataset: { autofocus: "" } }, "Play 50 random tunes") : null));
    if (!f.total) {
      view.append(h("div", { class: "empty-library" },
        h("p", {}, "There's no music here yet."),
        me.admin ? h("p", {}, h("a", { class: "button", href: "#/admin" }, "Add a music folder"))
          : h("p", { class: "sub" }, "An admin can add music folders on the Library page.")));
      return view;
    }
    view.append(h("p", { class: "sub" }, `${f.total.toLocaleString()} tunes in ${f.formats.length} formats. `,
      h("a", { href: "#/tunes" }, "Browse all tunes"), " · ", h("a", { href: "#/folders" }, "Browse folders")));
    const [played, added, random] = await Promise.all([
      webJson("tracks", { sort: "played", size: 10 }),
      webJson("tracks", { sort: "added", size: 10 }),
      api("getRandomSongs", { size: 10 }).then((r) => r.randomSongs.song || []),
    ]);
    if (played.song.length) view.append(section("Recently played", songTable(played.song)));
    view.append(section("Recently added", songTable(added.song),
      h("a", { class: "see-all", href: "#/tunes/added" }, "See all")));
    view.append(section("Some random tunes", songTable(random)));
    return view;
  },

  async tunes(sort = "title") { return tuneBrowser({ heading: "Tunes", sort }); },

  async systems(sort = "count") {
    const { systems } = await webJson("systems");
    const total = systems.reduce((n, s) => n + s.count, 0);
    const list = h("div", { class: "systems" });
    const sorts = [["count", "Most tunes"], ["name", "A–Z"], ["length", "Longest"]];
    const bar = h("div", { class: "filters", role: "group", "aria-label": "Sort systems" });
    function render() {
      const by = { count: (a, b) => b.count - a.count, name: (a, b) => a.name.localeCompare(b.name),
                   length: (a, b) => b.seconds - a.seconds }[sort];
      bar.replaceChildren(h("span", { class: "sub" }, "Sort:"), ...sorts.map(([k, label]) =>
        h("button", { type: "button", "aria-pressed": String(k === sort), class: k === sort ? "on" : "",
          onclick: () => { sort = k; history.replaceState(null, "", `#/systems/${k}`); render(); } }, label)));
      list.replaceChildren(...[...systems].sort(by).map((s) => h("section", { class: "system" },
        h("div", { class: "system-head" },
          h("h2", {}, h("a", { href: `#/system/${enc(s.name)}` }, s.name)),
          h("span", { class: "sub" }, `${s.count.toLocaleString()} tunes · ${fmtHours(s.seconds)}`)),
        h("ul", { class: "format-chips" }, s.formats.map((f) => h("li", {},
          h("a", { href: `#/system/${enc(s.name)}/${enc(f.key)}`, title: `.${f.key}` },
            f.name, h("span", { class: "count" }, f.count.toLocaleString()))))))));
    }
    render();
    return h("div", {}, h("div", { class: "page-head" }, h("h1", {}, "Systems"),
        h("span", { class: "sub" }, `${total.toLocaleString()} tunes on ${systems.length} systems`)),
      h("p", { class: "sub" }, "The computer or console each tune was written for, worked out from its format."),
      bar, list);
  },

  async system(name, fmt = "") {
    const { systems } = await webJson("systems");
    const s = systems.find((x) => x.name === name);
    const f = s?.formats.find((x) => x.key === fmt);
    const chips = s && s.formats.length > 1 ? h("ul", { class: "format-chips" },
      h("li", {}, h("a", { href: `#/system/${enc(name)}`, class: fmt ? "" : "on" }, "All formats")),
      s.formats.map((x) => h("li", {}, h("a", { href: `#/system/${enc(name)}/${enc(x.key)}`, class: x.key === fmt ? "on" : "" },
        x.name, h("span", { class: "count" }, x.count.toLocaleString()))))) : null;
    return tuneBrowser({ heading: f ? `${name}: ${f.name}` : name, fixed: { system: name, fmt },
      above: [h("p", {}, h("a", { href: "#/systems" }, "← Systems")), chips] });
  },

  genres() { location.replace("#/systems"); return h("div"); },
  genre(name) { return pages.system(name); },

  async folders(source = "", ...rest) {
    const path = rest.join("/");
    const r = await webJson("folder", { source, path, size: 300 });
    const crumbs = [h("a", { href: "#/folders" }, "Folders")];
    if (r.source) {
      crumbs.push(" / ", h("a", { href: `#/folders/${enc(r.source)}` }, r.label));
      let acc = "";
      for (const part of r.path ? r.path.split("/") : []) {
        acc = acc ? `${acc}/${part}` : part;
        crumbs.push(" / ", h("a", { href: `#/folders/${enc(r.source)}/${acc.split("/").map(enc).join("/")}` }, part));
      }
    }
    const view = h("div", {}, h("nav", { class: "crumbs" }, crumbs));
    if (r.dirs.length) {
      view.append(h("ul", { class: "folder-list" }, r.dirs.map((d) =>
        h("li", {}, h("a", { href: `#/folders/${enc(d.source)}/${d.path ? d.path.split("/").map(enc).join("/") : ""}` }, "📁 ", d.name),
          h("span", { class: "count" }, `${d.count.toLocaleString()} tunes`)))));
    }
    if (r.song.length) {
      const list = [...r.song];
      const body = h("tbody", {}, songRows(list, { all: list }));
      const more = h("button", { class: "more", type: "button", hidden: list.length >= r.total }, "More");
      more.addEventListener("click", async () => {
        const n = await webJson("folder", { source, path, offset: list.length, size: 300 });
        const start = list.length;
        list.push(...n.song);
        body.append(...songRows(n.song, { start, all: list }));
        more.hidden = list.length >= r.total;
      });
      view.append(h("div", { class: "page-head" }, h("h2", {}, `${r.total.toLocaleString()} tunes here`),
        h("button", { type: "button", onclick: () => player.playList(list, 0) }, "Play"),
        h("button", { type: "button", onclick: () => player.playList(shuffle([...list]), 0) }, "Shuffle")),
        h("table", { class: "songs" },
          h("thead", {}, h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Title"), h("th", {}, "Artist"),
            h("th", {}, "Album"), h("th", {}, "Format"), h("th", { class: "dur" }, "Length"), h("th", {}))), body), more);
    }
    if (!r.dirs.length && !r.song.length) view.append(h("p", { class: "empty" }, "Nothing here."));
    return view;
  },

  async albums(type = "alphabeticalByName") {
    const titles = { alphabeticalByName: "A–Z", newest: "Recently added", frequent: "Most played",
      recent: "Recently played", random: "Random", starred: "Starred" };
    return h("div", {}, h("h1", {}, "Albums"),
      h("p", { class: "sub" }, "Keygen groups get one album each; other tunes are grouped by artist, or by folder when the artist isn't known."),
      h("nav", { class: "letters" }, Object.entries(titles).map(([k, v]) =>
        h("a", { href: `#/albums/${k}`, class: k === type ? "on" : "" }, v))),
      pagedAlbums(albumList(type)));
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
        a.coverArt ? h("img", { class: "album-cover", src: coverUrl(a.coverArt, 400), alt: "" }) : null,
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
      s.coverArt ? h("img", { class: "now-cover", src: coverUrl(s.coverArt, 600), alt: "" }) : null,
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
        downloadLinks(s).length ? h("div", { class: "now-downloads" }, h("span", { class: "sub" }, "Download: "), downloadLinks(s)) : null,
        player.index + 1 < player.queue.length
          ? h("p", { class: "sub" }, `Next: ${player.queue[player.index + 1].title} – ${player.queue[player.index + 1].artist}`) : null));
  },

  admin(tab = "library", ...rest) {
    return tab === "users" ? pages.users() : tab === "settings" ? pages.settings()
      : tab === "unreadable" ? pages.unreadable(...rest) : pages.library();
  },

  async unreadable(source, key) {
    if (!me.admin) return h("p", { class: "empty" }, "Only admins can see this.");
    const first = await webJson("admin/unreadable", { source, key, size: 200 });
    key = key || first.groups[0]?.key;
    const view = h("div", { class: "library" }, adminTabs("library"),
      h("p", {}, h("a", { href: "#/admin/library" }, "← Music folders")),
      h("div", { class: "page-head" }, h("h2", {}, `Unreadable files in ${first.label}`),
        first.total ? h("button", { type: "button", onclick: async () => {
          try { await webJson("admin/scan", {}, { source, failed: true }); toast(`Reading ${first.label}'s unreadable files again`); location.hash = "#/admin/library"; }
          catch (e) { toast(e.message); }
        } }, "Read these again") : null),
      h("p", { class: "sub" }, first.total
        ? `${first.total.toLocaleString()} file${first.total === 1 ? "" : "s"} couldn't be read, for ${first.groups.length} reason${first.groups.length === 1 ? "" : "s"}. Pick a reason to see its files; open a file for the details.`
        : "Every file in this folder could be read."));
    if (!first.total) return view;
    const list = h("div", { class: "why-files" });
    const more = h("div");
    const groups = h("div", { class: "why-groups" }, first.groups.map((g) => h("button", {
      type: "button", class: `why-group${g.key === key ? " on" : ""}`, dataset: { key: g.key }, "aria-pressed": String(g.key === key),
      onclick: () => show(g.key) },
      h("span", {}, h("span", { class: "count" }, g.count.toLocaleString()), " · ", h("b", {}, g.headline)),
      h("span", { class: "sub" }, Object.entries(g.exts).sort((a, b) => b[1] - a[1]).map(([x, n]) => `.${x} ×${n}`).join("  ")),
      h("span", { class: "sub" }, g.explanation))));
    const fmtSize = (n) => n < 1024 ? `${n} bytes` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
    function fileRow(f) {
      const slash = f.relpath.lastIndexOf("/");
      const dl = `web/admin/unreadable/file?${new URLSearchParams({ source, relpath: f.relpath })}`;
      return h("details", { class: "why-file" },
        h("summary", {}, h("span", { class: "name" }, slash >= 0 ? h("span", { class: "dir" }, f.relpath.slice(0, slash + 1)) : null,
          f.relpath.slice(slash + 1)), h("span", { class: "sub" }, fmtSize(f.size))),
        h("div", { class: "detail" },
          h("p", {}, h("b", {}, f.headline), ". ", f.explanation),
          f.inside && f.inside !== "empty" && f.inside !== "zeros" ? h("p", {}, `Looking inside: it starts like ${f.inside}.`) : null,
          f.message ? h("div", {}, h("p", { class: "sub" }, "What the players said:"),
            h("div", { class: "msg" }, f.message.split("; ").join("\n"))) : null,
          h("p", { class: "sub" }, `${f.size.toLocaleString()} bytes · changed ${new Date(f.mtime * 1000).toLocaleString()}`),
          h("p", {}, h("a", { class: "button", href: dl, download: "" }, "Download the original"))));
    }
    async function show(k, offset = 0) {
      key = k;
      for (const b of groups.children) { b.classList.toggle("on", b.dataset.key === k); b.setAttribute("aria-pressed", String(b.dataset.key === k)); }
      history.replaceState(null, "", `#/admin/unreadable/${enc(source)}/${enc(k)}`);
      currentHash = location.hash;
      const d = offset === 0 && k === first.key ? first : await webJson("admin/unreadable", { source, key: k, offset, size: 200 });
      if (offset === 0) list.replaceChildren();
      list.append(...d.files.map(fileRow));
      const shown = offset + d.files.length;
      more.replaceChildren(shown < d.matching ? h("button", { type: "button", onclick: () => show(k, shown) },
        `Show more (${(d.matching - shown).toLocaleString()} left)`) : "");
    }
    view.append(groups, list, more);
    await show(key);
    return view;
  },

  async settings() {
    const PREFER = { gme: "NES, SNES, Game Boy, Atari… (gme)", sid: "C64 SID", hvl: "AHX / HivelyTracker",
      sc68: "Atari ST / Amiga SC68", midi: "MIDI", adplug: "AdLib FM", asap: "Atari 8-bit (ASAP)",
      v2m: "Farbrausch V2", uade: "Amiga replayers (UADE)" };
    if (!me.admin) return h("p", { class: "empty" }, "Only admins can change settings.");
    const view = h("div", { class: "library" }, adminTabs("settings"));
    const d = await webJson("admin/settings");
    const s = d.settings, locked = new Set(d.locked);
    const lockNote = (key) => locked.has(key) ? h("span", { class: "locked" }, ` (set in the config file)`) : null;
    const input = (attrs) => h("input", attrs);
    const f = {
      open: input({ type: "checkbox", checked: s.open }),
      stream_format: h("select", {}, ["opus", "mp3", "flac", "wav"].map((x) => h("option", { value: x, selected: x === s.stream_format },
        { opus: "Opus (small, best quality for the size)", mp3: "MP3 (plays everywhere)", flac: "FLAC (lossless, large)", wav: "WAV (uncompressed)" }[x]))),
      stream_bitrate: input({ type: "number", min: 32, max: 512, step: 8, value: s.stream_bitrate }),
      prefer: Object.fromEntries(Object.keys(PREFER).map((k) => [k, input({ type: "checkbox", checked: s.prefer_recordings.includes(k) })])),
      soundfont: input({ type: "text", value: s.soundfont, placeholder: "the first one found in /usr/share", spellcheck: false }),
      max_renders: input({ type: "number", min: 1, max: 64, value: s.max_renders }),
      cache_max_mb: input({ type: "number", min: 100, step: 100, value: s.cache_max_mb }),
      scan_threads: input({ type: "number", min: 1, max: 128, value: s.scan_threads }),
    };
    const sso = s.sso;
    const g = {
      enabled: input({ type: "checkbox", checked: sso.enabled }),
      name: input({ type: "text", value: sso.name, maxlength: 40 }),
      issuer: input({ type: "text", value: sso.issuer, placeholder: "https://auth.example.com/application/o/chipserver/", spellcheck: false }),
      client_id: input({ type: "text", value: sso.client_id, spellcheck: false, autocomplete: "off" }),
      client_secret: input({ type: "password", value: "", autocomplete: "new-password",
        placeholder: sso.client_secret_set ? "saved (leave empty to keep it)" : "" }),
      admin_group: input({ type: "text", value: sso.admin_group, placeholder: "e.g. chipserver admins" }),
      create_users: input({ type: "checkbox", checked: sso.create_users }),
      local_login: input({ type: "checkbox", checked: sso.local_login }),
      public_url: input({ type: "text", value: sso.public_url, placeholder: "only if the server can't tell its own address", spellcheck: false }),
    };
    const ssoFields = h("div", { class: "settings", hidden: !sso.enabled },
      h("label", {}, "Button says", h("span", {}, "Sign in with ", g.name)),
      h("label", {}, "Issuer", g.issuer),
      h("p", { class: "help" }, "In authentik: Applications → Providers → your OAuth2/OpenID provider → “OpenID Configuration Issuer”."),
      h("label", {}, "Client ID", g.client_id), h("label", {}, "Client secret", g.client_secret),
      h("p", { class: "help" }, `Redirect URI to enter in the provider: ${location.origin}${location.pathname.replace(/[^/]*$/, "")}web/sso/callback`),
      h("label", {}, "Admin group", g.admin_group),
      h("label", { class: "check" }, g.create_users, " Give people an account here the first time they sign in"),
      h("label", { class: "check" }, g.local_login, " Accounts made here may still sign in with a password"),
      h("label", {}, "Public address", g.public_url));
    g.enabled.addEventListener("change", () => { ssoFields.hidden = !g.enabled.checked; });
    const fs = (key, legend, ...kids) => h("fieldset", { disabled: locked.has(key) }, h("legend", {}, legend, lockNote(key)), ...kids);
    const msg = h("span", { class: "sub", role: "status" });
    const form = h("form", { class: "settings", onsubmit: async (e) => {
      e.preventDefault();
      const body = {
        open: f.open.checked, stream_format: f.stream_format.value, stream_bitrate: +f.stream_bitrate.value,
        prefer_recordings: Object.entries(f.prefer).filter(([, b]) => b.checked).map(([k]) => k),
        soundfont: f.soundfont.value, max_renders: +f.max_renders.value, cache_max_mb: +f.cache_max_mb.value,
        scan_threads: +f.scan_threads.value,
        sso: { enabled: g.enabled.checked, name: g.name.value, issuer: g.issuer.value, client_id: g.client_id.value,
          client_secret: g.client_secret.value, admin_group: g.admin_group.value, create_users: g.create_users.checked,
          local_login: g.local_login.checked, public_url: g.public_url.value },
      };
      for (const k of locked) delete body[k];
      if (locked.has("prefer_recordings")) delete body.prefer_recordings;
      try {
        await webJson("admin/settings", {}, body);
        g.client_secret.value = "";
        msg.textContent = "Saved. The changes are already in effect.";
        toast("Settings saved");
        const r = await fetch("web/me", { credentials: "same-origin" });
        if (r.ok) me = await r.json();
      } catch (err) { msg.textContent = ""; toast(err.message); }
    } },
      fs("open", "Signing in",
        h("label", { class: "check" }, f.open, " Open mode: no sign-in; anyone who can reach this server can use it, as an admin"),
        h("p", { class: "help" }, "Only for a server that nobody else can reach. Leave it off on a network.")),
      fs("stream_format", "Streaming",
        h("label", {}, "Format", f.stream_format),
        h("label", {}, "Bitrate (kbit/s)", f.stream_bitrate),
        h("p", { class: "help" }, "For tunes the server plays for the client. Opus and MP3 use the bitrate; FLAC and WAV don't. Apps can ask for something else.")),
      fs("prefer_recordings", "Recordings or emulation",
        h("p", { class: "help" }, "When a folder of recordings has the same tune, play the recording instead of emulating it for:"),
        ...Object.entries(f.prefer).map(([k, b]) => h("label", { class: "check" }, b, " ", PREFER[k]))),
      fs("soundfont", "MIDI", h("label", {}, "Soundfont", f.soundfont)),
      fs("max_renders", "Rendering",
        h("label", {}, "Renders at once", f.max_renders),
        h("label", {}, "Cache size (MB)", f.cache_max_mb),
        h("p", { class: "help" }, `Rendered tunes are kept in ${d.data_dir}/cache, oldest removed first.`)),
      fs("scan_threads", "Scanning", h("label", {}, "Files read at once", f.scan_threads),
        h("p", { class: "help" }, "More is faster on network folders; fewer is gentler on a slow disk.")),
      fs("sso", "Single sign-on (authentik, Keycloak, …)",
        h("label", { class: "check" }, g.enabled, " Let people sign in with an OpenID Connect provider"), ssoFields),
      h("p", { class: "help" }, d.config_file
        ? `Settings marked “set in the config file” come from ${d.config_file}; change them there and restart. Everything else is saved in ${d.data_dir}/settings.json.`
        : `Saved in ${d.data_dir}/settings.json. A config file is optional; whatever it sets takes priority over this page.`),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "primary" }, "Save settings"), msg));
    view.append(form);
    return view;
  },

  async library() {
    if (!me.admin) return h("p", { class: "empty" }, "Only admins can change the library.");
    const view = h("div", { class: "library" }, adminTabs("library"));
    const status = h("div", { class: "scan-status", role: "status" });
    const list = h("div");
    let data;

    async function refresh() {
      data = await webJson("admin/sources");
      list.replaceChildren(data.sources.length ? h("table", { class: "sources" },
        h("thead", {}, h("tr", {}, h("th", {}, "Folder"), h("th", {}, "Kind"), h("th", {}, "Files"), h("th", {}, "Tunes"), h("th", {}))),
        h("tbody", {}, data.sources.map((s) => h("tr", {},
          h("td", {}, h("b", {}, s.label), h("br"), h("span", { class: "sub" }, s.path),
            s.exists ? null : h("span", { class: "warn" }, " (missing)")),
          h("td", {}, s.kind_label, s.renders_of ? ` (${s.renders_of})` : ""),
          h("td", { class: "numcol" }, s.files.toLocaleString(), s.unreadable ? h("span", { class: "sub" }, " (",
            h("a", { class: "unreadable-link", href: `#/admin/unreadable/${enc(s.name)}` }, `${s.unreadable.toLocaleString()} unreadable`), ")") : ""),
          h("td", { class: "numcol" }, s.tunes.toLocaleString()),
          h("td", { class: "acts" },
            h("button", { type: "button", onclick: () => startScan({ source: s.name }) }, "Scan"),
            s.origin === "web"
              ? h("button", { type: "button", class: "danger", onclick: () => remove(s) }, "Remove")
              : h("button", { type: "button", disabled: true,
                  title: "This folder is listed in the config file. Remove it there and restart." }, "Remove"))))))
        : h("p", { class: "empty" }, "No music folders yet. Add one below."));
      showScan(data.scan);
    }

    const labelOf = (name) => data?.sources.find((s) => s.name === name)?.label || name;

    function showScan(st) {
      if (!st || (!st.running && !st.finished)) { status.replaceChildren(); return; }
      const label = labelOf(st.source || "");
      let text;
      if (st.phase === "listing") text = `Listing files in ${label}…`;
      else if (st.phase === "reading") text = `Reading ${label}: ${st.done.toLocaleString()} of ${st.total.toLocaleString()} new or changed files`;
      else if (st.phase === "organizing") text = `Sorting ${label}'s tunes into artists and albums…`;
      else if (st.phase === "done") text = `Scan finished: ${(st.tracks?.visible ?? 0).toLocaleString()} tunes.`;
      else if (st.phase === "stopped") text = `Scan stopped: ${(st.tracks?.visible ?? 0).toLocaleString()} tunes so far. Scanning again picks up where it left off.`;
      else if (st.phase === "failed") text = `Scan failed: ${st.error}`;
      else text = "Starting…";
      const pct = st.phase === "reading" && st.total ? (st.done / st.total) * 100 : st.phase === "organizing" || st.phase === "done" ? 100 : 0;
      const queued = st.running && st.queued?.length ? h("p", { class: "sub" }, `Waiting to scan next: ${st.queued.map(labelOf).join(", ")}`) : null;
      if (st.running && st.stopping) text += " Stopping after the files being read…";
      const stopBtn = st.running && !st.stopping ? h("button", { type: "button", class: "danger",
        onclick: async () => { try { showScan(await webJson("admin/scan", {}, { stop: true })); } catch (e) { toast(e.message); } } },
        st.queued?.length ? "Stop scanning (and clear the queue)" : "Stop scan") : null;
      const bad = st.phase === "reading" && st.unreadable && st.source ? h("span", {}, " (",
        h("a", { class: "unreadable-link", href: `#/admin/unreadable/${enc(st.source)}` }, `${st.unreadable.toLocaleString()} unreadable`), ")") : null;
      status.replaceChildren(h("div", { class: "page-head" }, h("p", {}, text, bad), stopBtn),
        st.running ? h("div", { class: "bar" }, h("div", { style: `width:${pct}%` })) : null, queued);
    }

    let polling = false;
    async function poll() {
      if (polling) return;
      polling = true;
      try {
        while (location.hash === "#/library" || location.hash === "#/admin" || location.hash === "#/admin/library") {
          const st = await webJson("admin/scan");
          showScan(st);
          if (!st.running) { await refresh(); break; }
          await new Promise((r) => setTimeout(r, 1000));
        }
      } finally { polling = false; }
    }

    async function startScan(body) {
      try {
        const st = await webJson("admin/scan", {}, body);
        showScan(st);
        if (st.queued?.length && st.source) toast(`Queued; ${labelOf(st.source)} is being scanned first`);
        poll();
      } catch (e) { toast(e.message); }
    }

    async function remove(s) {
      if (!confirm(`Remove “${s.label}” from the library? Its ${s.tunes} tunes disappear from the player; the files on disk aren't touched.`)) return;
      try { await webJson("admin/sources/remove", {}, { name: s.name }); toast(`Removed ${s.label}`); refresh(); } catch (e) { toast(e.message); }
    }

    // ---- add a folder: browse the server's folders ----
    const pathInput = h("input", { type: "text", "aria-label": "Folder path", spellcheck: "false" });
    const dirList = h("ul", { class: "dir-list" });
    const browseErr = h("p", { class: "warn" });
    async function browse(path) {
      try {
        const r = await webJson("admin/browse", { path });
        browseErr.textContent = "";
        pathInput.value = r.path;
        dirList.replaceChildren(
          ...(r.parent ? [h("li", {}, h("button", { type: "button", class: "link-button", onclick: () => browse(r.parent) }, "⬑ up"))] : []),
          ...r.dirs.map((d) => h("li", {}, h("button", { type: "button", class: "link-button",
            onclick: () => browse(r.path.replace(/\/$/, "") + "/" + d) }, "📁 ", d))));
        if (!r.dirs.length) dirList.append(h("li", { class: "sub" }, "(no folders inside)"));
        if (!labelInput.dataset.touched) labelInput.value = r.path.split("/").filter(Boolean).pop() || "";
      } catch (e) { browseErr.textContent = e.message; }
    }
    pathInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); browse(pathInput.value); } });
    const labelInput = h("input", { type: "text", "aria-label": "Name", oninput: (e) => { e.target.dataset.touched = "1"; } });
    const kindSel = h("select", { "aria-label": "Kind" });
    const rendersSel = h("select", { "aria-label": "Recordings of" });
    const rendersRow = h("label", { hidden: true }, "Recordings of ", rendersSel);
    kindSel.addEventListener("change", () => {
      rendersRow.hidden = kindSel.value !== "renders";
      rendersSel.replaceChildren(...(data?.sources || []).filter((s) => s.kind !== "renders").map((s) => h("option", { value: s.name }, s.label)));
    });
    const scanNow = h("input", { type: "checkbox", checked: true });
    const addForm = h("form", { class: "add-folder", onsubmit: async (e) => {
      e.preventDefault();
      try {
        const scan = scanNow.checked;
        const added = await webJson("admin/sources/add", {}, { path: pathInput.value, label: labelInput.value, kind: kindSel.value,
          renders_of: kindSel.value === "renders" ? rendersSel.value : null, scan });
        labelInput.dataset.touched = "";
        toast(!scan ? "Added. Scan it, or Scan all folders, when you're ready"
          : added.scanning_now && added.scanning_now !== added.name
          ? `Added; it'll be scanned after ${labelOf(added.scanning_now)}` : "Added; scanning it now");
        await refresh();
        poll();
      } catch (err) { toast(err.message); }
    } },
      h("h2", {}, "Add a music folder"),
      h("p", { class: "sub" }, "Folders on the server. They're only read, never changed. Subfolders are included."),
      h("div", { class: "path-row" }, pathInput, h("button", { type: "button", onclick: () => browse(pathInput.value) }, "Go")),
      browseErr, dirList,
      h("label", {}, "Name ", labelInput),
      h("label", {}, "Kind ", kindSel),
      h("p", { class: "sub kind-help" },
        "Music collection: any folder of modules, chiptunes and so on; artists come from the files. ",
        "Keygen music: one subfolder per cracking group, which becomes the artist. ",
        "Recordings: MP3/WAV/… renders of another folder's tunes, used for tunes that can't be played directly."),
      rendersRow,
      h("label", { class: "check" }, scanNow, " Scan it right away (otherwise use Scan or Scan all folders later)"),
      h("button", { type: "submit" }, "Add folder"));

    await refresh();
    kindSel.replaceChildren(...data.kinds.map((k) => h("option", { value: k.value }, k.label)));
    browse("");
    if (data.scan?.running) poll();
    view.append(h("div", { class: "page-head" }, h("h2", {}, "Music folders"),
      h("button", { type: "button", onclick: () => startScan({}) }, "Scan all folders"),
      h("button", { type: "button", title: "Read every file again, changed or not (slow)", onclick: () => startScan({ full: true }) }, "Re-read everything")),
      h("p", { class: "sub" }, "A scan reads new and changed files, then sorts tunes into artists and albums. You can keep listening while it runs."),
      status, list, addForm);
    return view;
  },

  async users() {
    if (!me.admin) return h("p", { class: "empty" }, "Only admins can manage users.");
    const view = h("div", { class: "library" }, adminTabs("users"));
    const list = h("div");
    const RIGHT_LABELS = { dl_original: "Download originals", dl_rendered: "Download renders",
      public_playlists: "Public playlists", admin: "Admin" };
    async function refresh() {
      const d = await webJson("admin/users");
      list.replaceChildren(h("table", { class: "sources" },
        h("thead", {}, h("tr", {}, h("th", {}, "User"), ...d.rights.map((r) => h("th", {}, RIGHT_LABELS[r])), h("th", {}))),
        h("tbody", {}, d.users.map((u) => h("tr", {},
          h("td", {}, h("b", {}, u.name), h("br"), h("span", { class: "sub" },
            u.origin === "config" ? "config file" : u.sso ? `via ${d.sso?.name || "SSO"}${u.email ? ` · ${u.email}` : ""}` : "password",
            u.last_seen ? ` · last seen ${new Date(u.last_seen * 1000).toLocaleDateString()}` : "")),
          ...d.rights.map((r) => h("td", {}, h("input", { type: "checkbox", checked: u[r], disabled: u.origin !== "web",
            "aria-label": `${RIGHT_LABELS[r]} for ${u.name}`, onchange: async (e) => {
              try { await webJson("admin/users/update", {}, { name: u.name, [r]: e.target.checked }); toast(`Updated ${u.name}`); }
              catch (err) { e.target.checked = !e.target.checked; toast(err.message); }
            } }))),
          h("td", { class: "acts" }, u.origin !== "web" ? h("span", { class: "sub" }, "edit in the config file") : [
            !u.sso ? h("button", { type: "button", onclick: async () => {
              const pw = prompt(`New password for ${u.name} (at least 8 characters):`);
              if (!pw) return;
              try { await webJson("admin/users/update", {}, { name: u.name, password: pw }); toast(`Password changed for ${u.name}`); } catch (e) { toast(e.message); }
            } }, "Set password") : null,
            u.name !== me.name ? h("button", { type: "button", class: "danger", onclick: async () => {
              if (!confirm(`Delete ${u.name}? Their app passwords stop working; their playlists stay.`)) return;
              try { await webJson("admin/users/delete", {}, { name: u.name }); refresh(); } catch (e) { toast(e.message); }
            } }, "Delete") : null]))))));
      ssoNote.replaceChildren(d.sso
        ? `Single sign-on: ${d.sso.name}. ${d.sso.create_users ? "People who sign in there get an account here automatically" : "Only people who already have an account here can sign in"}${d.sso.admin_group ? `; members of “${d.sso.admin_group}” are admins` : ""}. They use app passwords for Subsonic apps.`
        : h("span", {}, "Single sign-on isn't set up. ", h("a", { href: "#/admin/settings" }, "Set it up in Settings"),
          " to let people sign in with authentik or another OpenID Connect provider."));
    }
    const ssoNote = h("p", { class: "sub" });
    const name = h("input", { type: "text", required: true, autocomplete: "off" });
    const pw = h("input", { type: "password", required: true, minlength: 8, autocomplete: "new-password" });
    const boxes = Object.fromEntries(Object.keys(RIGHT_LABELS).map((r) => [r, h("input", { type: "checkbox", checked: r !== "admin" })]));
    const form = h("form", { class: "add-folder", onsubmit: async (e) => {
      e.preventDefault();
      try {
        await webJson("admin/users/create", {}, { name: name.value, password: pw.value,
          ...Object.fromEntries(Object.entries(boxes).map(([k, b]) => [k, b.checked])) });
        toast(`Added ${name.value}`); name.value = pw.value = ""; refresh();
      } catch (err) { toast(err.message); }
    } }, h("h2", {}, "Add a user"),
      h("label", {}, "User name ", name), h("label", {}, "Password ", pw),
      h("div", { class: "rights" }, Object.entries(boxes).map(([k, b]) => h("label", { class: "check" }, b, " ", RIGHT_LABELS[k]))),
      h("button", { type: "submit" }, "Add user"));
    await refresh();
    view.append(h("h2", {}, "Users"), ssoNote, list, form);
    return view;
  },

  async account() {
    const a = await webJson("account");
    const view = h("div", { class: "library" }, h("h1", {}, "Your account"));
    const rights = [a.admin && "admin", a.dl_original && "download originals", a.dl_rendered && "download renders",
      a.public_playlists && "make playlists public"].filter(Boolean);
    view.append(h("p", {}, h("b", {}, a.name), a.email ? ` · ${a.email}` : "", " · ",
      a.origin === "config" ? "set in the config file" : a.sso ? `signs in with ${me.sso_provider?.name || "SSO"}` : "password account"),
      h("p", { class: "sub" }, rights.length ? `You can ${rights.join(", ")}.` : "You can listen; downloads are turned off for you."));
    if (a.origin === "web" && a.has_password) {
      const cur = h("input", { type: "password", autocomplete: "current-password", required: true });
      const nw = h("input", { type: "password", autocomplete: "new-password", minlength: 8, required: true });
      view.append(h("form", { class: "add-folder", onsubmit: async (e) => {
        e.preventDefault();
        try { await webJson("account/password", {}, { current: cur.value, password: nw.value }); cur.value = nw.value = ""; toast("Password changed"); }
        catch (err) { toast(err.message); }
      } }, h("h2", {}, "Change your password"), h("label", {}, "Current ", cur), h("label", {}, "New ", nw),
        h("button", { type: "submit" }, "Change password")));
    }
    if (a.origin === "web") {
      const list = h("ul", { class: "app-list" });
      const shown = h("div");
      const draw = (apps) => list.replaceChildren(...(apps.length ? apps.map((x) => h("li", {},
        h("span", {}, h("b", {}, x.label), h("span", { class: "sub" }, ` · made ${new Date(x.created * 1000).toLocaleDateString()}`,
          x.last_used ? ` · last used ${new Date(x.last_used * 1000).toLocaleString()}` : " · not used yet")),
        h("button", { type: "button", class: "danger", onclick: async () => {
          if (!confirm(`Revoke “${x.label}”? Apps using it are signed out.`)) return;
          await webJson("account/app-passwords/revoke", {}, { id: x.id }); draw((await webJson("account")).app_passwords);
        } }, "Revoke"))) : [h("li", { class: "sub" }, "None yet.")]));
      draw(a.app_passwords);
      const label = h("input", { type: "text", placeholder: "e.g. Feishin on the laptop", maxlength: 60 });
      view.append(h("form", { class: "add-folder", onsubmit: async (e) => {
        e.preventDefault();
        try {
          const r = await webJson("account/app-passwords/create", {}, { label: label.value });
          label.value = "";
          shown.replaceChildren(h("div", { class: "secret" },
            h("p", {}, "Use these in the app. The password is shown only now."),
            h("p", {}, "Server: ", h("code", {}, location.origin)), h("p", {}, "User name: ", h("code", {}, r.user)),
            h("p", {}, "Password: ", h("code", { class: "big-code" }, r.secret))));
          draw((await webJson("account")).app_passwords);
        } catch (err) { toast(err.message); }
      } }, h("h2", {}, "App passwords"),
        h("p", { class: "sub" }, "For apps like Feishin, SOFA King or Tempus that sign in with a user name and password. "
          + "An app password can browse, play and download (as far as you may), and count plays, but can't change playlists, stars or anything else. Revoke it any time."),
        list, h("label", {}, "Name ", label), h("button", { type: "submit" }, "Make an app password"), shown));
    }
    return view;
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

function adminTabs(on) {
  return h("div", {}, h("h1", {}, "Admin"), h("nav", { class: "letters" },
    h("a", { href: "#/admin/library", class: on === "library" ? "on" : "" }, "Music folders"),
    h("a", { href: "#/admin/users", class: on === "users" ? "on" : "" }, "Users"),
    h("a", { href: "#/admin/settings", class: on === "settings" ? "on" : "" }, "Settings")));
}

function shuffle(a) {
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

async function playRandom() {
  try {
    const songs = (await api("getRandomSongs", { size: 50 })).randomSongs.song || [];
    if (!songs.length) { toast("No tunes to play yet"); return; }
    player.playList(songs, 0);
    toast(`Playing 50 random tunes, starting with “${songs[0].title}”`);
    if (!big?.isBig() && $("#queue").hidden) toggleQueue();
  } catch (e) {
    toast(`Couldn't get random tunes: ${e.message}`);
  }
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
    a.classList.toggle("on", a.getAttribute("href") === `#/${({ system: "systems" })[name] || name || ""}`);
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
  const menu = document.querySelector("details.dl[open], details.user-menu[open]");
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
          if (!paused) {
            await mods.play();
            if (mods.ctx?.state !== "running") blocked({ name: "NotAllowedError" });
          }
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
    if (!paused) audio.play().catch(blocked);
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

function blocked(e) {
  if (e?.name === "NotAllowedError") toast("The browser blocked playback until you interact with the page: press ▶");
  else if (e?.name !== "AbortError") console.warn("play failed:", e);
}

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
  if (s.coverArt) cover.src = coverUrl(s.coverArt, 120);
  cover.hidden = !s.coverArt;
  const title = $("#np-title"), artist = $("#np-artist");
  title.textContent = s.title;
  title.href = "#/now";
  artist.textContent = `${s.artist} · ${s.suffix}`;
  artist.href = s.artistId ? `#/artist/${enc(s.artistId)}` : "#/";
  $("#np-download").replaceChildren(downloadMenu(s, { up: true }) || "");
  $("#t-total").textContent = fmtTime(s.duration);
  $("#seek").max = s.duration;
  $("#seek").value = 0;
  $("#t-now").textContent = fmtTime(0);
  document.title = `${s.title} – ${s.artist} · chipserver`;
  if ("mediaSession" in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({ title: s.title, artist: s.artist, album: s.album,
      artwork: s.coverArt ? [{ src: new URL(coverUrl(s.coverArt, 512), location.href).href, sizes: "512x512", type: "image/jpeg" }] : [] });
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
  me = r.ok ? await r.json() : { user: null };
  if (me.setup) { showSetup(); return; }
  if (!me.user) { showLogin(); return; }
  $("#setup").hidden = true;
  $("#nav-admin").hidden = !me.admin;
  $("#user-menu-who").textContent = me.open ? "Open mode: no sign-in on this server"
    : `Signed in as ${me.name || me.user}${me.admin ? " (admin)" : ""}`;
  $("#logout").hidden = !!me.open;
  $("#login").hidden = true;
  $("#app").hidden = false;
  route();
}
start();
