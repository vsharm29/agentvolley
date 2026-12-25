import test from "node:test";
import assert from "node:assert/strict";
import { scene, shortGoal } from "../ui/moods.mjs";

const MON_0905 = new Date(2026, 0, 5, 9, 5, 0).getTime() / 1000;
const BASE_NOW = MON_0905 - 3600;
const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

function makeJob(overrides = {}) {
  return {
    id: "j1",
    kind: "task",
    to: "antigravity",
    from: "claude",
    goal: "Fix the bug",
    status: "ready",
    round: 1,
    created: BASE_NOW - 300,
    finished: BASE_NOW - 30,
    heartbeat: BASE_NOW - 30,
    ...overrides,
  };
}

test("shortGoal handles empty, non-string, markdown marks, whitespace and full stop", () => {
  assert.equal(shortGoal(""), "a task");
  assert.equal(shortGoal("   \n\t  \n"), "a task");
  assert.equal(shortGoal(null), "a task");
  assert.equal(shortGoal(undefined), "a task");
  assert.equal(shortGoal(123), "a task");
  assert.equal(shortGoal({}), "a task");

  assert.equal(shortGoal("\n  ##  Fix   the\tlogin.  \nSecond line"), "Fix the login");
  assert.equal(shortGoal("- Add unit tests.\nDetails"), "Add unit tests");
  assert.equal(shortGoal("*   Check   styles."), "Check styles");
  assert.equal(shortGoal("12.   Ship  it ."), "Ship it");
  assert.equal(shortGoal("#\nReal goal."), "Real goal");
  assert.equal(shortGoal("###\n-  "), "a task");
  assert.equal(shortGoal("Keep **bold** and 3.14 ratio"), "Keep **bold** and 3.14 ratio");
  assert.equal(shortGoal("Issue #123 and -5 degrees."), "Issue #123 and -5 degrees");
});

test("shortGoal truncates at word boundaries within 45 chars and protects surrogate pairs", () => {
  const exact44 = "a".repeat(44);
  assert.equal(shortGoal(exact44), exact44);

  const exact44WithSpace = `${"a".repeat(44)} world`;
  assert.equal(shortGoal(exact44WithSpace), `${exact44}…`);
  assert.equal(shortGoal(exact44WithSpace).length, 45);

  const longSentence = "Write comprehensive unit tests for the mood engine today";
  const shortened = shortGoal(longSentence);
  assert.ok(shortened.endsWith("…"));
  assert.ok(shortened.length <= 45);
  assert.equal(shortened, "Write comprehensive unit tests for the mood…");

  const oneLongWord = "x".repeat(60);
  assert.equal(shortGoal(oneLongWord), `${"x".repeat(44)}…`);
  assert.equal(shortGoal(oneLongWord).length, 45);

  const exact45 = "x".repeat(45);
  assert.equal(shortGoal(exact45), `${"x".repeat(44)}…`);
  assert.equal(shortGoal(exact45).length, 45);

  const emojiSplit = `${"x".repeat(43)}😀y`;
  const emojiCut = shortGoal(emojiSplit);
  assert.equal(emojiCut, `${"x".repeat(43)}…`);
  assert.equal(LONE_SURROGATE.test(emojiCut), false);

  const emojiFit = `${"x".repeat(42)}😀 end`;
  const emojiFitCut = shortGoal(emojiFit);
  assert.equal(emojiFitCut, `${"x".repeat(42)}😀…`);
  assert.equal(emojiFitCut.length, 45);
  assert.equal(LONE_SURROGATE.test(emojiFitCut), false);
});

test("hidden scene for empty, missing or invalid snapshots", () => {
  const hidden = { mood: "hidden", title: "", line: "", key: "hidden" };
  assert.deepEqual(scene(null), hidden);
  assert.deepEqual(scene(undefined), hidden);
  assert.deepEqual(scene({}), hidden);
  assert.deepEqual(scene({ now: NaN, jobs: [makeJob()] }), hidden);
  assert.deepEqual(scene({ now: BASE_NOW }), hidden);
  assert.deepEqual(scene({ now: BASE_NOW, jobs: null, limits: null }), hidden);
  assert.deepEqual(scene({ now: BASE_NOW, jobs: [], limits: {} }), hidden);
});

