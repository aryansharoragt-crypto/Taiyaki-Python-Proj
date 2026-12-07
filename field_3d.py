"""1:1 CAD-scale BIOBUZZ field, hive, flowers and game elements.

All geometry is built from the real dimensions in :mod:`config` (inches).
The A-Frame hive owns two bi-stable seesaws whose cells are real kinematic
colliders, so shots that miss the open cell bounce off the hive hardware.

The field builds its own Bullet colliders through :class:`physics_3d.Physics3D`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field as dc_field
from typing import Dict, Iterable, Optional, Tuple

from panda3d.core import Quat, TransparencyAttrib, Vec3
from ursina import Cylinder, Entity, Text, color, scene
from ursina.shaders import unlit_shader

import config
import physics_3d
from physics_3d import Physics3D


# ---------------------------------------------------------------------------
# small builders
# ---------------------------------------------------------------------------
CYLINDER = Cylinder(resolution=24, radius=0.5, height=1.0)


def _transparent(entity: Entity, alpha_bin: int = 12) -> Entity:
    try:
        entity.setTransparency(TransparencyAttrib.M_alpha)
        entity.setBin("transparent", alpha_bin)
    except Exception:
        pass
    return entity


def quat_from_to(direction) -> Quat:
    """Rotation that maps the local +Y axis onto ``direction``."""
    up = Vec3(0, 1, 0)
    d = Vec3(*direction)
    if d.length() < 0.00001:
        return Quat()
    d.normalize()
    dot = max(-1.0, min(1.0, up.dot(d)))
    quat = Quat()
    if dot > 0.99999:
        return quat
    if dot < -0.99999:
        quat.setFromAxisAngle(180.0, Vec3(1, 0, 0))
        return quat
    axis = up.cross(d)
    axis.normalize()
    quat.setFromAxisAngle(math.degrees(math.acos(dot)), axis)
    return quat


def strut(parent: Entity, p1, p2, thickness=1.6, color_value=config.TRUSS,
          model="cube", round_profile=False) -> Entity:
    """A box/cylinder stretched between two world points (truss member)."""
    start = Vec3(*p1)
    end = Vec3(*p2)
    delta = end - start
    length = max(delta.length(), 0.001)
    entity = Entity(parent=parent, model=model,
                    color=color.hex(color_value) if isinstance(color_value, str) else color_value,
                    scale=(thickness, length, thickness),
                    position=(start + end) * 0.5)
    entity.setQuat(quat_from_to(delta))
    return entity


def plate(parent: Entity, size, position, color_value, rotation=(0, 0, 0),
          alpha: float = 1.0) -> Entity:
    rgb = config.hex_rgb(color_value) if isinstance(color_value, str) else color_value
    entity = Entity(parent=parent, model="cube",
                    scale=(size[0], size[1], size[2]),
                    position=Vec3(*position),
                    rotation=Vec3(*rotation),
                    color=color.rgba(rgb[0], rgb[1], rgb[2], alpha))
    if alpha < 1.0:
        _transparent(entity)
    return entity


def label(parent: Entity, text: str, position, scale=4.0, color_value=config.HUD_TEXT,
          billboard=True) -> Text:
    return Text(text=text, parent=parent, position=Vec3(*position),
                scale=scale, billboard=billboard,
                color=color.hex(color_value) if isinstance(color_value, str) else color_value,
                origin=(0, 0))


# ---------------------------------------------------------------------------
# AprilTag markers
# ---------------------------------------------------------------------------
_TAG_CACHE: Dict[int, object] = {}


def apriltag_texture(tag_id: int):
    """Generate a deterministic AprilTag-36h11-style texture procedurally."""
    if tag_id in _TAG_CACHE:
        return _TAG_CACHE[tag_id]
    from PIL import Image, ImageDraw


    cells = 8
    pixels = 32          # 256x256 -> power of two for software renderers too
    image = Image.new("RGB", (cells * pixels, cells * pixels), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, cells * pixels - 1, cells * pixels - 1], outline="black",
                   width=pixels)
    seed = (tag_id * 2654435761) & 0xFFFFFFFF
    for row in range(6):
        for column in range(6):
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            filled = ((seed >> 16) & 1) == 1
            if filled:
                x0 = (column + 2) * pixels
                y0 = (row + 2) * pixels
                draw.rectangle([x0, y0, x0 + pixels - 1, y0 + pixels - 1], fill="black")
    try:
        from ursina import Texture
        texture = Texture(image)
    except Exception:
        texture = None
    _TAG_CACHE[tag_id] = texture
    return texture


def apriltag(parent: Entity, position, size=6.0, tag_id=1, rotation=(0, 0, 0)) -> Entity:
    rgb = config.hex_rgb("#f2f4f7")
    tag = Entity(parent=parent, model="quad", scale=size, position=Vec3(*position),
                 rotation=Vec3(*rotation), color=color.rgba(*rgb, 1))
    texture = apriltag_texture(tag_id)
    if texture is not None:
        tag.texture = texture
    return tag


# ---------------------------------------------------------------------------
# bi-stable seesaw hive
# ---------------------------------------------------------------------------
class HiveSeesaw:
    """One alliance's two-cell seesaw, pivoting on a physical central axle."""

    NORTH = "NORTH"
    SOUTH = "SOUTH"

    def __init__(self, field_: "Field3D", alliance: str, center_x: float):
        self.field = field_
        self.alliance = alliance
        self.center = Vec3(*config.field_to_world(center_x, config.HIVE_CENTER[1],
                                                  config.HIVE_PIVOT_HEIGHT))
        # OFFICIAL RULE: the cell pointing away from the nearest flower is UP.
        self.up_side = config.hive_start_up_side(alliance)
        self.tilt = 0.0
        self.target_tilt = 0.0
        self.tipping = False
        self.dumped = True
        self.score = 0
        self.tip_count = 0
        self.tip_elapsed = 0.0
        self.tip_from = 0.0
        self.capture_hold = 0.0
        self.balls: list[physics_3d.Ball] = []
        self.load = {"pollen": 0, "nectar": 0}
        self.on_score = None              # callback(alliance, points)
        self.on_dump = None               # callback(seesaw, balls, cell)

        self.root = Entity(name=f"hive_{alliance}", position=self.center)
        self.cell_roots: Dict[str, Entity] = {}
        self.cell_geometry: Dict[str, Entity] = {}
        self.beacons: Dict[str, Text] = {}
        self.glow: Dict[str, Entity] = {}
        self.covers: Dict[str, Entity] = {}
        self.rims: Dict[str, Entity] = {}
        self.probes: Dict[str, Entity] = {}
        self.cell_bodies: Dict[str, physics_3d.KinematicBody] = {}
        self._build()

    # -- construction ------------------------------------------------------
    def _build(self) -> None:
        base_color = config.BLUE if self.alliance == "blue" else config.RED
        # pivot axle (runs east-west through the hive centre)
        Entity(parent=self.root, model=CYLINDER,
               scale=(1.5, config.CELL_WIDTH, 1.5),
               rotation=(0, 0, 90), color=color.hex(config.DARK_METAL))
        Entity(parent=self.root, model="sphere", scale=2.4,
               color=color.hex(config.TRUSS))
        # bearing saddle: ties both buckets to the axle so nothing floats
        plate(self.root, (4.0, 3.2, 3.2), (0, 0, 0), config.DARK_METAL)
        for sign in (1.0, -1.0):
            plate(self.root, (3.4, 1.4, 6.4), (0, 0.1, sign * 5.4), config.TRUSS)

        for side, sign in ((self.NORTH, 1.0), (self.SOUTH, -1.0)):
            root = Entity(parent=self.root, name=f"cell_{self.alliance}_{side}")
            root.position = Vec3(0, 0.9, sign * (config.CELL_DEPTH * 0.5 + 1.4))
            self.cell_roots[side] = root

            width = config.CELL_WIDTH
            depth = config.CELL_DEPTH
            walls = config.CELL_WALL_HEIGHT
            floor_t = config.CELL_FLOOR

            cell = Entity(parent=root, name=f"cell_geo_{side}")
            self.cell_geometry[side] = cell
            # floor
            plate(cell, (width, floor_t, depth), (0, 0, 0), config.DARK_METAL)
            # perforated top skin of the floor (visual detail)
            plate(cell, (width - 1.6, 0.12, depth - 1.6), (0, floor_t * 0.5 + 0.05, 0),
                  base_color)
            # side walls
            plate(cell, (config.CELL_WALL, walls, depth),
                  (-(width * 0.5 + config.CELL_WALL * 0.5), walls * 0.5, 0), base_color)
            plate(cell, (config.CELL_WALL, walls, depth),
                  ((width * 0.5 + config.CELL_WALL * 0.5), walls * 0.5, 0), base_color)
            # outer end wall (away from the axle)
            plate(cell, (width, walls, config.CELL_WALL),
                  (0, walls * 0.5, sign * (depth * 0.5 + config.CELL_WALL * 0.5)),
                  base_color)
            # inner lip
            plate(cell, (width, walls * 0.35, config.CELL_WALL),
                  (0, walls * 0.18, -sign * (depth * 0.5)), base_color)

            probe = Entity(parent=root, position=(0, 1.0, 0))
            self.probes[side] = probe

            # AprilTag facing outwards from the end wall
            apriltag(cell, (0, walls * 0.55, sign * (depth * 0.5 + config.CELL_WALL + 0.12)),
                     size=5.6, tag_id=11 if self.alliance == "blue" else 12,
                     rotation=(0, 0 if sign > 0 else 180, 0))

            # closed lid: only shown on the DOWN cell so shots visibly bounce
            cover = plate(cell, (width - 0.8, 0.7, depth - 0.8),
                          (0, walls + 0.35, 0), config.DARK_METAL, alpha=0.95)
            self.covers[side] = cover
            cover.enabled = False
            # glowing rim: only shown on the UP cell so the open bucket reads
            rim = []
            for rx, rz, sx, sz in ((0, depth * 0.5, width, 0.9),
                                   (0, -depth * 0.5, width, 0.9),
                                   (width * 0.5, 0, 0.9, depth),
                                   (-width * 0.5, 0, 0.9, depth)):
                rim.append(plate(cell, (sx, 0.7, sz), (rx, walls + 0.9, rz),
                                 config.HIVE_UP_COLOR))
            for piece in rim:
                piece.enabled = False
            self.rims[side] = rim

            # glowing UP / DOWN beacon above the cell
            glow_color = config.HIVE_UP_COLOR
            glow = Entity(parent=root, model="quad", scale=(9.5, 2.6),
                          position=(0, walls + 2.6, 0), billboard=True,
                          shader=unlit_shader,
                          color=color.rgba(*config.hex_rgb(glow_color), 0.45))
            self.glow[side] = glow
            beacon = Text(text="UP • OPEN", parent=root, position=(0, walls + 3.2, 0),
                          scale=2.4, billboard=True, origin=(0, 0),
                          color=color.hex(glow_color))
            self.beacons[side] = beacon

            # kinematic collider for the cell floor / walls so stray shots bounce
            # Only a thin slab under the floor is solid: incoming shots fly over
            # the lip into the open cell (captured by gameplay code), while the
            # closed cell still deflects misses.
            body = self.field.physics.add_kinematic_box(
                (width + 2.0, floor_t, depth + 2.0), name=f"cell_{side}",
                restitution=0.45, friction=0.35)
            self.cell_bodies[side] = body

        self._apply_tilt(force=True)
        self._update_beacons()

    # -- state -------------------------------------------------------------
    @property
    def up_cell(self) -> Entity:
        return self.cell_roots[self.up_side]

    @property
    def down_side(self) -> str:
        return self.SOUTH if self.up_side == self.NORTH else self.NORTH

    def cell_for_side(self, side: str) -> Entity:
        return self.cell_roots[side]

    def threshold_reached(self) -> bool:
        nectar = self.load["nectar"]
        pollen = self.load["pollen"]
        return (nectar >= config.TIP_NECTAR and pollen >= config.TIP_POLLEN) or \
               (pollen >= config.TIP_POLLEN_ONLY) or \
               (nectar >= config.TIP_NECTAR_ONLY)

    def capture_test(self, world_point) -> Optional[str]:
        """Return the up side if the point is inside the open (up) cell."""
        if self.tipping:
            return None
        probe = self.probes[self.up_side]
        local = probe.getRelativePoint(scene, Vec3(*world_point))
        half_w = config.CELL_WIDTH * 0.5 - 0.5
        half_d = config.CELL_DEPTH * 0.5 - 0.5
        if abs(local.x) <= half_w + 1.0 and abs(local.z) <= half_d and -2.0 < local.y <= 11.5:
            return self.up_side
        return None

    def park_slot(self, index: int, radius: float) -> Vec3:
        """Local position inside the currently open cell for a parked ball."""
        side_sign = 1.0 if self.up_side == self.NORTH else -1.0
        per_row = 3
        row = index // per_row
        column = index % per_row
        x = (column - 1) * (config.CELL_WIDTH / 3.4)
        z = side_sign * (config.CELL_DEPTH * 0.5 - radius - 1.4 - row * radius * 1.8)
        y = config.CELL_FLOOR * 0.5 + radius + 0.1
        return Vec3(x, y, z)

    def add_ball(self, ball: physics_3d.Ball) -> None:
        side = self.up_side
        local = self.park_slot(len(self.balls), ball.radius)
        self.field.physics.capture(ball, self.cell_roots[side], local)
        ball.hive_scored = False
        self.balls.append(ball)
        self.load[ball.kind] += 1
        self.capture_hold = 0.0
        if self.threshold_reached() and not self.tipping:
            self.tip()

    def tip(self) -> None:
        if self.tipping:
            return
        self.tipping = True
        self.dumped = False
        self.capture_hold = 0.0
        self.tip_elapsed = 0.0
        self.tip_from = self.tilt
        flip = 1.0 if self.up_side == self.NORTH else -1.0
        # rotate through the axle to the opposite stop
        self.target_tilt = flip * (config.CELL_TILT_DEG + config.CELL_SAG_DEG)

    def _finish_dump(self) -> None:
        dumped_balls = list(self.balls)
        cell = self.cell_roots[self.up_side]
        self.balls.clear()
        self.load = {"pollen": 0, "nectar": 0}
        self.up_side = self.down_side
        self.tip_count += 1
        self.tipping = False
        self.dumped = True
        self.target_tilt = 0.0
        if self.on_score is not None:
            self.on_score(self.alliance, config.HIVE_POINTS)
        if self.on_dump is not None:
            self.on_dump(self, dumped_balls, cell)
        self._update_beacons()
        self.capture_hold = config.TIP_MIN_HOLD

    # -- per-frame ---------------------------------------------------------
    def update(self, dt: float) -> None:
        if self.tipping and not self.dumped:
            self.tip_elapsed += dt
            progress = min(1.0, self.tip_elapsed / max(1e-3, config.TIP_TIME))
            eased = progress * progress * (3.0 - 2.0 * progress)
            self.tilt = self.tip_from + (self.target_tilt - self.tip_from) * eased
            if progress >= 1.0:
                self.tilt = self.target_tilt
                self._finish_dump()
        else:
            sag = config.CELL_SAG_DEG * min(1.0, (self.load["pollen"] + self.load["nectar"]) / 5.0)
            sign = 1.0 if self.up_side == self.NORTH else -1.0
            wanted = -sign * (config.CELL_TILT_DEG + sag)
            self.tilt += (wanted - self.tilt) * min(1.0, dt * 8.0)
            self.target_tilt = wanted
        self._apply_tilt()
        self._update_beacons()
        if self.balls:
            for i, ball in enumerate(self.balls):
                self.field.physics.place_captured(ball, self.park_slot(i, ball.radius))

    def _apply_tilt(self, force: bool = False) -> None:
        self.root.rotation_x = self.tilt
        # keep the kinematic cell colliders glued to the animated cells
        # Only the DOWN cell is solid: it is the deflection face for missed
        # shots.  The UP cell must stay open so incoming balls reach the
        # capture volume instead of bouncing off a collider lip.
        down = self.down_side
        for side, root in self.cell_roots.items():
            body = self.cell_bodies[side]
            if side != down:
                body.set_pose((0.0, -600.0, 0.0), (0, 0, 0))
                continue
            matrix = root.getMat(scene)
            pos = matrix.xformPoint(Vec3(0, -config.CELL_FLOOR * 0.5 - 0.4, 0))
            body.set_pose(pos, root.getHpr(scene))

    def _update_beacons(self) -> None:
        for side in (self.NORTH, self.SOUTH):
            is_up = side == self.up_side and not self.tipping
            beacon = self.beacons[side]
            glow = self.glow[side]
            cover = self.covers.get(side)
            if cover is not None:
                cover.enabled = not is_up
            for piece in self.rims.get(side, ()):
                piece.enabled = is_up
            if is_up:
                beacon.text = "UP • OPEN"
                beacon.color = color.hex(config.HIVE_UP_COLOR)
                glow.color = color.rgba(*config.hex_rgb(config.HIVE_UP_COLOR), 0.45)
                glow.scale = (9.5, 2.6)
            else:
                beacon.text = "DOWN • CLOSED"
                beacon.color = color.hex(config.HIVE_DOWN_COLOR)
                glow.color = color.rgba(*config.hex_rgb(config.HIVE_DOWN_COLOR), 0.25)
                glow.scale = (11.0, 2.2)

    # -- pre-match nectar --------------------------------------------------
    def prestage(self, count: int) -> list[physics_3d.Ball]:
        balls = []
        for i in range(count):
            ball = self.field.physics.spawn_ball("nectar", self.center, owner="hive")
            self.field.physics.capture(ball, self.cell_roots[self.up_side],
                                       self.park_slot(i, ball.radius))
            self.balls.append(ball)
            self.load["nectar"] += 1
            balls.append(ball)
        return balls

    # -- reset -------------------------------------------------------------
    def reset_load(self) -> None:
        self.load = {"pollen": 0, "nectar": 0}
        self.balls.clear()
        self.tipping = False
        self.dumped = True
        self.tip_elapsed = 0.0
        self.tilt = 0.0
        self.up_side = config.hive_start_up_side(self.alliance)
        self._apply_tilt(force=True)
        self._update_beacons()


