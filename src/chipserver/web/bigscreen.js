// Big-screen mode: the web player on a TV, driven by a game controller (Gamepad API), a TV remote
// or the arrow keys. Focus moves spatially between large tiles and rows.
//
// Controller (standard mapping):          Keyboard / TV remote:
//   D-pad, left stick   move focus           arrows     move focus
//   A                   select / play        Enter      select / play
//   B                   back                 Escape, Backspace  back
//   X, Start            play / pause         Space, MediaPlayPause
//   Y                   queue                Q
//   LB / RB             previous / next      Shift+← / Shift+→ (any mode)
//   LT / RT             seek −10 s / +10 s   [ / ]
//   View (Select)       big-screen mode on/off

const BTN = { A: 0, B: 1, X: 2, Y: 3, LB: 4, RB: 5, LT: 6, RT: 7, SELECT: 8, START: 9, UP: 12, DOWN: 13, LEFT: 14, RIGHT: 15 };
const FIRST_REPEAT = 380, REPEAT = 110;   // ms, for held directions
const STICK = 0.5;
// a timer, not requestAnimationFrame: frames are throttled when the browser isn't compositing the
// page (a covered window, some TV browsers), and a quick button tap would fall between them
const POLL_MS = 16;

const FOCUSABLE = "a[href], button:not([disabled]), tr.song, summary, input:not([type=range]):not([disabled])";

function visible(el) {
  if (el.closest("[hidden]")) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
}

function candidates() {
  const app = document.querySelector("#app");
  return [...app.querySelectorAll(FOCUSABLE)].filter((el) => visible(el) && !el.closest(".big-hide, .dl-menu"));
}

// Pick the nearest focusable element in a direction: distance along the direction plus a
// penalty for sideways offset, so moving down from a tile picks the one below, not a far
// diagonal one.
export function move(dir) {
  const els = candidates();
  if (!els.length) return;
  const cur = document.activeElement;
  if (!cur || cur === document.body || !els.includes(cur)) {
    const view = document.querySelector("#view");
    const vr = view.getBoundingClientRect();
    const first = els.find((el) => view.contains(el) && el.getBoundingClientRect().top >= vr.top - 1) || els[0];
    focus(first);
    return;
  }
  // stay inside the current area (page, header, player bar, queue); leave it only at its edge
  const area = cur.closest(AREAS);
  const best = nearest(cur, dir, els.filter((el) => el.closest(AREAS) === area)) || nearest(cur, dir, els);
  if (best) focus(best);
}

const AREAS = "#view, .top, .player, #queue";

function nearest(cur, dir, els) {
  const a = cur.getBoundingClientRect();
  const ax = a.left + a.width / 2, ay = a.top + a.height / 2;
  let best = null, bestScore = Infinity;
  for (const el of els) {
    if (el === cur || el.contains(cur) || cur.contains(el)) continue;
    const b = el.getBoundingClientRect();
    const bx = b.left + b.width / 2, by = b.top + b.height / 2;
    let main, side;
    if (dir === "left" || dir === "right") {
      main = dir === "right" ? b.left - a.right : a.left - b.right;
      if ((dir === "right" ? bx - ax : ax - bx) <= 1) continue;
      const overlap = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      side = overlap > 0 ? 0 : Math.abs(by - ay);
    } else {
      main = dir === "down" ? b.top - a.bottom : a.top - b.bottom;
      if ((dir === "down" ? by - ay : ay - by) <= 1) continue;
      const overlap = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      side = overlap > 0 ? 0 : Math.abs(bx - ax);
    }
    const score = Math.max(0, main) + side * 2;
    if (score < bestScore) { bestScore = score; best = el; }
  }
  return best;
}

function focus(el) {
  el.focus({ preventScroll: true });
  el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
}