test("closed, unknown and broken jobs are ignored without throwing", () => {
  const result = scene({
    now: BASE_NOW,
    jobs: [
      null,
      undefined,
      "bad",
      42,
      {},
      { id: "missing-status" },
      { id: "bad-status", status: 123, finished: BASE_NOW },
      { status: "ready", finished: BASE_NOW },
      { id: "no-times", status: "ready", finished: null, heartbeat: null, created: null },
      { id: "no-active-times", status: "running", created: null, heartbeat: null },
      makeJob({ id: "a1", status: "accepted" }),
      makeJob({ id: "c1", status: "canceled" }),
      makeJob({ id: "l1", status: "limit_reached" }),
      makeJob({ id: "u1", status: "something_else" }),
    ],
    limits: [],
  });
  assert.deepEqual(result, { mood: "hidden", title: "", line: "", key: "hidden" });
});

test("working mood text for tasks, reviews, checking and agent names", () => {
  const antigravityTask = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "t1", status: "queued", to: "antigravity", created: BASE_NOW - 10, heartbeat: BASE_NOW })],
  });
  assert.deepEqual(antigravityTask, {
    mood: "working",
    title: "Dig dig dig!",
    line: "Balloon is on it, 1 min in: Fix the bug",
    key: "working:t1:1",
  });

  const claudeReview = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "r1", kind: "review", status: "running", to: "claude", round: 2, began: BASE_NOW - 180, heartbeat: BASE_NOW })],
  });
  assert.deepEqual(claudeReview, {
    mood: "working",
    title: "Dig dig dig!",
    line: "The dog is reviewing, 3 min in: Fix the bug",
    key: "working:r1:2",
  });

  const otherAgent = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "o1", status: "running", to: "codex", kind: "other", began: BASE_NOW - 125, heartbeat: BASE_NOW })],
  });
  assert.deepEqual(otherAgent, {
    mood: "working",
    title: "Dig dig dig!",
    line: "Someone is on it, 2 min in: Fix the bug",
    key: "working:o1:1",
  });

  const checking = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "c1", kind: "review", status: "checking", to: "claude", heartbeat: BASE_NOW })],
  });
  assert.deepEqual(checking, {
    mood: "working",
    title: "Sniff, sniff.",
    line: "Testing the work: Fix the bug",
    key: "working:c1:1",
  });

  const futureCreated = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "f1", status: "running", created: BASE_NOW + 60, heartbeat: BASE_NOW })],
  });
  assert.equal(futureCreated.line, "Balloon is on it, 1 min in: Fix the bug");
});

test("working selects the active job with newest created", () => {
  const result = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "old", status: "running", created: BASE_NOW - 500, heartbeat: BASE_NOW }),
      makeJob({ id: "new", status: "queued", created: BASE_NOW - 50, heartbeat: BASE_NOW - 40, goal: "Newer task" }),
    ],
  });
  assert.equal(result.key, "working:new:1");
  assert.equal(result.line, "Balloon is on it, 1 min in: Newer task");
});

test("all returned statuses produce exact titles, lines and keys", () => {
  const cases = [
    ["ready", "antigravity", "Got it, got it!", "Work is back: Fix the bug"],
    ["reviewed", "claude", "Got it, got it!", "The review is back: Fix the bug"],
    ["checks_failed", "antigravity", "Hmm, not quite.", "The tests failed: Fix the bug"],
    ["needs_input", "antigravity", "Quick question!", "Balloon asked something about: Fix the bug"],
    ["needs_input", "claude", "Quick question!", "The dog asked something about: Fix the bug"],
    ["needs_input", "unknown", "Quick question!", "Someone asked something about: Fix the bug"],
    ["no_changes", "claude", "Empty paws.", "Nothing was changed: Fix the bug"],
    ["out_of_scope", "claude", "Oops, wrong garden.", "It changed files it should not: Fix the bug"],
    ["failed", "antigravity", "Lost the ball.", "It stopped early: Fix the bug"],
    ["timed_out", "claude", "Lost the ball.", "Time ran out: Fix the bug"],
    ["lost", "claude", "Lost the ball.", "It stopped early: Fix the bug"],
  ];

  for (const [status, to, title, line] of cases) {
    const result = scene({
      now: BASE_NOW,
      jobs: [makeJob({ id: status, status, to, round: 3 })],
    });
    assert.deepEqual(result, { mood: "ready", title, line, key: `ready:${status}:3${status === "lost" ? ":lost" : ""}` });
  }
});