# ---------------------------------------------------------------------------
# flowers
# ---------------------------------------------------------------------------
class Flower3D:
    """Wall-mounted pollen dispenser.  Balls can only ever be extracted."""

    def __init__(self, field_: "Field3D", index: int, x: float, z: float,
                 fx: float = 0.0, fz: float = 1.0):
        self.field = field_
        self.index = index
        self.facing = Vec3(fx, 0.0, fz)
        self.position = Vec3(*config.field_to_world(x, z))
        self.stack: list[physics_3d.Ball] = []
        self.root = Entity(name=f"flower_{index}", position=self.position)
        self._build()
        self._build_collider()

    def _build(self) -> None:
        root = self.root
        base_rgb = config.hex_rgb("#20252c")
        # 8.5" outer base ring, flush with the wall
        Entity(parent=root, model=CYLINDER, scale=(config.FLOWER_BASE_RING,
                                                   0.9, config.FLOWER_BASE_RING),
               position=(0, 0.45, 0), color=color.rgba(*base_rgb, 1))
        Entity(parent=root, model=CYLINDER,
               scale=(config.FLOWER_COLUMN_RADIUS * 2, 0.4, config.FLOWER_COLUMN_RADIUS * 2),
               position=(0, 1.0, 0), color=color.hex("#3f4854"))
        # transparent column
        column = Entity(parent=root, model=CYLINDER,
                        scale=(config.FLOWER_COLUMN_RADIUS * 2, config.FLOWER_HEIGHT,
                               config.FLOWER_COLUMN_RADIUS * 2),
                        position=(0, config.FLOWER_HEIGHT * 0.5 + 0.9, 0),
                        color=color.rgba(*config.hex_rgb(config.POLYCARB_COLOR), 0.22))
        _transparent(column)
        # vertical aluminium posts
        for i in range(4):
            angle = math.radians(45 + i * 90)
            px = math.sin(angle) * config.FLOWER_COLUMN_RADIUS
            pz = math.cos(angle) * config.FLOWER_COLUMN_RADIUS
            Entity(parent=root, model="cube", scale=(0.6, config.FLOWER_HEIGHT, 0.6),
                   position=(px, config.FLOWER_HEIGHT * 0.5 + 0.9, pz),
                   color=color.hex(config.TRUSS))
        # top ring + pollen logo
        Entity(parent=root, model=CYLINDER, scale=(config.FLOWER_BASE_RING,
                                                   1.1, config.FLOWER_BASE_RING),
               position=(0, config.FLOWER_HEIGHT + 1.1, 0),
               color=color.hex(config.TRUSS))
        Entity(parent=root, model=CYLINDER, scale=(3.2, 0.5, 3.2),
               position=(0, config.FLOWER_HEIGHT + 1.8, 0),
               color=color.hex(config.POLLEN_COLOR))
        # 3.55" retrieval opening at the bottom, facing into the field
        yaw = math.degrees(math.atan2(self.facing.x, self.facing.z))
        opening = Entity(parent=root, model="cube", scale=(5.4, config.FLOWER_OPENING, 1.2),
                         position=self.facing * (config.FLOWER_COLUMN_RADIUS - 0.2)
                         + Vec3(0, 0.9 + config.FLOWER_OPENING * 0.5, 0),
                         rotation=(0, yaw, 0),
                         color=color.rgba(0.02, 0.02, 0.03, 1))
        label(root, "EXTRACT", self.facing * (config.FLOWER_COLUMN_RADIUS + 0.4)
              + Vec3(0, 2.1, 0),
              scale=1.5, color_value=config.POLLEN_COLOR)
        label(root, f"FLOWER {self.index + 1}", (0, config.FLOWER_HEIGHT + 3.6, 0),
              scale=1.8, color_value=config.FIELD_LINE)

    def _build_collider(self) -> None:
        # true cylinder, so robots slide around the flower instead of catching
        # a box corner and spraying balls everywhere
        height = config.FLOWER_HEIGHT + 1.2
        center = self.position + Vec3(0, height * 0.5, 0)
        self.field.physics.add_static_cylinder(
            center, config.FLOWER_BASE_RING * 0.5, height,
            name=f"flower_static_{self.index}", friction=0.4, restitution=0.3)

    # -- pollen ------------------------------------------------------------
    def stack_positions(self) -> list[Vec3]:
        positions = []
        for i in range(config.FLOWER_POLLEN):
            y = 0.9 + config.POLLEN_RADIUS + 0.6 + i * (config.POLLEN_RADIUS * 2 + 0.25)
            positions.append(Vec3(0, y, 0))
        return positions

    def prestage(self) -> None:
        for i in range(config.FLOWER_POLLEN):
            local = self.stack_positions()[i]
            world = self.root.getMat(scene).xformPoint(local)
            ball = self.field.physics.spawn_ball("pollen", world, owner="flower")
            self.field.physics.capture(ball, self.root, local)
            self.stack.append(ball)

    def can_extract(self, robot_position) -> bool:
        return bool(self.stack) and (Vec3(*robot_position) - self.position).length() < \
            config.FLOWER_EXTRACT_RANGE

    def extract(self) -> Optional[physics_3d.Ball]:
        """Release the bottom pollen out of the retrieval opening."""
        if not self.stack:
            return None
        ball = self.stack.pop(0)
        local = self.facing * (config.FLOWER_COLUMN_RADIUS + 1.2) \
            + Vec3(0, 0.9 + config.FLOWER_OPENING * 0.5, 0)
        world = self.root.getMat(scene).xformPoint(local)
        velocity = self.facing * 26.0 + Vec3(0, 58.0, 0)
        self.field.physics.release(ball, world, velocity)
        ball.owner = "field"
        # re-stack the remaining pollen visually
        for i, remaining in enumerate(self.stack):
            self.field.physics.place_captured(remaining, self.stack_positions()[i])
        return ball


