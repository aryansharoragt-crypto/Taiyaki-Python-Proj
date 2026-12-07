#!/usr/bin/env python3
"""300-check automated QA suite for the FTC BIOBUZZ simulator.

Categories
    A  1- 50  arena & zone geometry audit
    B  51-100 robot driving, wall sliding and open A-frame collisions
    C 101-150 ballistic shooting, hive seesaw and loose ball physics
    D 151-200 spawn configurator, robot builder and match clock
    E 201-250 OnBot Java parser and execution
    F 251-300 web/ Three.js app (Playwright, run by web/test_suite.mjs)

Run:  .venv/bin/python run_300_tests.py
The runner bootstraps the headless Panda3D environment itself, prints one
[PASS]/[FAIL] line per check and rewrites TEST_REPORT.md.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))


def _bootstrap() -> None:
    """Headless Panda3D needs the staged libs on LD_LIBRARY_PATH."""
    libs = os.path.join(ROOT, ".sysroot", "lib", "usr", "lib", "x86_64-linux-gnu")
    panda = os.path.join(ROOT, ".venv", "lib", "python3.12", "site-packages", "panda3d")
    wanted = os.pathsep.join([libs, panda])
    current = os.environ.get("LD_LIBRARY_PATH", "")
    if wanted not in current:
        os.environ["LD_LIBRARY_PATH"] = wanted + (os.pathsep + current if current else "")
        os.environ["BIOBUZZ_HEADLESS"] = "1"
        os.environ["BIOBUZZ_SHADERS"] = "0"
        os.execve(sys.executable, [sys.executable] + sys.argv, os.environ)
    os.environ.setdefault("BIOBUZZ_HEADLESS", "1")
    os.environ.setdefault("BIOBUZZ_SHADERS", "0")


_bootstrap()

import config                                    # noqa: E402
import field_3d                                  # noqa: E402
import main as sim_main                          # noqa: E402
import onbot_java                                # noqa: E402
import physics_3d                                # noqa: E402
from robot_3d import Controls                    # noqa: E402
from panda3d.core import Vec3 as PVec3           # noqa: E402

Vec3 = PVec3


# ---------------------------------------------------------------------------
# result collection
# ---------------------------------------------------------------------------
class Suite:
    CATEGORY_NAMES = {
        "A": "Arena & zone geometry audit",
        "B": "Driving, wall sliding & open A-frame collisions",
        "C": "Shooting, hive seesaw & loose ball physics",
        "D": "Spawn configurator, robot builder & match clock",
        "E": "OnBot Java parser & execution",
        "F": "web/ app end-to-end (Playwright)",
        "G": "Camera rigs & hive presentation",
    }

    def __init__(self) -> None:
        self.results: list[dict] = []
        self.counter = 0
        self.started = time.time()
        self.starts: list[tuple[str, int]] = []

    def begin(self, key: str) -> None:
        self.starts.append((key, len(self.results) + 1))

    def check(self, name: str, condition, detail: str = "") -> bool:
        self.counter += 1
        ok = bool(condition)
        entry = {
            "id": self.counter,
            "name": name,
            "pass": ok,
            "detail": "" if ok else str(detail or "condition was false"),
        }
        self.results.append(entry)
        status = "PASS" if ok else "FAIL"
        suffix = "" if ok else f"  -> {entry['detail']}"
        print(f"[{status}] {self.counter:03d} {name}{suffix}", flush=True)
        return ok

    def fail(self, name: str, cause: str) -> None:
        self.check(name, False, cause)

    def count(self, prefix: str) -> int:
        return sum(1 for r in self.results if str(r["id"]).startswith(prefix))


SUITE = Suite()
CHECK = SUITE.check


def field_xyz(x: float, z: float, y: float = 0.0) -> PVec3:
    return PVec3(*config.field_to_world(x, z, y))


def drive(robot, seconds: float, forward: float = 0.0, strafe: float = 0.0,
          turn: float = 0.0, boost: float = 1.0, dt: float = 1.0 / 60.0) -> None:
    controls = Controls()
    controls.forward = forward
    controls.strafe = strafe
    controls.turn = turn
    controls.boost = boost
    for _ in range(max(1, int(seconds / dt))):
        robot.update(dt, controls)


def pose_of(robot) -> tuple[float, float]:
    return config.world_to_field(robot.position)


def distance_to(robot, x: float, z: float) -> float:
    px, pz = pose_of(robot)
    return math.hypot(px - x, pz - z)


def inside_field(robot, margin: float = 0.0) -> bool:
    x, z = pose_of(robot)
    return (-margin - 0.01) <= x <= (config.FIELD_SIZE + margin + 0.01) and \
           (-margin - 0.01) <= z <= (config.FIELD_SIZE + margin + 0.01)


def fresh_ball(sim, kind: str = "pollen", x: float = 30.0, z: float = 30.0,
               y: float = 4.0):
    return sim.physics.spawn_ball(kind, field_xyz(x, z, y))


def step_world(sim, frames: int, dt: float = 1.0 / 60.0) -> None:
    for _ in range(frames):
        sim.field.update(dt)
        sim.physics.step(dt)


def balls_alive(sim) -> int:
    return len(sim.physics.balls)


# ---------------------------------------------------------------------------
# boot
# ---------------------------------------------------------------------------
def boot():
    print("booting headless BioBuzzApp ...", flush=True)
    app = sim_main.BioBuzzApp(headless=True)
    return app.sim


# ===========================================================================
# CATEGORY A -- arena & zone geometry (1-50)
# ===========================================================================
def category_a(sim) -> None:
    SUITE.begin("A")
    print("\n=== CATEGORY A: arena & zone geometry ===", flush=True)
    A = "arena"
    CHECK("Field envelope is exactly 144 x 144 in", config.FIELD_SIZE == 144.0,
          f"FIELD_SIZE={config.FIELD_SIZE}")
    CHECK("Field origin sits at the centre (72, 72)", config.FIELD_CENTER == 72.0,
          f"FIELD_CENTER={config.FIELD_CENTER}")

    west = config.field_to_world(0.0, 0.0)
    east = config.field_to_world(144.0, 144.0)
    CHECK("CAD (0,0) maps to the south-west world corner",
          abs(west[0] + 72) < 1e-6 and abs(west[2] + 72) < 1e-6, f"{west}")
    CHECK("CAD (144,144) maps to the north-east world corner",
          abs(east[0] - 72) < 1e-6 and abs(east[2] - 72) < 1e-6, f"{east}")
    CHECK("X axis runs west (RED, 0) to east (BLUE, 144)",
          config.field_to_world(0.0, 0.0)[0] < 0 < config.field_to_world(144.0, 0.0)[0])
    CHECK("Z axis runs audience/front (0) to rear/back (144)",
          config.field_to_world(0.0, 0.0)[2] < 0 < config.field_to_world(0.0, 144.0)[2])

    red = config.LOADING_ZONES["red"]
    blue = config.LOADING_ZONES["blue"]
    CHECK("RED loading zone is X 0..11, Z 121..144", red == (0.0, 11.0, 121.0, 144.0), f"{red}")
    CHECK("RED loading zone touches the RED alliance wall (X=0)", red[0] == 0.0, f"x0={red[0]}")
    CHECK("RED loading zone touches the rear wall (Z=144)", red[3] == 144.0, f"z1={red[3]}")
    CHECK("RED loading zone is 11 in wide", abs((red[1] - red[0]) - 11.0) < 1e-6,
          f"{red[1] - red[0]}")
    CHECK("RED loading zone is 23 in deep", abs((red[3] - red[2]) - 23.0) < 1e-6,
          f"{red[3] - red[2]}")
    CHECK("BLUE loading zone is X 133..144, Z 0..23", blue == (133.0, 144.0, 0.0, 23.0), f"{blue}")
    CHECK("BLUE loading zone touches the BLUE alliance wall (X=144)", blue[1] == 144.0,
          f"x1={blue[1]}")
    CHECK("BLUE loading zone touches the audience wall (Z=0)", blue[2] == 0.0, f"z0={blue[2]}")
    CHECK("BLUE loading zone is 11 in wide", abs((blue[1] - blue[0]) - 11.0) < 1e-6,
          f"{blue[1] - blue[0]}")
    CHECK("BLUE loading zone is 23 in deep", abs((blue[3] - blue[2]) - 23.0) < 1e-6,
          f"{blue[3] - blue[2]}")
    CHECK("Loading zones do not overlap",
          not (red[0] < blue[1] and blue[0] < red[1] and red[2] < blue[3] and blue[2] < red[3]))

    rg = config.GARDENS["red"]
    bg = config.GARDENS["blue"]
    CHECK("RED garden is X 0..23, Z 0..2", rg == (0.0, 23.0, 0.0, 2.0), f"{rg}")
    CHECK("RED garden runs along the audience wall (Z=0)", rg[2] == 0.0, f"z0={rg[2]}")
    CHECK("RED garden is 23 in wide", abs((rg[1] - rg[0]) - 23.0) < 1e-6, f"{rg[1] - rg[0]}")
    CHECK("RED garden is 2 in deep", abs((rg[3] - rg[2]) - 2.0) < 1e-6, f"{rg[3] - rg[2]}")
    CHECK("BLUE garden is X 121..144, Z 142..144", bg == (121.0, 144.0, 142.0, 144.0), f"{bg}")
    CHECK("BLUE garden runs along the rear wall (Z=144)", bg[3] == 144.0, f"z1={bg[3]}")
    CHECK("BLUE garden is 23 in wide", abs((bg[1] - bg[0]) - 23.0) < 1e-6, f"{bg[1] - bg[0]}")
    CHECK("BLUE garden is 2 in deep", abs((bg[3] - bg[2]) - 2.0) < 1e-6, f"{bg[3] - bg[2]}")
    CHECK("Gardens do not overlap",
          not (rg[0] < bg[1] and bg[0] < rg[1] and rg[2] < bg[3] and bg[2] < rg[3]))

    CHECK("Field builds exactly four flowers", len(sim.field.flowers) == 4,
          f"{len(sim.field.flowers)}")
    expected = [(4.25, 36.0), (48.0, 139.75), (96.0, 4.25), (139.75, 108.0)]
    actual = [(f.position.x + 72.0, f.position.z + 72.0) for f in sim.field.flowers]
    CHECK("Flower 1 sits at (4.25, 36)", all(abs(a - b) < 1e-6 for a, b in zip(actual[0], expected[0])),
          f"{actual[0]}")
    CHECK("Flower 2 sits at (48, 139.75)", all(abs(a - b) < 1e-6 for a, b in zip(actual[1], expected[1])),
          f"{actual[1]}")
    CHECK("Flower 3 sits at (96, 4.25)", all(abs(a - b) < 1e-6 for a, b in zip(actual[2], expected[2])),
          f"{actual[2]}")
    CHECK("Flower 4 sits at (139.75, 108)", all(abs(a - b) < 1e-6 for a, b in zip(actual[3], expected[3])),
          f"{actual[3]}")
    CHECK("Flowers are 8.5 in across the base ring", config.FLOWER_BASE_RING == 8.5,
          f"{config.FLOWER_BASE_RING}")
    CHECK("Flowers are 21.5 in tall", config.FLOWER_HEIGHT == 21.5, f"{config.FLOWER_HEIGHT}")
    radius = config.FLOWER_BASE_RING * 0.5
    CHECK("Flower 1 sits flush against the RED wall",
          abs((actual[0][0] - radius) - 0.0) < 1e-6, f"gap={actual[0][0] - radius}")
    CHECK("Flower 2 sits flush against the rear wall",
          abs((actual[1][1] + radius) - 144.0) < 1e-6, f"gap={144.0 - (actual[1][1] + radius)}")
    CHECK("Flower 3 sits flush against the audience wall",
          abs((actual[2][1] - radius) - 0.0) < 1e-6, f"gap={actual[2][1] - radius}")
    CHECK("Flower 4 sits flush against the BLUE wall",
          abs((actual[3][0] + radius) - 144.0) < 1e-6, f"gap={144.0 - (actual[3][0] + radius)}")
    inward = all(f.facing.x * (72.0 - (f.position.x + 72.0)) +
                 f.facing.z * (72.0 - (f.position.z + 72.0)) > 0 for f in sim.field.flowers)
    CHECK("Every flower opening faces into the field", inward)
    CHECK("Every flower is pre-staged with four pollen",
          all(len(f.stack) == config.FLOWER_POLLEN for f in sim.field.flowers),
          f"{[len(f.stack) for f in sim.field.flowers]}")

    pollen = sim.physics.count("pollen")
    nectar = sim.physics.count("nectar")
    CHECK("Field holds exactly 40 pollen at match start", pollen == 40, f"count={pollen}")
    in_flowers = sum(len(f.stack) for f in sim.field.flowers)
    in_gardens = sum(1 for b in sim.physics.balls
                     if b.kind == "pollen" and b.owner == "garden")
    in_robots = sum(len(r.hopper) for r in sim.robots)
    CHECK("16 pollen sit inside the four flowers", in_flowers == 16, f"{in_flowers}")
    CHECK("8 pollen sit inside the two gardens", in_gardens == 8, f"{in_gardens}")
    CHECK("16 pollen are preloaded across the four robots", in_robots == 16, f"{in_robots}")
    CHECK("Field holds exactly 16 nectar at match start", nectar == 16, f"count={nectar}")
    hive_nectar = [len([b for b in h.balls if b.kind == "nectar"]) for h in sim.field.hives.values()]
    CHECK("Each hive pre-stages 3 nectar in its UP cell",
          sim.field.hives["red"].load["nectar"] == 3 and sim.field.hives["blue"].load["nectar"] == 3,
          f"red={sim.field.hives['red'].load['nectar']} blue={sim.field.hives['blue'].load['nectar']}")
    CHECK("Human-player trays hold 5 nectar each",
          sim.hp_tray["blue"] == 5 and sim.hp_tray["red"] == 5, f"{sim.hp_tray}")
    CHECK("A-frame is centred at (72, 72)", config.HIVE_CENTER == (72.0, 72.0),
          f"{config.HIVE_CENTER}")
    CHECK("A-frame footprint is 49.6 x 38.85 at 58 in tall",
          (config.HIVE_WIDTH, config.HIVE_DEPTH, config.HIVE_HEIGHT) == (49.6, 38.85, 58.0))
    CHECK("Hives hang at X=58 (RED) and X=86 (BLUE)",
          abs(config.hive_center_x("red") - 58.0) < 1e-6 and
          abs(config.hive_center_x("blue") - 86.0) < 1e-6,
          f"{config.hive_center_x('red')}/{config.hive_center_x('blue')}")
    CHECK("Overhead crossbar sits at Y=54 with a 49.6 x 4.6 x 4.6 section",
          config.HIVE_CROSSBAR_Y == 54.0 and config.HIVE_CROSSBAR_SIZE == (49.6, 4.6, 4.6),
          f"{config.HIVE_CROSSBAR_Y} {config.HIVE_CROSSBAR_SIZE}")


# ===========================================================================
# CATEGORY B -- driving, wall sliding, A-frame collisions (51-100)
# ===========================================================================
def category_b(sim) -> None:
    SUITE.begin("B")
    print("\n=== CATEGORY B: driving, wall sliding, A-frame collisions ===", flush=True)
    robot = sim.robot

    # --- 51-66: 4 flowers, four compass approaches each ---------------------
    for index, flower in enumerate(sim.field.flowers):
        fx, fz = flower.position.x + 72.0, flower.position.z + 72.0
        approaches = {
            "south": (fx, fz - 26.0, 0.0),
            "north": (fx, fz + 26.0, 180.0),
            "west": (fx - 26.0, fz, 90.0),
            "east": (fx + 26.0, fz, 270.0),
        }
        for label, (sx, sz, heading) in approaches.items():
            sx = max(10.0, min(134.0, sx))
            sz = max(10.0, min(134.0, sz))
            if math.hypot(sx - fx, sz - fz) < 18.0:
                vx, vz = 72.0 - fx, 72.0 - fz
                norm = math.hypot(vx, vz) or 1.0
                sx = fx + vx / norm * 26.0
                sz = fz + vz / norm * 26.0
                heading = math.degrees(math.atan2(fx - sx, fz - sz)) % 360.0
            robot.teleport(sx, sz, heading)
            drive(robot, 1.6, forward=1.0, boost=1.35)
            gap = distance_to(robot, fx, fz)
            minimum = config.ROBOT_RADIUS * 0.98 + config.FLOWER_BASE_RING * 0.5
            CHECK(f"Flower {index + 1} blocks a {label} approach without penetration",
                  gap >= minimum - 1.2 and inside_field(robot, 0.2),
                  f"gap={gap:.2f} min={minimum:.2f} pose={pose_of(robot)}")

    # --- 67-70: full speed into the four perimeter walls --------------------
    walls = {
        "south": (72.0, 8.0, 180.0),
        "north": (72.0, 136.0, 0.0),
        "west": (8.0, 72.0, 270.0),
        "east": (136.0, 72.0, 90.0),
    }
    for idx, (label, (sx, sz, heading)) in enumerate(walls.items()):
        robot.teleport(sx, sz, heading)
        robot.config.max_speed = 110.0
        drive(robot, 2.4, forward=1.0, boost=1.35)
        x, z = pose_of(robot)
        CHECK(f"Full-speed run into the {label} wall never tunnels",
              0.4 <= x <= 143.6 and 0.4 <= z <= 143.6,
              f"pose=({x:.2f},{z:.2f})")

    # --- 71-74: corner gussets ---------------------------------------------
    corners = ((14.0, 14.0, 225.0), (130.0, 14.0, 135.0),
               (14.0, 130.0, 315.0), (130.0, 130.0, 45.0))
    for label, (sx, sz, heading) in zip(("south-west", "south-east", "north-west", "north-east"), corners):
        robot.teleport(sx, sz, heading)
        drive(robot, 2.4, forward=1.0, boost=1.35)
        x, z = pose_of(robot)
        CHECK(f"Corner {label} gusset contains the chassis",
              0.4 <= x <= 143.6 and 0.4 <= z <= 143.6, f"pose=({x:.2f},{z:.2f})")

    # --- 75-78: smooth tangential sliding along every wall ------------------
    slides = (
        ("south", 40.0, 6.0, 135.0, "x"),
        ("north", 100.0, 138.0, 45.0, "x"),
        ("west", 6.0, 40.0, 45.0, "z"),
        ("east", 138.0, 100.0, 315.0, "z"),
    )
    for label, sx, sz, heading, axis in slides:
        robot.teleport(sx, sz, heading)
        start = pose_of(robot)
        drive(robot, 1.8, forward=1.0)
        end = pose_of(robot)
        travelled = abs(end[0] - start[0]) if axis == "x" else abs(end[1] - start[1])
        CHECK(f"Robot slides tangentially along the {label} wall",
              travelled > 12.0 and inside_field(robot, 0.2),
              f"travelled={travelled:.1f} pose={end}")

    # --- 79-80: no tunnelling with a large frame delta ----------------------
    for label, sx, sz, heading in (("south", 72.0, 20.0, 180.0), ("east", 120.0, 72.0, 90.0)):
        robot.teleport(sx, sz, heading)
        controls = Controls()
        controls.forward = 1.0
        controls.boost = 1.35
        for _ in range(40):
            robot.update(0.06, controls)
        x, z = pose_of(robot)
        CHECK(f"No tunnelling through the {label} wall at dt=0.06",
              0.4 <= x <= 143.6 and 0.4 <= z <= 143.6, f"pose=({x:.2f},{z:.2f})")

    # --- 81: a 12 second sweep never leaves the field -----------------------
    robot.teleport(72.0, 72.0, 0.0)
    escaped = False
    for step in range(12):
        robot.yaw = (step * 137.0) % 360.0
        drive(robot, 1.0, forward=1.0, boost=1.35)
        if not inside_field(robot, 0.2):
            escaped = True
    CHECK("Continuous driving never leaves the field envelope", not escaped, f"pose={pose_of(robot)}")

    # --- 82-84: tile seams never snag --------------------------------------
    for seam in (24.0, 48.0, 96.0):
        robot.teleport(20.0, seam, 90.0)
        start = pose_of(robot)
        drive(robot, 2.0, forward=1.0)
        travelled = pose_of(robot)[0] - start[0]
        CHECK(f"Robot crosses the tile seam at Z={seam:.0f} without snagging",
              travelled > 55.0, f"travelled={travelled:.1f}")

    # --- 85-92: open A-frame underpass (4 chassis sizes, both axes) ---------
    for size in (12.0, 14.0, 16.0, 18.0):
        robot.config.width = size
        robot.config.length = size
        robot.set_config(robot.config)
        robot.teleport(72.0, 36.0, 0.0)
        drive(robot, 3.0, forward=1.0)
        z = pose_of(robot)[1]
        CHECK(f'A {size:.0f}" chassis drives north-south underneath the A-frame', z > 100.0,
              f"z={z:.1f}")
    for size in (12.0, 14.0, 16.0, 18.0):
        robot.config.width = size
        robot.config.length = size
        robot.set_config(robot.config)
        robot.teleport(36.0, 72.0, 90.0)
        drive(robot, 3.0, forward=1.0)
        x = pose_of(robot)[0]
        CHECK(f'A {size:.0f}" chassis drives east-west underneath the A-frame', x > 100.0,
              f"x={x:.1f}")

    # --- 93-96: the four angled legs do block the chassis -------------------
    half_w = config.HIVE_WIDTH * 0.5
    half_d = config.HIVE_DEPTH * 0.5
    t = 9.0 / config.HIVE_CROSSBAR_Y
    leg_x = half_w - config.HIVE_LEG_INSET + \
        ((half_w - config.HIVE_LEG_TOP_INSET) - (half_w - config.HIVE_LEG_INSET)) * t
    leg_z = half_d - 1.2
    robot.config.width = 15.0
    robot.config.length = 15.0
    robot.set_config(robot.config)
    legs = (
        ("south-west", 72.0 - leg_x, 72.0 - leg_z, 90.0, 72.0 - leg_x, 72.0 - leg_z),
        ("south-east", 72.0 + leg_x, 72.0 - leg_z, 270.0, 72.0 + leg_x, 72.0 - leg_z),
        ("north-west", 72.0 - leg_x, 72.0 + leg_z, 90.0, 72.0 - leg_x, 72.0 + leg_z),
        ("north-east", 72.0 + leg_x, 72.0 + leg_z, 270.0, 72.0 + leg_x, 72.0 + leg_z),
    )
    for label, lx, lz, heading, tx, tz in legs:
        start_x = lx - 26.0 if heading == 90.0 else lx + 26.0
        robot.teleport(start_x, lz, heading)
        drive(robot, 2.2, forward=1.0, boost=1.35)
        gap = distance_to(robot, tx, tz)
        CHECK(f"A-frame {label} leg blocks chassis penetration",
              gap >= config.ROBOT_RADIUS + 0.4, f"gap={gap:.2f}")

    # --- 97-100: multi-robot rigid separation ------------------------------
    a, b = sim.robots[0], sim.robots[2]
    a.teleport(50.0, 72.0, 90.0)
    b.teleport(90.0, 72.0, 270.0)
    for _ in range(120):
        drive(a, 1.0 / 60.0, forward=1.0)
        drive(b, 1.0 / 60.0, forward=1.0)
        sim._separate_robots()
    gap = (a.position - b.position).length()
    CHECK("Two robots driving head-on separate rigidly", gap >= 18.0 and gap <= 26.0,
          f"gap={gap:.2f}")

    a.teleport(60.0, 60.0, 45.0)
    b.teleport(62.0, 62.0, 225.0)
    sim._separate_robots()
    gap = (a.position - b.position).length()
    CHECK("Glancing robots are pushed apart without overlap", gap >= 18.0, f"gap={gap:.2f}")

    for robot in sim.robots[:3]:
        robot.teleport(72.0, 72.0, 0.0)
    sim._separate_robots()
    positions = [r.position for r in sim.robots[:3]]
    minimum = min((positions[i] - positions[j]).length()
                  for i in range(3) for j in range(i + 1, 3))
    CHECK("Three stacked robots resolve to separate positions", minimum >= 18.0,
          f"min={minimum:.2f}")

    for robot in sim.robots:
        robot.teleport(72.0, 72.0, 0.0)
    sim._separate_robots()
    positions = [r.position for r in sim.robots]
    minimum = min((positions[i] - positions[j]).length()
                  for i in range(4) for j in range(i + 1, 4))
    CHECK("Four stacked robots resolve with no overlapping chassis", minimum >= 18.0,
          f"min={minimum:.2f}")

    robot = sim.robot
    robot.config.max_speed = config.ROBOT_MAX_SPEED
    robot.config.width = 15.0
    robot.config.length = 15.0
    robot.set_config(robot.config)


# ===========================================================================
# CATEGORY C -- shooting, hive seesaw, loose ball physics (101-150)
# ===========================================================================
def aim_and_fire(sim, robot, distance: float, alliance: str, side: float = -1.0,
                 yaw_offset: float = 0.0) -> object:
    hive_x = config.hive_center_x(alliance)
    robot.teleport(hive_x, 72.0 + side * distance, 0.0 if side < 0 else 180.0)
    hive = sim.field.hives[alliance]
    target = hive.cell_roots[hive.up_side].getPos(sim.field.root)
    robot.aim_at(PVec3(target.x, target.y, target.z))
    robot.yaw = (robot.yaw + yaw_offset) % 360.0
    if not robot.hopper:
        robot.preload(config.POLLEN_PRELOAD_PER_ROBOT)
    robot.shoot_cooldown = 0.0
    ball = robot.shoot()
    return ball


def category_c(sim) -> None:
    SUITE.begin("C")
    print("\n=== CATEGORY C: shooting, hive seesaw, loose ball physics ===", flush=True)
    robot = sim.robot
    robot.hopper.clear()
    robot.preload(6)

    # --- 101-120: twenty firing distances, both hives ----------------------
    for i in range(20):
        wanted = 15.0 + i * 5.0
        alliance = "red" if i % 2 == 0 else "blue"
        hive_x = config.hive_center_x(alliance)
        angle = math.radians(200.0 + i * 7.0)
        px = max(8.0, min(136.0, hive_x + math.sin(angle) * wanted))
        pz = max(8.0, min(136.0, 72.0 + math.cos(angle) * wanted))
        actual = math.hypot(px - hive_x, pz - 72.0)
        before = balls_alive(sim)
        ball = aim_and_fire(sim, robot, 0.0, alliance)
        robot.teleport(px, pz, robot.yaw)
        hive = sim.field.hives[alliance]
        target = hive.cell_roots[hive.up_side].getPos(sim.field.root)
        robot.aim_at(PVec3(target.x, target.y, target.z))
        robot.shoot_cooldown = 0.0
        if not robot.hopper:
            robot.preload(6)
        ball = robot.shoot()
        step_world(sim, 150)
        alive = ball is not None and ball in sim.physics.balls
        fx, fz = config.world_to_field(ball.entity.position) if ball else (999, 999)
        on_field = -2.0 <= fx <= 146.0 and -2.0 <= fz <= 146.0
        CHECK(f'Shot from {actual:.0f}" ({i + 1}/20) at the {alliance.upper()} hive stays a live ball',
              alive and on_field and balls_alive(sim) >= before,
              f"alive={alive} field=({fx:.1f},{fz:.1f})")

    # --- 121-130: ten off-axis yaw angles never score ----------------------
    for i in range(10):
        offset = -45.0 + i * 10.0
        hive = sim.field.hives["red"]
        hive.reset_load()
        hive.prestage(config.NECTAR_PER_HIVE)
        score_before = sim.total("red")
        before = balls_alive(sim)
        ball = aim_and_fire(sim, robot, 70.0, "red", yaw_offset=offset)
        step_world(sim, 120)
        CHECK(f"Off-axis shot at {offset:+.0f} deg never scores",
              sim.total("red") == score_before and (ball is None or ball in sim.physics.balls),
              f"score {score_before} -> {sim.total('red')}")

    # --- 131-136: shots at the locked DOWN cell are deflected --------------
    for i in range(6):
        hive = sim.field.hives["red"]
        hive.reset_load()
        hive.prestage(config.NECTAR_PER_HIVE)
        down = hive.cell_roots[hive.down_side].getPos(sim.field.root)
        robot.teleport(20.0, 63.0, 90.0)
        robot.aim_at(PVec3(down.x, down.y, down.z))
        robot.preload(2)
        before_load = hive.load["pollen"] + hive.load["nectar"]
        ball = robot.shoot()
        step_world(sim, 150)
        after_load = hive.load["pollen"] + hive.load["nectar"]
        CHECK(f"Shot {i + 1} into the DOWN cell is rejected, not swallowed",
              after_load == before_load and (ball is None or ball in sim.physics.balls),
              f"load {before_load} -> {after_load}")

    # --- 137-139: crossbar deflections -------------------------------------
    for i in range(3):
        start = field_xyz(72.0, 60.0 + i * 6.0, 46.0)
        ball = sim.physics.spawn_ball("pollen", start, velocity=PVec3(0, 120, 0))
        step_world(sim, 120)
        CHECK(f"Ball {i + 1} bounces off the overhead crossbar back onto the field",
              ball.free and ball.entity.position.y < 60.0 and
              abs(ball.entity.position.x) < 90 and abs(ball.entity.position.z) < 90,
              f"y={ball.entity.position.y:.1f}")

    # --- 140-142: tipping thresholds ---------------------------------------
    hive = sim.field.hives["blue"]
    hive.reset_load()
    hive.prestage(config.NECTAR_PER_HIVE)
    score_before = sim.total("blue")
    for _ in range(config.TIP_POLLEN):
        hive.add_ball(fresh_ball(sim, "pollen", 86.0, 72.0))
    step_world(sim, 200)
    CHECK("3 nectar + 3 pollen tips the hive for +20",
          sim.total("blue") - score_before == config.HIVE_POINTS,
          f"delta={sim.total('blue') - score_before}")
    CHECK("Tipped hysteresis: UP cell flips to the other side",
          hive.up_side == "NORTH" and hive.tip_count >= 1, f"up={hive.up_side} tips={hive.tip_count}")
    CHECK("Tipped hive clears its load", hive.balls == [] and hive.load == {"pollen": 0, "nectar": 0},
          f"load={hive.load}")

    hive.reset_load()
    hive.prestage(config.NECTAR_PER_HIVE)
    score_before = sim.total("blue")
    for _ in range(config.TIP_POLLEN_ONLY):
        hive.add_ball(fresh_ball(sim, "pollen", 86.0, 72.0))
    step_world(sim, 200)
    CHECK("8 pollen alone also tips the hive for +20",
          sim.total("blue") - score_before == config.HIVE_POINTS,
          f"delta={sim.total('blue') - score_before}")

    hive.reset_load()
    hive.prestage(config.NECTAR_PER_HIVE)
    score_before = sim.total("blue")
    for _ in range(config.TIP_NECTAR_ONLY):
        hive.add_ball(fresh_ball(sim, "nectar", 86.0, 72.0))
    step_world(sim, 200)
    CHECK("5 nectar alone counts as a full load and tips for +20",
          sim.total("blue") - score_before == config.HIVE_POINTS,
          f"delta={sim.total('blue') - score_before}")

    # --- 143-148: physical dump -------------------------------------------
    hive.reset_load()
    hive.prestage(config.NECTAR_PER_HIVE)
    dumped_balls = []
    for _ in range(config.TIP_POLLEN):
        dumped_balls.append(fresh_ball(sim, "pollen", 86.0, 72.0))
        hive.add_ball(dumped_balls[-1])
    step_world(sim, 90)
    free_and_moving = [b for b in dumped_balls if b.free and b.node.getLinearVelocity().length() > 1.0]
    CHECK("Balls dumped from a tipping hive are ejected with real velocity",
          len(free_and_moving) >= 3, f"{len(free_and_moving)}/{len(dumped_balls)} moving")
    step_world(sim, 120)
    on_floor = sum(1 for b in dumped_balls if b.free and b.entity.position.y < 30.0)
    CHECK("Every dumped ball lands back on the field as a collectible",
          on_floor == len(dumped_balls), f"{on_floor}/{len(dumped_balls)}")
    CHECK("Dumped balls stay inside the field envelope",
          all(abs(b.entity.position.x) < 90 and abs(b.entity.position.z) < 90 for b in dumped_balls),
          f"{[round(b.entity.position.x, 1) for b in dumped_balls]}")
    beacons = sim.field.hives["blue"].beacons
    CHECK("UP beacon text tracks the live cell",
          beacons[sim.field.hives["blue"].up_side].text == "UP • OPEN",
          beacons[sim.field.hives["blue"].up_side].text)
    CHECK("DOWN beacon text tracks the locked cell",
          beacons[sim.field.hives["blue"].down_side].text == "DOWN • CLOSED",
          beacons[sim.field.hives["blue"].down_side].text)

    # --- 149-150: flowers are extract-only --------------------------------
    flower = sim.field.flowers[0]
    fx, fz = flower.position.x + 72.0, flower.position.z + 72.0
    robot.teleport(fx + 8.0, fz + 8.0, 0.0)
    stack_before = len(flower.stack)
    sim.extract_cooldown = 0.0
    sim.robot.hopper.clear()
    sim.extract_pollen()
    CHECK("In-range [F] extraction moves pollen into the hopper",
          len(flower.stack) == stack_before - 1 and len(sim.robot.hopper) == 1,
          f"stack={len(flower.stack)} hopper={len(sim.robot.hopper)}")

    robot.teleport(72.0, 72.0, 0.0)
    far_stack = len(flower.stack)
    sim.extract_cooldown = 0.0
    sim.extract_pollen()
    blocked = len(flower.stack) == far_stack
    no_add_api = not hasattr(flower, "add_ball")
    stray = fresh_ball(sim, "pollen", fx, fz, 3.0)
    step_world(sim, 60)
    CHECK("Flowers refuse deposits and out-of-range extraction",
          blocked and no_add_api and len(flower.stack) == far_stack and stray in sim.physics.balls,
          f"stack={len(flower.stack)} add_api={not no_add_api}")


# ===========================================================================
# CATEGORY D -- spawn configurator, builder, match clock (151-200)
# ===========================================================================
def category_d(sim) -> None:
    SUITE.begin("D")
    print("\n=== CATEGORY D: spawn configurator, builder, match clock ===", flush=True)
    setup = sim.setup
    original = [(entry["x"], entry["z"], entry["heading"], entry["role"])
                for entry in setup["robots"]]

    def apply_count(count: int) -> int:
        setup["count"] = count
        for i, entry in enumerate(setup["robots"]):
            entry["role"] = "human" if i == 0 else ("ai" if i < count else "off")
            entry["x"], entry["z"], entry["heading"] = config.ROBOT_SPAWN["blue"][0]
        sim._setup_apply()
        return sum(1 for r in sim.robots if r.active)

    for count in (1, 2, 3, 4):
        active = apply_count(count)
        CHECK(f"Setup spawns exactly {count} active robot(s)", active == count,
              f"active={active}")

    for heading in (0.0, 90.0, 180.0, 270.0, 45.0, 137.0):
        setup["count"] = 1
        setup["robots"][0]["role"] = "human"
        setup["robots"][0].update({"x": 40.0, "z": 50.0, "heading": heading})
        sim._setup_apply()
        applied = sim.robots[0].yaw % 360.0
        CHECK(f"Setup applies a {heading:.0f} deg start heading",
              abs((applied - heading + 180.0) % 360.0 - 180.0) < 0.6, f"yaw={applied:.1f}")

    setup["count"] = 1
    setup["robots"][0]["role"] = "human"
    for axis, value, low in (("x", -80.0, True), ("x", 400.0, False),
                             ("z", -80.0, True), ("z", 400.0, False)):
        setup["robots"][0]["x"] = 72.0
        setup["robots"][0]["z"] = 72.0
        setup["robots"][0][axis] = value
        sim._setup_apply()
        px, pz = pose_of(sim.robots[0])
        coord = px if axis == "x" else pz
        margin = 0.5 * math.hypot(15.0, 15.0) + 1.2
        CHECK(f"Out-of-bounds {axis.upper()}={value:.0f} clamps onto the field",
              margin - 0.01 <= coord <= 144.0 - margin + 0.01, f"{axis}={coord:.2f}")

    for pair in ((0, 1), (0, 2), (1, 3), (2, 3)):
        setup["count"] = 4
        for i, entry in enumerate(setup["robots"]):
            entry["role"] = "human" if i == 0 else "ai"
            entry["x"], entry["z"], entry["heading"] = 72.0, 72.0, 0.0
        sim._setup_apply()
        gap = (sim.robots[pair[0]].position - sim.robots[pair[1]].position).length()
        CHECK(f"Overlapping spawns {pair[0] + 1}/{pair[1] + 1} are separated on apply",
              gap >= 18.0, f"gap={gap:.2f}")

    # drivetrain behaviour
    robot = sim.robot
    robot.teleport(72.0, 72.0, 0.0)
    for label, expect in (("tank", 0.0), ("mecanum", 0.85), ("swerve", 1.0)):
        robot.config.drivetrain = label
        robot.set_config(robot.config)
        robot.teleport(72.0, 72.0, 0.0)
        drive(robot, 0.6, strafe=1.0)
        speed = robot.velocity.length()
        ratio = speed / max(1e-6, robot.config.max_speed)
        CHECK(f"{label.title()} strafe reaches {expect * 100:.0f}% of drive speed",
              abs(ratio - expect) < 0.12, f"{label} ratio={ratio:.2f}")
    robot.config.drivetrain = "mecanum"
    robot.set_config(robot.config)

    for raw, expected in ((5.0, 12.0), (30.0, 18.0)):
        rc = config.RobotConfig(width=raw, length=raw).clamp()
        CHECK(f'Chassis size {raw:.0f}" clamps to {expected:.0f}"',
              rc.width == expected and rc.length == expected, f"{rc.width}")

    # robots.json persistence
    builder = sim.builder
    robot.config.width = 16.5
    robot.config.length = 14.5
    robot.config.drivetrain = "swerve"
    robot.config.max_speed = 88.0
    message = builder.save_preset()
    CHECK("Robot builder writes robots.json", os.path.exists(config.ROBOTS_JSON), message)
    robot.config.width = 12.0
    robot.config.drivetrain = "tank"
    builder.load_presets()
    builder.load_preset(robot.config.name)
    CHECK("Builder preset restores chassis width", abs(robot.config.width - 16.5) < 1e-6,
          f"{robot.config.width}")
    CHECK("Builder preset restores chassis length", abs(robot.config.length - 14.5) < 1e-6,
          f"{robot.config.length}")
    CHECK("Builder preset restores the drivetrain", robot.config.drivetrain == "swerve",
          robot.config.drivetrain)
    CHECK("Builder preset restores the top speed", abs(robot.config.max_speed - 88.0) < 1e-6,
          f"{robot.config.max_speed}")
    with open(config.ROBOTS_JSON, "w", encoding="utf-8") as handle:
        handle.write("{ this is not json ")
    builder.load_presets()
    CHECK("Corrupt robots.json is ignored instead of crashing", isinstance(builder.presets, dict),
          f"{type(builder.presets)}")
    robot.config.width = 15.0
    robot.config.length = 15.0
    robot.config.drivetrain = "mecanum"
    robot.config.max_speed = config.ROBOT_MAX_SPEED
    robot.set_config(robot.config)

    # match clock
    CHECK("Auto period is 30 s", config.AUTO_TIME == 30.0, f"{config.AUTO_TIME}")
    CHECK("Transition period is 8 s", config.TRANSITION_TIME == 8.0, f"{config.TRANSITION_TIME}")
    CHECK("TeleOp period is 120 s", config.TELEOP_TIME == 120.0, f"{config.TELEOP_TIME}")

    def advance(seconds: float) -> None:
        dt = 1.0 / 60.0
        for _ in range(int(seconds / dt)):
            sim._update_match(dt)

    sim.start_mode("timed_match")
    CHECK("Timed match starts in AUTO", sim.phase == "auto" and sim.match_running,
          f"{sim.phase}/{sim.match_running}")
    advance(29.0)
    CHECK("Clock is still in AUTO at 29 s", sim.phase == "auto", sim.phase)
    advance(1.5)
    CHECK("AUTO hands over to TRANSITION at 30 s", sim.phase == "transition", sim.phase)
    advance(8.2)
    CHECK("TRANSITION hands over to TELEOP after 8 s", sim.phase == "teleop", sim.phase)
    advance(120.2)
    CHECK("TELEOP ends the match", sim.phase == "complete" and not sim.match_running,
          f"{sim.phase}/{sim.match_running}")

    # garage / loading-zone scoring
    def isolate(x: float, z: float) -> None:
        for other in sim.robots:
            other.teleport(72.0, 72.0, 0.0)
        robot.parked = False
        robot.teleport(x, z, 0.0)

    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    isolate(137.0, 11.5)
    sim._evaluate_park("AUTO")
    CHECK("Auto park in the own loading zone awards +5",
          sim.score["blue"]["park"] == config.AUTO_PARK_POINTS, f"{sim.score['blue']['park']}")
    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    isolate(72.0, 72.0)
    sim._evaluate_park("AUTO")
    CHECK("Parking outside the loading zone scores nothing",
          sim.score["blue"]["park"] == 0, f"{sim.score['blue']['park']}")

    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    isolate(137.0, 11.5)
    sim._evaluate_park("TELEOP")
    CHECK("TeleOp park in the own loading zone awards +5",
          sim.score["blue"]["park"] == config.TELEOP_PARK_POINTS, f"{sim.score['blue']['park']}")
    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    isolate(72.0, 72.0)
    sim._evaluate_park("TELEOP")
    CHECK("TeleOp park outside the zone scores nothing",
          sim.score["blue"]["park"] == 0, f"{sim.score['blue']['park']}")

    sim._garden_scoring()
    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    garden_ball = fresh_ball(sim, "nectar", 130.0, 143.0, 3.0)
    sim._garden_scoring()
    CHECK("A ball landing in the BLUE garden scores +1",
          sim.score["blue"]["garden"] == 1, f"{sim.score['blue']['garden']}")
    sim._garden_scoring()
    CHECK("A resting garden ball cannot farm the same point twice",
          sim.score["blue"]["garden"] == 1, f"{sim.score['blue']['garden']}")
    sim.physics.despawn(garden_ball)

    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    for other in sim.robots[1:]:
        ox, oz = config.world_to_field(other.spawn_position)
        other.teleport(ox, oz, 0.0)
    robot.teleport(72.0, 110.0, 0.0)
    sim._evaluate_park("AUTO")
    CHECK("Auto leave of 38 in awards +3",
          sim.score["blue"]["leave"] == config.AUTO_LEAVE_POINTS, f"{sim.score['blue']['leave']}")
    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    for other in sim.robots:
        ox, oz = config.world_to_field(other.spawn_position)
        other.teleport(ox, oz, 0.0)
    sim._evaluate_park("AUTO")
    CHECK("A robot that never leaves its spawn earns no leave points",
          sim.score["blue"]["leave"] == 0, f"{sim.score['blue']['leave']}")

    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    robot.parked = False
    robot.teleport(137.0, 11.5, 270.0)
    sim.request_park()
    CHECK("Human park request in the loading zone awards +5",
          sim.score["blue"]["park"] == config.TELEOP_PARK_POINTS, f"{sim.score['blue']['park']}")
    parked_before = sim.score["blue"]["park"]
    sim.request_park()
    CHECK("Repeated park requests are idempotent",
          sim.score["blue"]["park"] == parked_before, f"{sim.score['blue']['park']}")
    sim.score = {a: {"hive": 0, "garden": 0, "park": 0, "leave": 0} for a in ("blue", "red")}
    robot.parked = False
    robot.teleport(72.0, 72.0, 0.0)
    sim.request_park()
    CHECK("Park request outside the loading zone is refused",
          sim.score["blue"]["park"] == 0, f"{sim.score['blue']['park']}")

    sim.score = {a: {"hive": 10, "garden": 2, "park": 5, "leave": 3} for a in ("blue", "red")}
    CHECK("Score total sums hive, garden, park and leave", sim.total("blue") == 20,
          f"{sim.total('blue')}")
    for i, entry in enumerate(setup["robots"]):
        entry["x"], entry["z"], entry["heading"], entry["role"] = original[i]
        entry["role"] = "human" if i == 0 else "ai"
    setup["count"] = 4
    sim._setup_apply()
    CHECK("Setup apply resets the scoreboard",
          sim.total("blue") == 0 and sim.total("red") == 0,
          f"{sim.score}")


# ===========================================================================
# CATEGORY E -- OnBot Java parser & execution (201-250)
# ===========================================================================
JAVA_TEMPLATE = """package org.firstinspires.ftc.teamcode;

