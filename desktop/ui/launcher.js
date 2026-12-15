// The launcher: saved servers (kept in this page's localStorage) and the local server.
const $ = (s) => document.querySelector(s);
const invoke = window.__TAURI__?.core?.invoke;
const KEY = "servers", LAST = "lastServer", AUTO = "autoOpen";
const load = () => JSON.parse(localStorage.getItem(KEY) || "[]");
const save = (list) => localStorage.setItem(KEY, JSON.stringify(list));

function normalize(input) {
  let s = input.trim();
  if (!/^https?:\/\//i.test(s)) s = (/^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(s) ? "http://" : "https://") + s;
  const u = new URL(s);
  return u.origin + u.pathname.replace(/\/+$/, "") + "/";
}

function open(url) {
  localStorage.setItem(LAST, url);
  location.href = url;
}

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k.startsWith("on") ? e.addEventListener(k.slice(2), v) : e.setAttribute(k, v);
  e.append(...kids);
  return e;
}

function render() {
  const list = load();
  $("#servers").replaceChildren(...(list.length ? list.map((s, i) => el("li", {},
    el("button", { class: "open", type: "button", onclick: () => open(s.url) }, el("b", {}, s.name), el("span", {}, s.url)),
    el("button", { type: "button", title: "Remove", "aria-label": `Remove ${s.name}`, onclick: () => {
      const l = load(); l.splice(i, 1); save(l); render();
    } }, "✕"))) : [el("li", { class: "empty" }, "No servers yet. Add one below.")]));
}

$("#add").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("#add-msg");
  msg.className = "msg";
  let url;
  try { url = normalize($("#add-url").value); } catch { msg.className = "msg err"; msg.textContent = "That isn't an address."; return; }
  msg.textContent = `Checking ${url}…`;
  try {
    // any Subsonic server answers ping, even without a login (with an error that still says who it is)
    const r = await fetch(`${url}rest/ping?v=1.16.1&c=chipserver-desktop&f=json`);
    const body = (await r.json())["subsonic-response"];
    if (!body) throw new Error("not a Subsonic server");
    const kind = body.type === "chipserver" ? "chipserver" : `${body.type || "Subsonic"} server`;
    const list = load().filter((s) => s.url !== url);
    list.push({ name: $("#add-name").value.trim() || new URL(url).host, url });
    save(list);
    $("#add").reset();
    msg.textContent = `Added (${kind}).`;
    render();
  } catch (err) {
    msg.className = "msg err";
    msg.textContent = `Couldn't reach a chipserver at ${url}: ${err.message}`;
  }
});

async function refreshLocal() {
  if (!invoke) { $("#local").disabled = true; $("#local-msg").textContent = "Only available in the desktop app."; return; }
  const st = await invoke("local_server_status");
  $("#local-stop").hidden = !st.running;
  $("#local").textContent = st.running ? "Open music on this computer (running)" : "Open music on this computer";
  if (!st.running) $("#local-msg").textContent = st.bundled ? "" : `Uses ${st.binary} (no server bundled with this build).`;
}

$("#local").addEventListener("click", async () => {
  const msg = $("#local-msg"), log = $("#local-log");
  msg.className = "msg"; msg.textContent = "Starting…"; log.hidden = true;
  try {
    open(await invoke("start_local_server"));
  } catch (err) {
    msg.className = "msg err";
    const [first, ...rest] = String(err).split("\n");
    msg.textContent = `Couldn't start it: ${first}`;
    if (rest.length) { log.textContent = rest.join("\n"); log.hidden = false; }
  }
});
$("#local-stop").addEventListener("click", async () => { await invoke("stop_local_server"); refreshLocal(); });

$("#auto").checked = localStorage.getItem(AUTO) === "1";
$("#auto").addEventListener("change", (e) => localStorage.setItem(AUTO, e.target.checked ? "1" : "0"));

render();
refreshLocal();
// auto-open the last server, unless we came back here on purpose (Switch server…)
const last = localStorage.getItem(LAST);
if (location.hash !== "#switch" && localStorage.getItem(AUTO) === "1" && last) {
  if (last.startsWith("http://127.0.0.1:")) $("#local").click();      // the local server's port changes
  else open(last);
}
