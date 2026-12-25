const HIDDEN = Object.freeze({ mood: "hidden", title: "", line: "", key: "hidden" });
const HELLO = Object.freeze({
  mood: "hello",
  title: "Hi there!",
  line: "We'll show up here when there's work.",
  key: "hello",
});

const ACTIVE_STATUSES = new Set(["queued", "running", "checking"]);
const RETURNED_STATUSES = new Set([
  "ready",
  "reviewed",
  "checks_failed",
  "out_of_scope",
  "no_changes",
  "needs_input",
  "failed",
  "timed_out",
  "lost",
]);

const LOST_AFTER_SECONDS = 60;
const DONE_SECONDS = 10;
const HELLO_SECONDS = 10;
const FRESH_RETURN_SECONDS = 120;
const RECENT_RETURN_SECONDS = 1800;
const NEEDS_HUMAN_SECONDS = 86400;
const LIMIT_WEEKDAY_AFTER_SECONDS = 20 * 3600;
const MAX_GOAL_LENGTH = 44;

const APPS = { antigravity: "Antigravity", claude: "Claude" };
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function isFiniteNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function firstFinite(...values) {
  for (const value of values) {
    if (isFiniteNumber(value)) return value;
  }
  return null;
}

function isUsableId(id) {
  return (typeof id === "string" && id.length > 0) || isFiniteNumber(id);
}

function agentName(agent) {
  if (agent === "antigravity") return "Balloon";
  if (agent === "claude") return "The dog";
  return "Someone";
}

function safeSliceEnd(text, limit) {
  let end = limit;
  if (end > 0 && end < text.length) {
    const prev = text.charCodeAt(end - 1);
    const next = text.charCodeAt(end);
    // Avoid splitting a UTF-16 surrogate pair across the truncation boundary.
    if (prev >= 0xd800 && prev <= 0xdbff && next >= 0xdc00 && next <= 0xdfff) {
      end -= 1;
    }
  }
  return end;
}

