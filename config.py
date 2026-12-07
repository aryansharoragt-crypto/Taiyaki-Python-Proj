"""Central configuration for the FTC BIOBUZZ 2026-2027 3D simulator.

Every length in this project is expressed in inches (1 unit == 1 inch) and
every angle in degrees, matching the CAD model of the real field.  The field
coordinate system is ``x`` in [0, 144] (west -> east) and ``z`` in [0, 144]
(south -> north); Ursina's world origin sits at the centre of the field, so
``field_to_world`` converts CAD coordinates into engine coordinates.

Nothing in this module imports Ursina, so it can be unit tested head-lessly.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field, fields
from typing import Dict, Tuple

VERSION = "1.0.0"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROBOTS_JSON = os.path.join(BASE_DIR, "robots.json")
OPMODE_DIR = os.path.join(BASE_DIR, "opmodes")
SCREENSHOT_DIR = os.path.join(BASE_DIR, "screenshots")

# --------------------------------------------------------------------------
# Runtime switches (environment driven so the same build runs windowed on a
# desktop and off-screen in CI / cloud machines without a GPU.)
# --------------------------------------------------------------------------
HEADLESS = os.environ.get("BIOBUZZ_HEADLESS", "0") not in ("0", "", "false", "False")
USE_SHADERS = os.environ.get("BIOBUZZ_SHADERS", "1") not in ("0", "false", "False")
SHADOWS = os.environ.get("BIOBUZZ_SHADOWS", "1") not in ("0", "false", "False")
SHOW_FPS = os.environ.get("BIOBUZZ_FPS", "0") not in ("0", "false", "False")

# --------------------------------------------------------------------------
# Physics -- real values for a 12 V FTC robot on 24" EVA foam tiles
# --------------------------------------------------------------------------
GRAVITY = 386.09            # in/s^2  (9.80665 m/s^2)
PHYSICS_DT = 1.0 / 240.0    # fixed Bullet sub-step
MAX_SUBSTEPS = 12           # never simulate more than this many sub-steps/frame
TILE_FRICTION = 0.28        # rolling friction of the foam tiles
BALL_RESTITUTION = 0.62     # bounce of pollen / nectar on the tiles
BALL_FRICTION = 0.28
BALL_LINEAR_DAMPING = 0.06
BALL_ANGULAR_DAMPING = 0.22
BALL_MASS = 0.11            # kg-equivalent; only ratios matter for the seesaw
MAX_BALL_SPEED = 1200.0     # in/s safety clamp
BALL_SLEEP_LIMIT = 0.35     # seconds of rest before a ball is put to sleep

# --------------------------------------------------------------------------
# Field envelope
# --------------------------------------------------------------------------
FIELD_SIZE = 144.0
FIELD_CENTER = FIELD_SIZE * 0.5
TILE_SIZE = 24.0
TILE_GRID = 6
TILE_THICKNESS = 0.45
TILE_GAP = 0.10             # visible interlocking seam between tiles
WALL_HEIGHT = 12.0
WALL_THICKNESS = 0.65
WALL_ALPHA = 0.42
WALL_FRAME_COLOR = "#8f98a3"
POLYCARB_COLOR = "#bfe9ff"
CORNER_GUSSET = 9.0
CONTAINMENT_HEIGHT = 52.0   # invisible upper walls keep missed shots in play
TAPE_WIDTH = 2.0
FIELD_EDGE_MARGIN = 1.0

# Loading zones (23" x 11", tape inclusive)
LOADING_ZONES: Dict[str, Tuple[float, float, float, float]] = {
    "blue": (1.0, 24.0, 1.0, 12.0),        # bottom-left  (south-west)
    "red": (120.0, 143.0, 132.0, 143.0),   # top-right    (north-east)
}

# Gardens (23" x 2", tape inclusive) -- pre-staged with 4 pollen each
GARDENS: Dict[str, Tuple[float, float, float, float]] = {
    "blue": (1.0, 24.0, 142.0, 144.0),     # top-left (north-west)
    "red": (120.0, 143.0, 0.0, 2.0),       # bottom-right (south-east)
}
GARDEN_POINTS = 1
GARDEN_POLLEN = 4
AUTO_PARK_POINTS = 5
TELEOP_PARK_POINTS = 5

# --------------------------------------------------------------------------
# Central A-Frame hive structure
# --------------------------------------------------------------------------
HIVE_CENTER = (72.0, 72.0)
HIVE_WIDTH = 49.6
HIVE_DEPTH = 38.85
HIVE_HEIGHT = 58.0
HIVE_PIVOT_HEIGHT = 31.5
HIVE_TRUSS = 1.6
HIVE_CROSS_BEAMS = 3
HIVE_TOWER_COLOR = "#a8b1bb"

CELL_WIDTH = 20.0
CELL_DEPTH = 14.0
CELL_WALL_HEIGHT = 7.0
CELL_WALL = 1.0
CELL_FLOOR = 0.8
CELL_TILT_DEG = 18.0        # resting tilt of the seesaw
CELL_SAG_DEG = 3.2          # extra sag from the mass of loaded balls
TIP_TIME = 1.15             # seconds for the seesaw to flop over
TIP_MIN_HOLD = 0.55         # ball must be settled this long before tipping

HIVE_POINTS = 20
TIP_NECTAR = 3
TIP_POLLEN = 3
TIP_POLLEN_ONLY = 8
NECTAR_PER_HIVE = 3

# --------------------------------------------------------------------------
# Wall-mounted flowers (pollen dispensers).  Never accept balls.
# --------------------------------------------------------------------------
FLOWER_POSITIONS = (
    (48.0, 4.25, 1.0),      # x, z, facing direction (+1 => +z into field)
    (96.0, 4.25, 1.0),
    (48.0, 139.75, -1.0),
    (96.0, 139.75, -1.0),
)
FLOWER_HEIGHT = 21.5
FLOWER_BASE_RING = 8.5      # outer diameter of the 3D base ring
FLOWER_BASE_RADIUS = FLOWER_BASE_RING * 0.5
FLOWER_COLUMN_RADIUS = 3.4
FLOWER_OPENING = 3.55       # bottom retrieval opening height
FLOWER_POLLEN = 4
FLOWER_EXTRACT_RANGE = 15.0
FLOWER_EXTRACT_TIME = 0.45

# --------------------------------------------------------------------------
# Balls
# --------------------------------------------------------------------------
POLLEN_RADIUS = 1.4         # 2.8" diameter
NECTAR_RADIUS = 1.8         # 3.6" diameter
POLLEN_TOTAL = 40
NECTAR_TOTAL = 16
POLLEN_PRELOAD_PER_ROBOT = 4
HP_NECTAR_PER_ALLIANCE = 5
HP_FEED_COOLDOWN = 1.1

# --------------------------------------------------------------------------
# Robots
# --------------------------------------------------------------------------
ROBOT_MIN_SIZE = 12.0
ROBOT_MAX_SIZE = 18.0
ROBOT_HEIGHT = 17.5
ROBOT_WHEEL_RADIUS = 2.6
ROBOT_GROUND_CLEARANCE = 2.2
ROBOT_HOPPER_CAPACITY = 6
ROBOT_VISIBLE_SLOTS = 4
ROBOT_MASS = 16.0           # kg, used for inertia / pushing feel
ROBOT_MAX_SPEED = 60.0      # in/s  (~5 ft/s, realistic FTC drive)
ROBOT_MAX_ACCEL = 150.0     # in/s^2
ROBOT_TURN_RATE = 190.0     # deg/s
ROBOT_STRAFE_EFFICIENCY = 0.85   # 85% of commanded speed on foam (mecanum)
ROBOT_SPAWN = {
    "blue": ((5.6, 20.0, 0.0), (5.6, 34.0, 0.0)),
    "red": ((138.4, 110.0, 180.0), (138.4, 124.0, 180.0)),
}
ROBOT_MUZZLE_HEIGHT = 19.5
ROBOT_INTAKE_RANGE = 13.0
ROBOT_SHOOT_COOLDOWN = 0.32

DRIVETRAINS = ("tank", "mecanum", "swerve")
DRIVETRAIN_LABEL = {
    "tank": "Tank",
    "mecanum": "Mecanum",
    "swerve": "Swerve",
}
DRIVETRAIN_BLURB = {
    "tank": "2 DOF - fast, no strafing",
    "mecanum": "3 DOF - 85% strafe efficiency on foam",
    "swerve": "3 DOF - full strafe, independent steer pods",
}


@dataclass
class RobotConfig:
    """A customisable 12"-18" FTC chassis + flywheel shooter."""

    name: str = "Biobuzz V1"
    width: float = 15.0
    length: float = 15.0
    drivetrain: str = "mecanum"
    max_speed: float = ROBOT_MAX_SPEED
    acceleration: float = ROBOT_MAX_ACCEL
    flywheel_velocity: float = 305.0     # in/s muzzle speed
    launch_pitch: float = 26.0           # degrees above horizontal
    hopper_capacity: int = ROBOT_HOPPER_CAPACITY
    intake_speed: float = 55.0

    def clamp(self) -> "RobotConfig":
        self.width = _clamp(self.width, ROBOT_MIN_SIZE, ROBOT_MAX_SIZE)
        self.length = _clamp(self.length, ROBOT_MIN_SIZE, ROBOT_MAX_SIZE)
        if self.drivetrain not in DRIVETRAINS:
            self.drivetrain = "mecanum"
        self.max_speed = _clamp(self.max_speed, 20.0, 110.0)
        self.acceleration = _clamp(self.acceleration, 40.0, 400.0)
        self.flywheel_velocity = _clamp(self.flywheel_velocity, 120.0, 600.0)
        self.launch_pitch = _clamp(self.launch_pitch, 5.0, 75.0)
        self.hopper_capacity = int(_clamp(self.hopper_capacity, 1, 12))
        return self

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "RobotConfig":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known}).clamp()

    def copy(self) -> "RobotConfig":
        return RobotConfig.from_dict(self.to_dict())


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


# --------------------------------------------------------------------------
# Match timings & modes
# --------------------------------------------------------------------------
AUTO_TIME = 30.0
TRANSITION_TIME = 8.0
TELEOP_TIME = 120.0
MATCH_MODES = ("free_play", "timed_match", "scrimmage", "onbot")
MODE_LABEL = {
    "free_play": "FREE PLAY",
    "timed_match": "TIMED MATCH",
    "scrimmage": "2v2 AI SCRIMMAGE",
    "onbot": "ONBOT JAVA SANDBOX",
}
CAMERA_MODES = ("driver", "orbit", "robot")
CAMERA_LABEL = {
    "driver": "DRIVER STATION POV",
    "orbit": "ORBIT / PAN / ZOOM",
    "robot": "ROBOT CHASE CAM",
}

# --------------------------------------------------------------------------
# Presentation
# --------------------------------------------------------------------------
BACKGROUND_COLOR = "#101822"
SKY_TOP = "#101722"
SKY_BOTTOM = "#05070a"
TILE_COLORS = ("#4a505a", "#525963", "#454b55", "#4f565f")
FIELD_LINE = "#d9dee6"
TILE_SIDE = "#1a1d22"
TRUSS = "#9aa4b1"
DARK_METAL = "#3a4048"
BLUE = "#2f6df6"
BLUE_DARK = "#1d4ed8"
RED = "#e03a3a"
RED_DARK = "#b91c1c"
POLLEN_COLOR = "#f7c948"
NECTAR_COLOR = "#ff8a3d"
HIVE_UP_COLOR = "#39ff9e"
HIVE_DOWN_COLOR = "#ff5c5c"
HUD_BG = "#0b1017"
HUD_TEXT = "#e9eef5"


def hex_rgb(value: str) -> Tuple[float, float, float]:
    """'#rrggbb' -> (r, g, b) floats 0..1 (no Ursina dependency)."""
    value = value.lstrip("#")
    return (
        int(value[0:2], 16) / 255.0,
        int(value[2:4], 16) / 255.0,
        int(value[4:6], 16) / 255.0,
    )


def field_to_world(x: float, z: float, y: float = 0.0) -> Tuple[float, float, float]:
    """CAD field coordinates (0..144) -> Ursina world coordinates."""
    return (x - FIELD_CENTER, y, z - FIELD_CENTER)


def world_to_field(position) -> Tuple[float, float]:
    return (position[0] + FIELD_CENTER, position[2] + FIELD_CENTER)


def in_rect(x: float, z: float, rect: Tuple[float, float, float, float]) -> bool:
    x0, x1, z0, z1 = rect
    return x0 <= x <= x1 and z0 <= z <= z1


def alliance_side_color(alliance: str) -> str:
    return BLUE if alliance == "blue" else RED


def friendly_name(alliance: str) -> str:
    return "BLUE" if alliance == "blue" else "RED"


__all__ = [name for name in dir() if not name.startswith("_")]
