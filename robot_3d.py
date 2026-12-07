"""3D FTC robots: chassis, drivetrains, hopper, ballistic shooter and AI.

The chassis is a 12"-18" square/tank footprint built from CAD-ish primitives
in inches.  Motion uses a velocity/acceleration model with inertia so the
robot feels heavy, while collisions use an oriented bounding box against the
field walls and the hive spine.  A kinematic Bullet body mirrors the chassis
so balls bounce off it.

Drivetrains:
    tank      - 2 DOF (forward + turn), no strafing
    mecanum   - 3 DOF, lateral strafe at 85% efficiency on foam
    swerve    - 3 DOF, full strafe with independent steering pods
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from typing import Iterable, Optional

from panda3d.core import TransparencyAttrib, Vec3
from ursina import Cylinder, Entity, Text, color, destroy, scene
from ursina.shaders import unlit_shader

import config
import physics_3d
from physics_3d import Physics3D

WHEEL_MESH = Cylinder(resolution=20, radius=0.5, height=1.0, direction=(1, 0, 0))
ROLLER_MESH = Cylinder(resolution=10, radius=0.5, height=1.0, direction=(0, 1, 0))
DISC_MESH = Cylinder(resolution=24, radius=0.5, height=1.0, direction=(0, 0, 1))
TUBE_MESH = Cylinder(resolution=14, radius=0.5, height=1.0)
PAD_MESH = Cylinder(resolution=48, radius=0.5, height=1.0)


def _shadow_entity(parent: Entity, size: float, alpha: float = 0.34) -> Entity:
    shadow = Entity(parent=parent, model="quad", scale=(size, size),
                    rotation=(-90, 0, 0), shader=unlit_shader,
                    color=color.rgba(0, 0, 0, alpha))
    try:
        shadow.setTransparency(TransparencyAttrib.M_alpha)
        shadow.setBin("transparent", 4)
        shadow.setDepthWrite(False)
    except Exception:
        pass
    return shadow


@dataclass
class Controls:
    forward: float = 0.0
    strafe: float = 0.0
    turn: float = 0.0
    boost: float = 1.0


class Robot3D:
    """A driveable (or AI driven) BIOBUZZ robot."""

    def __init__(self, robot_config: config.RobotConfig, alliance: str,
                 physics: Optional[Physics3D], spawn_field, heading: float,
                 label_text: str = "ROBOT", player: bool = False,
                 field_ref=None):
        self.config = robot_config.copy().clamp()
        self.alliance = alliance
        self.physics = physics
        self.field = field_ref
        self.player = player
        self.label_text = label_text

        self.position = Vec3(*config.field_to_world(spawn_field[0], spawn_field[1], 0.0))
        self.spawn_position = Vec3(self.position)
        self.spawn_heading = heading
        self.yaw = heading
        self.velocity = Vec3(0, 0, 0)
        self.angular_velocity = 0.0
        self.hopper: list[physics_3d.Ball] = []
        self.shoot_cooldown = 0.0
        self.intake_active = False
        self.intake_spin = 0.0
        self.wheel_spin = 0.0
        self.steer_angle = 0.0
        self.flywheel_spin = 0.0
        self.parked = False
        self.turret_yaw = 0.0
        self.distance_travelled = 0.0
        self.last_shot: Optional[physics_3d.Ball] = None
        self.visible = True
        self.active = True
        self.role = "human" if player else "ai"
        self.obstacles = self._build_obstacles()

        self.root = Entity(name=f"robot_{label_text}", position=self.position,
                           rotation_y=self.yaw)
        self.shadow = _shadow_entity(scene, self.config.width + 6.0, 0.30)
        self.arc = TrajectoryArc(self.alliance)
        self._build_visual()
        self._build_collider()

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------
    def _build_visual(self) -> None:
        root = self.root
        w = self.config.width
        length = self.config.length
        alliance_color = config.alliance_side_color(self.alliance)

        # chassis plate + electronics deck
        Entity(parent=root, model="cube", scale=(w, 3.2, length),
               position=(0, 5.0, 0), color=color.hex("#2b3038"))
        Entity(parent=root, model="cube", scale=(w * 0.86, 2.2, length * 0.8),
               position=(0, 7.6, 0), color=color.hex("#3c434d"))
        # side rails
        for sx in (-1, 1):
            Entity(parent=root, model="cube", scale=(0.6, 2.0, length * 0.95),
                   position=(sx * w * 0.5, 6.4, 0), color=color.hex(config.TRUSS))
        # alliance bumpers (low, so the wheels stay visible)
        self.bumpers = []
        for sx, sz in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            if sx:
                scale = (0.9, 3.0, length * 0.92)
                pos = (sx * (w * 0.5 + 0.35), 2.9, 0)
            else:
                scale = (w * 0.92, 3.0, 0.9)
                pos = (0, 2.9, sz * (length * 0.5 + 0.35))
            self.bumpers.append(Entity(parent=root, model="cube", scale=scale, position=pos,
                                       color=color.hex(alliance_color)))
        # number plate on the rear panel (readable from the chase camera)
        Entity(parent=root, model="cube", scale=(7.0, 3.0, 0.22),
               position=(0, 3.0, -length * 0.5 - 0.5),
               color=color.hex(alliance_color), shader=unlit_shader)
        Text(text=self.label_text, parent=root, position=(0, 3.0, -length * 0.5 - 0.66),
             scale=1.4, color=color.white, billboard=False, origin=(0, 0),
             rotation_y=180)

        # wheels + (for swerve) steering pods
        wheel_radius = config.ROBOT_WHEEL_RADIUS
        self.wheels = []
        self.pods = []
        inset = w * 0.5 + 0.15
        for sx in (-1, 1):
            for sz in (-1, 1):
                pod = Entity(parent=root, position=(sx * inset, wheel_radius,
                                                    sz * (length * 0.5 - 2.4)))
                wheel = Entity(parent=pod, model=WHEEL_MESH,
                               scale=(2.8, wheel_radius * 2, wheel_radius * 2),
                               color=color.hex("#2c323a"))
                # mecanum rollers
                for i in range(3):
                    Entity(parent=wheel, model=ROLLER_MESH,
                           scale=(0.55, wheel_radius * 1.4, wheel_radius * 1.4),
                           position=(0.2 if i % 2 else -0.2, 0, 0),
                           rotation=(0, 0, 35 * (1 if i % 2 else -1)),
                           color=color.hex("#4b525c"))
                Entity(parent=wheel, model=DISC_MESH, scale=(2.9, wheel_radius * 1.2,
                                                             wheel_radius * 1.2),
                       color=color.hex("#c3ccd8"))
                self.wheels.append(wheel)
                self.pods.append(pod)

        # intake: side plates + counter-rotating rollers
        front = length * 0.5 + 1.6
        for sx in (-1, 1):
            Entity(parent=root, model="cube", scale=(0.5, 3.0, 6.0),
                   position=(sx * w * 0.35, 3.4, front - 1.6),
                   color=color.hex(config.DARK_METAL))
        self.intake_rollers = []
        for i, y in enumerate((2.0, 4.6)):
            roller = Entity(parent=root, model=WHEEL_MESH,
                            scale=(w * 0.62, 2.4, 2.4),
                            position=(0, y, front - 1.0),
                            color=color.hex("#5b6470"))
            self.intake_rollers.append(roller)

        # hopper: four visible ball slots inside an open frame
        self.slot_markers = []
        hopper_base = 8.8
        pot = config.POLLEN_RADIUS * 2.6
        for i in range(config.ROBOT_VISIBLE_SLOTS):
            column = i % 2
            row = i // 2
            sx = (-1 if column == 0 else 1) * w * 0.22
            sz = (-1 if row == 0 else 1) * length * 0.18
            # dark pocket floor so the stored ball reads as "inside the hopper"
            marker = Entity(parent=root, model="cube", scale=(pot, 0.4, pot),
                            position=(sx, hopper_base, sz),
                            color=color.hex("#171b21"))
            self.slot_markers.append(marker)
            # polycarb slot tube with an alliance-coloured rim
            tube = Entity(parent=root, model=TUBE_MESH,
                          scale=(pot, 5.6, pot),
                          position=(sx, hopper_base + 2.9, sz),
                          color=color.rgba(*config.hex_rgb(config.POLYCARB_COLOR), 0.16))
            Entity(parent=root, model=TUBE_MESH, scale=(pot * 1.02, 0.5, pot * 1.02),
                   position=(sx, hopper_base + 5.7, sz),
                   color=color.hex(alliance_color))
            try:
                tube.setTransparency(TransparencyAttrib.M_alpha)
            except Exception:
                pass
        for sx in (-1, 1):
            Entity(parent=root, model="cube", scale=(0.4, 7.0, length * 0.5),
                   position=(sx * w * 0.34, hopper_base + 3.4, 0),
                   color=color.hex(config.TRUSS))

        # angled flywheel hood + spinning flywheel + barrel
        pitch = self.config.launch_pitch
        self.hood = Entity(parent=root, position=(0, hopper_base + 6.4, -length * 0.1),
                           rotation_x=-pitch)
        Entity(parent=self.hood, model="cube", scale=(w * 0.7, 0.8, 7.5),
               position=(0, 0.4, 0), color=color.hex(config.DARK_METAL))
        for sx in (-1, 1):
            Entity(parent=self.hood, model="cube", scale=(0.5, 3.0, 7.0),
                   position=(sx * w * 0.30, 1.9, 0), color=color.hex(config.TRUSS))
        self.flywheel = Entity(parent=self.hood, model=DISC_MESH,
                               scale=(w * 0.58, 3.6, 3.6),
                               position=(0, 2.2, -0.6),
                               color=color.hex("#c9d2dd"))
        self.barrel = Entity(parent=self.hood, model="cube",
                             scale=(w * 0.34, 1.2, 4.2),
                             position=(0, 2.6, 3.4),
                             color=color.hex(alliance_color))
        # status light
        self.status_light = Entity(parent=root, model="cube", scale=(w * 0.4, 0.5, 0.9),
                                   position=(0, hopper_base + 10.0, length * 0.4),
                                   color=color.hex(config.HIVE_UP_COLOR))
        self._refresh_hopper_visuals()

    def _build_collider(self) -> None:
        if self.physics is None:
            self.collider = None
            return
        self.collider = self.physics.add_kinematic_box(
            (self.config.width + 1.0, config.ROBOT_HEIGHT, self.config.length + 1.0),
            name=f"robot_{self.label_text}", restitution=0.35, friction=0.5)
        self._sync_collider()

    def _sync_collider(self) -> None:
        if self.collider is not None:
            self.collider.set_pose(
                (self.position.x, config.ROBOT_HEIGHT * 0.5, self.position.z),
                (0, self.yaw, 0),
            )

    # ------------------------------------------------------------------
    # geometry helpers
    # ------------------------------------------------------------------
    def muzzle_local(self) -> Vec3:
        return Vec3(0, config.ROBOT_MUZZLE_HEIGHT + 1.4,
                    -(self.config.length * 0.1) + 6.0)

    def muzzle_world(self) -> Vec3:
        return self.root.getMat(scene).xformPoint(self.muzzle_local())

    def forward(self) -> Vec3:
        rad = math.radians(self.yaw)
        return Vec3(math.sin(rad), 0, math.cos(rad))

    def right(self) -> Vec3:
        rad = math.radians(self.yaw)
        return Vec3(math.cos(rad), 0, -math.sin(rad))

    def heading_to(self, target) -> float:
        delta = Vec3(*target) - self.position
        return math.degrees(math.atan2(delta.x, delta.z))

    def hopper_slot_local(self, index: int) -> Vec3:
        column = index % 2
        row = (index // 2) % 2
        sx = (-1 if column == 0 else 1) * self.config.width * 0.22
        sz = (-1 if row == 0 else 1) * self.config.length * 0.18
        return Vec3(sx, 10.0 + 1.4, sz)

    # ------------------------------------------------------------------
    # preload / hopper
    # ------------------------------------------------------------------
    def preload(self, count: int = config.POLLEN_PRELOAD_PER_ROBOT) -> None:
        if self.physics is None:
            return
        for i in range(count):
            slot = self.hopper_slot_local(i)
            world = self.root.getMat(scene).xformPoint(slot)
            ball = self.physics.spawn_ball("pollen", world, owner="robot")
            self.physics.capture(ball, self.root, slot)
            self.hopper.append(ball)
        self._refresh_hopper_visuals()

    def _refresh_hopper_visuals(self) -> None:
        for i, marker in enumerate(self.slot_markers):
            if i < len(self.hopper):
                marker.color = color.hex(config.POLLEN_COLOR)
            else:
                marker.color = color.rgba(*config.hex_rgb(config.DARK_METAL), 0.5)
        if hasattr(self, "status_light"):
            self.status_light.color = color.hex(
                config.HIVE_UP_COLOR if self.hopper else config.HIVE_DOWN_COLOR)

    def add_ball(self, ball: physics_3d.Ball) -> bool:
        if len(self.hopper) >= self.config.hopper_capacity:
            return False
        slot = self.hopper_slot_local(len(self.hopper))
        self.physics.capture(ball, self.root, slot)
        ball.owner = "robot"
        self.hopper.append(ball)
        self._refresh_hopper_visuals()
        return True

    # ------------------------------------------------------------------
    # per-frame
    # ------------------------------------------------------------------
    def update(self, dt: float, controls: Controls) -> None:
        self.shoot_cooldown = max(0.0, self.shoot_cooldown - dt)
        speed = self.config.max_speed
        accel = self.config.acceleration

        strafe_eff = 0.0
        if self.config.drivetrain == "mecanum":
            strafe_eff = config.ROBOT_STRAFE_EFFICIENCY
        elif self.config.drivetrain == "swerve":
            strafe_eff = 1.0

        desired_local = Vec3(controls.strafe * speed * strafe_eff, 0,
                             controls.forward * speed)
        desired_world = self.forward() * desired_local.z + self.right() * desired_local.x
        if controls.boost > 1.0:
            desired_world *= controls.boost
        delta = desired_world - self.velocity
        max_delta = accel * dt
        if delta.length() > max_delta:
            delta = delta.normalized() * max_delta
        self.velocity += delta
        # rolling resistance / inertia bleed when no input
        if abs(controls.forward) < 0.01 and abs(controls.strafe) < 0.01:
            self.velocity *= max(0.0, 1.0 - 4.0 * dt)

        previous = Vec3(self.position)
        self.position += self.velocity * dt
        self._resolve_wall_collision()
        self.distance_travelled += (self.position - previous).length()

        # yaw with angular inertia
        turn_rate = config.ROBOT_TURN_RATE * (1.15 if self.config.drivetrain == "swerve" else 1.0)
        target_angular = controls.turn * turn_rate
        self.angular_velocity += (target_angular - self.angular_velocity) * min(1.0, dt * 9.0)
        self.yaw = (self.yaw + self.angular_velocity * dt) % 360.0

        self._animate(dt, controls)
        self.root.position = Vec3(self.position.x, 0, self.position.z)
        self.root.rotation_y = self.yaw
        self.shadow.position = Vec3(self.position.x, 0.07, self.position.z)
        self._sync_collider()

        for i, ball in enumerate(self.hopper):
            if self.physics is not None:
                self.physics.place_captured(ball, self.hopper_slot_local(i))

        if self.arc.visible:
            self.arc.show(self.muzzle_world(), self.launch_vector(), self.alliance)

    def _animate(self, dt: float, controls: Controls) -> None:
        ground_speed = Vec3(self.velocity.x, 0, self.velocity.z).length()
        direction = 1.0 if controls.forward >= -0.01 else -1.0
        self.wheel_spin = (self.wheel_spin + direction * ground_speed * dt /
                           config.ROBOT_WHEEL_RADIUS * 57.3) % 360.0
        for wheel in self.wheels:
            wheel.rotation_x = self.wheel_spin
        self.flywheel_spin = (self.flywheel_spin + 2200.0 * dt) % 360.0
        self.flywheel.rotation_z = self.flywheel_spin

        if self.intake_active:
            self.intake_spin = (self.intake_spin + 1500.0 * dt) % 360.0
        for i, roller in enumerate(self.intake_rollers):
            roller.rotation_x = self.intake_spin * (1 if i % 2 == 0 else -1)
        self.hood.rotation_x = -self.config.launch_pitch

        # swerve pods steer toward the commanded direction
        if self.config.drivetrain == "swerve" and (abs(controls.strafe) > 0.05 or abs(controls.forward) > 0.05):
            self.steer_angle = math.degrees(math.atan2(controls.strafe, controls.forward))
        elif self.config.drivetrain == "swerve":
            self.steer_angle *= max(0.0, 1.0 - dt * 6.0)
        for pod in self.pods:
            pod.rotation_y = self.steer_angle

    @staticmethod
    def _build_obstacles() -> list:
        """(world_x, world_z, radius) circles the chassis may not enter.

        Flowers are true cylinders in the physics world; here they (and the
        A-frame leg posts at robot height) are solved analytically so a robot
        slides around them smoothly instead of snagging on a box corner.
        """
        obstacles = []
        for (x, z, _fx, _fz) in config.FLOWER_POSITIONS:
            obstacles.append((x - config.FIELD_CENTER, z - config.FIELD_CENTER,
                              config.FLOWER_BASE_RING * 0.5))
        cx, cz = config.HIVE_CENTER
        half_w = config.HIVE_WIDTH * 0.5
        half_d = config.HIVE_DEPTH * 0.5
        t = 9.0 / config.HIVE_CROSSBAR_Y          # leg offset at chassis height
        for x_sign in (-1, 1):
            for z_sign in (-1, 1):
                foot_x = half_w - config.HIVE_LEG_INSET
                head_x = half_w - config.HIVE_LEG_TOP_INSET
                leg_x = cx + x_sign * (foot_x + (head_x - foot_x) * t)
                leg_z = cz + z_sign * (half_d - 1.2)
                obstacles.append((leg_x - config.FIELD_CENTER,
                                  leg_z - config.FIELD_CENTER, 2.0))
        return obstacles

    def set_active(self, value: bool) -> None:
        """Enable / disable this robot without destroying it."""
        self.active = bool(value)
        self.root.enabled = self.active
        if getattr(self, "shadow", None) is not None:
            self.shadow.enabled = self.active
        if not self.active:
            self.velocity = Vec3(0, 0, 0)
            self.arc.visible = False
            if self.collider is not None:
                self.collider.set_pose((0.0, -600.0, 0.0), (0, 0, 0))
        elif self.collider is not None:
            self._sync_collider()

    def _resolve_wall_collision(self) -> None:
        # Walls are an exact clamp on the chassis footprint: no tunnelling is
        # possible and the tangential component is preserved, so the robot
        # slides along a wall instead of sticking to it.
        half = config.FIELD_SIZE * 0.5 - 1.2
        rad = math.radians(self.yaw)
        c, s = abs(math.cos(rad)), abs(math.sin(rad))
        hx = c * self.config.width * 0.5 + s * self.config.length * 0.5
        hz = s * self.config.width * 0.5 + c * self.config.length * 0.5

        clamped_x = max(-half + hx, min(half - hx, self.position.x))
        clamped_z = max(-half + hz, min(half - hz, self.position.z))
        if clamped_x != self.position.x:
            self.velocity.x = 0.0
            self.position.x = clamped_x
        if clamped_z != self.position.z:
            self.velocity.z = 0.0
            self.position.z = clamped_z

        # Circular obstacles: flowers + the four A-frame legs at chassis height.
        # The A-frame itself is open - robots drive straight through the middle.
        radius = 0.5 * math.hypot(self.config.width, self.config.length) * 0.82
        for ox, oz, obstacle_radius in self.obstacles:
            dx = self.position.x - ox
            dz = self.position.z - oz
            distance_sq = dx * dx + dz * dz
            minimum = radius + obstacle_radius
            if distance_sq >= minimum * minimum:
                continue
            distance = math.sqrt(max(distance_sq, 1e-6))
            nx, nz = dx / distance, dz / distance
            self.position.x = ox + nx * minimum
            self.position.z = oz + nz * minimum
            inward = self.velocity.x * nx + self.velocity.z * nz
            if inward < 0.0:                 # cancel only the inward component
                self.velocity.x -= inward * nx
                self.velocity.z -= inward * nz

    # ------------------------------------------------------------------
    # actions
    # ------------------------------------------------------------------
    def launch_vector(self) -> Vec3:
        return physics_3d.launch_velocity(self.yaw, self.config.launch_pitch,
                                          self.config.flywheel_velocity)

    def shoot(self) -> Optional[physics_3d.Ball]:
        if self.physics is None or self.shoot_cooldown > 0 or not self.hopper:
            return None
        ball = self.hopper.pop(0)
        ball.entity.parent = scene
        velocity = self.launch_vector()
        self.physics.release(ball, self.muzzle_world(), velocity)
        ball.owner = "field"
        ball.hive_scored = False
        ball.garden_scored = False
        self.last_shot = ball
        self.shoot_cooldown = config.ROBOT_SHOOT_COOLDOWN
        self._refresh_hopper_visuals()
        return ball

    def aim_at(self, target, tolerance: float = 1.6) -> bool:
        """Turn the chassis toward a world point; returns True when on target."""
        wanted = self.heading_to(target)
        error = (wanted - self.yaw + 180.0) % 360.0 - 180.0
        if abs(error) <= tolerance:
            return True
        self.yaw = (self.yaw + max(-160.0 * tolerance, min(160.0 * tolerance, error))) % 360.0
        return False

    def intake_pose(self) -> Vec3:
        forward = self.forward()
        return self.position + forward * (self.config.length * 0.5 + config.ROBOT_INTAKE_RANGE * 0.55) + \
            Vec3(0, 1.5, 0)

    def rebuild_visual(self) -> None:
        self.hopper_balls = list(self.hopper)
        for child in list(self.root.children):
            destroy(child)
        self._build_visual()
        if self.collider is not None:
            self.collider.destroy()
            self.collider = None
        self._build_collider()
        self._sync_collider()

    def set_config(self, robot_config: config.RobotConfig) -> None:
        old = self.config.copy()
        self.config = robot_config.copy().clamp()
        self.hood.rotation_x = -self.config.launch_pitch
        if (abs(old.width - self.config.width) > 0.01
                or abs(old.length - self.config.length) > 0.01
                or old.drivetrain != self.config.drivetrain):
            self.rebuild_visual()

    def set_alliance(self, alliance: str) -> None:
        if alliance == self.alliance:
            return
        self.alliance = alliance
        alliance_color = color.hex(config.alliance_side_color(alliance))
        for bumper in getattr(self, "bumpers", []):
            bumper.color = alliance_color
        self._refresh_hopper_visuals()
        self.arc.set_alliance(alliance)

    def teleport(self, field_x: float, field_z: float, heading: float) -> None:
        self.position = Vec3(*config.field_to_world(field_x, field_z, 0.0))
        self.velocity = Vec3(0, 0, 0)
        self.yaw = heading
        self.root.position = self.position
        self.root.rotation_y = heading
        self._sync_collider()

    def reset(self) -> None:
        self.position = Vec3(self.spawn_position)
        self.velocity = Vec3(0, 0, 0)
        self.yaw = self.spawn_heading
        self.parked = False
        self.distance_travelled = 0.0
        self.root.position = self.position
        self.root.rotation_y = self.yaw
        self._sync_collider()


# ---------------------------------------------------------------------------
# trajectory prediction arc
# ---------------------------------------------------------------------------
class TrajectoryArc:
    """Live 3D parabola preview for the flywheel shooter."""

    def __init__(self, alliance: str = "blue", points: int = 28):
        self.entities: list[Entity] = []
        self.set_alliance(alliance)
        for _ in range(points):
            entity = Entity(model="sphere", scale=0.9, shader=unlit_shader,
                            color=color.rgba(1, 1, 1, 0.6), enabled=False)
            try:
                entity.setTransparency(TransparencyAttrib.M_alpha)
            except Exception:
                pass
            self.entities.append(entity)
        self.visible = False
        self.impact = None

    def set_alliance(self, alliance: str) -> None:
        self.base_rgb = config.hex_rgb(config.alliance_side_color(alliance))

    def show(self, start, velocity, alliance: Optional[str] = None) -> None:
        if alliance:
            self.set_alliance(alliance)
        points = physics_3d.trajectory_points(start, velocity, len(self.entities), 0.042)
        self.visible = True
        hit_ground = False
        self.impact = None
        for i, (entity, point) in enumerate(zip(self.entities, points)):
            if hit_ground or point.y < 0.4:
                entity.enabled = False
                if not hit_ground and point.y < 0.4:
                    self.impact = Vec3(point.x, 0.4, point.z)
                hit_ground = True
                continue
            entity.enabled = True
            entity.position = point
            fade = 1.0 - i / max(1, len(self.entities)) * 0.55
            entity.color = color.rgba(self.base_rgb[0], self.base_rgb[1],
                                      self.base_rgb[2], 0.85 * fade)

    def hide(self) -> None:
        self.visible = False
        for entity in self.entities:
            entity.enabled = False

    def destroy(self) -> None:
        for entity in self.entities:
            destroy(entity)
        self.entities.clear()


# ---------------------------------------------------------------------------
# AI opponent / alliance partner
# ---------------------------------------------------------------------------
class AIController:
    """Simple but competent 2v2 robot: collect pollen, then shoot the hive."""

    def __init__(self, robot: Robot3D, field, physics: Physics3D, skill: float = 0.72):
        self.robot = robot
        self.field = field
        self.physics = physics
        self.skill = skill
        self.state = "collect"
        self.target_ball = None
        self.aim_error = 0.0
        self.timer = 0.0
        self.shot_timer = 0.0

    def hive(self):
        return self.field.hives[self.robot.alliance]

    def shoot_spot(self) -> Vec3:
        hive = self.hive()
        side = -1.0 if self.robot.alliance == "blue" else 1.0
        base = hive.center
        cell = hive.cell_roots[hive.up_side].getPos(scene)
        return Vec3(base.x + side * 42.0, 0, cell.z)

    def update(self, dt: float) -> Controls:
        controls = Controls()
        robot = self.robot
        self.timer += dt

        if self.state == "collect":
            ball = self._nearest_ball()
            if ball is None:
                self.state = "drive" if self.timer % 6.0 < 3.0 else "collect"
                controls.forward = 0.35
                return controls
            distance = (ball.entity.position - robot.position).length()
            heading = robot.heading_to(ball.entity.position)
            error = (heading - robot.yaw + 180.0) % 360.0 - 180.0
            controls.turn = max(-1.0, min(1.0, error / 25.0))
            controls.forward = 1.0 if distance > 8.0 else 0.45
            if distance < config.ROBOT_INTAKE_RANGE * 0.8:
                robot.intake_active = True
            if len(robot.hopper) >= 2 or distance > 190.0:
                self.state = "shoot"
                self.aim_error = (1.0 - self.skill) * 9.0 * math.sin(self.timer * 1.7)
            return controls

        # shoot state: drive to a spot with a clean look at the open cell
        target = self.shoot_spot()
        distance = (target - robot.position).length()
        heading = robot.heading_to(target)
        error = (heading - robot.yaw + 180.0) % 360.0 - 180.0
        controls.turn = max(-1.0, min(1.0, error / 24.0))
        controls.forward = 1.0 if distance > 10.0 else 0.0
        robot.intake_active = False

        if distance <= 12.0:
            hive = self.hive()
            cell = hive.cell_roots[hive.up_side]
            aim_point = cell.getMat(scene).xformPoint(Vec3(0, 3.0, 0))
            wanted = robot.heading_to(aim_point) + self.aim_error
            error = (wanted - robot.yaw + 180.0) % 360.0 - 180.0
            controls.turn = max(-1.0, min(1.0, error / 14.0))
            if abs(error) < 4.0 and robot.hopper and robot.shoot_cooldown <= 0:
                robot.shoot()
                self.shot_timer += 1.0
                if not robot.hopper:
                    self.state = "collect"
                    self.aim_error = (1.0 - self.skill) * 6.0 * math.sin(self.timer * 2.3)
        return controls

    def _nearest_ball(self) -> Optional[physics_3d.Ball]:
        best = None
        best_distance = 999.0
        for ball in self.physics.balls:
            if not ball.free or ball.kind != "pollen":
                continue
            distance = (ball.entity.position - self.robot.position).length()
            if distance < best_distance:
                best = ball
                best_distance = distance
        return best


# ---------------------------------------------------------------------------
# interactive robot builder
# ---------------------------------------------------------------------------
class RobotBuilder:
    """Live turntable preview + preset persistence for the robot config."""

    def __init__(self, sim):
        self.sim = sim
        self.open = False
        self.angle = 25.0
        self.presets: dict[str, dict] = {}
        pad = config.field_to_world(72.0, 116.0, 0.0)
        self.preview = Robot3D(sim.robot.config, sim.robot.alliance, None,
                              (72.0, 116.0, 0.0), 0.0, label_text="PREVIEW",
                              player=False, field_ref=sim.field)
        self.preview.root.position = Vec3(*pad)
        self.preview.root.enabled = False
        self.preview.arc.visible = False
        self.pad = Entity(model=PAD_MESH, scale=(30, 0.5, 30),
                          position=(pad[0], 0.25, pad[2]),
                          color=color.rgba(0.12, 0.14, 0.18, 1), enabled=False)
        self.labels: list[Text] = []
        self.load_presets()

    # -- view state --------------------------------------------------------
    def enter(self) -> None:
        self.open = True
        self.preview.root.enabled = True
        self.pad.enabled = True
        self.sim.robot.root.enabled = False
        self.preview.arc.visible = True

    def leave(self) -> None:
        self.open = False
        self.preview.root.enabled = False
        self.pad.enabled = False
        self.preview.arc.visible = False
        self.sim.robot.root.enabled = True

    def update(self, dt: float) -> None:
        if not self.open:
            return
        self.angle = (self.angle + 26.0 * dt) % 360.0
        self.preview.root.rotation_y = self.angle
        self.preview.update(dt, Controls())
        self.preview.arc.show(self.preview.muzzle_world(),
                              self.preview.launch_vector(), self.preview.alliance)

    # -- editing -----------------------------------------------------------
    def adjust(self, field_name: str, delta: float) -> None:
        robot_config = self.sim.robot.config
        if field_name == "drivetrain":
            index = config.DRIVETRAINS.index(robot_config.drivetrain)
            robot_config.drivetrain = config.DRIVETRAINS[(index + (1 if delta > 0 else -1)) %
                                                         len(config.DRIVETRAINS)]
        else:
            setattr(robot_config, field_name, getattr(robot_config, field_name) + delta)
        robot_config.clamp()
        self.apply()

    def apply(self) -> None:
        self.sim.robot.set_config(self.sim.robot.config)
        self.preview.set_config(self.sim.robot.config)
        self.sim.hud.toast("Config applied - width %.0f\" length %.0f\" %s" % (
            self.sim.robot.config.width, self.sim.robot.config.length,
            self.sim.robot.config.drivetrain.upper()), config.HIVE_UP_COLOR)

    def save_preset(self) -> str:
        name = self.sim.robot.config.name or "custom"
        self.presets[name] = self.sim.robot.config.to_dict()
        try:
            os.makedirs(os.path.dirname(config.ROBOTS_JSON), exist_ok=True)
            with open(config.ROBOTS_JSON, "w", encoding="utf-8") as handle:
                json.dump(self.presets, handle, indent=2)
        except OSError as error:
            return f"SAVE FAILED: {error}"
        return f"Preset '{name}' saved to robots.json"

    def load_presets(self) -> None:
        if not os.path.exists(config.ROBOTS_JSON):
            return
        try:
            with open(config.ROBOTS_JSON, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                self.presets = {str(k): v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, json.JSONDecodeError):
            self.presets = {}

    def load_preset(self, name: Optional[str] = None) -> str:
        if not self.presets:
            return "No presets saved yet (press S in the builder)"
        if name is None:
            name = next(iter(self.presets))
        if name not in self.presets:
            name = next(iter(self.presets))
        self.sim.robot.config = config.RobotConfig.from_dict(self.presets[name])
        self.apply()
        return f"Loaded preset '{name}'"