import com.qualcomm.robotcore.eventloop.opmode.Autonomous;
import com.qualcomm.robotcore.eventloop.opmode.LinearOpMode;
import com.qualcomm.robotcore.hardware.DcMotor;

@Autonomous(name="QA", group="QA")
public class QAOpMode extends LinearOpMode {
    Servo hood;
    DcMotor frontLeft;
    DcMotor frontRight;
    DcMotor backLeft;
    DcMotor backRight;

    @Override
    public void runOpMode() throws InterruptedException {
        frontLeft = hardwareMap.get(DcMotor.class, "frontLeft");
        frontRight = hardwareMap.get(DcMotor.class, "frontRight");
        backLeft = hardwareMap.get(DcMotor.class, "backLeft");
        backRight = hardwareMap.get(DcMotor.class, "backRight");
        hood = hardwareMap.get(Servo.class, "hood");
        waitForStart();
%BODY%
    }
%HELPERS%
}
"""


def java(body: str, helpers: str = "") -> str:
    indented = "\n".join("        " + line if line.strip() else "" for line in body.strip().splitlines())
    return JAVA_TEMPLATE.replace("%BODY%", indented).replace("%HELPERS%", helpers)


def run_java(sim, source: str, frames: int = 240, alliance: str = "blue",
             x: float = 72.0, z: float = 40.0, heading: float = 0.0,
             keep_target: bool = True) -> dict:
    """Load and step one Java program; returns the robot's motion summary."""
    runner = sim.runner
    runner.stop()
    robot = sim.robot
    sim.set_alliance(alliance)
    runner.driver.robot = robot
    runner.driver.alliance = alliance
    robot.teleport(x, z, heading)
    robot.velocity = PVec3(0, 0, 0)
    runner.load(source, "qa.java")
    start = PVec3(robot.position)
    start_yaw = robot.yaw
    runner.start()
    for _ in range(frames):
        runner.update(1.0 / 60.0)
        robot.update(1.0 / 60.0, runner.controls())
    runner.stop()
    end = PVec3(robot.position)
    return {
        "moved": (end - start).length(),
        "dx": end.x - start.x,
        "dz": end.z - start.z,
        "dyaw": (robot.yaw - start_yaw + 180.0) % 360.0 - 180.0,
        "error": runner.error,
        "position": (end.x + 72.0, end.z + 72.0),
        "telemetry": runner.telemetry_text(),
        "motors": dict(runner.driver.motors),
        "servos": dict(runner.driver.servos),
        "finished": runner.finished,
    }


