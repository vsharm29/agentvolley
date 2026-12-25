// Where the planets are on a given date.
// Orbital elements: E. M. Standish, JPL, "Keplerian elements for approximate positions
// of the major planets", valid 1800 to 2050. https://ssd.jpl.nasa.gov/planets/approx_pos.html
(function (root) {
  "use strict";
  const DEG = Math.PI / 180;
  const LIGHT_MINUTES_PER_AU = 8.316746;

  // Each row: value at J2000, then change per century.
  // a (AU), e, inclination, mean longitude, longitude of perihelion, longitude of the node (degrees)
  const ELEMENTS = {
    mercury: [[0.38709927, 0.20563593, 7.00497902, 252.2503235, 77.45779628, 48.33076593], [0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081]],
    venus: [[0.72333566, 0.00677672, 3.39467605, 181.9790995, 131.60246718, 76.67984255], [0.0000039, -0.00004107, -0.0007889, 58517.81538729, 0.00268329, -0.27769418]],
    earth: [[1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0], [0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0]],
    mars: [[1.52371034, 0.0933941, 1.84969142, -4.55343205, -23.94362959, 49.55953891], [0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343]],
    jupiter: [[5.202887, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909], [-0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106]],
    saturn: [[9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448], [-0.0012506, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794]],
    uranus: [[19.18916464, 0.04725744, 0.77263783, 313.23810451, 170.9542763, 74.01692503], [-0.00196176, -0.00004397, -0.00242939, 428.48202785, 0.40805281, 0.04240589]],
    neptune: [[30.06992276, 0.00859048, 1.77004347, -55.12002969, 44.96476227, 131.78422574], [0.00026291, 0.00005105, 0.00035372, 218.45945325, -0.32241464, -0.00508664]],
  };

  const list = [
    { id: "mercury", name: "Mercury", color: "#b8a99a", radiusKm: 2440, periodDays: 87.97, distanceAu: 0.39, moons: 0, fact: "A year here lasts only 88 Earth days." },
    { id: "venus", name: "Venus", color: "#e8c27a", radiusKm: 6052, periodDays: 224.7, distanceAu: 0.72, moons: 0, fact: "It spins so slowly that its day is longer than its year." },
    { id: "earth", name: "Earth", color: "#4f8ef7", radiusKm: 6371, periodDays: 365.26, distanceAu: 1, moons: 1, fact: "The only world we know of with life on it." },
    { id: "mars", name: "Mars", color: "#d9643a", radiusKm: 3390, periodDays: 686.98, distanceAu: 1.52, moons: 2, fact: "Home of Olympus Mons, the tallest known volcano." },
    { id: "jupiter", name: "Jupiter", color: "#d8a878", radiusKm: 69911, periodDays: 4332.59, distanceAu: 5.2, moons: null, fact: "It has more than twice the mass of all the other planets together." },
    { id: "saturn", name: "Saturn", color: "#e6cf9c", radiusKm: 58232, periodDays: 10759.22, distanceAu: 9.54, moons: null, fact: "It is less dense than water." },
    { id: "uranus", name: "Uranus", color: "#9fe3e6", radiusKm: 25362, periodDays: 30688.5, distanceAu: 19.19, moons: null, fact: "It rolls around the sun almost on its side." },
    { id: "neptune", name: "Neptune", color: "#4668e8", radiusKm: 24622, periodDays: 60182, distanceAu: 30.07, moons: null, fact: "It was found with maths before anyone saw it." },
  ];
  const MOONS = { jupiter: "over 90", saturn: "over 270", uranus: "over 25", neptune: "16" };
  for (const planet of list) if (planet.moons === null) planet.moons = MOONS[planet.id];

  // The orbit's shape and direction on a date.
  function shape(id, date) {
    if (!ELEMENTS[id]) throw new Error("Unknown planet: " + id);
    const centuries = (date.getTime() - Date.UTC(2000, 0, 1, 12)) / 86400000 / 36525;
    const [a, e, inc, meanLongitude, perihelion, node] = ELEMENTS[id][0].map((v, i) => v + ELEMENTS[id][1][i] * centuries);
    return { a, e, inc: inc * DEG, arg: (perihelion - node) * DEG, node: node * DEG, mean: (meanLongitude - perihelion) * DEG };
  }

  // Kepler's equation, solved with Newton's method.
  function eccentricAnomaly(mean, e) {
    const m = Math.atan2(Math.sin(mean), Math.cos(mean));
    let anomaly = m + e * Math.sin(m);
    for (let i = 0; i < 20; i++) {
      const step = (anomaly - e * Math.sin(anomaly) - m) / (1 - e * Math.cos(anomaly));
      anomaly -= step;
      if (Math.abs(step) < 1e-12) break;
    }
    return anomaly;
  }

  function point(s, anomaly) {
    const x = s.a * (Math.cos(anomaly) - s.e);
    const y = s.a * Math.sqrt(1 - s.e * s.e) * Math.sin(anomaly);
    const u = x * Math.cos(s.arg) - y * Math.sin(s.arg);
    const v = x * Math.sin(s.arg) + y * Math.cos(s.arg);
    return {
      x: u * Math.cos(s.node) - v * Math.cos(s.inc) * Math.sin(s.node),
      y: u * Math.sin(s.node) + v * Math.cos(s.inc) * Math.cos(s.node),
      z: v * Math.sin(s.inc),
    };
  }

  function position(id, date) {
    const s = shape(id, date);
    return point(s, eccentricAnomaly(s.mean, s.e));
  }

  // Starts at the planet and follows its direction of travel.
  function orbit(id, date, steps) {
    const s = shape(id, date);
    const start = eccentricAnomaly(s.mean, s.e);
    return Array.from({ length: steps }, (_, i) => point(s, start + (2 * Math.PI * i) / steps));
  }

  function distance(idA, idB, date) {
    const a = position(idA, date);
    const b = position(idB, date);
    return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
  }

  const lightMinutes = (au) => au * LIGHT_MINUTES_PER_AU;

  root.Planets = { list, position, orbit, distance, lightMinutes };
  if (typeof module !== "undefined") module.exports = root.Planets;
})(typeof window !== "undefined" ? window : globalThis);
