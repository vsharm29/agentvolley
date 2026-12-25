# AgentVolley widget

The dog is Claude, Balloon is Antigravity. They live on your taskbar and show what AgentVolley is doing. The widget only reads `~/.agentvolley`. It never changes anything there.

- `ui/`: the page. `moods.mjs` decides what to show, `app.mjs` shows it, `scenes/` holds the drawings.
- `src-tauri/`: the window and the reader of the jobs.

```
node --test tests/moods.test.mjs       # tests of the moods
cd src-tauri
cargo test                             # tests of the reader
cargo run                              # start it
cargo build --release --features tauri/custom-protocol   # the real app, in target/release
```

`volley widget` in a checkout uses the program in `target/release`. Releases build it on GitHub and put it into the Windows package.

Building needs [Rust and the tools Tauri lists](https://v2.tauri.app/start/prerequisites/). To see the page without them, serve `ui/` and open `index.html?mood=ready` (or `working`, `needs`, `limit`, `done`, `hello`).