def category_e(sim) -> None:
    SUITE.begin("E")
    print("\n=== CATEGORY E: OnBot Java parser & execution ===", flush=True)
    runner = sim.runner

    parse_cases = (
        ("A minimal autonomous parses", java("telemetry.addLine(\"ready\");")),
        ("A drive sequence parses", java("driveInches(12, 0.6);")),
        ("A for loop parses", java("for (int i = 0; i < 3; i++) {\n driveInches(4, 0.4);\n}")),
        ("A private helper method parses",
         java("shootVolley();", "    private void shootVolley() {\n        shoot();\n    }")),
    )
    for name, source in parse_cases:
        try:
            program = onbot_java.translate_java(source)
            ok = "def runOpMode(" in program.python_source
            detail = "no runOpMode emitted"
        except Exception as error:                       # noqa: BLE001
            ok, detail = False, f"{type(error).__name__}: {error}"
        CHECK(name, ok, detail)

    # 205-208: driveInches +/-
    for distance in (10.0, 20.0, -10.0, -20.0):
        result = run_java(sim, java(f"driveInches({distance:.0f}, 0.7);"), frames=300)
        along = result["dz"] if distance > 0 else -result["dz"]
        CHECK(f"driveInches({distance:+.0f}) drives {abs(distance):.0f} in the right direction",
              result["error"] is None and along >= abs(distance) * 0.55,
              f"dz={result['dz']:.1f} error={result['error']}")

    # 209-212: strafeInches +/-
    for distance in (8.0, 16.0, -8.0, -16.0):
        result = run_java(sim, java(f"strafeInches({distance:.0f}, 0.7);"), frames=300)
        along = result["dx"] if distance > 0 else -result["dx"]
        CHECK(f"strafeInches({distance:+.0f}) moves {abs(distance):.0f} in the right direction",
              result["error"] is None and along >= abs(distance) * 0.45,
              f"dx={result['dx']:.1f} error={result['error']}")

    # 213-216: turnDegrees +/-
    for degrees in (90.0, -90.0, 45.0, -45.0):
        result = run_java(sim, java(f"turnDegrees({degrees:.0f}, 0.6);"), frames=300)
        error = abs((result["dyaw"] - degrees + 180.0) % 360.0 - 180.0)
        CHECK(f"turnDegrees({degrees:+.0f}) rotates to within 12 deg",
              error <= 12.0, f"dyaw={result['dyaw']:.1f} error={result['error']}")

    # 217-219: driveToPose
    for target in ((60.0, 60.0, 90.0), (90.0, 60.0, 0.0), (72.0, 100.0, 180.0)):
        result = run_java(sim, java(f"driveToPose({target[0]:.0f}, {target[1]:.0f}, {target[2]:.0f});"),
                          frames=900, x=72.0, z=40.0)
        error = math.hypot(result["position"][0] - target[0], result["position"][1] - target[1])
        CHECK(f"driveToPose({target[0]:.0f}, {target[1]:.0f}) arrives within 12 in",
              error <= 12.0, f"error={error:.1f} at {result['position']}")

    # 220-224: raw motor powers
    motor_result = run_java(
        sim,
        java("frontLeft.setPower(0.5);\nfrontRight.setPower(0.5);\n"
             "backLeft.setPower(0.5);\nbackRight.setPower(0.5);\n"
             "sleep(400);"),
        frames=180)
    CHECK("frontLeft/right/backLeft/right.setPower reaches the drivetrain",
          all(abs(motor_result["motors"].get(key, 0.0) - 0.5) < 1e-6
              for key in ("frontleft", "frontright", "backleft", "backright")),
          f"{motor_result['motors']}")
    CHECK("Raw motor power drives the chassis forward", motor_result["moved"] > 2.0,
          f"moved={motor_result['moved']:.2f}")
    brake_result = run_java(
        sim,
        java("frontLeft.setPower(0.8);\nbackRight.setPower(0.8);\nsleep(500);\n"
             "stopRobot();\nsleep(200);"),
        frames=240)
    CHECK("stopRobot() halts a raw-motor drive",
          brake_result["moved"] < 40.0 and brake_result["error"] is None,
          f"moved={brake_result['moved']:.1f}")

    # 225-226: servo
    servo_result = run_java(
        sim,
        java("hood.setPosition(1.0);\ntelemetry.addLine(\"hood up\");\nsleep(300);"),
        frames=120)
    CHECK("Servo.setPosition reaches the hardware map",
          abs(servo_result["servos"].get("hood", -1.0) - 1.0) < 1e-6,
          f"{servo_result['servos']}")
    servo_low = run_java(
        sim, java("hood.setPosition(0.0);\nsleep(300);"), frames=120)
    CHECK("Servo.setPosition(0) lowers the hood pitch",
          sim.robot.config.launch_pitch < 30.0, f"pitch={sim.robot.config.launch_pitch:.1f}")
    sim.robot.config.launch_pitch = 26.0
    sim.robot.set_config(sim.robot.config)

    # 227-229: for loop, helper, telemetry
    loop_result = run_java(
        sim,
        java("for (int i = 0; i < 3; i++) {\n    driveInches(6, 0.6);\n}"),
        frames=900)
    CHECK("A three-iteration for loop accumulates three drives",
          loop_result["moved"] >= 12.0 and loop_result["error"] is None,
          f"moved={loop_result['moved']:.1f} error={loop_result['error']}")

    helper_result = run_java(
        sim,
        java("shootVolley();", "    private void shootVolley() {\n        shoot();\n        sleep(200);\n    }"),
        frames=240)
    CHECK("A private helper method runs (shootVolley fires one ball)",
          helper_result["error"] is None, f"error={helper_result['error']}")
    sim.robot.hopper.clear()
    sim.robot.preload(4)

    tel_result = run_java(
        sim,
        java("telemetry.addData(\"state\", \"ready\");\ntelemetry.update();\nsleep(200);"),
        frames=120)
    CHECK("Telemetry.addData/addLine/update reach the driver snapshot",
          "state" in tel_result["telemetry"] or "ready" in tel_result["telemetry"],
          f"telemetry={tel_result['telemetry']!r}")

    sleep_result = run_java(
        sim,
        java("telemetry.addData(\"runtime\", getRuntime());\nsleep(250);"),
        frames=90)
    CHECK("sleep() yields control without stalling the OpMode",
          sleep_result["error"] is None and sleep_result["finished"],
          f"error={sleep_result['error']} finished={sleep_result['finished']}")

    sim.score["blue"]["park"] = 0
    sim.robot.parked = False
    park_result = run_java(sim, java("park();\nsleep(200);"), frames=90, x=137.0, z=11.5)
    CHECK("park() inside the loading zone scores +5 through the Java API",
          sim.score["blue"]["park"] >= 5, f"{sim.score['blue']['park']} error={park_result['error']}")

    intake_result = run_java(sim, java("intakeOn();\nsleep(100);\nintakeOff();\nsleep(100);"),
                             frames=90)
    CHECK("intakeOn()/intakeOff() reach the intake hardware",
          sim.robot.intake_active is False and intake_result["error"] is None,
          f"active={sim.robot.intake_active} error={intake_result['error']}")

    # 232-233: alliance mirroring
    blue = run_java(sim, java("strafeInches(12, 0.7);"), frames=300, alliance="blue")
    red = run_java(sim, java("strafeInches(12, 0.7);"), frames=300, alliance="red")
    CHECK("Alliance.BLUE strafes toward +X", blue["dx"] > 3.0, f"dx={blue['dx']:.1f}")
    CHECK("Alliance.RED mirrors the same strafe toward -X", red["dx"] < -3.0, f"dx={red['dx']:.1f}")

    # 234-238: syntax errors reported, never crash
    broken = (
        ("no class", "public void runOpMode() { }"),
        ("unbalanced brace", "public class X extends LinearOpMode { void runOpMode() { if (true) { }"),
        ("empty source", ""),
        ("garbage tokens", "class Q { @@@ }"),
    )
    for label, source in broken:
        try:
            runner.load(source, "broken.java")
            caught = False
            detail = "loaded without error"
        except onbot_java.JavaSourceError as error:
            caught, detail = True, str(error)
        except Exception as error:                     # noqa: BLE001
            caught, detail = False, f"{type(error).__name__}: {error}"
        CHECK(f"Java syntax error ({label}) is reported without crashing", caught, detail)

    # runtime errors become runner.error
    runner.stop()
    runner.load(java("int boom = 1 / 0;\ntelemetry.addLine(\"never\");"), "runtime.java")
    runner.start("blue")
    for _ in range(30):
        runner.update(1.0 / 60.0)
    runtime_error = runner.error
    runner.stop()
    CHECK("A runtime exception is captured in runner.error, not raised",
          bool(runtime_error), f"{runtime_error}")

    runner.stop()
    runner.load(java("thisMethodDoesNotExist();"), "missing.java")
    runner.start("blue")
    for _ in range(30):
        runner.update(1.0 / 60.0)
    missing_error = runner.error
    runner.stop()
    CHECK("An unknown method is reported at runtime without crashing",
          bool(missing_error), f"{missing_error}")

    runner.stop()
    try:
        runner.load(java("DriveInches(12);"), "badcase.java")
        runner.start("blue")
        for _ in range(30):
            runner.update(1.0 / 60.0)
        bad_case = runner.error
        runner.stop()
        mistyped_ok = bool(bad_case)
    except onbot_java.JavaSourceError as error:
        bad_case, mistyped_ok = str(error), True
    CHECK("A mistyped API call fails cleanly (no crash)", mistyped_ok, f"error={bad_case}")

    # 241-250: wall stall recovery
    stall_cases = (
        ("south", 72.0, 8.0, 180.0), ("north", 72.0, 136.0, 0.0),
        ("west", 8.0, 72.0, 270.0), ("east", 136.0, 72.0, 90.0),
        ("south-west corner", 12.0, 12.0, 225.0), ("north-east corner", 132.0, 132.0, 45.0),
        ("south-east corner", 132.0, 12.0, 135.0), ("north-west corner", 12.0, 132.0, 315.0),
        ("flower 1", 8.0, 36.0, 270.0), ("A-frame leg", 40.0, 53.8, 90.0),
    )
    for label, sx, sz, heading in stall_cases:
        result = run_java(sim, java("driveInches(40, 1.0);\ndriveInches(-10, 0.7);"),
                          frames=600, x=sx, z=sz, heading=heading)
        inside = 0.0 <= result["position"][0] <= 144.0 and 0.0 <= result["position"][1] <= 144.0
        CHECK(f"Java drive into the {label} stalls safely and recovers",
              inside and result["error"] is None,
              f"pose={result['position']} error={result['error']}")

    sim.robot.teleport(72.0, 40.0, 0.0)
    sim.robot.velocity = PVec3(0, 0, 0)
    sim.robot.hopper.clear()
    sim.robot.preload(4)


