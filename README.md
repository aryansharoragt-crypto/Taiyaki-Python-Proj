# BIOBUZZ 2026–2027 — 3D FTC Robotics Simulator

A true 3D, 1:1 CAD-scale simulator of the FIRST Tech Challenge **BIOBUZZ** field,
built with **Python + Ursina / Panda3D** and a real Bullet rigid-body world.

One world unit = **one inch**. The arena is 144" × 144" with a 12" polycarbonate
perimeter, the central A-frame Hive with two bi-stable seesaw cells, four wall
Flowers, loading zones, gardens, four robots and physically simulated balls.

![Arena overview](docs/screenshot.png)

---

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python main.py                     # windowed simulator
python main.py --selftest          # headless logic + physics verification
python main.py --headless --frames 120 --shot out.png   # off-screen render
```

`main.py --selftest` checks the ball inventory, gravity/restitution, the hive
tip, garden scoring, flower extraction, the Java pipeline and a 20-frame render.

---

## Controls

| Key | Action |
| --- | --- |
| `W` / `S` | drive forward / back |
| `A` / `D` | rotate chassis |
| `Q` / `E` | strafe (Mecanum / Swerve) |
| `Shift` | boost |
| `Space` | fire the flywheel (real ballistic shot) |
| `Z` / `X` | lower / raise hood pitch (changes the arc) |
| `R` | intake on / off (collects free balls) |
| `F` | extract pollen from a nearby Flower |
| `H` | feed a nectar from the Human Player tray into the Loading Zone |
| `P` | request park (free play) |
| `C` | cycle Driver Station POV → Orbit → Robot chase |
| `V` | toggle robot first-person inside the chase camera |
| `M` | cycle game mode |
| `T` | switch Blue / Red alliance |
| `B` | robot builder (live turntable) |
| `O` | OnBot Java editor, `J` run, `F5` load saved opmode |
| `F1` | toggle the controls panel |
| `F2` | toggle the trajectory arc |
| `Esc` | close a panel |

Orbit camera: right-mouse drag to orbit, middle-mouse drag to pan, scroll to zoom.
Builder: `←`/`→` field, `↑`/`↓` value, `1`–`9` drivetrain / preset, `Enter`
apply, `S` save preset, `Esc` close. Editor: type or paste Java, `Esc` closes.

---

## The field

* **Surface** — 6×6 grid of 24" × 24" EVA tiles (`mu = 0.28`, restitution 0.62),
  12" transparent polycarbonate walls with corner gussets and alliance driver walls.
* **Hive** — 49.6" W × 38.85" D × 58" A-frame truss at field centre holding two
  seesaws: **Blue west**, **Red east**. Each hive has a NORTH and a SOUTH
  20" × 14" cell on a pivot axle; the UP cell glows with an `UP • OPEN` beacon and
  AprilTag markers, the DOWN cell rests against its stop.
* **Tip rule** — 3 nectar + 3 pollen, or 8 pollen. The seesaw physically rotates,
  dumps its balls onto the field with gravity, awards **+20**, and the newly
  raised cell locks as UP • OPEN.
* **Flowers** — four 21.5" wall columns at (48, 4.25), (96, 4.25), (48, 139.75),
  (96, 139.75) with 4 pollen each, extracted through a 3.55" bottom opening
  (`F`). Balls can never be added to a flower.
* **Loading zones / gardens** — 23" × 11" zones (Blue bottom-left, Red top-right)
  for Auto/TeleOp park (**+5**); 23" × 2" gardens (Blue top-left, Red
  bottom-right) with 4 pollen each, **+1** per overlapping ball.
* **Inventory** — exactly 40 pollen (16 in flowers, 8 in gardens, 16 preloaded
  as 4 per robot) and 16 nectar (3 per hive plus 5 per alliance HP tray).

## Robots and shooting

Robots are 12"–18" long, spawn against the alliance wall with 4 preloaded pollen,
and drive with real inertia and AABB collisions against the walls, hive, flowers
and each other. Tank, Mecanum (85 % lateral slip on foam) and Swerve drivetrains
are modelled, with rotating wheels, intake rollers, an angled flywheel hood and
four visible hopper slots.

`Space` launches a ball from the muzzle with gravity **386.09 in/s²** along the
robot heading and hood pitch, with a live arc preview. A ball that enters the
open UP cell is captured and adds mass to the seesaw; misses bounce off the hive,
the DOWN cell lid and the walls and stay on the field as live, collectible balls.

## Game modes (`M`)

1. **Free Play** — sandbox, park with `P`.
2. **Timed Match** — 30 s Auto → 8 s Transition → 2:00 TeleOp with parks scored at
   each phase change.
3. **2v2 AI Scrimmage** — your Blue partner plus two Red opponents run a
   collect → aim → shoot state machine.
4. **OnBot Java Sandbox** — run your own autonomous (`O`, `J`).

## OnBot Java

`O` opens the editor, `J` runs the buffer (or the loaded sample). Real
`LinearOpMode` classes are translated to Python generators and executed against
the 3D robot over simulated time, including helper methods, `while`/`for` loops,
`getAlliance()`, `driveInches`, `strafeInches`, `turnDegrees`, `driveToPose`,
`DcMotor.setPower`, `Servo.setPosition`, `telemetry` and `sleep`.

Sample opmodes (`BlueHiveAuto.java`, `RedHiveAuto.java`, `TournamentAuto.java`)
are written to `opmodes/` on first launch.

## Robot builder

`B` opens a rotating turntable preview of your robot with its live shooter arc.
Tune width, length, drivetrain, top speed, acceleration, flywheel velocity and
hood pitch, apply, and save presets to `robots.json`.

---

## Architecture

| File | Responsibility |
| --- | --- |
| `config.py` | every dimension, rule constant, colour, `RobotConfig`, field↔world mapping |
| `physics_3d.py` | Bullet world with fixed 1/240 s substeps, kinematic bodies, `Ball` (free / captured / garden), projectile maths |
| `field_3d.py` | tiles, walls, zones, A-frame hive, seesaw cells and tilt logic, flowers, pre-staging, capture and overlap queries |
| `robot_3d.py` | chassis/wheels/intake/hopper/flywheel visuals, drivetrain motion, collisions, shooting, arc preview, AI, robot builder |
| `onbot_java.py` | Java→Python translation, FTC API stubs, command driver, opmode store |
| `ui_overlays.py` | HUD, toasts, builder panel, Java editor panel |
| `main.py` | camera rig, simulation orchestration (modes, scoring, input), Ursina app, self-test, CLI |

### Environment flags

| Variable | Effect |
| --- | --- |
| `BIOBUZZ_HEADLESS=1` | off-screen `p3tinydisplay` renderer (no GPU/X server) |
| `BIOBUZZ_SHADERS=0` | disable the lit/shadow shader (fallback for weak GPUs) |
| `BIOBUZZ_SHADOWS=0` | keep lighting but skip shadow maps |

---

## Browser preview (no-GPU machines)

On a machine without a GLX/EGL context the windowed app cannot open, so
`web_preview.py` runs the simulator on Panda3D's offscreen software pipe and
streams JPEG frames to a browser page that also draws the HUD as real HTML text
and forwards keyboard / orbit / zoom input:

```bash
python web_preview.py 3000      # open http://localhost:3000 and click the view
```

## Verification notes

`python main.py --selftest` passes all 17 checks (inventory, gravity, bounce,
arc apex, hive tip +20 and flip, garden scoring, flower extraction, Java
translation and 12.8" autonomous drive, preset round-trip, 20 rendered frames).

The arena, hive, flowers, robots and ball physics were additionally rendered
off-screen and inspected. Known limitation of the off-screen `p3tinydisplay`
renderer used on headless machines: it cannot rasterise Ursina's text shader, so
screenshots show HUD text as solid blocks. On a real GPU the text renders
normally; the 3D geometry shown in `docs/screenshot.png` is unaffected.
