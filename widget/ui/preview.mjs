// Stands in for the app when the page is opened in a browser: index.html?mood=ready
const mood = new URLSearchParams(location.search).get("mood") ?? "working";
const accepted = Date.now() / 1000 + 4; // mood=done: a few seconds after the start
const STATUS = { done: "ready", working: "running", ready: "ready", needs: "needs_human" };

export const app = {
  async snapshot() {
    const now = Date.now() / 1000;
    const job = { id: "v-preview", kind: "task", to: "antigravity", from: "claude", goal: "Build the settings page with light and dark themes",
      status: STATUS[mood], round: 0, created: now - 370, finished: mood === "working" ? null : now - 5, heartbeat: now };
    if (mood === "done" && now >= accepted) Object.assign(job, { status: "accepted", accepted });
    return { now, jobs: STATUS[mood] ? [job] : [], limits: mood === "limit" ? { antigravity: { until: Math.ceil(now / 3600) * 3600, known: true } } : {} };
  },
  async layout(size) { document.documentElement.dataset.size = size; },
  drag() {},
};
