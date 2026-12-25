# Solar system

![A 3D solar system with all eight planets, their orbits, a timeline, and a card with facts about Saturn](../../docs/images/solar-system.jpg)

Drag to turn it, scroll to zoom, click a planet. Space plays and pauses, the arrow keys move by a day.

**Run it:** open `index.html` in a browser. There is nothing to install.
**Test it:** `node --test`

## Who did what

| | Made by |
|---|---|
| `planets.js`: where the planets are | Claude |
| `planets.test.js`: checked against real sky events, such as the Mars approach of 2003 | Claude |
| `index.html`: the whole page | Antigravity |

Antigravity needed about 4 minutes for the first version and 4 more for the fixes, on 25 December 2026.

## The exact prompts

The request:

```
Build an interactive 3D solar system that shows where the planets really are on any date. Add tests.
```

You only write that. The rest is what Claude wrote to Antigravity. AI answers differ every time, so yours will not look exactly the same.

<details>
<summary><b>1. The task</b></summary>

```
Build the page for a showpiece demo: a beautiful, interactive 3D solar system that shows where the planets really are on any date. Create exactly one file: examples/solar-system/index.html (HTML, CSS and JavaScript inline).

Another agent is writing examples/solar-system/planets.js at the same time. Do NOT create it. Load it with <script src="planets.js"></script>. It defines a global object `Planets`:
- Planets.list: array of 8 objects in order from Mercury to Neptune: {id:"earth", name:"Earth", color:"#4f8ef7", radiusKm:6371, periodDays:365.26, distanceAu:1.0, moons:1, fact:"one short sentence"}
- Planets.position(id, date): -> {x, y, z} heliocentric ecliptic coordinates in AU for a JavaScript Date (z is height above the ecliptic plane)
- Planets.orbit(id, date, steps): -> array of `steps` {x, y, z} points around the full orbit in AU
- Planets.distance(idA, idB, date): -> distance between two planets in AU
- Planets.lightMinutes(au): -> minutes light needs for that distance

Rules: no libraries, no CDN, no web fonts, no network, no images: draw everything with one full-window 2D canvas and your own perspective projection. It must work by double-clicking index.html (file://), so no modules and no fetch.

Scene:
- Deep space background, near black with a very subtle blue/violet tint, several hundred stars of varied size and brightness with gentle twinkle, a faint milky band.
- A glowing sun with layered radial gradients in warm colours.
- Planets as shaded spheres (radial gradient lit from the direction of the sun, dark night side), each with its own look: bands on Jupiter, blue and green with a thin atmosphere glow on Earth, rust on Mars, tilted rings on Saturn drawn correctly behind and in front of the planet, pale cyan Uranus, deep blue Neptune.
- Orbit lines in the planet's colour that are brightest just behind the planet and fade out along the orbit, like a comet trail.
- Compress distances so all 8 planets are visible together (for example radius ** 0.5 scaling, keeping the direction exact) and exaggerate sizes so even Mercury is clearly visible. Say "Distances and sizes are not to scale" in small text.
- Depth sort everything. Camera starts tilted about 25 to 35 degrees above the plane, slowly drifting; all 8 planets must fit in the first view at 1600x1000 and none may hide behind the panels.
- Small name labels beside planets that never overlap a panel.

Interaction: drag to rotate, wheel to zoom, touch works too, click a planet to select it, keyboard: space plays and pauses, arrow keys step one day.

Interface (elegant, minimal, glass-like panels, system font stack, lots of space, no emoji):
- Top left: title "Solar System" and the current date in large light type.
- Bottom centre: a timeline bar with play/pause button, a range slider from 1900 to 2050, speed choices (1 day/s, 1 week/s, 1 month/s, 1 year/s) and a "Today" button.
- Right: a card for the selected planet (Saturn selected at the start): name, fact, distance from the sun now, distance from Earth now with light travel time, length of year, radius, moons.
- Starts playing at 1 week/s from today.
- Support URL parameters for screenshots: ?date=YYYY-MM-DD sets the date, &paused=1 starts paused with the camera not drifting, &planet=saturn selects a planet.
- Responsive: on narrow screens the card moves to the bottom above the timeline and stays compact. Buttons have accessible names, visible focus, and prefers-reduced-motion stops the drift and the twinkle.
- If planets.js is missing, show a short friendly message instead of a blank page.

Quality matters most here: this picture is the first thing visitors of the project see. Sharp on high-dpi screens (devicePixelRatio, cap 2), smooth at 60 fps (pre-render stars and glow to offscreen canvases). Keep the code tidy and readable.
```
</details>

<details>
<summary><b>2. The six faults Claude sent back</b></summary>

```
Fix these faults in examples/solar-system/index.html. I tested it in a browser at 1600x1000 with ?paused=1&date=2026-12-25&planet=saturn. Keep everything else as it is; it looks great.

1. The light is backwards in depth. A planet on the far side of the sun (seen from the camera) must show its lit face to us: full and bright. Now Saturn, Uranus and Neptune are there and look dark. A planet between the camera and the sun must show mostly its night side with a bright rim on the side towards the sun: now Jupiter is there and looks fully lit. Compute the light direction in camera space from the planet to the sun, including the depth component with the right sign, and use it for every planet. Keep some ambient light, so the night side is still recognisable (about 25 to 30 percent brightness, with the planet's colours visible).
2. The play/pause button shows both the play and the pause icon at once. Show only one: pause while playing, play while paused.
3. Planets are too small for a showpiece. Make every planet about 1.6 times as large (Jupiter and Saturn the largest) without inner planets overlapping their neighbours, and make the first view fill the free area between the title, the card and the timeline better (the system may be about 10 percent larger at 1600x1000). Labels must keep a gap from the bigger planets and rings.
4. The orbit trails look dotted, because the segments overlap with round caps at partial opacity. Make them one smooth line (butt caps, no overlap, or a gradient), and hide the last part of the trail underneath the planet's disk, so it does not cross Saturn.
5. The sun may be a little larger, with a softer, wider glow.
6. The small labels ("SOLAR SYSTEM", "FROM SUN", ...) are all capitals with wide letter spacing. Use normal sentence case and normal spacing instead.
```
</details>

Planet positions use [JPL's approximate elements](https://ssd.jpl.nasa.gov/planets/approx_pos.html), which are good from 1800 to 2050.
