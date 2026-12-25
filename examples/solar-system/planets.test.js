// Run with: node --test
const test = require("node:test");
const assert = require("node:assert");
const Planets = require("./planets.js");

const near = (actual, expected, tolerance) =>
  assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} is not within ${tolerance} of ${expected}`);
const day = (text) => new Date(text + "T00:00:00Z");
const longitude = (id, date) => {
  const p = Planets.position(id, date);
  return ((Math.atan2(p.y, p.x) * 180) / Math.PI + 360) % 360;
};
const apart = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

test("lists the eight planets from the sun outwards", () => {
  assert.equal(Planets.list.length, 8);
  const distances = Planets.list.map((p) => p.distanceAu);
  assert.deepEqual(distances, [...distances].sort((a, b) => a - b));
});

test("every planet stays between its nearest and farthest point", () => {
  for (const planet of Planets.list)
    for (let year = 1900; year <= 2050; year += 7) {
      const p = Planets.position(planet.id, day(`${year}-06-01`));
      near(Math.hypot(p.x, p.y, p.z) / planet.distanceAu, 1, 0.22);
    }
});

test("Earth is closest to the sun in early January", () => {
  const r = (text) => {
    const p = Planets.position("earth", day(text));
    return Math.hypot(p.x, p.y, p.z);
  };
  near(r("2025-01-04"), 0.9833, 0.0005);
  near(r("2025-07-03"), 1.0167, 0.0005);
});

test("Earth is at 180 degrees at the March equinox", () => {
  near(apart(longitude("earth", new Date("2000-03-20T07:35:00Z")), 180), 0, 0.05);
});

test("Mars was unusually close in August 2003", () => {
  near(Planets.distance("earth", "mars", day("2003-08-27")), 0.3727, 0.001);
});

test("Jupiter and Saturn lined up on 21 December 2020", () => {
  const from = (id) => {
    const date = new Date("2020-12-21T18:00:00Z");
    const e = Planets.position("earth", date);
    const p = Planets.position(id, date);
    return (Math.atan2(p.y - e.y, p.x - e.x) * 180) / Math.PI;
  };
  near(apart(from("jupiter"), from("saturn")), 0, 0.3);
});

test("inner planets cross the sun, outer planets sit opposite it, on the right days", () => {
  const events = [
    ["mercury", "2019-11-11T15:20:00Z", 0.2], // transit
    ["venus", "2012-06-06T01:30:00Z", 0.1], // transit
    ["saturn", "2023-08-27T08:00:00Z", 0.2], // opposition
    ["uranus", "2023-11-13T17:00:00Z", 0.2],
    ["neptune", "2023-09-19T11:00:00Z", 0.2],
  ];
  for (const [id, time, tolerance] of events)
    near(apart(longitude(id, new Date(time)), longitude("earth", new Date(time))), 0, tolerance);
});

test("an orbit starts at the planet and closes", () => {
  const date = day("2026-12-25");
  const points = Planets.orbit("mars", date, 360);
  const now = Planets.position("mars", date);
  assert.equal(points.length, 360);
  near(Math.hypot(points[0].x - now.x, points[0].y - now.y, points[0].z - now.z), 0, 1e-9);
  near(Math.hypot(points[359].x - now.x, points[359].y - now.y), 0, 0.05);
});

test("sunlight needs about 8.3 minutes to reach Earth", () => near(Planets.lightMinutes(1), 8.317, 0.001));

test("an unknown planet is an error", () => assert.throws(() => Planets.position("pluto", new Date())));