test("heartbeat 60s boundary converts stale active jobs into lost", () => {
  const stillActive = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "hb60", status: "running", heartbeat: BASE_NOW - 60 })],
  });
  assert.equal(stillActive.mood, "working");
  assert.equal(stillActive.key, "working:hb60:1");

  const lostFresh = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "hb61", status: "running", heartbeat: BASE_NOW - 61, goal: "Stale job" }),
      makeJob({ id: "ok", status: "running", heartbeat: BASE_NOW - 5, goal: "Live job" }),
    ],
  });
  assert.deepEqual(lostFresh, {
    mood: "ready",
    title: "Lost the ball.",
    line: "It stopped early: Stale job",
    key: "ready:hb61:1:lost",
  });

  const lostOldBehindActive = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "hb121", status: "running", heartbeat: BASE_NOW - 121 }),
      makeJob({ id: "ok", status: "running", heartbeat: BASE_NOW - 5 }),
    ],
  });
  assert.equal(lostOldBehindActive.mood, "working");
  assert.equal(lostOldBehindActive.key, "working:ok:1");

  const lostOldAlone = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "hb121", status: "running", heartbeat: BASE_NOW - 121 })],
  });
  assert.equal(lostOldAlone.mood, "ready");
  assert.equal(lostOldAlone.title, "Lost the ball.");
  assert.equal(lostOldAlone.key, "ready:hb121:1:lost");
});

test("needs_human text and exact 86400s boundary", () => {
  const atBoundary = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "nh", status: "needs_human", finished: BASE_NOW - 86400, round: 4 }),
      makeJob({ id: "ret", status: "ready", finished: BASE_NOW }),
      makeJob({ id: "act", status: "running", heartbeat: BASE_NOW }),
    ],
  });
  assert.deepEqual(atBoundary, {
    mood: "needs",
    title: "They're not speaking.",
    line: "You decide: Fix the bug",
    key: "needs:nh:4",
  });

  const pastBoundary = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "nh", status: "needs_human", finished: BASE_NOW - 86400.1 }),
      makeJob({ id: "ret", status: "ready", finished: BASE_NOW - 10 }),
    ],
  });
  assert.equal(pastBoundary.mood, "ready");
  assert.equal(pastBoundary.key, "ready:ret:1");
});

test("priority order and 120s / 1800s boundaries", () => {
  const freshBeatsActive = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "ret120", status: "ready", finished: BASE_NOW - 120 }),
      makeJob({ id: "act", status: "running", heartbeat: BASE_NOW }),
    ],
  });
  assert.equal(freshBeatsActive.mood, "ready");
  assert.equal(freshBeatsActive.key, "ready:ret120:1");

  const activeBeatsRecent = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "ret121", status: "ready", finished: BASE_NOW - 120.1 }),
      makeJob({ id: "act", status: "running", heartbeat: BASE_NOW }),
    ],
  });
  assert.equal(activeBeatsRecent.mood, "working");
  assert.equal(activeBeatsRecent.key, "working:act:1");

  const recentAt1800BeatsLimit = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "ret1800", status: "ready", finished: BASE_NOW - 1800 })],
    limits: { claude: { until: BASE_NOW + 300, known: false } },
  });
  assert.equal(recentAt1800BeatsLimit.mood, "ready");
  assert.equal(recentAt1800BeatsLimit.key, "ready:ret1800:1");

  const past1800FallsToLimit = scene({
    now: BASE_NOW,
    jobs: [makeJob({ id: "ret1801", status: "ready", finished: BASE_NOW - 1800.1 })],
    limits: { claude: { until: BASE_NOW + 300, known: false } },
  });
  assert.equal(past1800FallsToLimit.mood, "limit");
});

