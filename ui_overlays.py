"""Camera-space overlays: match HUD, builder panel and OnBot Java editor.

Everything here is plain Ursina ``camera.ui`` geometry so it stays crisp at
any resolution and never interferes with the 3D scene.
"""

from __future__ import annotations

from typing import Optional

from panda3d.core import TransparencyAttrib
from ursina import Entity, Text, camera, color, destroy
from ursina.shaders import unlit_shader

import config
from onbot_java import JavaBuffer


def _rgb(hex_value: str, alpha: float = 1.0):
    red, green, blue = config.hex_rgb(hex_value)
    return color.rgba(red, green, blue, alpha)


def panel(x: float, y: float, width: float, height: float,
          tint: str = config.HUD_BG, alpha: float = 0.78) -> Entity:
    entity = Entity(parent=camera.ui, model="quad", scale=(width, height),
                    position=(x, y), color=_rgb(tint, alpha), shader=unlit_shader)
    try:
        entity.setTransparency(TransparencyAttrib.M_alpha)
    except Exception:
        pass
    return entity


def mono_text(text: str, position, scale: float = 0.9,
              tint: str = config.HUD_TEXT, origin=(-0.5, 0.5),
              alpha: float = 1.0) -> Text:
    return Text(text=text, parent=camera.ui, position=position,
                origin=origin, scale=scale, font="VeraMono.ttf",
                color=_rgb(tint, alpha))


