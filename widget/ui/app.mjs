import { scene } from "./moods.mjs";

const EVERY = 2500; // ms between two looks at the jobs
const NEWS = 9000; // ms the characters stay big for news
const FRAME = 125; // ms between two frames of the drawings
const ASLEEP = 30; // s between two looks that mean the computer slept
const WAKING = 15; // s for running jobs to show that they are still alive
const CLICK_SLOP = 5; // px the pointer may move in a click before it is a drag

const tauri = window.__TAURI__?.core;
const app = tauri ? { snapshot: () => tauri.invoke("snapshot"), layout: (size) => tauri.invoke("layout", { size }), drag: () => tauri.invoke("drag") }
  : (await import("./preview.mjs")).app;

const $ = (id) => document.getElementById(id);
let since; // when the widget started, by the clock of the jobs
let last;
let awake = 0;
let now = { mood: "hidden", title: "", line: "", key: "hidden" };
let big = false;
const told = new Set(); // news is told once, also when another job came in between
let shown = "";
let timer;
let film;

/** Left alone, the browser repaints a moving drawing at every refresh of the screen. Eight times a second is enough. */
function play() {
  const moves = $("art").firstElementChild.getAnimations({ subtree: true });
  moves.forEach((move) => move.pause());
  const began = performance.now();
  if (moves.length) film = setInterval(() => moves.forEach((move) => { move.currentTime = performance.now() - began; }), FRAME);
}

async function load(file) {
  const answer = await fetch(file);
  if (!answer.ok) throw new Error(`${file}: ${answer.status}`);
  return answer.text();
}

async function draw() {
  try {
    await redraw();
  } catch (error) {
    shown = ""; // so that the next look tries again
    console.error(error);
  }
}

async function redraw() {
  const size = now.mood === "hidden" ? "hidden" : big ? "big" : "small";
  $("title").textContent = now.title;
  $("line").textContent = now.line;
  $("widget").setAttribute("aria-label", `${now.title} ${now.line}`);
  const picture = `${size}-${now.mood}`;
  if (picture === shown) return;
  shown = picture;
  clearInterval(film);
  const drawing = size === "hidden" ? "" : await load(`scenes/${size}-${now.mood === "done" || now.mood === "hello" ? "ready" : now.mood}.svg`);
  if (picture !== shown) return;
  // Empty the window before it changes size, so that nothing jumps.
  $("widget").hidden = true;
  await app.layout(size);
  if (picture !== shown) return;
  $("art").innerHTML = drawing;
  if (size === "hidden") return;
  $("widget").classList.toggle("big", size === "big");
  $("widget").hidden = false;
  play();
}

function grow(forever) {
  clearTimeout(timer);
  big = true;
  if (!forever) timer = setTimeout(shrink, NEWS);
}

function shrink() {
  clearTimeout(timer);
  big = false;
  draw();
}

async function look() {
  try {
    const snapshot = await app.snapshot();
    since ??= snapshot.now;
    if (snapshot.now - last > ASLEEP) awake = snapshot.now + WAKING;
    last = snapshot.now;
    const next = snapshot.now < awake ? now : scene(snapshot, since);
    const news = next.key !== now.key;
    now = next;
    if (news) {
      clearTimeout(timer);
      big = false;
      if (!told.has(now.key)) {
        if (now.mood === "needs") grow(true); // stays until the person has seen it
        if (now.mood === "done" || now.mood === "hello") grow(true); // goes away by itself
        if (now.mood === "ready") grow(false);
      }
      told.add(now.key);
    }
    await draw();
  } catch (error) {
    console.error(error); // a file can be half written; the next look will do
  }
  setTimeout(look, EVERY);
}

let start = null;
$("widget").addEventListener("pointerdown", (event) => { if (event.button === 0) start = event; });
window.addEventListener("pointerup", () => { start = null; });
window.addEventListener("pointermove", (event) => {
  if (!(event.buttons & 1)) start = null; // let go outside the window
  if (!start || Math.hypot(event.screenX - start.screenX, event.screenY - start.screenY) < CLICK_SLOP) return;
  start = null;
  app.drag();
});
$("widget").addEventListener("click", () => {
  if (big) return shrink();
  grow(now.mood === "needs");
  draw();
});

look();