test("fallback timestamp order and future finished time", () => {
  const usesHeartbeat = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "hb", status: "ready", finished: null, heartbeat: BASE_NOW - 60, created: BASE_NOW - 5000 }),
    ],
  });
  assert.equal(usesHeartbeat.mood, "ready");
  assert.equal(usesHeartbeat.key, "ready:hb:1");

  const usesCreated = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "cr", status: "ready", finished: undefined, heartbeat: "bad", created: BASE_NOW - 100 }),
    ],
  });
  assert.equal(usesCreated.mood, "ready");
  assert.equal(usesCreated.key, "ready:cr:1");

  const futureWins = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "nowish", status: "ready", finished: BASE_NOW - 1 }),
      makeJob({ id: "future", status: "reviewed", finished: BASE_NOW + 300 }),
    ],
  });
  assert.equal(futureWins.mood, "ready");
  assert.equal(futureWins.key, "ready:future:1");

  const futureNeeds = scene({
    now: BASE_NOW,
    jobs: [
      makeJob({ id: "nh-old", status: "needs_human", finished: BASE_NOW - 100 }),
      makeJob({ id: "nh-future", status: "needs_human", finished: BASE_NOW + 50 }),
    ],
  });
  assert.equal(futureNeeds.mood, "needs");
  assert.equal(futureNeeds.key, "needs:nh-future:1");
});

test("limits formatting, 20h weekday rule, agent names and tie-breaking", () => {
  const untilExact20h = MON_0905;
  const nowExact20h = untilExact20h - 20 * 3600;
  const knownNoDay = scene({
    now: nowExact20h,
    jobs: [],
    limits: {
      antigravity: { until: untilExact20h, known: true },
      claude: { until: nowExact20h, known: true },
    },
  });
  assert.deepEqual(knownNoDay, {
    mood: "limit",
    title: "Shhh.",
    line: "Balloon is out of air till 09:05.",
    key: `limit:antigravity:${untilExact20h}`,
  });

  const nowOver20h = untilExact20h - 20 * 3600 - 1;
  const knownWithDay = scene({
    now: nowOver20h,
    jobs: [],
    limits: {
      antigravity: { until: nowOver20h + 60, known: true },
      claude: { until: untilExact20h, known: true },
    },
  });
  assert.deepEqual(knownWithDay, {
    mood: "limit",
    title: "Shhh.",
    line: "The dog is worn out till Mon 09:05.",
    key: `limit:claude:${untilExact20h}`,
  });

  const unknownOther = scene({
    now: BASE_NOW,
    jobs: [],
    limits: {
      codex: { until: BASE_NOW + 600, known: false },
      broken: null,
      expired: { until: BASE_NOW, known: true },
    },
  });
  assert.deepEqual(unknownOther, {
    mood: "limit",
    title: "Shhh.",
    line: "Someone is out of puff for now.",
    key: `limit:codex:${BASE_NOW + 600}`,
  });

  const activeLimitOnly = scene({
    now: BASE_NOW,
    jobs: [],
    limits: {
      antigravity: { until: BASE_NOW - 1, known: true },
      claude: { until: BASE_NOW, known: false },
    },
  });
  assert.deepEqual(activeLimitOnly, { mood: "hidden", title: "", line: "", key: "hidden" });
});

test("a job accepted after the start is done for ten seconds", () => {
  const accepted = (age, extra) => makeJob({ id: "a", status: "accepted", accepted: BASE_NOW - age, ...extra });
  const at = (jobs, since = BASE_NOW - 60) => scene({ now: BASE_NOW, jobs }, since);

  assert.deepEqual(at([accepted(3)]), { mood: "done", title: "All done!", line: "Fix the bug", key: "done:a:1" });
  assert.equal(at([accepted(10)]).mood, "done");
  assert.equal(at([accepted(10.1)]).mood, "hidden");
  assert.equal(at([accepted(-0.5)]).mood, "done");
  assert.equal(at([accepted(-60)]).mood, "hidden");
  assert.equal(at([accepted(3, { accepted: null })]).mood, "hidden");

  // Accepted before, or exactly at, the start of the widget.
  assert.equal(at([accepted(3)], BASE_NOW).mood, "hello");
  assert.equal(at([accepted(3)], BASE_NOW - 3).mood, "hello");
  assert.equal(scene({ now: BASE_NOW, jobs: [accepted(3)] }).mood, "hidden");

  assert.equal(at([accepted(8), accepted(2, { id: "b" })]).key, "done:b:1");
  assert.equal(at([accepted(3), makeJob(), makeJob({ status: "running", heartbeat: BASE_NOW })]).mood, "done");
  assert.equal(at([accepted(3), makeJob({ status: "needs_human" })]).mood, "needs");
});