# ---------------------------------------------------------------------------
# field
# ---------------------------------------------------------------------------
class Field3D:
    def __init__(self, physics: Physics3D):
        self.physics = physics
        self.root = Entity(name="field_root")
        self.hives: Dict[str, HiveSeesaw] = {}
        self.flowers: list[Flower3D] = []
        self.trays: Dict[str, list] = {"red": [], "blue": []}
        self.tray_roots: Dict[str, Entity] = {}
        self.gardens: Dict[str, Tuple[float, float, float, float]] = dict(config.GARDENS)
        self.loading_zones = dict(config.LOADING_ZONES)
        self._build_floor()
        self._build_walls()
        self._build_tape_zones()
        self._build_hive()
        self._build_flowers()
        self._build_trays()
        self._build_colliders()
        self.prestage()

    # -- floor -------------------------------------------------------------
    def _build_floor(self) -> None:
        # dark substrate visible through the 6x6 tile seams
        Entity(parent=self.root, model="cube",
               scale=(config.FIELD_SIZE + 4, 0.6, config.FIELD_SIZE + 4),
               position=(0, -0.75, 0), color=color.hex("#0d1014"))
        for gx in range(config.TILE_GRID):
            for gz in range(config.TILE_GRID):
                cx = gx * config.TILE_SIZE + config.TILE_SIZE * 0.5
                cz = gz * config.TILE_SIZE + config.TILE_SIZE * 0.5
                tile_color = config.TILE_COLORS[(gx + gz * 2) % len(config.TILE_COLORS)]
                Entity(
                    parent=self.root, model="cube",
                    scale=(config.TILE_SIZE - config.TILE_GAP,
                           config.TILE_THICKNESS,
                           config.TILE_SIZE - config.TILE_GAP),
                    position=config.field_to_world(cx, cz, -config.TILE_THICKNESS * 0.5),
                    color=color.hex(tile_color),
                )
        # centre line + hive footprint tape
        plate(self.root, (config.FIELD_SIZE, 0.05, 2.0), (0, 0.03, 0),
              config.FIELD_LINE, alpha=0.35)

    # -- walls -------------------------------------------------------------
    def _build_walls(self) -> None:
        half = config.FIELD_SIZE * 0.5
        thickness = config.WALL_THICKNESS
        height = config.WALL_HEIGHT
        poly = config.hex_rgb(config.POLYCARB_COLOR)
        frame = color.hex(config.WALL_FRAME_COLOR)

        specs = (
            ("south", Vec3(0, height * 0.5, -half - thickness * 0.5), (config.FIELD_SIZE + 2, height, thickness)),
            ("north", Vec3(0, height * 0.5, half + thickness * 0.5), (config.FIELD_SIZE + 2, height, thickness)),
            ("west", Vec3(-half - thickness * 0.5, height * 0.5, 0), (thickness, height, config.FIELD_SIZE)),
            ("east", Vec3(half + thickness * 0.5, height * 0.5, 0), (thickness, height, config.FIELD_SIZE)),
        )
        for name, position, size in specs:
            panel = Entity(parent=self.root, model="cube", scale=size, position=position,
                           color=color.rgba(*poly, config.WALL_ALPHA))
            _transparent(panel, 20)
            # top and bottom rails
            if name in ("south", "north"):
                rail_scale = (size[0], 0.9, thickness + 0.2)
                for y in (0.45, height - 0.45):
                    Entity(parent=self.root, model="cube", scale=rail_scale,
                           position=(position[0], y, position[2]), color=frame)
            else:
                rail_scale = (thickness + 0.2, 0.9, size[2])
                for y in (0.45, height - 0.45):
                    Entity(parent=self.root, model="cube", scale=rail_scale,
                           position=(position[0], y, position[2]), color=frame)
            # wall posts every 24"
            for i in range(-3, 4):
                offset = i * config.TILE_SIZE
                if name in ("south", "north"):
                    post_pos = (offset, height * 0.5, position[2])
                    post_scale = (0.9, height, thickness + 0.2)
                else:
                    post_pos = (position[0], height * 0.5, offset)
                    post_scale = (thickness + 0.2, height, 0.9)
                Entity(parent=self.root, model="cube", scale=post_scale,
                       position=post_pos, color=frame)

        # corner gussets
        for sx in (-1, 1):
            for sz in (-1, 1):
                gx = sx * (half + config.CORNER_GUSSET * 0.35)
                gz = sz * (half + config.CORNER_GUSSET * 0.35)
                Entity(parent=self.root, model="cube",
                       scale=(config.CORNER_GUSSET, height, 1.2),
                       position=(gx, height * 0.5, gz),
                       rotation=(0, 45, 0), color=frame)

        # alliance station driver walls: RED on the west wall (rear-left),
        # BLUE on the east wall (front-right) - matching the official layout
        blue = config.hex_rgb(config.BLUE)
        red = config.hex_rgb(config.RED)
        Entity(parent=self.root, model="cube", scale=(3.0, 15.0, 26.0),
               position=config.field_to_world(-1.2, 132.0, 7.5),
               color=color.rgba(*red, 0.55))
        Entity(parent=self.root, model="cube", scale=(3.0, 15.0, 26.0),
               position=config.field_to_world(145.2, 11.5, 7.5),
               color=color.rgba(*blue, 0.55))
        label(self.root, "RED ALLIANCE STATION", config.field_to_world(6.0, 132.0, 3.0),
              scale=2.4, color_value=config.RED)
        label(self.root, "BLUE ALLIANCE STATION", config.field_to_world(138.0, 11.5, 3.0),
              scale=2.4, color_value=config.BLUE)

    def _build_tape_zones(self) -> None:
        for alliance, rect in self.gardens.items():
            self._tape_rect(rect, config.alliance_side_color(alliance), alpha=0.85,
                            fill_alpha=0.28)
            x0, x1, z0, z1 = rect
            label(self.root, f"{config.friendly_name(alliance)} GARDEN",
                  config.field_to_world((x0 + x1) * 0.5, (z0 + z1) * 0.5 + 0.1, 0.8),
                  scale=1.7, color_value=config.alliance_side_color(alliance))
        for alliance, rect in self.loading_zones.items():
            self._tape_rect(rect, config.alliance_side_color(alliance), alpha=0.95,
                            fill_alpha=0.20)
            x0, x1, z0, z1 = rect
            label(self.root, f"{config.friendly_name(alliance)} LOADING ZONE",
                  config.field_to_world((x0 + x1) * 0.5, (z0 + z1) * 0.5, 0.8),
                  scale=1.8, color_value=config.alliance_side_color(alliance))

    def _tape_rect(self, rect, color_value, alpha=0.9, fill_alpha=0.1) -> None:
        x0, x1, z0, z1 = rect
        rgb = config.hex_rgb(color_value)
        width = config.TAPE_WIDTH
        # fill
        fill = Entity(parent=self.root, model="quad",
                      scale=(x1 - x0, z1 - z0), rotation=(-90, 0, 0),
                      position=config.field_to_world((x0 + x1) * 0.5, (z0 + z1) * 0.5, 0.06),
                      color=color.rgba(*rgb, fill_alpha))
        _transparent(fill, 8)
        for (px, pz, sx, sz) in (
            (x0 + width * 0.5, (z0 + z1) * 0.5, width, z1 - z0),
            (x1 - width * 0.5, (z0 + z1) * 0.5, width, z1 - z0),
            ((x0 + x1) * 0.5, z0 + width * 0.5, x1 - x0, width),
            ((x0 + x1) * 0.5, z1 - width * 0.5, x1 - x0, width),
        ):
            Entity(parent=self.root, model="cube", scale=(sx, 0.12, sz),
                   position=config.field_to_world(px, pz, 0.07),
                   color=color.rgba(*rgb, alpha))

    # -- hive --------------------------------------------------------------
    def _build_hive(self) -> None:
        cx, cz = config.HIVE_CENTER
        base = config.field_to_world(cx, cz, 0.0)
        truss = Entity(parent=self.root, name="hive_aframe", position=base)
        half_w = config.HIVE_WIDTH * 0.5
        half_d = config.HIVE_DEPTH * 0.5
        top_y = config.HIVE_HEIGHT

        # A-frame legs on the north and south faces
        for z_sign in (-1, 1):
            z = z_sign * (half_d - 1.2)
            for x_sign in (-1, 1):
                foot = (x_sign * (half_w - 1.5), 0.0, z)
                head = (x_sign * (half_w - 11.0), top_y - 2.0, z)
                strut(truss, foot, head, thickness=1.7, color_value=config.TRUSS)
                # secondary A leg for the classic A-frame silhouette
                strut(truss, (x_sign * 8.0, 0.0, z), head, thickness=1.2,
                      color_value=config.TRUSS)
            # horizontal rungs
            for y in (14.0, 27.0, 40.0, top_y - 3.0):
                spread = (half_w - 1.5) - (y / (top_y - 2.0)) * 9.5
                strut(truss, (-spread, y, z), (spread, y, z), thickness=1.0,
                      color_value=config.HIVE_TOWER_COLOR)
            # cross braces
            strut(truss, (-half_w + 2.0, 3.0, z), (half_w - 12.0, 22.0, z),
                  thickness=0.8, color_value=config.DARK_METAL)
            strut(truss, (half_w - 2.0, 3.0, z), (-half_w + 12.0, 22.0, z),
                  thickness=0.8, color_value=config.DARK_METAL)

        # top spine beams
        strut(truss, (-half_w, top_y, -half_d + 1.2), (-half_w, top_y, half_d - 1.2),
              thickness=1.4)
        strut(truss, (half_w, top_y, -half_d + 1.2), (half_w, top_y, half_d - 1.2),
              thickness=1.4)
        strut(truss, (-half_w, top_y, -half_d + 1.2), (half_w, top_y, -half_d + 1.2),
              thickness=1.4)
        strut(truss, (-half_w, top_y, half_d - 1.2), (half_w, top_y, half_d - 1.2),
              thickness=1.4)
        # banner
        label(truss, "BIOBUZZ  •  HIVE", (0, top_y - 6.5, half_d - 0.9),
              scale=3.4, color_value=config.HIVE_UP_COLOR)
        label(truss, "2026 — 2027  FIRST  TECH  CHALLENGE", (0, top_y - 9.4, half_d - 0.9),
              scale=2.0, color_value=config.FIELD_LINE)

        # hive housing frames around each seesaw
        for x_sign in (-1, 1):
            housing_cx = x_sign * (half_w * 0.5)
            for z_sign in (-1, 1):
                z = z_sign * (half_d - 6.0)
                strut(truss, (housing_cx - 11.0, config.HIVE_PIVOT_HEIGHT - 13.0, z),
                      (housing_cx + 11.0, config.HIVE_PIVOT_HEIGHT - 13.0, z),
                      thickness=1.0, color_value=config.DARK_METAL)
                strut(truss, (housing_cx - 11.0, config.HIVE_PIVOT_HEIGHT + 11.0, z),
                      (housing_cx + 11.0, config.HIVE_PIVOT_HEIGHT + 11.0, z),
                      thickness=1.0, color_value=config.TRUSS)
                strut(truss, (housing_cx - 11.0, config.HIVE_PIVOT_HEIGHT - 13.0, z),
                      (housing_cx - 11.0, config.HIVE_PIVOT_HEIGHT + 11.0, z),
                      thickness=1.0, color_value=config.TRUSS)
                strut(truss, (housing_cx + 11.0, config.HIVE_PIVOT_HEIGHT - 13.0, z),
                      (housing_cx + 11.0, config.HIVE_PIVOT_HEIGHT + 11.0, z),
                      thickness=1.0, color_value=config.TRUSS)
            # end plate (RED hive is the west one, BLUE the east one)
            plate(truss, (1.0, 22.0, 30.0),
                  (x_sign * (half_w - 0.4), config.HIVE_PIVOT_HEIGHT, 0),
                  config.RED if x_sign < 0 else config.BLUE, alpha=0.35)

        # overhead crossbar: the hives hang from it and robots drive underneath
        Entity(parent=truss, model="cube",
               scale=(config.HIVE_CROSSBAR_SIZE[0], config.HIVE_CROSSBAR_SIZE[1],
                      config.HIVE_CROSSBAR_SIZE[2]),
               position=(0, config.HIVE_CROSSBAR_Y, 0), color=color.hex(config.TRUSS))
        for x_sign in (-1, 1):
            Entity(parent=truss, model="cube", scale=(1.2, config.HIVE_CROSSBAR_Y, 4.0),
                   position=(x_sign * config.HIVE_X_OFFSET, config.HIVE_CROSSBAR_Y * 0.5, 0),
                   color=color.hex(config.DARK_METAL))

        label(truss, "RED HIVE", (-config.HIVE_X_OFFSET, config.HIVE_PIVOT_HEIGHT + 18.0, 0),
              scale=2.8, color_value=config.RED)
        label(truss, "BLUE HIVE", (config.HIVE_X_OFFSET, config.HIVE_PIVOT_HEIGHT + 18.0, 0),
              scale=2.8, color_value=config.BLUE)

        self.hives["red"] = HiveSeesaw(self, "red", config.hive_center_x("red"))
        self.hives["blue"] = HiveSeesaw(self, "blue", config.hive_center_x("blue"))

    # -- flowers -----------------------------------------------------------
    def _build_flowers(self) -> None:
        for i, (x, z, fx, fz) in enumerate(config.FLOWER_POSITIONS):
            self.flowers.append(Flower3D(self, i, x, z, fx, fz))

    # -- colliders ---------------------------------------------------------
    def _build_colliders(self) -> None:
        half = config.FIELD_SIZE * 0.5
        thickness = 1.5
        # perimeter walls keep balls in play
        self.physics.add_static_box((0, config.WALL_HEIGHT * 0.5, -half - thickness * 0.5),
                                    (config.FIELD_SIZE + 4, config.WALL_HEIGHT, thickness),
                                    name="wall_south")
        self.physics.add_static_box((0, config.WALL_HEIGHT * 0.5, half + thickness * 0.5),
                                    (config.FIELD_SIZE + 4, config.WALL_HEIGHT, thickness),
                                    name="wall_north")
        self.physics.add_static_box((-half - thickness * 0.5, config.WALL_HEIGHT * 0.5, 0),
                                    (thickness, config.WALL_HEIGHT, config.FIELD_SIZE + 4),
                                    name="wall_west")
        self.physics.add_static_box((half + thickness * 0.5, config.WALL_HEIGHT * 0.5, 0),
                                    (thickness, config.WALL_HEIGHT, config.FIELD_SIZE + 4),
                                    name="wall_east")
        # invisible upper containment so high misses come back down in play
        limit = config.CONTAINMENT_HEIGHT * 0.5
        for cx, cz, sx, sz in (
            (0, -half - 1.0, config.FIELD_SIZE + 4, 1.0),
            (0, half + 1.0, config.FIELD_SIZE + 4, 1.0),
            (-half - 1.0, 0, 1.0, config.FIELD_SIZE + 4),
            (half + 1.0, 0, 1.0, config.FIELD_SIZE + 4),
        ):
            self.physics.add_static_box((cx, config.WALL_HEIGHT + limit, cz),
                                        (sx, config.CONTAINMENT_HEIGHT, sz),
                                        name="containment", restitution=0.35)
        # The A-frame is NOT one solid box: only the four diagonal legs that
        # touch the floor and the overhead crossbar at Y = 54 are solid, so a
        # robot can drive right through the middle of the structure.
        cx, cz = config.HIVE_CENTER
        half_w = config.HIVE_WIDTH * 0.5
        half_d = config.HIVE_DEPTH * 0.5
        for x_sign in (-1, 1):
            for z_sign in (-1, 1):
                foot = Vec3(cx + x_sign * (half_w - config.HIVE_LEG_INSET), 0.0,
                            cz + z_sign * (half_d - 1.2))
                head = Vec3(cx + x_sign * (half_w - config.HIVE_LEG_TOP_INSET),
                            config.HIVE_CROSSBAR_Y, cz + z_sign * (half_d - 1.2))
                middle = (foot + head) * 0.5
                length = max((head - foot).length(), 1.0)
                self.physics.add_static_box(
                    config.field_to_world(middle.x, middle.z, middle.y),
                    (3.2, length, 3.2), name="hive_leg",
                    quat=quat_from_to(head - foot), friction=0.35)
        self.physics.add_static_box(
            config.field_to_world(cx, cz, config.HIVE_CROSSBAR_Y),
            config.HIVE_CROSSBAR_SIZE, name="hive_crossbar", friction=0.4)

    # -- human-player nectar trays -----------------------------------------
    def _build_trays(self) -> None:
        for alliance, rect in self.loading_zones.items():
            x = (rect[0] + rect[1]) * 0.5
            z = (rect[2] + rect[3]) * 0.5
            root = Entity(parent=self.root, name=f"tray_{alliance}",
                          position=config.field_to_world(x, z, 0.0))
            self.tray_roots[alliance] = root
            color_value = config.BLUE if alliance == "blue" else config.RED
            plate(root, (11.0, 1.2, 22.0), (0, 0.6, 0), config.DARK_METAL)
            plate(root, (11.0, 0.3, 22.0), (0, 1.25, 0), color_value, alpha=0.55)

    def tray_slot(self, index: int, radius: float) -> Vec3:
        return Vec3(0.0, 1.6 + radius, (index - 2) * (radius * 2.0 + 0.6))

    def _prestage_trays(self) -> None:
        for alliance in self.trays:
            root = self.tray_roots[alliance]
            for i in range(config.HP_NECTAR_PER_ALLIANCE):
                ball = self.physics.spawn_ball("nectar", root.getPos(scene), owner="tray")
                radius = ball.radius
                self.physics.capture(ball, root, self.tray_slot(i, radius))
                self.trays[alliance].append(ball)

    def take_tray_ball(self, alliance: str):
        balls = self.trays.get(alliance) or []
        if not balls:
            return None
        ball = balls.pop(0)
        root = self.tray_roots[alliance]
        world = root.getPos(scene) + Vec3(0, 16.0, 0)
        direction = 1.0 if alliance == "blue" else -1.0
        self.physics.release(ball, world, Vec3(direction * 26.0, 20.0, 0))
        ball.owner = "tray"
        for i, remaining in enumerate(balls):
            self.physics.place_captured(remaining, self.tray_slot(i, remaining.radius))
        return ball

    def reset_trays(self) -> None:
        for alliance, balls in self.trays.items():
            for ball in balls:
                self.physics.despawn(ball)
            balls.clear()
        self._prestage_trays()

    # -- pre-match setup ---------------------------------------------------
    def prestage(self) -> None:
        for hive in self.hives.values():
            hive.prestage(config.NECTAR_PER_HIVE)
        for flower in self.flowers:
            flower.prestage()
        for alliance, rect in self.gardens.items():
            self._prestage_garden(alliance, rect)
        self._prestage_trays()

    def _prestage_garden(self, alliance: str, rect) -> None:
        x0, x1, z0, z1 = rect
        cx = (x0 + x1) * 0.5
        cz = (z0 + z1) * 0.5
        offsets = (-6.0, -2.0, 2.0, 6.0)
        for dx in offsets:
            position = config.field_to_world(cx + dx, cz, config.POLLEN_RADIUS + 0.4)
            ball = self.physics.spawn_ball("pollen", position, owner="garden")
            # pre-staged garden pollen does not score until it leaves and returns
            ball.garden_scored = True

    # -- queries -----------------------------------------------------------
    def garden_for_point(self, point) -> Optional[str]:
        x, z = config.world_to_field(point)
        for alliance, rect in self.gardens.items():
            if config.in_rect(x, z, rect):
                return alliance
        return None

    def loading_zone_for_point(self, point) -> Optional[str]:
        x, z = config.world_to_field(point)
        for alliance, rect in self.loading_zones.items():
            if config.in_rect(x, z, rect):
                return alliance
        return None

    def nearest_flower(self, position, max_distance=config.FLOWER_EXTRACT_RANGE) -> Optional[Flower3D]:
        best = None
        best_distance = max_distance
        for flower in self.flowers:
            distance = (Vec3(*position) - flower.position).length()
            if distance <= best_distance:
                best = flower
                best_distance = distance
        return best

    def update(self, dt: float) -> None:
        for hive in self.hives.values():
            hive.update(dt)
