"""FTC BIOBUZZ 2026-2027 -- 3D CAD-scale robotics simulator.

Run:
    python main.py                 windowed (Ursina / Panda3D)
    python main.py --headless      off-screen render + screenshot (CI)
    python main.py --selftest      headless logic + physics verification

Controls are listed in game (F1) and summarised in the README.
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sys
import time

# ---------------------------------------------------------------------------
# Panda3D must be configured before Ursina creates the window.
# ---------------------------------------------------------------------------
from panda3d.core import Vec3 as PVec3
from panda3d.core import loadPrcFileData

import config

if config.HEADLESS or "--headless" in sys.argv or "--selftest" in sys.argv:
    config.HEADLESS = True
    loadPrcFileData("", "load-display p3tinydisplay\nwindow-type offscreen")
loadPrcFileData("", "\n".join((
    "audio-library-name null",
    "sync-video 0",
    "win-size 1280 720",
    "framebuffer-multisample 0",
    "notify-level-glgsg error",
    "notify-level-display error",
    "clock-mode limited",
    "clock-frame-rate 60",
)))

from ursina import (AmbientLight, DirectionalLight, Entity, Text, Ursina, Vec2,
                    Vec3, application, camera, color, destroy, held_keys,
                    mouse, scene, time as ursina_time, window)
from ursina.shaders import lit_with_shadows_shader, unlit_shader

import field_3d
import onbot_java
import physics_3d
import robot_3d
import ui_overlays
from physics_3d import Physics3D
from robot_3d import AIController, Controls, Robot3D

try:
    import pyperclip
except Exception:                       # clipboard is optional
    pyperclip = None


# ---------------------------------------------------------------------------
# camera rig
# ---------------------------------------------------------------------------
class CameraRig:
    """Four viewpoints: first-person, driver station, chase and free orbit.

    Every view supports a right-drag look (yaw + full pitch), keyboard nudges
    and a wheel action: FOV zoom for the driver station, pivot zoom for orbit.
    """

    def __init__(self, sim):
        self.sim = sim
        self.mode = "orbit"
        self.first_person = False
        # free orbit
        self.orbit_yaw = 24.0
        self.orbit_pitch = 33.0
        self.orbit_distance = 240.0
        pivot = config.ORBIT_PIVOT
        self.orbit_target = Vec3(*config.field_to_world(pivot[0], pivot[2], pivot[1]))
        # first person
        self.fp_yaw = 0.0
        self.fp_pitch = 0.0
        self.fp_fov = 78.0
        # driver station
        self.driver_yaw = 0.0
        self.driver_pitch = 0.0
        self.driver_fov = config.DRIVER_FOV
        # chase
        self.chase_yaw = 0.0
        self.chase_pitch = 0.0
        self._position = Vec3(-120, 110, -180)
        self._look = Vec3(0, 20, 0)
        camera.fov = config.ORBIT_FOV
        camera.clip_plane_near = 0.2
        camera.clip_plane_far = 3000

    # -- mode --------------------------------------------------------------
    @property
    def label(self) -> str:
        if self.mode == "robot" and self.first_person:
            return "ROBOT FIRST PERSON"
        return config.CAMERA_LABEL[self.mode]

    def cycle(self) -> str:
        modes = list(config.CAMERA_MODES)
        self.mode = modes[(modes.index(self.mode) + 1) % len(modes)]
        self.first_person = False
        return self.label

    def toggle_first_person(self) -> str:
        if self.mode != "robot":
            self.mode = "robot"
            self.first_person = True
        else:
            self.first_person = not self.first_person
        if self.first_person:
            self.fp_yaw = 0.0
            self.fp_pitch = 0.0
        return self.label

    def recenter(self) -> str:
        """Snap the active view back to looking straight ahead."""
        self.fp_yaw = 0.0
        self.fp_pitch = 0.0
        self.chase_yaw = 0.0
        self.chase_pitch = 0.0
        self.driver_yaw = 0.0
        self.driver_pitch = 0.0
        self.driver_fov = config.DRIVER_FOV
        return self.label

    # -- look --------------------------------------------------------------
    def pitch_limits(self) -> tuple:
        if self.first_person:
            return (config.FP_PITCH_MIN, config.FP_PITCH_MAX)
        if self.mode == "driver":
            return (-65.0, 65.0)
        if self.mode == "robot":
            return (-60.0, 60.0)
        return (4.0, 88.0)

    def look(self, dx: float, dy: float) -> None:
        """Right-drag look: drag right looks right, drag up looks up."""
        low, high = self.pitch_limits()
        if self.first_person:
            self.fp_yaw = (self.fp_yaw - dx * 0.22) % 360.0
            self.fp_pitch = max(low, min(high, self.fp_pitch + dy * 0.22))
        elif self.mode == "driver":
            self.driver_yaw = (self.driver_yaw - dx * 0.20) % 360.0
            self.driver_pitch = max(low, min(high, self.driver_pitch + dy * 0.18))
        elif self.mode == "robot":
            self.chase_yaw = max(-75.0, min(75.0, self.chase_yaw - dx * 0.18))
            self.chase_pitch = max(low, min(high, self.chase_pitch + dy * 0.16))
        else:
            self.orbit_yaw = (self.orbit_yaw - dx * 0.20) % 360.0
            self.orbit_pitch = max(low, min(high, self.orbit_pitch + dy * 0.16))

    def nudge(self, key: str, dt: float = 1.0 / 60.0) -> None:
        step = dt * 70.0
        if key in ("up arrow", "i"):
            self.look(0.0, step)
        elif key in ("down arrow", "k"):
            self.look(0.0, -step)
        elif key == "left arrow":
            self.look(step, 0.0)
        elif key == "right arrow":
            self.look(-step, 0.0)

    def pan(self, dx: float, dy: float) -> None:
        if self.mode != "orbit":
            return
        right = Vec3(math.cos(math.radians(self.orbit_yaw)), 0,
                     -math.sin(math.radians(self.orbit_yaw)))
        forward = Vec3(-math.sin(math.radians(self.orbit_yaw)), 0,
                       -math.cos(math.radians(self.orbit_yaw)))
        scale = self.orbit_distance * 0.0018
        self.orbit_target -= right * dx * scale
        self.orbit_target += forward * dy * scale
        self.orbit_target.y = max(0.0, self.orbit_target.y)

    def zoom(self, steps: float) -> None:
        """steps > 0 zooms in (wheel up)."""
        if self.mode == "driver":
            self.driver_fov = max(config.DRIVER_FOV_MIN,
                                  min(config.DRIVER_FOV_MAX, self.driver_fov - steps * 3.0))
        elif self.mode == "robot":
            return                      # chase framing is fixed
        else:
            magnitude = min(40.0, abs(steps))
            factor = (0.93 if steps > 0 else 1.075) ** magnitude
            self.orbit_distance = max(config.ORBIT_MIN,
                                      min(config.ORBIT_MAX, self.orbit_distance * factor))

    # -- targets -----------------------------------------------------------
    def _desired(self):
        sim = self.sim
        if sim.builder.open:
            pad = Vec3(0, 0, 44)          # builder turntable on the field
            position = pad + Vec3(0, 27, 58)
            return position, pad + Vec3(3, 12, 0)

        if self.mode == "driver":
            alliance = sim.player_alliance
            eye_x = config.DRIVER_EYE_X[alliance]
            position = Vec3(*config.field_to_world(eye_x, config.DRIVER_EYE_Z,
                                                   config.DRIVER_EYE_HEIGHT))
            look = Vec3(*config.field_to_world(*config.DRIVER_LOOK))
            delta = look - position
            base_yaw = math.degrees(math.atan2(delta.x, delta.z))
            base_pitch = math.degrees(math.asin(max(-1.0, min(1.0,
                                                             delta.y / max(1e-6, delta.length())))))
            yaw = math.radians(base_yaw + self.driver_yaw)
            pitch = math.radians(max(-89.0, min(89.0, base_pitch + self.driver_pitch)))
            direction = Vec3(math.sin(yaw) * math.cos(pitch), math.sin(pitch),
                             math.cos(yaw) * math.cos(pitch))
            return position, position + direction * 240.0

        if self.mode == "robot":
            robot = sim.robot
            if self.first_person:
                position = robot.position + robot.forward() * config.FP_FORWARD + \
                    Vec3(0, config.FP_EYE_HEIGHT, 0)
                yaw = math.radians(robot.yaw + self.fp_yaw)
                pitch = math.radians(self.fp_pitch)
                direction = Vec3(math.sin(yaw) * math.cos(pitch), math.sin(pitch),
                                 math.cos(yaw) * math.cos(pitch))
                return position, position + direction * 120.0
            back = math.radians(robot.yaw + 180.0 + self.chase_yaw)
            height = config.CHASE_UP + self.chase_pitch * 0.35
            position = robot.position + Vec3(math.sin(back) * config.CHASE_BACK,
                                             height,
                                             math.cos(back) * config.CHASE_BACK)
            look = robot.position + robot.forward() * 26.0 + Vec3(0, 10, 0)
            return position, look

        # orbit
        yaw = math.radians(self.orbit_yaw)
        pitch = math.radians(self.orbit_pitch)
        radius = self.orbit_distance
        offset = Vec3(math.sin(yaw) * radius * math.cos(pitch),
                      math.sin(pitch) * radius,
                      math.cos(yaw) * radius * math.cos(pitch))
        return self.orbit_target + offset, self.orbit_target

    def update(self, dt: float) -> None:
        self._handle_look(dt)
        desired_position, desired_look = self._desired()

        if self.mode == "driver":
            target_fov = self.driver_fov
        elif self.mode == "robot" and self.first_person:
            target_fov = self.fp_fov
        elif self.sim.builder.open:
            target_fov = 44.0
        else:
            target_fov = config.ORBIT_FOV
        camera.fov += (target_fov - camera.fov) * min(1.0, dt * 8.0)

        if self.first_person and self.mode == "robot" and not self.sim.builder.open:
            self._position = desired_position
            self._look = desired_look
        else:
            blend = min(1.0, dt * (6.0 if self.mode != "orbit" else 9.0))
            self._position = self._position + (desired_position - self._position) * blend
            self._look = self._look + (desired_look - self._look) * blend
        self._aim(self._position, self._look)

    @staticmethod
    def _aim(position, target) -> None:
        """Place the camera and orient it without introducing roll."""
        camera.position = position
        delta = Vec3(target) - Vec3(position)
        if delta.length() < 0.0001:
            return
        delta = delta.normalized()
        heading = math.degrees(math.atan2(delta.x, delta.z))
        pitch = -math.degrees(math.asin(max(-1.0, min(1.0, delta.y))))
        camera.rotation = (pitch, heading, 0)

    @staticmethod
    def _held(key: str) -> bool:
        return key in held_keys and bool(held_keys[key])

    def _handle_look(self, dt: float) -> None:
        velocity = mouse.velocity
        if velocity is not None and (abs(velocity[0]) > 0.01 or abs(velocity[1]) > 0.01):
            if self._held("right mouse"):
                self.look(velocity[0], velocity[1])
            elif self._held("middle mouse") or (self._held("left mouse") and self._held("shift")):
                self.pan(velocity[0], velocity[1])
        for key in ("left arrow", "right arrow", "up arrow", "down arrow", "i", "k"):
            if self._held(key):
                self.nudge(key, dt)


# ---------------------------------------------------------------------------
# simulation
# ---------------------------------------------------------------------------
class Simulation:
    def __init__(self, app: Ursina):
        self.app = app
        self.physics = Physics3D()
        self.field = field_3d.Field3D(self.physics)
        self.robots: list[Robot3D] = []
        self.ai: list[AIController] = []
        self.score = {alliance: {"hive": 0, "garden": 0, "park": 0, "leave": 0}
                      for alliance in ("blue", "red")}
        self.player_alliance = "blue"
        self.mode = "free_play"
        self.phase = "practice"
        self.phase_timer = 0.0
        self.match_running = False
        self.intake_cooldown = 0.0
        self.hp_tray = {a: len(self.field.trays[a]) for a in ("blue", "red")}
        self.hp_cooldown = 0.0
        self.extract_cooldown = 0.0
        self.arc_enabled = True
        self.editor_open = False
        self.editor_name = "BlueHiveAuto.java"
        self.editor_status = "ready"
        self.fps = 60.0
        self.elapsed = 0.0
        self.last_shot_time = -10.0
        self.hud = ui_overlays.HUD()

        self._create_robots()
        self.setup = self._default_setup()
        self.setup_open = False
        self.setup_index = 0
        self.setup_field = "x"
        self.setup_typed = ""
        self._mouse_left = False
        self.setup_panel = ui_overlays.SetupPanel()
        self.cameras = CameraRig(self)
        self.builder = robot_3d.RobotBuilder(self)
        self.builder_panel = ui_overlays.BuilderPanel()

        onbot_java.ensure_sample_opmodes()
        sample = onbot_java.list_opmodes()
        self.opmode_files = sample
        self.opmode_index = 0
        source = onbot_java.load_opmode(sample[0]) if sample else onbot_java.DEFAULT_PROGRAM
        if sample:
            self.editor_name = os.path.basename(sample[0])
        self.editor_buffer = onbot_java.JavaBuffer(source)
        self.editor_panel = ui_overlays.JavaEditorPanel(self.editor_buffer)
        self.runner = onbot_java.OpModeRunner(self)

        for hive in self.field.hives.values():
            hive.on_score = self._on_hive_score
            hive.on_dump = self._on_hive_dump

        self.hud.toast("BIOBUZZ 3D READY - press C for camera, M for mode", config.HIVE_UP_COLOR)
        self.hud.banner("FTC BIOBUZZ  2026-2027", 3.0, config.HIVE_UP_COLOR)

    # ------------------------------------------------------------------
    @property
    def robot(self) -> Robot3D:
        """The human-controlled robot (falls back to the first active one)."""
        for robot in self.robots:
            if getattr(robot, "role", "") == "human" and robot.active:
                return robot
        for robot in self.robots:
            if robot.active:
                return robot
        return self.robots[0]

    @property
    def java_robot(self):
        """The robot the OnBot Java program drives, if one is assigned."""
        for robot in self.robots:
            if getattr(robot, "role", "") == "java" and robot.active:
                return robot
        return None

    # ------------------------------------------------------------------
    def _create_robots(self) -> None:
        layouts = (
            ("blue", 0, "BLUE 1", True),
            ("blue", 1, "BLUE 2", False),
            ("red", 0, "RED 1", False),
            ("red", 1, "RED 2", False),
        )
        for alliance, index, label, is_player in layouts:
            spawn = config.ROBOT_SPAWN[alliance][index]
            robot_config = config.RobotConfig(
                name=f"{label.title()} chassis",
                drivetrain="mecanum" if is_player else random.choice(("tank", "mecanum", "swerve")),
                width=15.0, length=15.0,
            ).clamp()
            robot = Robot3D(robot_config, alliance, self.physics,
                            (spawn[0], spawn[1]), spawn[2],
                            label_text=label, player=is_player,
                            field_ref=self.field)
            robot.preload(config.POLLEN_PRELOAD_PER_ROBOT)
            self.robots.append(robot)
            if not is_player:
                self.ai.append(AIController(robot, self.field, self.physics,
                                            skill=0.62 + 0.1 * index))

    # ------------------------------------------------------------------
    # match setup & spawn editor ([G])
    # ------------------------------------------------------------------
    def _default_setup(self) -> dict:
        robots = []
        for robot in self.robots:
            x, z = config.world_to_field(robot.position)
            robots.append({
                "alliance": robot.alliance,
                "label": robot.label_text,
                "role": "human" if robot.player else "ai",
                "x": round(x, 1),
                "z": round(z, 1),
                "heading": round(robot.yaw) % 360,
            })
        return {"count": len(robots), "index": 0, "robots": robots}

    def toggle_setup(self, value=None) -> None:
        new_value = (not self.setup_open) if value is None else bool(value)
        self.setup_open = new_value
        self.setup_panel.set_visible(new_value)
        self.setup_typed = ""
        if new_value:
            self.hud.toast("MATCH SETUP: count, roles, spawns - G to close",
                           config.HIVE_UP_COLOR)

    def _setup_entry(self) -> dict:
        return self.setup["robots"][self.setup["index"]]

    def _setup_adjust(self, step: float) -> None:
        entry = self._setup_entry()
        if self.setup_field == "x":
            entry["x"] = max(2.0, min(142.0, entry["x"] + step))
        elif self.setup_field == "z":
            entry["z"] = max(2.0, min(142.0, entry["z"] + step))
        elif self.setup_field == "heading":
            entry["heading"] = (entry["heading"] + 15.0 * step) % 360.0
        elif self.setup_field == "role":
            roles = list(config.SETUP_ROLES)
            index = roles.index(entry["role"])
            entry["role"] = roles[(index + (1 if step > 0 else -1)) % len(roles)]

    def _setup_count(self, step: int) -> None:
        self.setup["count"] = int(max(config.SETUP_MIN_ROBOTS,
                                      min(config.SETUP_MAX_ROBOTS,
                                          self.setup["count"] + step)))

    def _setup_preset(self, step: int = 1) -> None:
        entry = self._setup_entry()
        presets = [p for p in config.SPAWN_PRESETS
                   if p[0].lower().startswith(entry["alliance"])] or list(config.SPAWN_PRESETS)
        current = None
        for i, preset in enumerate(presets):
            if abs(preset[1] - entry["x"]) < 0.6 and abs(preset[2] - entry["z"]) < 0.6:
                current = i
        index = 0 if current is None else (current + step) % len(presets)
        name, x, z, heading = presets[index]
        entry["x"], entry["z"], entry["heading"] = x, z, heading
        self.hud.toast(f"{entry['label']} -> {name}", config.HIVE_UP_COLOR)

    def _setup_commit_typed(self) -> None:
        text = self.setup_typed
        if not text or text in (".", "-"):
            return
        try:
            value = float(text)
        except ValueError:
            return
        entry = self._setup_entry()
        if self.setup_field == "x":
            entry["x"] = max(2.0, min(142.0, value))
        elif self.setup_field == "z":
            entry["z"] = max(2.0, min(142.0, value))
        elif self.setup_field == "heading":
            entry["heading"] = value % 360.0

    def _setup_apply(self) -> None:
        for i, robot in enumerate(self.robots):
            entry = self.setup["robots"][i]
            active = i < self.setup["count"] and entry["role"] != "off"
            robot.role = entry["role"]
            robot.set_active(active)
            if active:
                margin = 0.5 * math.hypot(robot.config.width, robot.config.length) + 1.2
                entry["x"] = max(margin, min(config.FIELD_SIZE - margin, entry["x"]))
                entry["z"] = max(margin, min(config.FIELD_SIZE - margin, entry["z"]))
                entry["heading"] = entry["heading"] % 360.0
                robot.teleport(entry["x"], entry["z"], entry["heading"])
                robot.velocity = Vec3(0, 0, 0)
                robot.angular_velocity = 0.0
        self._separate_robots()
        for alliance in ("blue", "red"):
            self.score[alliance] = {"hive": 0, "garden": 0, "park": 0, "leave": 0}
        self.field.reset_trays()
        self.hp_tray = {a: len(self.field.trays[a]) for a in ("blue", "red")}
        summary = "  ".join(
            f"{r.label_text}:{config.SETUP_ROLE_LABEL[r.role].split()[0]}"
            for r in self.robots if r.active)
        self.hud.banner(f"MATCH SETUP: {self.setup['count']} ROBOTS", 2.0,
                        config.HIVE_UP_COLOR)
        self.hud.toast(summary or "no active robots", config.FIELD_LINE)

    def _setup_pointer(self) -> None:
        """Click the 3D field to place the selected robot and aim it at the hive."""
        from ursina import mouse
        pressed = bool(getattr(mouse, "left", False))
        if pressed and not self._mouse_left:
            point = getattr(mouse, "point", None)
            if point is not None:
                x, z = config.world_to_field(point)
                if 2.0 <= x <= 142.0 and 2.0 <= z <= 142.0:
                    entry = self._setup_entry()
                    entry["x"], entry["z"] = round(x, 1), round(z, 1)
                    heading = math.degrees(math.atan2(config.HIVE_CENTER[0] - x,
                                                      config.HIVE_CENTER[1] - z))
                    entry["heading"] = (round(heading / 5.0) * 5.0) % 360.0
                    self.setup_typed = ""
                    self.hud.toast(
                        f"{entry['label']} placed at ({entry['x']:.0f}\", {entry['z']:.0f}\")",
                        config.HIVE_UP_COLOR)
        self._mouse_left = pressed

    def _setup_key(self, key: str) -> bool:
        setup = self.setup
        if key in ("g", "escape"):
            self.toggle_setup(False)
            return True
        if key == "up arrow":
            setup["index"] = (setup["index"] - 1) % len(setup["robots"])
            self.setup_typed = ""
        elif key == "down arrow":
            setup["index"] = (setup["index"] + 1) % len(setup["robots"])
            self.setup_typed = ""
        elif key == "left arrow":
            self._setup_adjust(-1.0)
        elif key == "right arrow":
            self._setup_adjust(1.0)
        elif key == "tab":
            order = ("x", "z", "heading", "role")
            self.setup_field = order[(order.index(self.setup_field) + 1) % len(order)] \
                if self.setup_field in order else "x"
            self.setup_typed = ""
        elif key in ("[", "bracketleft"):
            self._setup_count(-1)
        elif key in ("]", "bracketright"):
            self._setup_count(1)
        elif key == "p":
            self._setup_preset(1)
        elif key == "enter":
            self._setup_apply()
            self.toggle_setup(False)
        elif key == "backspace":
            self.setup_typed = self.setup_typed[:-1]
            self._setup_commit_typed()
        elif len(key) == 1 and (key.isdigit() or key == "."):
            self.setup_typed = (self.setup_typed + key)[-6:]
            self._setup_commit_typed()
        return True

    # ------------------------------------------------------------------
    # scoring & events
    # ------------------------------------------------------------------
    def total(self, alliance: str) -> int:
        return sum(self.score[alliance].values())

    def add_score(self, alliance: str, points: int, kind: str) -> None:
        if alliance not in self.score:
            return
        self.score[alliance][kind] = self.score[alliance].get(kind, 0) + points
        self.hud.toast(f"{alliance.upper()} +{points} {kind.upper()}", config.HIVE_UP_COLOR)

    def _on_hive_score(self, alliance: str, points: int) -> None:
        self.add_score(alliance, points, "hive")
        self.hud.banner(f"{alliance.upper()} HIVE TIPPED  +{points}", 1.8,
                        config.BLUE if alliance == "blue" else config.RED)

    def _on_hive_dump(self, hive, balls, cell) -> None:
        transform = cell.getMat(scene)
        for ball in balls:
            local = getattr(ball, "capture_local", Vec3(0, 3, 0))
            world = transform.xformPoint(local)
            direction = Vec3(world.x, 0, world.z)
            if direction.length() < 0.01:
                direction = Vec3(0, 0, 1)
            direction = direction.normalized()
            velocity = direction * random.uniform(14.0, 30.0) + Vec3(0, -10.0, 0)
            self.physics.release(ball, world, velocity)
            ball.owner = "field"
            ball.garden_scored = False
        self.hud.toast(f"{len(balls)} balls dumped out of the hive", config.HIVE_UP_COLOR)

    def register_shot(self, robot: Robot3D) -> None:
        self.last_shot_time = self.elapsed

    def notify_park(self, alliance: str) -> None:
        if not self.robot.parked:
            self.robot.parked = True
            self.add_score(alliance, config.TELEOP_PARK_POINTS, "park")

    # ------------------------------------------------------------------
    # modes
    # ------------------------------------------------------------------
    def cycle_mode(self) -> None:
        modes = list(config.MATCH_MODES)
        self.start_mode(modes[(modes.index(self.mode) + 1) % len(modes)])

    def start_mode(self, mode: str) -> None:
        if self.editor_open:
            self.toggle_editor(False)
        if self.builder.open:
            self.builder.leave()
            self.builder_panel.set_visible(False)
        self.mode = mode
        if mode in ("timed_match", "scrimmage"):
            self.score = {alliance: {"hive": 0, "garden": 0, "park": 0, "leave": 0}
                          for alliance in ("blue", "red")}
            self.phase = "auto"
            self.phase_timer = config.AUTO_TIME
            self.match_running = True
            for robot in self.robots:
                robot.reset()
                robot.parked = False
            self.runner.stop() if self.runner.running else None
            self.hud.banner("AUTONOMOUS  30s", 2.4, config.HIVE_UP_COLOR)
        elif mode == "onbot":
            self.phase = "sandbox"
            self.phase_timer = 0.0
            self.match_running = False
            self.hud.banner("ONBOT JAVA SANDBOX", 2.0, config.BLUE)
        else:
            self.phase = "practice"
            self.phase_timer = 0.0
            self.match_running = False
            self.hud.banner("FREE PLAY", 1.6, config.FIELD_LINE)
        self.hud.toast(f"MODE: {config.MODE_LABEL[mode]}")

    def _update_match(self, dt: float) -> None:
        if not self.match_running:
            return
        self.phase_timer -= dt
        if self.phase == "auto" and self.phase_timer <= 0:
            self._evaluate_park("AUTO")
            self.phase = "transition"
            self.phase_timer = config.TRANSITION_TIME
            self.hud.banner("AUTO COMPLETE  ->  TRANSITION", 2.5, config.FIELD_LINE)
        elif self.phase == "transition" and self.phase_timer <= 0:
            self.phase = "teleop"
            self.phase_timer = config.TELEOP_TIME
            self.hud.banner("TELEOP  2:00", 2.5, config.HIVE_UP_COLOR)
        elif self.phase == "teleop" and self.phase_timer <= 0:
            self._evaluate_park("TELEOP")
            self.phase = "complete"
            self.match_running = False
            winner = "BLUE" if self.total("blue") > self.total("red") else (
                "RED" if self.total("red") > self.total("blue") else "TIE")
            self.hud.banner(f"MATCH COMPLETE  -  {winner}", 5.0, config.HIVE_UP_COLOR)

    def _evaluate_park(self, phase: str) -> None:
        points = config.AUTO_PARK_POINTS if phase == "AUTO" else config.TELEOP_PARK_POINTS
        for robot in self.robots:
            if phase == "AUTO" and robot.active:
                travelled = (robot.position - robot.spawn_position).length()
                if travelled >= config.AUTO_LEAVE_DISTANCE:
                    self.score[robot.alliance]["leave"] += config.AUTO_LEAVE_POINTS
                    self.hud.toast(f"{robot.label_text} auto leave +{config.AUTO_LEAVE_POINTS}",
                                   config.FIELD_LINE)
            zone = self.field.loading_zone_for_point(robot.position)
            if zone == robot.alliance:
                robot.parked = True
                self.score[robot.alliance]["park"] += points
                self.hud.toast(f"{robot.label_text} parked ({phase}) +{points}",
                               config.HIVE_UP_COLOR)

    # ------------------------------------------------------------------
    # player actions
    # ------------------------------------------------------------------
    def toggle_alliance(self) -> None:
        self.set_alliance("red" if self.player_alliance == "blue" else "blue")

    def set_alliance(self, alliance: str) -> None:
        if alliance not in ("blue", "red"):
            return
        self.player_alliance = alliance
        robot = self.robot
        robot.set_alliance(alliance)
        spawn = config.ROBOT_SPAWN[alliance][0]
        robot.spawn_position = Vec3(*config.field_to_world(spawn[0], spawn[1], 0))
        robot.spawn_heading = spawn[2]
        robot.teleport(spawn[0], spawn[1], spawn[2])
        self.hud.toast(f"ALLIANCE: {alliance.upper()}", config.alliance_side_color(alliance))

    def player_controls(self) -> Controls:
        held = CameraRig._held
        controls = Controls()
        controls.forward = (1.0 if held("w") else 0.0) - (1.0 if held("s") else 0.0)
        controls.turn = (1.0 if held("d") else 0.0) - (1.0 if held("a") else 0.0)
        controls.strafe = (1.0 if held("e") else 0.0) - (1.0 if held("q") else 0.0)
        controls.boost = 1.35 if held("shift") else 1.0
        return controls

    def fire(self) -> None:
        if self.runner.running:
            return
        robot = self.robot
        if robot.shoot() is None:
            self.hud.toast("Hopper empty - press R to intake or F at a flower",
                           config.HIVE_DOWN_COLOR)
        else:
            self.register_shot(robot)
            self.hud.toast("Flywheel shot away!", config.POLLEN_COLOR)

    def toggle_intake(self) -> None:
        robot = self.robot
        robot.intake_active = not robot.intake_active
        self.hud.toast(f"INTAKE {'ON' if robot.intake_active else 'OFF'}",
                       config.HIVE_UP_COLOR if robot.intake_active else config.FIELD_LINE)

    def extract_pollen(self) -> None:
        if self.extract_cooldown > 0:
            return
        flower = self.field.nearest_flower(self.robot.position)
        if flower is None:
            self.hud.toast("No flower within reach", config.HIVE_DOWN_COLOR)
            return
        ball = flower.extract()
        if ball is None:
            self.hud.toast("That flower is empty", config.HIVE_DOWN_COLOR)
            return
        self.extract_cooldown = config.FLOWER_EXTRACT_TIME
        if self.robot.add_ball(ball):
            self.hud.toast("Pollen extracted into hopper", config.POLLEN_COLOR)
        else:
            self.hud.toast("Pollen ejected - hopper full", config.POLLEN_COLOR)

    def human_player_feed(self) -> None:
        if self.hp_cooldown > 0:
            return
        alliance = self.player_alliance
        if self.hp_tray[alliance] <= 0:
            self.hud.toast(f"No nectar left in the {alliance.upper()} tray",
                           config.HIVE_DOWN_COLOR)
            return
        if self.field.take_tray_ball(alliance) is None:
            self.hud.toast(f"No nectar left in the {alliance.upper()} tray",
                           config.HIVE_DOWN_COLOR)
            return
        self.hp_tray[alliance] = len(self.field.trays[alliance])
        self.hp_cooldown = config.HP_FEED_COOLDOWN
        self.hud.toast(f"Human player fed NECTAR ({self.hp_tray[alliance]} left)",
                       config.NECTAR_COLOR)

    def request_park(self) -> None:
        zone = self.field.loading_zone_for_point(self.robot.position)
        if zone == self.robot.alliance:
            self.notify_park(self.robot.alliance)
            self.hud.toast("PARKED +5", config.HIVE_UP_COLOR)
        else:
            self.hud.toast("Park in your Loading Zone first", config.HIVE_DOWN_COLOR)

    # ------------------------------------------------------------------
    # builder / editor
    # ------------------------------------------------------------------
    def toggle_builder(self) -> None:
        if self.builder.open:
            self.builder.leave()
            self.builder_panel.set_visible(False)
            self.hud.set_visible(True)
        else:
            if self.editor_open:
                self.toggle_editor(False)
            self.builder.enter()
            self.builder_panel.set_visible(True)
            self.hud.toast("BUILDER - arrows resize, 1/2/3 drivetrain, S saves")

    def toggle_editor(self, value: bool = None) -> None:
        if value is None:
            value = not self.editor_open
        if value and self.builder.open:
            self.toggle_builder()
        self.editor_open = value
        self.editor_panel.set_visible(value)
        self.hud.set_visible(not value)
        if value:
            self.editor_status = "editing - J runs, ESC closes"
            self.hud.toast("ONBOT JAVA EDITOR")

    def load_editor_file(self, step: int = 0) -> None:
        self.opmode_files = onbot_java.list_opmodes()
        if not self.opmode_files:
            return
        self.opmode_index = (self.opmode_index + step) % len(self.opmode_files)
        path = self.opmode_files[self.opmode_index]
        try:
            self.editor_buffer.load(path)
            self.editor_name = os.path.basename(path)
            self.editor_status = f"loaded {self.editor_name}"
        except OSError as error:
            self.editor_status = f"load failed: {error}"

    def save_editor_file(self) -> None:
        path = os.path.join(config.OPMODE_DIR, self.editor_name)
        try:
            self.editor_buffer.save(path)
            self.editor_status = f"saved {self.editor_name}"
            self.hud.toast(f"Saved {self.editor_name}", config.HIVE_UP_COLOR)
        except OSError as error:
            self.editor_status = f"save failed: {error}"

    def run_java(self) -> None:
        source = self.editor_buffer.text
        try:
            self.runner.load(source, self.editor_name)
            self.editor_status = "compiled OK"
        except onbot_java.JavaSourceError as error:
            self.editor_status = f"COMPILE ERROR: {error}"
            self.hud.toast(f"Java error: {error}", config.HIVE_DOWN_COLOR)
            return
        except Exception as error:      # compile errors from translated python
            self.editor_status = f"COMPILE ERROR: {error}"
            self.hud.toast(f"Compile error: {error}", config.HIVE_DOWN_COLOR)
            return
        if self.editor_open:
            self.toggle_editor(False)
        self.start_mode("onbot")
        target = self.java_robot
        if target is not None and hasattr(self.runner, "driver"):
            self.runner.driver.robot = target
        try:
            self.runner.start(self.player_alliance)
        except onbot_java.JavaSourceError as error:
            self.editor_status = f"RUN ERROR: {error}"
            self.hud.toast(f"Java error: {error}", config.HIVE_DOWN_COLOR)
            return
        self.hud.banner(f"RUNNING {self.editor_name}", 2.0, config.BLUE)

    # ------------------------------------------------------------------
    # frame
    # ------------------------------------------------------------------
    def tick(self, dt: float) -> None:
        dt = max(0.0, min(dt, 0.06))
        self.elapsed += dt
        self._update_match(dt)
        self.intake_cooldown = max(0.0, self.intake_cooldown - dt)
        self.hp_cooldown = max(0.0, self.hp_cooldown - dt)
        self.extract_cooldown = max(0.0, self.extract_cooldown - dt)

        if self.runner.running:
            controls = self.runner.controls()
        elif self.editor_open or self.builder.open or self.setup_open:
            controls = Controls()
        else:
            controls = self.player_controls()
        player = self.robot
        player.arc.visible = self.arc_enabled and not self.editor_open and player.active
        if player.active:
            player.update(dt, controls)
        if self.runner.running:
            self.runner.update(dt)

        ai_allowed = self.mode in ("scrimmage", "timed_match")
        for controller in self.ai:
            robot = controller.robot
            if not robot.active or robot is player:
                continue
            if robot.role == "ai" and ai_allowed:
                robot.update(dt, controller.update(dt))
            else:
                robot.update(dt, Controls())
        self._separate_robots()

        self._collect_balls()
        self.field.update(dt)
        self.physics.step(dt)
        self._hive_captures()
        self._garden_scoring()
        self.cameras.update(dt)
        self.hud.update(dt, self)
        if self.builder.open:
            self.builder.update(dt)
            self.builder_panel.update(self)
        if self.editor_open:
            self.editor_panel.update(self)
        if self.setup_open:
            self._setup_pointer()
            self.setup_panel.update(self)
        self.fps = self.fps * 0.92 + (1.0 / dt if dt > 0 else 60.0) * 0.08

    def _separate_robots(self) -> None:
        """Rigid robot-robot separation: chassis are kinematic, so two robots
        driving into each other would otherwise occupy the same space."""
        active = [robot for robot in self.robots if robot.active]
        for _pass in range(6):
            moved = False
            for i in range(len(active)):
                for j in range(i + 1, len(active)):
                    moved = self._separate_pair(active[i], active[j], i, j) or moved
            if not moved:
                break

    @staticmethod
    def _separate_pair(a, b, i: int = 0, j: int = 1) -> bool:
        ra = 0.5 * math.hypot(a.config.width, a.config.length) * 0.92
        rb = 0.5 * math.hypot(b.config.width, b.config.length) * 0.92
        dx = b.position.x - a.position.x
        dz = b.position.z - a.position.z
        distance = math.hypot(dx, dz)
        minimum = ra + rb
        if distance >= minimum - 1e-4:
            return False
        if distance < 1e-4:
            angle = (i * 2 + j) * 1.7
            dx, dz, distance = math.cos(angle), math.sin(angle), 1.0
        nx, nz = dx / distance, dz / distance
        push = (minimum - distance) * 0.5
        a.position.x -= nx * push
        a.position.z -= nz * push
        b.position.x += nx * push
        b.position.z += nz * push
        closing = (b.velocity.x - a.velocity.x) * nx + \
                  (b.velocity.z - a.velocity.z) * nz
        if closing < 0.0:
            correction = closing * 0.5
            a.velocity.x += nx * correction
            a.velocity.z += nz * correction
            b.velocity.x -= nx * correction
            b.velocity.z -= nz * correction
        for robot in (a, b):
            robot.root.position = Vec3(robot.position.x, 0, robot.position.z)
            robot._sync_collider()
        return True

    def _collect_balls(self) -> None:
        if self.intake_cooldown > 0:
            return
        for robot in self.robots:
            if not robot.intake_active or len(robot.hopper) >= robot.config.hopper_capacity:
                continue
            origin = robot.intake_pose()
            for ball in self.physics.balls:
                if not ball.free:
                    continue
                if (ball.entity.position - origin).length() <= config.ROBOT_INTAKE_RANGE * 0.8:
                    if robot.add_ball(ball):
                        ball.owner = "robot"
                        self.intake_cooldown = 0.14
                        if robot is self.robot:
                            self.hud.toast(f"Intook {ball.kind}", config.POLLEN_COLOR)
                    break

    def _hive_captures(self) -> None:
        for ball in self.physics.balls:
            if not ball.free or ball.entity.position.y < 16.0:
                continue
            for hive in self.field.hives.values():
                if hive.tipping:
                    continue
                if hive.capture_test(ball.entity.position):
                    hive.add_ball(ball)
                    self.hud.toast(f"{ball.kind.upper()} into {hive.alliance.upper()} hive",
                                   config.HIVE_UP_COLOR)
                    break

    def _garden_scoring(self) -> None:
        # A ball scores a garden point once per ball; it never re-arms, so a
        # ball resting on the tape line cannot farm points.
        for ball in self.physics.balls:
            if not ball.free or ball.garden_scored:
                continue
            zone = self.field.garden_for_point(ball.entity.position)
            if zone:
                ball.garden_scored = True
                self.score[zone]["garden"] += config.GARDEN_POINTS
                self.hud.toast(f"GARDEN {zone.upper()} +1", config.alliance_side_color(zone))

    # ------------------------------------------------------------------
    # input
    # ------------------------------------------------------------------
    def on_input(self, key: str) -> None:
        if key.endswith(" up"):
            return
        if self.setup_open:
            self._setup_key(key)
            return
        if self.editor_open:
            self._editor_key(key)
            return
        if self.builder.open:
            if self._builder_key(key):
                return

        if key == "escape":
            if self.builder.open:
                self.toggle_builder()
            return
        if key == "f1":
            self.hud.toggle_help()
        elif key == "f2":
            self.arc_enabled = not self.arc_enabled
            self.hud.toast(f"Trajectory arc {'ON' if self.arc_enabled else 'OFF'}")
        elif key == "f5":
            self.load_editor_file(1)
        elif key == "c":
            self.hud.toast(self.cameras.cycle(), config.HIVE_UP_COLOR)
        elif key == "v":
            self.hud.toast(self.cameras.toggle_first_person(), config.HIVE_UP_COLOR)
        elif key == "m":
            self.cycle_mode()
        elif key == "b":
            self.toggle_builder()
        elif key == "o":
            self.toggle_editor()
        elif key == "j":
            self.run_java()
        elif key == "t":
            self.toggle_alliance()
        elif key == "g":
            self.toggle_setup()
        elif key == "h":
            self.human_player_feed()
        elif key == "f":
            self.extract_pollen()
        elif key == "p":
            self.request_park()
        elif key == "space":
            self.fire()
        elif key == "z":
            self.robot.config.launch_pitch = max(5.0, self.robot.config.launch_pitch - 2.0)
            self.robot.set_config(self.robot.config)
        elif key == "x":
            self.robot.config.launch_pitch = min(75.0, self.robot.config.launch_pitch + 2.0)
            self.robot.set_config(self.robot.config)
        elif key == "scroll up":
            self.cameras.zoom(1.0)
        elif key == "scroll down":
            self.cameras.zoom(-1.0)
        elif key in ("up arrow", "down arrow", "left arrow", "right arrow", "i", "k"):
            self.cameras.nudge(key)
        elif key == "r":
            if self.cameras.first_person:
                self.hud.toast("CAMERA RECENTERED", config.HIVE_UP_COLOR)
                self.cameras.recenter()
            else:
                self.toggle_intake()

    def _builder_key(self, key: str) -> bool:
        builder = self.builder
        if key in ("b", "escape"):
            self.toggle_builder()
            return True
        if key == "left arrow":
            builder.adjust("width", -0.5)
        elif key == "right arrow":
            builder.adjust("width", 0.5)
        elif key == "up arrow":
            builder.adjust("length", 0.5)
        elif key == "down arrow":
            builder.adjust("length", -0.5)
        elif key == "1":
            self.robot.config.drivetrain = "tank"
            builder.apply()
        elif key == "2":
            self.robot.config.drivetrain = "mecanum"
            builder.apply()
        elif key == "3":
            self.robot.config.drivetrain = "swerve"
            builder.apply()
        elif key in ("-", "minus", "numpad minus"):
            builder.adjust("max_speed", -5.0)
        elif key in ("+", "=", "plus", "numpad plus"):
            builder.adjust("max_speed", 5.0)
        elif key == "z":
            builder.adjust("flywheel_velocity", -10.0)
        elif key == "x":
            builder.adjust("flywheel_velocity", 10.0)
        elif key == "comma":
            builder.adjust("launch_pitch", -1.5)
        elif key == "period":
            builder.adjust("launch_pitch", 1.5)
        elif key == "s":
            self.hud.toast(builder.save_preset(), config.HIVE_UP_COLOR)
        elif key == "l":
            self.hud.toast(builder.load_preset(), config.HIVE_UP_COLOR)
        return True

    def _editor_key(self, key: str) -> None:
        buffer = self.editor_buffer
        if key == "escape":
            self.toggle_editor(False)
        elif key == "enter":
            buffer.newline()
        elif key == "backspace":
            buffer.backspace()
        elif key == "delete":
            buffer.delete()
        elif key == "tab":
            buffer.insert("    ")
        elif key == "space":
            buffer.insert(" ")
        elif key == "left arrow":
            buffer.move(0, -1)
        elif key == "right arrow":
            buffer.move(0, 1)
        elif key == "up arrow":
            buffer.move(-1)
        elif key == "down arrow":
            buffer.move(1)
        elif key == "home":
            buffer.home()
        elif key == "end":
            buffer.end()
        elif key in ("control-v", "ctrl-v"):
            if pyperclip is not None:
                buffer.paste(pyperclip.paste())
                self.editor_status = "pasted from clipboard"
            else:
                self.editor_status = "clipboard unavailable (pip install pyperclip)"
        elif key in ("control-s", "ctrl-s"):
            self.save_editor_file()
        elif key == "f5":
            self.load_editor_file(1)
        elif key == "f6":
            self.load_editor_file(-1)
        elif key.startswith("shift-") and len(key) == 7:
            buffer.insert(key[-1].upper())
        elif len(key) == 1:
            buffer.insert(key)

    # ------------------------------------------------------------------
    # HUD data
    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        robot = self.robot
        phase = ""
        clock = "FREE PLAY"
        if self.match_running:
            phase = {"auto": "AUTO", "transition": "TRANSITION",
                     "teleop": "TELEOP"}.get(self.phase, self.phase.upper())
            clock = f"{phase}  {max(0.0, self.phase_timer):5.1f}s"
        elif self.mode == "onbot":
            clock = "SANDBOX"
            phase = "ONBOT"
        elif self.phase == "complete":
            clock = "MATCH COMPLETE"
        return {
            "mode": config.MODE_LABEL[self.mode],
            "mode_short": self.mode.replace("_", " ").upper(),
            "phase": phase,
            "clock": clock,
            "alliance": self.player_alliance,
            "camera": self.cameras.label,
            "drivetrain": config.DRIVETRAIN_LABEL[robot.config.drivetrain],
            "hopper": len(robot.hopper),
            "capacity": robot.config.hopper_capacity,
            "intake": robot.intake_active,
            "flywheel": robot.config.flywheel_velocity,
            "pitch": robot.config.launch_pitch,
            "speed": Vec3(robot.velocity.x, 0, robot.velocity.z).length(),
            "pose": config.world_to_field(robot.position),
            "arc": self.arc_enabled,
            "fps": self.fps,
            "score": {
                "blue": {**self.score["blue"], "total": self.total("blue"),
                         "tips": self.field.hives["blue"].tip_count},
                "red": {**self.score["red"], "total": self.total("red"),
                        "tips": self.field.hives["red"].tip_count},
            },
            "telemetry": self.runner.telemetry_text() if self.runner.running or self.runner.finished else "",
            "java": ("JAVA RUNNING" if self.runner.running else
                     (self.runner.error or "")),
        }


# ---------------------------------------------------------------------------
# application
# ---------------------------------------------------------------------------
class BioBuzzApp:
    """Owns the Ursina application + simulation (Ursina is a singleton)."""

    def __init__(self, headless: bool = False):
        self.app = Ursina(
            title="FTC BIOBUZZ 2026-2027 - 3D Simulator",
            window_type="offscreen" if headless else "onscreen",
            development_mode=False,
            fullscreen=False,
            borderless=False,
            size=(1280, 720),
            vsync=not headless,
            show_ursina_splash=False,
            editor_ui_enabled=False,
        )
        self.headless = headless
        self.taskMgr = self.app.taskMgr
        window.color = color.hex(config.BACKGROUND_COLOR)
        window.title = "FTC BIOBUZZ 2026-2027 - 3D Simulator"
        self._setup_lighting()
        if config.USE_SHADERS:
            Entity.default_shader = lit_with_shadows_shader

        self.sim = Simulation(self)
        if config.USE_SHADERS and config.SHADOWS:
            try:
                self.sun.update_bounds(scene)
            except Exception:
                pass
        self.taskMgr.add(self._frame_task, "biobuzz_frame")

        import __main__
        self._previous_input = getattr(__main__, "input", None)
        __main__.input = self.sim.on_input
        if not headless:
            __main__.update = lambda: None    # real ticking happens in the task
        self.sim.hud.toast("C camera · M mode · B builder · O Java editor · J run Java")

    # ------------------------------------------------------------------
    def _setup_lighting(self) -> None:
        self.sun = DirectionalLight(shadows=config.SHADOWS and config.USE_SHADERS,
                                    rotation=(52, 32, 0),
                                    color=color.rgba(1.0, 0.96, 0.9, 1))
        self.sun.shadow_map_resolution = Vec2(2048, 2048)
        self.ambient = AmbientLight(color=color.rgba(0.66, 0.70, 0.78, 1))
        # arena apron so the field does not float in the void
        Entity(model="plane", scale=(900, 900), y=-1.1, color=color.hex("#070a0e"),
               shader=unlit_shader)
        Entity(model="cube", scale=(900, 0.4, 900), position=(0, -1.4, 0),
               color=color.hex("#05070a"), shader=unlit_shader)

    def _frame_task(self, task):
        if application.paused:
            return task.cont
        self.sim.tick(ursina_time.dt)
        return task.cont

    def step_headless(self, frames: int, dt: float = 1.0 / 60.0,
                      screenshot: str = None) -> None:
        for _ in range(frames):
            self.sim.tick(dt)
            self.app.step()
        if screenshot:
            os.makedirs(os.path.dirname(screenshot) or ".", exist_ok=True)
            self.app.win.getScreenshot().write(screenshot)


# ---------------------------------------------------------------------------
# self test
# ---------------------------------------------------------------------------
def run_selftest(app: BioBuzzApp) -> int:
    sim = app.sim
    results: list[tuple[str, bool, str]] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        results.append((name, bool(condition), detail))

    pollen = sim.physics.count("pollen")
    nectar = sim.physics.count("nectar")
    check("Pollen budget is exactly 40", pollen == config.POLLEN_TOTAL, f"count={pollen}")
    check("Nectar pre-staged (3+3 hives, 5+5 trays)",
          nectar == config.NECTAR_TOTAL,
          f"count={nectar}")
    check("Four robots spawned", len(sim.robots) == 4, f"{len(sim.robots)}")
    check("Every robot preloaded with 4 pollen",
          all(len(r.hopper) == config.POLLEN_PRELOAD_PER_ROBOT for r in sim.robots))

    # -- rigid body gravity / bounce ------------------------------------
    ball = sim.physics.spawn_ball("pollen", config.field_to_world(30, 30, 40))
    start_y = ball.entity.position.y
    bounced = False
    lowest = start_y
    for _ in range(180):
        sim.physics.step(1 / 60.0)
        y = ball.entity.position.y
        lowest = min(lowest, y)
        if y > lowest + 1.5:
            bounced = True
    check("Ball falls under 386.09 in/s^2 gravity", lowest < 5.0, f"low={lowest:.2f}")
    check("Ball bounces (restitution 0.62)", bounced, f"low={lowest:.2f}")

    # -- ballistic trajectory -------------------------------------------
    start = PVec3(0, 20, 0)
    velocity = physics_3d.launch_velocity(0, 40, 300)
    points = physics_3d.trajectory_points(start, velocity, 20, 0.05)
    apex = max(p.y for p in points)
    check("Parabolic arc apex above launch", apex > start.y, f"apex={apex:.1f}")
    check("Arc reaches the hive height band", 30.0 < apex, f"apex={apex:.1f}")

    # -- hive tipping ----------------------------------------------------
    hive = sim.field.hives["blue"]
    before = sim.total("blue")
    for _ in range(config.TIP_POLLEN):
        shot = sim.physics.spawn_ball("pollen", sim.robot.position)
        hive.add_ball(shot)
    for _ in range(200):
        sim.field.update(1 / 60.0)
    tipped = sim.total("blue") - before >= config.HIVE_POINTS
    check("Hive tips at 3 pollen and awards 20 pts", tipped,
          f"delta={sim.total('blue') - before}")
    check("Seesaw flips to the opposite cell", hive.up_side == "NORTH",
          f"up={hive.up_side}")

    # -- garden scoring --------------------------------------------------
    garden_ball = sim.physics.spawn_ball(
        "nectar", config.field_to_world(132.0, 143.0, 3.0))
    before_garden = sim.score["blue"]["garden"]
    sim._garden_scoring()
    check("Garden overlap scores 1 point",
          sim.score["blue"]["garden"] == before_garden + config.GARDEN_POINTS,
          f"{before_garden} -> {sim.score['blue']['garden']}")

    # -- flower extraction ----------------------------------------------
    flower = sim.field.flowers[0]
    stack_before = len(flower.stack)
    sim.robot.teleport(48.0, 10.0, 0.0)
    extracted = flower.extract()
    check("Flower pollen can be extracted", extracted is not None and
          len(flower.stack) == stack_before - 1, f"stack={len(flower.stack)}")

    # -- java transpile + run -------------------------------------------
    source = onbot_java.DEFAULT_PROGRAM
    program = onbot_java.translate_java(source)
    check("Java -> Python translation produces runOpMode",
          "def runOpMode(" in program.python_source)
    check("Java helper calls become generator commands",
          "yield from _api.driveInches(" in program.python_source)

    sim.robot.teleport(6.0, 20.0, 0.0)
    start_position = Vec3(sim.robot.position)
    sim.runner.load(source, "selftest.java")
    sim.runner.start("blue")
    for _ in range(240):
        sim.runner.update(1 / 60.0)
        controls = sim.runner.controls()
        sim.robot.update(1 / 60.0, controls)
    moved = (sim.robot.position - start_position).length()
    check("Java autonomous actually drives the 3D robot", moved > 3.0,
          f"moved={moved:.1f} in")

    # -- builder presets -------------------------------------------------
    sim.robot.config.width = 17.0
    message = sim.builder.save_preset()
    sim.robot.config.width = 14.0
    sim.builder.load_presets()
    sim.builder.load_preset(sim.robot.config.name)
    check("Builder saves/loads robots.json preset",
          abs(sim.robot.config.width - 17.0) < 0.01, message)

    # -- official field layout ------------------------------------------
    zones_ok = (
        config.LOADING_ZONES["red"] == (0.0, 11.0, 121.0, 144.0)
        and config.LOADING_ZONES["blue"] == (133.0, 144.0, 0.0, 23.0)
        and config.GARDENS["red"] == (0.0, 23.0, 0.0, 2.0)
        and config.GARDENS["blue"] == (121.0, 144.0, 142.0, 144.0))
    check("Loading zones / gardens match the official diagram", zones_ok,
          f"red load {config.LOADING_ZONES['red']} blue load {config.LOADING_ZONES['blue']}")
    flower_ok = [(p[0], p[1]) for p in config.FLOWER_POSITIONS] == [
        (4.25, 36.0), (48.0, 139.75), (96.0, 4.25), (139.75, 108.0)]
    check("Four flowers sit on the official wall positions", flower_ok,
          f"{len(config.FLOWER_POSITIONS)} flowers")
    check("Hives hang at X=58 (red) and X=86 (blue)",
          abs(config.hive_center_x("red") - 58.0) < 0.01 and
          abs(config.hive_center_x("blue") - 86.0) < 0.01,
          f"red={config.hive_center_x('red')} blue={config.hive_center_x('blue')}")
    check("Each hive starts with the cell away from its nearest flower UP",
          config.hive_start_up_side("red") == "NORTH"
          and config.hive_start_up_side("blue") == "SOUTH"
          and sim.field.hives["red"].up_side == "NORTH",
          f"red={config.hive_start_up_side('red')} blue={config.hive_start_up_side('blue')}")

    # -- A-frame is open underneath --------------------------------------
    collider_names = [np.getName() for np in sim.physics.statics]
    check("A-frame uses 4 angled legs + crossbar (no solid spine)",
          collider_names.count("hive_leg") == 4
          and "hive_crossbar" in collider_names
          and "hive_spine" not in collider_names,
          f"legs={collider_names.count('hive_leg')} crossbar={'hive_crossbar' in collider_names}")
    flower_cylinders = sum(1 for name in collider_names if name.startswith("flower_static_"))
    check("Flowers use cylindrical colliders", flower_cylinders == 4, f"{flower_cylinders}")

    sim.robot.teleport(72.0, 44.0, 0.0)
    sim.robot.velocity = Vec3(0, 0, 0)
    drive = Controls()
    drive.forward = 1.0
    for _ in range(90):
        sim.robot.update(1 / 60.0, drive)
    passthrough = config.world_to_field(sim.robot.position)[1]
    check("Robot drives through the middle of the A-frame", passthrough > 88.0,
          f"z={passthrough:.1f}")

    # -- match setup configurator ---------------------------------------
    sim.setup["count"] = 3
    sim.setup["robots"][0]["role"] = "human"
    sim.setup["robots"][1]["role"] = "off"
    sim.setup["robots"][2]["role"] = "ai"
    sim.setup["robots"][2]["x"], sim.setup["robots"][2]["z"] = 20.0, 40.0
    sim.setup["robots"][2]["heading"] = 90.0
    sim._setup_apply()
    active = [r for r in sim.robots if r.active]
    placed = config.world_to_field(sim.robots[2].position)
    check("Setup applies robot count, roles and spawn pose",
          len(active) == 2 and sim.robots[1].active is False and sim.robots[3].active is False
          and abs(placed[0] - 20.0) < 0.6 and abs(placed[1] - 40.0) < 0.6
          and abs(sim.robots[2].yaw - 90.0) < 0.6,
          f"active={len(active)} pose=({placed[0]:.1f},{placed[1]:.1f}) yaw={sim.robots[2].yaw:.0f}")
    sim.setup["count"] = 4
    for i, entry in enumerate(sim.setup["robots"]):
        entry["role"] = "human" if i == 0 else "ai"
    sim._setup_apply()
    check("Setup restore re-activates all four robots",
          all(r.active for r in sim.robots), f"{sum(1 for r in sim.robots if r.active)}")

    # -- full frame smoke test -------------------------------------------
    try:
        app.step_headless(20, screenshot=os.path.join(config.SCREENSHOT_DIR, "selftest.png"))
        frame_error = ""
    except Exception as error:      # noqa: BLE001
        frame_error = f"{type(error).__name__}: {error}"
    check("20 full frames render without exception", not frame_error, frame_error)

    print("\n=== BIOBUZZ SIMULATOR SELF-TEST ===")
    failures = 0
    for name, ok, detail in results:
        status = "PASS" if ok else "FAIL"
        if not ok:
            failures += 1
        print(f"[{status}] {name}" + (f"   ({detail})" if detail else ""))
    print(f"=== {len(results) - failures}/{len(results)} checks passed ===")
    return 1 if failures else 0


# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="FTC BIOBUZZ 3D simulator")
    parser.add_argument("--headless", action="store_true",
                        help="render off-screen (no window)")
    parser.add_argument("--selftest", action="store_true",
                        help="run the automated physics/Java/UI self-test")
    parser.add_argument("--frames", type=int, default=90,
                        help="frames to simulate in headless mode")
    parser.add_argument("--shot", default=os.path.join(config.SCREENSHOT_DIR,
                                                       "biobuzz.png"),
                        help="screenshot path for headless mode")
    parser.add_argument("--mode", default=None,
                        choices=list(config.MATCH_MODES))
    args = parser.parse_args()

    if args.selftest:
        config.USE_SHADERS = False
        config.SHADOWS = False
        app = BioBuzzApp(headless=True)
        return run_selftest(app)

    if args.headless or config.HEADLESS:
        config.USE_SHADERS = os.environ.get("BIOBUZZ_SHADERS", "0") not in ("1", "true", "True")
        config.SHADOWS = config.USE_SHADERS
        app = BioBuzzApp(headless=True)
        if args.mode:
            app.sim.start_mode(args.mode)
        app.sim.cameras.mode = "orbit"
        app.step_headless(max(1, args.frames), screenshot=args.shot)
        print(f"rendered {args.frames} frames -> {args.shot}")
        print(f"balls={len(app.sim.physics.balls)} robots={len(app.sim.robots)} "
              f"score={ {k: app.sim.total(k) for k in ('blue', 'red')} }")
        app.app.userExit()
        return 0

    app = BioBuzzApp(headless=False)
    if args.mode:
        app.sim.start_mode(args.mode)
    app.app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