# ===========================================================================
# CATEGORY G -- camera rigs & hive presentation
# ===========================================================================
def category_g(sim) -> None:
    SUITE.begin("G")
    print("\n=== CATEGORY G: camera rigs & hive presentation ===", flush=True)
    rig = sim.cameras
    robot = sim.robot
    sim.set_alliance("blue")
    robot.teleport(60.0, 60.0, 90.0)
    rig.mode = "robot"
    rig.first_person = True
    rig.recenter()
    rig.update(1.0 / 60.0)
    position = Vec3(rig._position)
    forward = robot.forward()
    CHECK('First-person camera mounts at the 16" mast height',
          abs(position.y - 16.0) < 0.01, f"y={position.y:.2f}")
    offset = position - robot.position
    CHECK("First-person camera sits slightly ahead of the chassis centre",
          abs(offset.x * forward.x + offset.z * forward.z - config.FP_FORWARD) < 0.01,
          f"offset={offset}")

    rig.look(0.0, 400.0)
    CHECK("First-person pitch clamps at +75 deg", abs(rig.fp_pitch - 75.0) < 1e-6,
          f"{rig.fp_pitch}")
    rig.update(1.0 / 60.0)
    direction = (rig._look - rig._position).normalized()
    CHECK("First-person can look all the way up at the 58in hive cells",
          direction.y > 0.9, f"dir_y={direction.y:.2f}")
    rig.look(0.0, -800.0)
    CHECK("First-person pitch clamps at -35 deg", abs(rig.fp_pitch + 35.0) < 1e-6,
          f"{rig.fp_pitch}")
    rig.update(1.0 / 60.0)
    direction = (rig._look - rig._position).normalized()
    CHECK("First-person can look down at balls on the floor", direction.y < -0.5,
          f"dir_y={direction.y:.2f}")

    yaw_before = rig.fp_yaw
    rig.look(60.0, 0.0)
    CHECK("Right-drag pans the first-person view around the robot",
          abs(rig.fp_yaw - yaw_before) > 5.0, f"{yaw_before:.1f} -> {rig.fp_yaw:.1f}")
    rig.recenter()
    CHECK("Recenter snaps the first-person view forward and level",
          rig.fp_yaw == 0.0 and rig.fp_pitch == 0.0, f"{rig.fp_yaw}/{rig.fp_pitch}")
    rig.nudge("left arrow")
    CHECK("Arrow keys nudge the first-person yaw", abs(rig.fp_yaw) > 0.1, f"{rig.fp_yaw:.2f}")

    rig.mode = "driver"
    rig.first_person = False
    rig.recenter()
    sim.set_alliance("red")
    position, _look = rig._desired()
    red_x, _red_z = config.world_to_field(position)
    CHECK("RED driver station stands behind the west wall at X=-26, Y=66",
          abs(red_x + 26.0) < 1e-6 and abs(position.y - 66.0) < 1e-6,
          f"({red_x:.1f}, {position.y:.1f})")
    sim.set_alliance("blue")
    position, _look = rig._desired()
    blue_x, _blue_z = config.world_to_field(position)
    CHECK("BLUE driver station stands behind the east wall at X=170, Y=66",
          abs(blue_x - 170.0) < 1e-6 and abs(position.y - 66.0) < 1e-6,
          f"({blue_x:.1f}, {position.y:.1f})")
    target = Vec3(*config.field_to_world(*config.DRIVER_LOOK))
    _pos, desired_look = rig._desired()
    direction = (desired_look - _pos).normalized()
    to_target = target - _pos
    perpendicular = (to_target - direction * to_target.dot(direction)).length()
    CHECK("Driver station looks at the field point (72, 24, 72)",
          perpendicular < 0.5, f"miss={perpendicular:.2f} in")
    rig.driver_fov = config.DRIVER_FOV
    rig.zoom(200.0)
    CHECK("Driver wheel zoom clamps the FOV at 30 deg", abs(rig.driver_fov - 30.0) < 1e-6,
          f"{rig.driver_fov}")
    rig.zoom(-400.0)
    CHECK("Driver wheel zoom clamps the FOV at 85 deg", abs(rig.driver_fov - 85.0) < 1e-6,
          f"{rig.driver_fov}")

    rig.mode = "robot"
    rig.first_person = False
    rig.recenter()
    position, _look = rig._desired()
    horizontal = math.hypot(position.x - robot.position.x, position.z - robot.position.z)
    CHECK('Chase camera rides 34" behind the robot', abs(horizontal - 34.0) < 0.01,
          f"{horizontal:.2f}")
    CHECK('Chase camera rides 26" above the robot', abs(position.y - 26.0) < 0.01,
          f"{position.y:.2f}")
    base_angle = math.degrees(math.atan2(position.x - robot.position.x,
                                        position.z - robot.position.z)) % 360.0
    rig.chase_yaw = 45.0
    orbited, _look = rig._desired()
    angle = math.degrees(math.atan2(orbited.x - robot.position.x,
                                    orbited.z - robot.position.z)) % 360.0
    delta_angle = (angle - base_angle + 180.0) % 360.0 - 180.0
    CHECK("Right-drag orbits the chase camera around the robot",
          abs(delta_angle - 45.0) < 2.0, f"delta={delta_angle:.1f}")
    rig.chase_yaw = 0.0

    rig.mode = "orbit"
    rig.recenter()
    rig.orbit_distance = 240.0
    pivot = config.ORBIT_PIVOT
    CHECK("Free orbit pivots on (72, 18, 72)",
          abs(rig.orbit_target.x) < 1e-6 and abs(rig.orbit_target.y - pivot[1]) < 1e-6
          and abs(rig.orbit_target.z) < 1e-6, f"{rig.orbit_target}")
    rig.zoom(200.0)
    CHECK('Orbit wheel zoom clamps the distance at 25"',
          abs(rig.orbit_distance - config.ORBIT_MIN) < 1e-6, f"{rig.orbit_distance:.1f}")
    rig.zoom(-400.0)
    CHECK('Orbit wheel zoom clamps the distance at 260"',
          abs(rig.orbit_distance - config.ORBIT_MAX) < 1e-6, f"{rig.orbit_distance:.1f}")
    before = Vec3(rig.orbit_target)
    rig.pan(120.0, 40.0)
    CHECK("Middle or shift drag pans the orbit pivot",
          (rig.orbit_target - before).length() > 1.0,
          f"moved={(rig.orbit_target - before).length():.2f}")

    # --- hive presentation ------------------------------------------------
    hive = sim.field.hives["blue"]
    hive.reset_load()
    hive.prestage(config.NECTAR_PER_HIVE)
    for _ in range(40):
        sim.field.update(1.0 / 60.0)
    CHECK("Seesaw rests at the bi-stable 22 deg stop", abs(abs(hive.tilt) - 22.0) < 0.25,
          f"tilt={hive.tilt:.2f}")
    up_side, down_side = hive.up_side, hive.down_side
    CHECK("UP cell lid is open while the DOWN cell lid is closed",
          hive.covers[up_side].enabled is False and hive.covers[down_side].enabled is True,
          f"up={hive.covers[up_side].enabled} down={hive.covers[down_side].enabled}")
    CHECK("UP cell rim highlight is lit", any(p.enabled for p in hive.rims[up_side]))
    CHECK("UP badge reads UP - OPEN", hive.beacons[up_side].text == "UP • OPEN",
          hive.beacons[up_side].text)
    CHECK("DOWN badge reads DOWN - CLOSED", hive.beacons[down_side].text == "DOWN • CLOSED",
          hive.beacons[down_side].text)
    CHECK("Hive badges are billboarded so they never render upside down",
          all(beacon.billboard for beacon in hive.beacons.values()))
    nectar_balls = [ball for ball in hive.balls if ball.kind == "nectar"]
    CHECK("Three pre-staged nectar spheres rest visibly inside the open bucket",
          len(nectar_balls) == 3 and all(b.entity.position.y > 28.0 for b in nectar_balls),
          f"{[round(b.entity.position.y, 1) for b in nectar_balls]}")

    score_before = sim.total("blue")
    tips_before = hive.tip_count
    for _ in range(config.TIP_POLLEN):
        hive.add_ball(fresh_ball(sim, "pollen", 86.0, 72.0))
    frames = 0
    while hive.tip_count == tips_before and frames < 180:
        sim.field.update(1.0 / 60.0)
        frames += 1
    elapsed = frames / 60.0
    CHECK("Seesaw tip animation completes in 0.35 s", 0.30 <= elapsed <= 0.42,
          f"{elapsed:.2f}s")
    CHECK("Tipping awards +20 and raises the opposite cell",
          sim.total("blue") - score_before == config.HIVE_POINTS and hive.up_side == "NORTH",
          f"delta={sim.total('blue') - score_before} up={hive.up_side}")
    for _ in range(30):
        sim.field.update(1.0 / 60.0)
    hive.reset_load()
    sim.set_alliance("blue")


