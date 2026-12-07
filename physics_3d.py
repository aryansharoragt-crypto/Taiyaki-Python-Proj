"""True rigid-body physics for the BIOBUZZ field (Panda3D Bullet backend).

The simulator uses a real Bullet world with a 1/240 s fixed sub-step.  Balls
are genuine rigid bodies (spheres) with restitution 0.62 and foam friction
0.28; the seesaw cells, the hive and the robot chassis are Bullet colliders,
so missed shots bounce off real geometry instead of being faked.

Units are inches / seconds throughout, so gravity is 386.09 in/s^2.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, Optional, Sequence, Tuple

from panda3d.bullet import (
    BulletBoxShape,
    BulletCylinderShape,
    BulletPlaneShape,
    BulletRigidBodyNode,
    BulletSphereShape,
    BulletWorld,
)
from panda3d.core import NodePath, Point3, TransformState, Vec3

import config
from ursina import Entity, color, scene

_UP = Vec3(0, 1, 0)


# ---------------------------------------------------------------------------
# ballistic helpers
# ---------------------------------------------------------------------------
def launch_velocity(heading_deg: float, pitch_deg: float, speed: float) -> Vec3:
    """Velocity vector for a barrel at ``heading`` / ``pitch`` (Ursina axes)."""
    heading = math.radians(heading_deg)
    pitch = math.radians(pitch_deg)
    horizontal = math.cos(pitch) * speed
    return Vec3(
        math.sin(heading) * horizontal,
        math.sin(pitch) * speed,
        math.cos(heading) * horizontal,
    )


def trajectory_points(start, velocity, count: int = 34, dt: float = 0.045) -> list[Vec3]:
    """Analytic parabola used for the live 3D aiming arc."""
    points: list[Vec3] = []
    gravity = config.GRAVITY
    for i in range(count):
        t = i * dt
        points.append(
            Vec3(
                start[0] + velocity[0] * t,
                start[1] + velocity[1] * t - 0.5 * gravity * t * t,
                start[2] + velocity[2] * t,
            )
        )
    return points


def time_to_height(start_y: float, vy: float, y: float) -> Optional[float]:
    """Smallest positive time for the ball to reach height ``y``."""
    a = -0.5 * config.GRAVITY
    b = vy
    c = start_y - y
    disc = b * b - 4 * a * c
    if disc < 0:
        return None
    root = math.sqrt(disc)
    candidates = [t for t in ((-b - root) / (2 * a), (-b + root) / (2 * a)) if t > 0]
    return min(candidates) if candidates else None


# ---------------------------------------------------------------------------
# bodies
# ---------------------------------------------------------------------------
class KinematicBody:
    """A collider whose transform is driven by gameplay code (robot, cells)."""

    def __init__(self, world: BulletWorld, size, name: str = "kinematic",
                 friction: float = config.TILE_FRICTION,
                 restitution: float = 0.25, visible: bool = False):
        self.world = world
        self.size = size
        self.node = BulletRigidBodyNode(name)
        self.node.setMass(0.0)
        self.node.setKinematic(True)
        self.node.addShape(BulletBoxShape(Vec3(size[0] * 0.5, size[1] * 0.5, size[2] * 0.5)))
        self.node.setFriction(friction)
        self.node.setRestitution(restitution)
        self.node.setDeactivationEnabled(False)
        self.np: NodePath = scene.attachNewNode(self.node)
        self.node.setPythonTag("kind", "kinematic")
        world.attachRigidBody(self.node)
        if visible:
            # debug visualisation of the collider (off by default)
            Entity(model="wireframe_cube", parent=scene, scale=size,
                   position=(0, 0, 0), color=color.rgba(0, 255, 255, 90))

    def set_pose(self, position, hpr=(0.0, 0.0, 0.0)) -> None:
        self.np.setPos(Vec3(*position))
        self.np.setHpr(Vec3(*hpr))
        self.node.setTransform(TransformState.makePosHpr(Vec3(*position), Vec3(*hpr)))

    def destroy(self) -> None:
        try:
            self.world.removeRigidBody(self.node)
        except Exception:
            pass
        self.np.removeNode()


@dataclass
class Ball:
    """A live pollen / nectar sphere (rigid body + visual)."""

    kind: str                       # 'pollen' | 'nectar'
    radius: float
    mass: float
    node: BulletRigidBodyNode
    np: NodePath
    entity: Entity
    owner: str = "field"            # 'field' | 'flower' | 'garden' | 'robot' | 'tray'
    free: bool = True
    captured_by: object = None
    garden_scored: bool = False
    hive_scored: bool = False
    last_bounce: float = 0.0

    @property
    def position(self) -> Vec3:
        return self.entity.position

    def sync_visual(self) -> None:
        if self.free:
            self.entity.position = self.np.getPos()
            self.entity.rotation = self.np.getHpr()

    def park(self, world_pos) -> None:
        """Freeze the visual inside a cell / hopper (physics body detached)."""
        self.entity.position = Vec3(*world_pos)


class Physics3D:
    """Wrapper around a Bullet world tuned for 1:1 inch-scale FTC physics."""

    def __init__(self) -> None:
        self.world = BulletWorld()
        self.world.setGravity(Vec3(0, -config.GRAVITY, 0))
        try:
            self.world.setSubsteps(2)
        except Exception:      # older Panda builds
            pass
        self.accumulator = 0.0
        self.balls: list[Ball] = []
        self.statics: list[NodePath] = []
        self.kinematics: list[KinematicBody] = []
        self.time = 0.0
        self._material = None
        self._ground_body = None
        self._build_ground()

    # -- construction ------------------------------------------------------
    def _build_ground(self) -> None:
        body = BulletRigidBodyNode("field_ground")
        body.setMass(0.0)
        body.addShape(BulletPlaneShape(Vec3(0, 1, 0), 0))
        body.setFriction(config.TILE_FRICTION)
        body.setRestitution(config.BALL_RESTITUTION)
        body.setPythonTag("kind", "ground")
        self._ground_body = body
        self.world.attachRigidBody(body)

    def add_static_box(self, center, size, name: str = "static",
                       friction: float = config.TILE_FRICTION,
                       restitution: float = config.BALL_RESTITUTION,
                       quat=None) -> NodePath:
        """Axis-aligned unless ``quat`` is given (used for the angled A-frame legs)."""
        body = BulletRigidBodyNode(name)
        body.setMass(0.0)
        body.addShape(BulletBoxShape(Vec3(size[0] * 0.5, size[1] * 0.5, size[2] * 0.5)))
        body.setFriction(friction)
        body.setRestitution(restitution)
        body.setPythonTag("kind", "static")
        np = scene.attachNewNode(body)
        np.setPos(Vec3(*center))
        if quat is not None:
            np.setQuat(quat)
            body.setTransform(TransformState.makePosHpr(Vec3(*center), quat.getHpr()))
        self.world.attachRigidBody(body)
        self.statics.append(np)
        return np

    def add_static_cylinder(self, center, radius: float, height: float,
                            name: str = "cylinder",
                            friction: float = 0.4,
                            restitution: float = 0.3) -> NodePath:
        """True cylindrical collider (flowers, posts) - no boxy corner snags."""
        body = BulletRigidBodyNode(name)
        body.setMass(0.0)
        body.addShape(BulletCylinderShape(radius, height))
        body.setFriction(friction)
        body.setRestitution(restitution)
        body.setPythonTag("kind", "static")
        np = scene.attachNewNode(body)
        np.setPos(Vec3(*center))
        self.world.attachRigidBody(body)
        self.statics.append(np)
        return np

    def add_kinematic_box(self, size, name: str = "kinematic",
                          restitution: float = 0.25,
                          friction: float = 0.4) -> KinematicBody:
        body = KinematicBody(self.world, size, name=name,
                             friction=friction, restitution=restitution)
        self.kinematics.append(body)
        return body

    # -- balls -------------------------------------------------------------
    def spawn_ball(self, kind: str, position, velocity=None,
                   owner: str = "field", color_override=None) -> Ball:
        radius = config.POLLEN_RADIUS if kind == "pollen" else config.NECTAR_RADIUS
        base_color = config.POLLEN_COLOR if kind == "pollen" else config.NECTAR_COLOR
        shape = BulletSphereShape(radius)
        node = BulletRigidBodyNode(f"ball_{kind}")
        node.setMass(config.BALL_MASS)
        node.addShape(shape)
        node.setRestitution(config.BALL_RESTITUTION)
        node.setFriction(config.BALL_FRICTION)
        node.setLinearDamping(config.BALL_LINEAR_DAMPING)
        node.setAngularDamping(config.BALL_ANGULAR_DAMPING)
        node.setCcdMotionThreshold(radius * 0.4)
        node.setCcdSweptSphereRadius(radius * 0.85)
        node.setPythonTag("kind", "ball")
        np = scene.attachNewNode(node)
        np.setPos(Vec3(*position))
        self.world.attachRigidBody(node)

        entity = Entity(
            model="sphere",
            color=color.hex(color_override or base_color),
            scale=radius * 2.0,
            position=Vec3(*position),
        )
        ball = Ball(kind=kind, radius=radius, mass=config.BALL_MASS,
                    node=node, np=np, entity=entity, owner=owner)
        self.balls.append(ball)
        if velocity is not None:
            self.set_velocity(ball, velocity)
        return ball

    def set_velocity(self, ball: Ball, velocity) -> None:
        v = Vec3(*velocity)
        speed = v.length()
        if speed > config.MAX_BALL_SPEED:
            v *= config.MAX_BALL_SPEED / speed
        ball.node.setLinearVelocity(v)
        ball.node.setAngularVelocity(Vec3(0, 0, 0))
        ball.node.setActive(True)

    def capture(self, ball: Ball, holder: object, local_position) -> None:
        """Remove a ball from the simulation and park it inside a cell."""
        if ball.free:
            self.world.removeRigidBody(ball.node)
            ball.free = False
        ball.captured_by = holder
        ball.capture_local = Vec3(*local_position)
        ball.entity.parent = scene
        self.place_captured(ball, local_position)

    def place_captured(self, ball: Ball, local_position) -> None:
        holder = ball.captured_by
        if holder is None:
            return
        root = getattr(holder, "root", holder)
        ball.park(root.getMat(scene).xformPoint(Vec3(*local_position)))

    def release(self, ball: Ball, position, velocity) -> None:
        """Put a captured ball back into the Bullet world (used when tipping)."""
        was_captured = not ball.free
        ball.captured_by = None
        ball.free = True
        ball.np.setPos(Vec3(*position))
        ball.np.setHpr(Vec3(0, 0, 0))
        if was_captured:
            self.world.attachRigidBody(ball.node)
        ball.entity.parent = scene
        self.set_velocity(ball, velocity)

    def despawn(self, ball: Ball) -> None:
        try:
            self.world.removeRigidBody(ball.node)
        except Exception:
            pass
        ball.np.removeNode()
        if ball.entity:
            from ursina import destroy
            destroy(ball.entity)
        if ball in self.balls:
            self.balls.remove(ball)

    # -- simulation --------------------------------------------------------
    def step(self, dt: float) -> None:
        """Advance the Bullet world with a fixed 240 Hz sub-step."""
        dt = min(max(dt, 0.0), 0.12)
        self.accumulator += dt
        self.time += dt
        steps = 0
        while self.accumulator >= config.PHYSICS_DT and steps < config.MAX_SUBSTEPS:
            self.world.doPhysics(config.PHYSICS_DT)
            self.accumulator -= config.PHYSICS_DT
            steps += 1
        if steps >= config.MAX_SUBSTEPS:
            self.accumulator = 0.0

        for ball in self.balls:
            if ball.free:
                pos = ball.np.getPos()
                if pos.y < -25.0 or abs(pos.x) > 260 or abs(pos.z) > 260:
                    # safety net: never lose a scored ball off the world
                    ball.np.setPos(Vec3(0, 20, 0))
                    ball.node.setLinearVelocity(Vec3(0, 0, 0))
                ball.sync_visual()

    def free_balls(self) -> Iterable[Ball]:
        return (b for b in self.balls if b.free)

    def count(self, kind: Optional[str] = None, free_only: bool = False) -> int:
        return sum(1 for b in self.balls
                   if (kind is None or b.kind == kind) and (not free_only or b.free))

    def balls_near(self, point, radius: float, kinds: Sequence[str] = ("pollen", "nectar")) -> list[Ball]:
        point = Vec3(*point)
        found = []
        for ball in self.balls:
            if not ball.free or ball.kind not in kinds:
                continue
            if (ball.entity.position - point).length() <= radius:
                found.append(ball)
        return found