export function shortGoal(goal) {
  if (typeof goal !== "string") return "a task";

  let text = "";
  for (const raw of goal.split(/\r\n|\r|\n/)) {
    const cleaned = raw
      .trim()
      .replace(/^(?:(?:#+|[-*]|\d+\.)(?:\s+|$))+/, "")
      .replace(/\s+/g, " ")
      .replace(/\.$/, "")
      .trim();
    if (cleaned) {
      text = cleaned;
      break;
    }
  }

  if (!text) return "a task";
  if (text.length <= MAX_GOAL_LENGTH) return text;

  let cut = MAX_GOAL_LENGTH;
  if (text[MAX_GOAL_LENGTH] !== " ") {
    const lastSpace = text.slice(0, MAX_GOAL_LENGTH).lastIndexOf(" ");
    if (lastSpace > 0) cut = lastSpace;
  }

  return `${text.slice(0, safeSliceEnd(text, cut))}…`;
}

function jobKey(mood, job) {
  return `${mood}:${job.id}:${job.round}`;
}

function workingScene(job, now) {
  const goal = shortGoal(job.goal);
  if (job.status === "checking") {
    return {
      mood: "working",
      title: "Sniff, sniff.",
      line: `Testing the work: ${goal}`,
      key: jobKey("working", job),
    };
  }

  const who = agentName(job.to);
  const min = Math.max(1, Math.floor((now - job.began) / 60));
  const verb = job.kind === "review" ? "is reviewing" : "is on it";
  return {
    mood: "working",
    title: "Dig dig dig!",
    line: `${who} ${verb}, ${min} min in: ${goal}`,
    key: jobKey("working", job),
  };
}

function readyScene(job) {
  const goal = shortGoal(job.goal);
  const who = agentName(job.to);
  let title;
  let line;

  switch (job.status) {
    case "ready":
      title = "Got it, got it!";
      line = `Work is back: ${goal}`;
      break;
    case "reviewed":
      title = "Got it, got it!";
      line = `The review is back: ${goal}`;
      break;
    case "checks_failed":
      title = "Hmm, not quite.";
      line = `The tests failed: ${goal}`;
      break;
    case "needs_input":
      title = "Quick question!";
      line = `${who} asked something about: ${goal}`;
      break;
    case "no_changes":
      title = "Empty paws.";
      line = `Nothing was changed: ${goal}`;
      break;
    case "out_of_scope":
      title = "Oops, wrong garden.";
      line = `It changed files it should not: ${goal}`;
      break;
    case "timed_out":
      title = "Lost the ball.";
      line = `Time ran out: ${goal}`;
      break;
    case "failed":
      if (job.signedOut) {
        title = "Locked out!";
        line = `Sign in to ${APPS[job.to] ?? "the other app"} again: ${goal}`;
        break;
      }
    // falls through
    case "lost":
      title = "Lost the ball.";
      line = `It stopped early: ${goal}`;
      break;
    default:
      return HIDDEN;
  }

  // A job can look lost after a sleep and still finish: that is news again.
  const key = jobKey("ready", job) + (job.status === "lost" ? ":lost" : "");
  return { mood: "ready", title, line, key };
}

function needsScene(job) {
  return {
    mood: "needs",
    title: "They're not speaking.",
    line: `You decide: ${shortGoal(job.goal)}`,
    key: jobKey("needs", job),
  };
}

function doneScene(job) {
  return { mood: "done", title: "All done!", line: shortGoal(job.goal), key: jobKey("done", job) };
}

function limitScene(agent, entry, now) {
  let base;
  if (agent === "antigravity") {
    base = "Balloon is out of air";
  } else if (agent === "claude") {
    base = "The dog is worn out";
  } else {
    base = "Someone is out of puff";
  }

  let suffix = " for now.";
  const dt = new Date(entry.until * 1000);
  if (entry.known === true && !Number.isNaN(dt.getTime())) {
    const hh = String(dt.getHours()).padStart(2, "0");
    const mm = String(dt.getMinutes()).padStart(2, "0");
    if (entry.until - now > LIMIT_WEEKDAY_AFTER_SECONDS) {
      suffix = ` till ${WEEKDAYS[dt.getDay()]} ${hh}:${mm}.`;
    } else {
      suffix = ` till ${hh}:${mm}.`;
    }
  }

  return {
    mood: "limit",
    title: "Shhh.",
    line: `${base}${suffix}`,
    key: `limit:${agent}:${entry.until}`,
  };
}

function classifyJobs(jobs, now) {
  let newestNeeds = null;
  let newestReturned = null;
  let newestActive = null;
  let newestAccepted = null;

  for (const raw of jobs) {
    if (!raw || typeof raw !== "object") continue;
    if (typeof raw.status !== "string") continue;
    if (!isUsableId(raw.id)) continue;

    const base = {
      id: raw.id,
      kind: raw.kind,
      to: raw.to,
      goal: raw.goal,
      status: raw.status,
      signedOut: raw.signed_out === true,
      round: isFiniteNumber(raw.round) ? raw.round : 0,
    };

    if (ACTIVE_STATUSES.has(raw.status)) {
      if (isFiniteNumber(raw.heartbeat) && now - raw.heartbeat > LOST_AFTER_SECONDS) {
        const lost = { ...base, status: "lost", finished: raw.heartbeat };
        if (!newestReturned || lost.finished > newestReturned.finished) {
          newestReturned = lost;
        }
        continue;
      }

      const created = firstFinite(raw.created, raw.heartbeat);
      if (created === null) continue;
      // A reply starts a new round, and `created` is the start of the first one.
      const began = firstFinite(raw.began, base.round > 0 ? raw.heartbeat : null, created);
      const active = { ...base, created, began };
      if (!newestActive || active.created > newestActive.created) {
        newestActive = active;
      }
      continue;
    }

    if (raw.status === "accepted") {
      if (isFiniteNumber(raw.accepted) && !(newestAccepted?.accepted >= raw.accepted)) {
        newestAccepted = { ...base, accepted: raw.accepted };
      }
      continue;
    }

    if (raw.status === "needs_human") {
      const finished = firstFinite(raw.finished, raw.heartbeat, raw.created);
      if (finished === null) continue;
      const needs = { ...base, finished };
      if (!newestNeeds || needs.finished > newestNeeds.finished) {
        newestNeeds = needs;
      }
      continue;
    }

    if (RETURNED_STATUSES.has(raw.status)) {
      const finished = firstFinite(raw.finished, raw.heartbeat, raw.created);
      if (finished === null) continue;
      const returned = { ...base, finished };
      if (!newestReturned || returned.finished > newestReturned.finished) {
        newestReturned = returned;
      }
    }
  }

  return { newestNeeds, newestReturned, newestActive, newestAccepted };
}

function latestLimit(limits, now) {
  if (!limits || typeof limits !== "object" || Array.isArray(limits)) return null;

  let best = null;
  for (const [agent, entry] of Object.entries(limits)) {
    if (!entry || typeof entry !== "object") continue;
    if (!isFiniteNumber(entry.until) || entry.until <= now) continue;
    if (!best || entry.until > best.entry.until) {
      best = { agent, entry };
    }
  }
  return best;
}

/** `since` is when the widget started: jobs accepted before that are old news. */
export function scene(snapshot, since = Infinity) {
  if (!snapshot || typeof snapshot !== "object" || !isFiniteNumber(snapshot.now)) {
    return { ...HIDDEN };
  }

  const now = snapshot.now;
  const jobs = Array.isArray(snapshot.jobs) ? snapshot.jobs : [];
  const { newestNeeds, newestReturned, newestActive, newestAccepted } = classifyJobs(jobs, now);

  if (newestNeeds && Math.max(0, now - newestNeeds.finished) <= NEEDS_HUMAN_SECONDS) {
    return needsScene(newestNeeds);
  }

  // Accepting can fall just after `now` was read, so a small negative age is fine.
  if (newestAccepted?.accepted > since && Math.abs(now - newestAccepted.accepted) <= DONE_SECONDS) {
    return doneScene(newestAccepted);
  }

  const returnedAge = newestReturned ? Math.max(0, now - newestReturned.finished) : Infinity;
  if (returnedAge <= FRESH_RETURN_SECONDS) {
    return readyScene(newestReturned);
  }

  if (newestActive) {
    return workingScene(newestActive, now);
  }

  if (returnedAge <= RECENT_RETURN_SECONDS) {
    return readyScene(newestReturned);
  }

  const limit = latestLimit(snapshot.limits, now);
  if (limit) {
    return limitScene(limit.agent, limit.entry, now);
  }

  if (isFiniteNumber(since) && now >= since && now - since < HELLO_SECONDS) {
    return { ...HELLO };
  }

  return { ...HIDDEN };
}