class HUD:
    """Score, timers, toasts, control hints and the aim read-out."""

    def __init__(self):
        self.visible = True
        self.help_visible = True
        self.banner_timer = 0.0
        self.toasts: list[dict] = []
        self._cache: dict[str, str] = {}

        self.root = Entity(parent=camera.ui)
        self.blue_panel = panel(-0.385, 0.375, 0.215, 0.205, config.BLUE_DARK, 0.85)
        self.red_panel = panel(0.385, 0.375, 0.215, 0.205, config.RED_DARK, 0.85)
        self.mode_panel = panel(0.0, 0.452, 0.34, 0.085, config.HUD_BG, 0.85)
        self.status_panel = panel(-0.335, -0.425, 0.32, 0.135, config.HUD_BG, 0.78)
        self.readout_panel = panel(0.0, -0.425, 0.30, 0.135, config.HUD_BG, 0.78)
        self.right_panel = panel(0.335, -0.425, 0.32, 0.135, config.HUD_BG, 0.78)
        self.help_panel = panel(-0.5, 0.0, 0.30, 0.62, "#05080c", 0.90)
        self.help_panel.x = -0.35
        self.banner_panel = panel(0.0, 0.17, 0.62, 0.10, "#05080c", 0.86)
        self.banner_panel.enabled = False

        self.blue_text = mono_text("", (-0.48, 0.465), 0.86)
        self.red_text = mono_text("", (0.275, 0.465), 0.86)
        self.mode_text = mono_text("", (0.0, 0.485), 1.05,
                                   origin=(0, 0.5), tint="#ffffff")
        self.status_text = mono_text("", (-0.49, -0.365), 0.78, tint="#c9d4e3")
        self.readout_text = mono_text("", (-0.145, -0.365), 0.78,
                                      origin=(0, 0.5), tint="#e9eef5")
        self.right_text = mono_text("", (0.18, -0.365), 0.74, tint="#9fb3c8")
        self.help_text = mono_text("", (-0.49, 0.295), 0.72, tint="#d7e3f2")
        self.banner_text = mono_text("", (0.0, 0.19), 1.55, origin=(0, 0.5),
                                     tint="#ffffff")
        self.banner_text.enabled = False

        # crosshair + aim marker
        self.crosshair = Entity(parent=camera.ui, model="quad", scale=(0.012, 0.0018),
                                color=_rgb("#ffffff", 0.8), shader=unlit_shader)
        self.crosshair.y = 0.0
        Entity(parent=camera.ui, model="quad", scale=(0.0018, 0.012),
               color=_rgb("#ffffff", 0.8), shader=unlit_shader)
        self.aim_marker = Text(text="^", parent=camera.ui, origin=(0, 0),
                               scale=1.4, color=_rgb(config.HIVE_UP_COLOR),
                               position=(0, 0.02))
        self.help_text.text = self._help_body()

        self.toast_texts = [
            mono_text("", (0.0, -0.30 + i * 0.028), 0.74, origin=(0, 0.5))
            for i in range(4)
        ]
        for text in self.toast_texts:
            text.enabled = False

        self.set_visible(True)

    # ------------------------------------------------------------------
    def _help_body(self) -> str:
        return (
            "BIOBUZZ 3D  -  CONTROLS\n"
            "--------------------------------\n"
            "W / S      drive fwd / back\n"
            "A / D      turn chassis\n"
            "Q / E      strafe (mecanum/swerve)\n"
            "SHIFT      boost\n"
            "SPACE      fire flywheel\n"
            "Z / X      hood pitch down / up\n"
            "R          intake on / off\n"
            "F          extract pollen from flower\n"
            "H          feed nectar from HP tray\n"
            "P          request park (free play)\n"
            "--------------------------------\n"
            "C          camera: driver/orbit/robot\n"
            "V          first person (robot POV)\n"
            "RIGHT DRAG look around / pitch\n"
            "I / K      pitch up / down (arrows too)\n"
            "WHEEL      zoom (driver FOV / orbit)\n"
            "R          recenter POV (or intake)\n"
            "M          game mode\n"
            "T          switch alliance\n"
            "B          robot builder\n"
            "G          match setup / spawns\n"
            "O          OnBot Java editor\n"
            "J          run Java auto\n"
            "F1         hide this help\n"
            "F2         toggle trajectory arc\n"
            "ESC        release mouse / close panel\n"
        )

    def set_visible(self, value: bool) -> None:
        self.visible = value
        for entity in (self.blue_panel, self.red_panel, self.mode_panel,
                       self.status_panel, self.readout_panel, self.right_panel,
                       self.blue_text, self.red_text, self.mode_text,
                       self.status_text, self.readout_text, self.right_text,
                       self.crosshair, self.aim_marker):
            entity.enabled = value
        for text in self.toast_texts:
            if not value:
                text.enabled = False
        self.help_panel.enabled = value and self.help_visible
        self.help_text.enabled = value and self.help_visible

    def toggle_help(self) -> None:
        self.help_visible = not self.help_visible
        self.help_panel.enabled = self.help_visible and self.visible
        self.help_text.enabled = self.help_visible and self.visible

    # ------------------------------------------------------------------
    def _set(self, key: str, entity: Text, value: str) -> None:
        if self._cache.get(key) != value:
            self._cache[key] = value
            entity.text = value

    def toast(self, message: str, tint: str = config.HUD_TEXT) -> None:
        self.toasts.append({"text": message, "color": tint, "life": 4.0})
        self.toasts = self.toasts[-4:]

    def banner(self, message: str, seconds: float = 2.2,
               tint: str = "#ffffff") -> None:
        self.banner_text.text = message
        self.banner_text.color = _rgb(tint)
        self.banner_text.enabled = True
        self.banner_panel.enabled = True
        self.banner_timer = seconds

    # ------------------------------------------------------------------
    def update(self, dt: float, sim) -> None:
        snapshot = sim.snapshot()
        blue = snapshot["score"]["blue"]
        red = snapshot["score"]["red"]

        self._set("blue", self.blue_text, (
            f"BLUE  {blue['total']:>3} PTS\n"
            f"HIVE TIPS {blue['tips']}\n"
            f"GARDEN    {blue['garden']}\n"
            f"PARK      {blue['park']}"
        ))
        self._set("red", self.red_text, (
            f"RED   {red['total']:>3} PTS\n"
            f"HIVE TIPS {red['tips']}\n"
            f"GARDEN    {red['garden']}\n"
            f"PARK      {red['park']}"
        ))
        self._set("mode", self.mode_text,
                  f"{snapshot['mode']}   {snapshot['clock']}")

        self._set("status", self.status_text, (
            f"ALLIANCE  {snapshot['alliance'].upper()}   [{snapshot['camera']}]\n"
            f"DRIVE     {snapshot['drivetrain']}\n"
            f"HOPPER    {'●' * snapshot['hopper']}{'○' * max(0, snapshot['capacity'] - snapshot['hopper'])}\n"
            f"INTAKE    {'ON' if snapshot['intake'] else 'OFF'}"
        ))
        self._set("readout", self.readout_text, (
            f"FLYWHEEL {snapshot['flywheel']:.0f} in/s\n"
            f"HOOD     {snapshot['pitch']:.0f}°\n"
            f"SPEED    {snapshot['speed']:.0f} in/s\n"
            f"POSE     {snapshot['pose'][0]:.0f},{snapshot['pose'][1]:.0f}"
        ))
        self._set("right", self.right_text, self._right_body(snapshot))

        self.crosshair.enabled = self.visible and snapshot["camera"] != "driver"
        self.aim_marker.enabled = self.visible and snapshot["arc"]

        if self.banner_timer > 0.0:
            self.banner_timer -= dt
            if self.banner_timer <= 0.0:
                self.banner_panel.enabled = False
                self.banner_text.enabled = False

        # toasts
        self.toasts = [t for t in self.toasts if t["life"] > 0.0]
        for toast in self.toasts:
            toast["life"] -= dt
        for i, widget in enumerate(self.toast_texts):
            if i < len(self.toasts):
                toast = self.toasts[-1 - i]
                widget.enabled = True
                widget.text = toast["text"]
                widget.color = _rgb(toast["color"], min(1.0, toast["life"]))
            else:
                widget.enabled = False

    def _right_body(self, snapshot) -> str:
        lines = [f"MODE  {snapshot['mode_short']}"]
        if snapshot["phase"]:
            lines.append(f"PHASE {snapshot['phase']}")
        if snapshot["telemetry"]:
            lines.extend(snapshot["telemetry"].splitlines()[-3:])
        elif snapshot["java"]:
            lines.append(snapshot["java"])
        lines.append(f"FPS   {snapshot['fps']:.0f}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
class BuilderPanel:
    """Tuning panel for the live 3D robot builder."""

    def __init__(self):
        self.root = Entity(parent=camera.ui)
        self.panel = panel(0.34, 0.02, 0.30, 0.60, "#060a10", 0.92)
        self.title = mono_text("ROBOT BUILDER", (0.205, 0.29), 1.15,
                               tint=config.HIVE_UP_COLOR)
        self.body = mono_text("", (0.205, 0.245), 0.80)
        self.footer = mono_text("", (0.205, -0.235), 0.68, tint="#8fa3ba")
        self.set_visible(False)

    def set_visible(self, value: bool) -> None:
        for entity in (self.panel, self.title, self.body, self.footer):
            entity.enabled = value

    def update(self, sim) -> None:
        robot_config = sim.robot.config
        self.body.text = (
            f"PRESET   {robot_config.name}\n"
            f"\n"
            f"WIDTH     {robot_config.width:5.1f} in   [LEFT/RIGHT]\n"
            f"LENGTH    {robot_config.length:5.1f} in   [UP/DOWN]\n"
            f"DRIVETRAIN {config.DRIVETRAIN_LABEL[robot_config.drivetrain]:<8} [1/2/3]\n"
            f"  {config.DRIVETRAIN_BLURB[robot_config.drivetrain]}\n"
            f"TOP SPEED {robot_config.max_speed:5.0f} in/s  [-/+]\n"
            f"ACCEL     {robot_config.acceleration:5.0f} in/s² [SHIFT -/+]\n"
            f"FLYWHEEL  {robot_config.flywheel_velocity:5.0f} in/s  [Z/X]\n"
            f"HOOD PITCH{robot_config.launch_pitch:5.0f}°      [ , / . ]\n"
            f"HOPPER    {robot_config.hopper_capacity:5d} balls\n"
            f"\n"
            f"BALLISTIC: g = {config.GRAVITY:.2f} in/s²\n"
        )
        self.footer.text = (
            "S save preset   L load preset\n"
            "B / ESC close builder"
        )


# ---------------------------------------------------------------------------
class JavaEditorPanel:
    """Full-screen-ish OnBot Java text editor with syntax-friendly display."""

    ROWS = 26

    def __init__(self, buffer: JavaBuffer):
        self.buffer = buffer
        self.root = Entity(parent=camera.ui)
        self.panel = panel(0.0, 0.0, 0.94, 0.86, "#05080d", 0.95)
        self.title = mono_text("", (-0.45, 0.405), 0.95, tint=config.HIVE_UP_COLOR)
        self.gutter = mono_text("", (-0.445, 0.355), 0.66, tint="#5d6f85")
        self.code = mono_text("", (-0.405, 0.355), 0.66, tint="#d9e5f4")
        self.status = mono_text("", (-0.445, -0.405), 0.68, tint="#8fa3ba")
        self.cursor = Entity(parent=camera.ui, model="quad",
                             scale=(0.006, 0.022), color=_rgb("#39ff9e", 0.65),
                             shader=unlit_shader)
        self.scroll = 0
        self.set_visible(False)

    def set_visible(self, value: bool) -> None:
        for entity in (self.panel, self.title, self.gutter, self.code,
                       self.status, self.cursor):
            entity.enabled = value

    def update(self, sim) -> None:
        buffer = self.buffer
        self.title.text = f"ONBOT JAVA  -  {sim.editor_name}"
        self.scroll = max(0, min(max(0, len(buffer.lines) - self.ROWS),
                                 buffer.row - self.ROWS // 2))
        visible = buffer.lines[self.scroll:self.scroll + self.ROWS]
        gutter = []
        code = []
        for i, line in enumerate(visible):
            index = self.scroll + i
            marker = ">" if index == buffer.row else " "
            gutter.append(f"{marker}{index + 1:>4}")
            code.append(line.replace("\t", "    "))
        self.gutter.text = "\n".join(gutter)
        self.code.text = "\n".join(code) if code else " "
        row = buffer.row - self.scroll
        self.cursor.position = (-0.405 + min(0.55, buffer.column * 0.0062),
                                0.345 - row * 0.0265)
        self.cursor.enabled = True
        self.status.text = (
            f"L{buffer.row + 1}:C{buffer.column + 1}   {sim.editor_status}\n"
            "type to edit   TAB indent   CTRL+V paste   CTRL+S save   "
            "F5 load   J run   ESC close"
        )


# ---------------------------------------------------------------------------
class SetupPanel:
    """Match setup & spawn editor ([G]): robot count, roles, start poses."""

    COUNT_LABEL = {1: "SOLO", 2: "1v1", 3: "2v1", 4: "2v2 SCRIMMAGE"}

    def __init__(self):
        self.root = Entity(parent=camera.ui)
        self.panel = panel(0.33, 0.02, 0.46, 0.66, "#060a10", 0.94)
        self.title = mono_text("MATCH SETUP & SPAWNS", (0.115, 0.315), 1.05,
                               tint=config.HIVE_UP_COLOR)
        self.body = mono_text("", (0.115, 0.283), 0.62)
        self.footer = mono_text("", (0.115, -0.29), 0.56, tint="#8fa3ba")
        self.set_visible(False)

    def set_visible(self, value: bool) -> None:
        for entity in (self.panel, self.title, self.body, self.footer):
            entity.enabled = value

    def update(self, sim) -> None:
        if not sim.setup_open:
            return
        setup = sim.setup
        lines = [
            f"ACTIVE ROBOTS  {setup['count']}  ({self.COUNT_LABEL.get(setup['count'], '')})   [ / ]",
            "",
        ]
        for i, entry in enumerate(setup["robots"]):
            active = i < setup["count"] and entry["role"] != "off"
            cursor = ">" if i == setup["index"] else " "
            heading = int(round(entry["heading"])) % 360
            lines.append(
                f"{cursor}[{i + 1}] {entry['label']:<8}{'ON ' if active else 'off'} "
                f"{config.SETUP_ROLE_LABEL[entry['role']]:<18}")
            lines.append(
                f"     X {entry['x']:6.1f}   Z {entry['z']:6.1f}   HDG {heading:3d}deg")
        lines.append("")
        lines.append(f"EDIT: {sim.setup_field.upper()}   typed: {sim.setup_typed or '-'}")
        self.body.text = "\n".join(lines)
        self.footer.text = (
            "TAB field   LEFT/RIGHT adjust   digits type\n"
            "P wall preset   click the field to place/aim\n"
            "ENTER apply + restart   G / ESC close"
        )