export function setup({ player, toggleQueue, back }) {
  const body = document.body;
  const isBig = () => body.classList.contains("big");

  let ownFullscreen = false;     // big-screen mode made the page full screen
  function setBig(on) {
    body.classList.toggle("big", on);
    localStorage.setItem("bigScreen", on ? "1" : "0");
    const b = document.querySelector("#big-toggle");
    if (b) {
      b.setAttribute("aria-pressed", String(on));
      b.textContent = on ? "Leave big screen" : "Big screen";
    }
    if (on) {
      if (!document.fullscreenElement && navigator.userActivation?.isActive) {
        document.documentElement.requestFullscreen?.().then(() => { ownFullscreen = true; }).catch(() => {});
      }
      setTimeout(() => move("down"), 50);
    } else if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    }
  }
  setBig(localStorage.getItem("bigScreen") === "1" || new URLSearchParams(location.search).has("big"));
  // Escape (or the browser's own control) leaving full screen leaves big-screen mode too. The
  // browser keeps that Escape to itself, so this is the only way the page learns of it.
  document.addEventListener("fullscreenchange", () => {
    if (!document.fullscreenElement && ownFullscreen) {
      ownFullscreen = false;
      if (isBig()) setBig(false);
    }
  });

  function activate() {
    const el = document.activeElement;
    if (!el || el === document.body) { move("down"); return; }
    if (el.matches("tr.song")) el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    else if (el.matches("input[type=checkbox]")) { el.checked = !el.checked; el.dispatchEvent(new Event("change")); }
    else if (el.matches("input")) el.focus();
    else el.click();
  }

  const actions = {
    up: () => move("up"), down: () => move("down"), left: () => move("left"), right: () => move("right"),
    select: activate, back, playPause: () => player.toggle(), queue: toggleQueue,
    prev: () => player.prev(), next: () => player.next(),
    rewind: () => player.seek(player.position() - 10), forward: () => player.seek(player.position() + 10),
    big: () => setBig(!isBig()),
  };

  // ---- keyboard and TV remotes (arrow keys move focus only in big-screen mode) ----
  document.addEventListener("keydown", (e) => {
    if (!isBig() || e.ctrlKey || e.metaKey || e.altKey) return;
    const typing = e.target.closest("input:not([type=checkbox]), textarea");
    const map = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
                  Escape: "back", BrowserBack: "back", GoBack: "back", MediaPlayPause: "playPause",
                  q: "queue", "[": "rewind", "]": "forward" };
    if (!typing) map.Backspace = "back";
    let action = map[e.key];
    if (e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) return;   // skip, handled by app.js
    if (typing && (action === "left" || action === "right" || action === "queue" || action === "rewind" || action === "forward")) return;
    if (!action) return;
    e.preventDefault();
    e.stopPropagation();
    if (typing && action === "back") { e.target.blur(); return; }
    actions[action]();
  }, true);

  // ---- game controllers ----
  const held = new Map();     // action -> {since, last}
  let polling = false;

  function pressed(pad, i) { return !!pad.buttons[i]?.pressed; }

  function poll(now) {
    const pads = [...(navigator.getGamepads?.() || [])].filter(Boolean);
    if (!pads.length) { polling = false; held.clear(); return; }
    const want = new Set();
    for (const pad of pads) {
      const [x = 0, y = 0] = pad.axes;
      if (pressed(pad, BTN.UP) || y < -STICK) want.add("up");
      if (pressed(pad, BTN.DOWN) || y > STICK) want.add("down");
      if (pressed(pad, BTN.LEFT) || x < -STICK) want.add("left");
      if (pressed(pad, BTN.RIGHT) || x > STICK) want.add("right");
      if (pressed(pad, BTN.A)) want.add("select");
      if (pressed(pad, BTN.B)) want.add("back");
      if (pressed(pad, BTN.X) || pressed(pad, BTN.START)) want.add("playPause");
      if (pressed(pad, BTN.Y)) want.add("queue");
      if (pressed(pad, BTN.LB)) want.add("prev");
      if (pressed(pad, BTN.RB)) want.add("next");
      if (pressed(pad, BTN.LT)) want.add("rewind");
      if (pressed(pad, BTN.RT)) want.add("forward");
      if (pressed(pad, BTN.SELECT)) want.add("big");
    }
    for (const a of [...held.keys()]) if (!want.has(a)) held.delete(a);
    for (const a of want) {
      const repeats = ["up", "down", "left", "right", "rewind", "forward"].includes(a);
      const h = held.get(a);
      if (!h) {
        held.set(a, { since: now, last: now });
        if (a !== "big" && !isBig()) setBig(true);       // first controller use opens big-screen mode
        actions[a]();
      } else if (repeats && now - h.since > FIRST_REPEAT && now - h.last > (a === "rewind" || a === "forward" ? 400 : REPEAT)) {
        h.last = now;
        actions[a]();
      }
    }
    setTimeout(() => poll(performance.now()), POLL_MS);
  }

  function startPolling() {
    if (!polling) { polling = true; poll(performance.now()); }
  }
  window.addEventListener("gamepadconnected", startPolling);
  if ([...(navigator.getGamepads?.() || [])].some(Boolean)) startPolling();

  document.querySelector("#big-toggle")?.addEventListener("click", () => setBig(!isBig()));
  return { setBig, isBig, move };
}