test("a job that looked lost and still finishes is news again", () => {
  const job = makeJob({ status: "running", heartbeat: BASE_NOW - 61 });
  const before = scene({ now: BASE_NOW, jobs: [job] });
  const after = scene({ now: BASE_NOW + 9, jobs: [{ ...job, status: "ready", finished: BASE_NOW + 5 }] });
  assert.notEqual(before.key, after.key);
});

test("a signed-out agent asks for the sign-in", () => {
  const at = (to) => scene({ now: BASE_NOW, jobs: [makeJob({ status: "failed", signed_out: true, to })] });
  assert.equal(at("antigravity").title, "Locked out!");
  assert.equal(at("antigravity").line, "Sign in to Antigravity again: Fix the bug");
  assert.equal(at("claude").line, "Sign in to Claude again: Fix the bug");
  assert.equal(at("codex").line, "Sign in to the other app again: Fix the bug");
});

test("minutes count from the start of the round", () => {
  const line = (extra) => scene({ now: BASE_NOW, jobs: [makeJob({ status: "running", created: BASE_NOW - 7200, heartbeat: BASE_NOW, ...extra })] }).line;
  assert.match(line({ began: BASE_NOW - 180 }), /, 3 min in/);
  assert.match(line({ round: 1 }), /, 1 min in/); // queued after a reply
  assert.match(line({ round: 0 }), /, 120 min in/);
});

test("an impossible reset time is not shown", () => {
  assert.equal(scene({ now: BASE_NOW, limits: { claude: { until: 1e20, known: true } } }).line, "The dog is worn out for now.");
});

test("hello is shown for ten seconds after the start when nothing else applies", () => {
  const hello = { mood: "hello", title: "Hi there!", line: "We'll show up here when there's work.", key: "hello" };
  const hidden = { mood: "hidden", title: "", line: "", key: "hidden" };
  const empty = (now = BASE_NOW) => ({ now, jobs: [], limits: {} });

  // Shown at the start and just before 10 seconds.
  assert.deepEqual(scene(empty(), BASE_NOW), hello);
  assert.deepEqual(scene(empty(BASE_NOW + 9.9), BASE_NOW), hello);

  // Gone at and after 10 seconds, and not shown before `since`.
  assert.deepEqual(scene(empty(BASE_NOW + 10), BASE_NOW), hidden);
  assert.deepEqual(scene(empty(BASE_NOW + 11), BASE_NOW), hidden);
  assert.deepEqual(scene(empty(BASE_NOW - 0.1), BASE_NOW), hidden);

  // Hidden with default or non-finite `since`, and for invalid snapshots.
  assert.deepEqual(scene(empty()), hidden);
  assert.deepEqual(scene(empty(), Infinity), hidden);
  assert.deepEqual(scene(empty(), -Infinity), hidden);
  assert.deepEqual(scene(empty(), NaN), hidden);
  assert.deepEqual(scene(empty(), null), hidden);
  assert.deepEqual(scene(null, BASE_NOW), hidden);
  assert.deepEqual(scene({ now: NaN, jobs: [], limits: {} }, BASE_NOW), hidden);

  // Every other mood wins over hello.
  assert.equal(scene({ now: BASE_NOW, jobs: [makeJob({ status: "needs_human" })] }, BASE_NOW).mood, "needs");
  assert.equal(scene({ now: BASE_NOW, jobs: [makeJob({ status: "accepted", accepted: BASE_NOW + 1 })] }, BASE_NOW).mood, "done");
  assert.equal(scene({ now: BASE_NOW, jobs: [makeJob({ status: "ready" })] }, BASE_NOW).mood, "ready");
  assert.equal(scene({ now: BASE_NOW, jobs: [makeJob({ status: "running", heartbeat: BASE_NOW })] }, BASE_NOW).mood, "working");
  assert.equal(scene({ now: BASE_NOW, jobs: [], limits: { antigravity: { until: BASE_NOW + 60, known: true } } }, BASE_NOW).mood, "limit");
});