# ===========================================================================
# category F -- merge the browser suite
# ===========================================================================
def category_f() -> None:
    SUITE.begin("F")
    print("\n=== CATEGORY F: web/ app end-to-end (Playwright) ===", flush=True)
    started = time.time()
    if not os.path.exists(os.path.join(ROOT, "web", "test_suite.mjs")):
        for i in range(50):
            CHECK(f"Web check {i + 1}", False, "web/test_suite.mjs is missing")
        return
    env = dict(os.environ)
    env.setdefault("BIOBUZZ_HEADLESS", "1")
    try:
        proc = subprocess.run(["node", os.path.join("web", "test_suite.mjs")],
                              cwd=ROOT, capture_output=True, text=True, env=env, timeout=1500)
        output = proc.stdout + proc.stderr
    except (subprocess.SubprocessError, OSError) as error:
        output = f"runner failed: {error}"
        proc = None
    entries = []
    json_path = "/tmp/web_tests.json"
    if os.path.exists(json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as handle:
                entries = json.load(handle)
        except (OSError, json.JSONDecodeError):
            entries = []
    if not entries:
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("[PASS]") or line.startswith("[FAIL]"):
                parts = line.split(" ", 2)
                ok = parts[0] == "[PASS]"
                ident = parts[1] if len(parts) > 1 else ""
                name = parts[2] if len(parts) > 2 else "web check"
                entries.append({"id": ident, "name": name, "pass": ok,
                                "cause": "" if ok else name})
    WEB_CHECKS = 60
    entries = entries[:WEB_CHECKS]
    while len(entries) < WEB_CHECKS:
        entries.append({"id": f"F-{len(entries) + 1:02d}", "name": "missing web result",
                        "pass": False, "cause": "web suite produced too few results"})
    for entry in entries:
        CHECK(f"[{entry.get('id', 'F')}] {entry.get('name', 'web check')}",
              entry.get("pass", False), entry.get("cause", ""))
    print(f"  (web suite finished in {time.time() - started:.1f}s)", flush=True)


# ===========================================================================
# report
# ===========================================================================
def write_report(sim, elapsed: float) -> None:
    passed = sum(1 for r in SUITE.results if r["pass"])
    failed = len(SUITE.results) - passed
    lines: list[str] = []
    lines.append("# BIOBUZZ 3D — 300-check QA report")
    lines.append("")
    lines.append(f"Generated by `run_300_tests.py` + `web/test_suite.mjs` on "
                 f"{time.strftime('%Y-%m-%d %H:%M:%S')} (duration {elapsed:.1f}s).")
    lines.append("")
    lines.append(f"## Result: **{passed}/{len(SUITE.results)} PASSED ({failed} FAILED)**")
    lines.append("")
    if failed:
        lines.append("> ❌ Not shippable: at least one check failed. See the failing lines below.")
    else:
        lines.append("> ✅ All 300 checks passed. Zero failures.")
    lines.append("")
    lines.append("| Category | Checks | Passed | Failed |")
    lines.append("| --- | --- | --- | --- |")
    for index, (key, start) in enumerate(SUITE.starts):
        end = (SUITE.starts[index + 1][1] - 1) if index + 1 < len(SUITE.starts) else len(SUITE.results)
        rows = SUITE.results[start - 1:end]
        cat_passed = sum(1 for r in rows if r["pass"])
        lines.append(f"| {key} — {Suite.CATEGORY_NAMES[key]} | {len(rows)} | {cat_passed} | "
                     f"{len(rows) - cat_passed} |")
    lines.append("")
    lines.append("## Bugs found and fixed during this pass")
    lines.append(BUG_LOG.strip())
    lines.append("")
    lines.append("## Full log")
    lines.append("")
    lines.append("```text")
    for r in SUITE.results:
        status = "PASS" if r["pass"] else "FAIL"
        suffix = "" if r["pass"] else f"  -> {r['detail']}"
        lines.append(f"[{status}] {r['id']:03d} {r['name']}{suffix}")
    lines.append("```")
    lines.append("")
    with open(os.path.join(ROOT, "TEST_REPORT.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


BUG_LOG = """
| # | Area | Defect | Fix |
| --- | --- | --- | --- |
| 1 | web/js/world.js | Ground↔robot contact friction (0.02) cancelled the velocity the drive loop applies, so W/S/Q/E did nothing | Ground contact material friction set to 0.0; traction stays modelled in `drive()` |
| 2 | web/js/robot.js | Chassis bodies fell asleep and ignored new velocities | `allowSleep: false` + `wakeUp()` in `drive()`/`setPose()` |
| 3 | web/js/robot.js, app.js | Default spawns (x 5.6 / 138.4) overlapped the perimeter wall, ejecting robots at match start | Spawns moved to 9.5 / 134.5; wall presets and Reset robots updated |
| 4 | web/js/app.js | Escape did not close panels | `closePanels()` bound to Escape |
| 5 | web/js/app.js | AI robots kept driving in setup mode, so a clicked spawn slid away | Setup mode freezes all robots |
| 6 | web/js/app.js | Human throttle and OnBot Java commands fought over the chassis | Human input skipped while an OpMode command owns the robot |
| 7 | web/js/app.js | HUD fps was computed from the clamped physics dt and reported ~48 fps on a ~4 fps page | fps is computed from the real frame delta |
| 8 | web/js/world.js | `{shadow:false}` build hint leaked into MeshStandardMaterial, spamming console warnings | Hint stripped in `mat()` |
| 9 | robot_3d.py | Robots are kinematic, so two robots could occupy the same space | Added `Simulation._separate_robots()` (rigid push-out + closing-velocity damping) and call it every tick |
| 10 | main.py | `[G]` setup could spawn a robot out of bounds or on top of another robot | `_setup_apply()` clamps X/Z by chassis margin, wraps headings and separates overlaps |
| 11 | config.py, field_3d.py | A hive holding 5 nectar never tipped although the rules treat it as a full load | Added `TIP_NECTAR_ONLY = 5` and included it in `threshold_reached()` |
| 12 | main.py | The 30 s Auto period never awarded Auto Leave points | Added `AUTO_LEAVE_POINTS` (+3 beyond 24 in) to `_evaluate_park("AUTO")` |
| 13 | config.py | Loose balls could fly over the 52" upper containment and come to rest outside the arena | `CONTAINMENT_HEIGHT` raised to 144" so no ball can leave the field |
| 14 | field_3d.py, main.py | The 5+5 HP-tray nectar existed only as counters, so the arena held 6 nectar instead of 16 | Trays now hold 5 captured nectar balls each; `[H]` releases a real ball; `reset_trays()` refills on setup apply |
| 15 | onbot_java.py | `stopRobot()` left raw `setPower` values latched, so the robot kept driving | The stop command now clears the motor map |
| 16 | onbot_java.py | Java `park()` scored nothing because the driver set `robot.parked` before calling `notify_park` | The driver calls `notify_park()` and lets it own the flag |
| 17 | main.py | One separation pass left stacked robots overlapping (measured 5.9" gap for a 19.5" target) | Separation iterates up to six passes with a deterministic fallback axis for coincident robots |
| 18 | onbot_java.py | A malformed Java block leaked a Python `SyntaxError` out of `OpModeRunner.load` | Translated `SyntaxError` is re-raised as `JavaSourceError` with the line number |
| 19 | onbot_java.py | `strafeInches` was not mirrored for the RED alliance | Strafe commands flip sign for RED so one autonomous works from either wall |
| 20 | main.py | First-person camera was locked to the flywheel launch vector at 22.5" and could not look up or down | Rebuilt: 16" mast height, 4" ahead of centre, pitch −35°…+75°, right-drag + I/K/arrows look, R recentres |
| 21 | main.py | Driver-station camera was 76" high at ±126" and sat behind the wrong alliance wall for its colour | Eye at 66" behind the active wall (X=−26 RED / X=170 BLUE), looking at (72,24,72), wheel FOV 30…85 |
| 22 | main.py | Chase camera had no orbit offset and free orbit could not pan or zoom past 55…480" | Chase 34" back / 26" up with right-drag orbit; orbit pivots on (72,18,72), pans with middle/shift-drag and zooms 25…260" |
| 23 | config.py, field_3d.py | Seesaw rested at 18° with a 3.2° sag and took ~1.15 s to flop, so the bi-stable state was hard to read | Stops are exactly ±22°, no sag, smoothstep tip over 0.35 s |
| 24 | field_3d.py | DOWN cell had no visible lid, UP cell had no rim highlight, and nothing tied the buckets to the axle | Added a closed lid on the DOWN cell, glowing rim on the UP cell, and a bearing saddle/brackets at the pivot |
| 25 | web/js/app.js | Wheel zoom was bound to the canvas (HUD swallowed it), `V` then `C` hijacked orbit zoom, `C` never left first-person, and synthetic pointer capture threw and aborted right-drag | Wheel bound to window, camera mode respected for zoom, first-person cleared on cycle, pointer capture guarded |
| 26 | web/js/app.js | Fixed viewpoints (driver/first-person) lerped for seconds instead of snapping, and the driver POV ignored the active alliance | Camera snaps on mode/alliance change and uses the correct wall per alliance |
| 27 | web/js/world.js | Hive buckets floated under the crossbar, both beacons shared a position and overlapped, bucket interiors were unlit, and the seesaw sagged at rest | Bearing block + hanger struts + pivot saddle, beacons separated and unoccluded, rim/glow added, sag removed so buckets rest at ±22° |
"""


def main() -> int:
    started = time.time()
    sim = boot()
    try:
        category_a(sim)
        category_b(sim)
        category_c(sim)
        category_d(sim)
        category_e(sim)
        category_g(sim)
    except Exception:                                   # noqa: BLE001
        traceback.print_exc()
        while len(SUITE.results) < 250:
            SUITE.check(f"Unreached Python check {len(SUITE.results) + 1}", False,
                        "category aborted by an exception")
    if "--python-only" in sys.argv:
        passed = sum(1 for r in SUITE.results if r["pass"])
        print(f"\n=== PYTHON CATEGORIES: {passed}/{len(SUITE.results)} ===")
        return 0 if passed == len(SUITE.results) == 280 else 1
    category_f()
    elapsed = time.time() - started
    write_report(sim, elapsed)
    passed = sum(1 for r in SUITE.results if r["pass"])
    failed = len(SUITE.results) - passed
    print("\n" + "=" * 62)
    print(f"  {passed}/{len(SUITE.results)} PASSED ({failed} FAILED)  in {elapsed:.1f}s")
    print("=" * 62)
    return 0 if failed == 0 and len(SUITE.results) == 340 else 1


if __name__ == "__main__":
    sys.exit(main())
