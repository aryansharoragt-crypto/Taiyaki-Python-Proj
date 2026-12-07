"""OnBot Java: paste a real FTC LinearOpMode and run it on the 3D robot.

The simulator cannot run the JVM, so this module contains a small, focused
Java -> Python transpiler for the subset of LinearOpMode code teams actually
write for autonomous: field declarations, helper methods, ``if``/``while``/
``for`` blocks, telemetry, ``DcMotor``/``Servo`` hardware calls and the
BIOBUZZ helper API (``getAlliance``, ``driveInches``, ``strafeInches``,
``turnDegrees``, ``driveToPose``, ``sleep``).

Every translated method becomes a Python *generator*: hardware commands
``yield`` a command dictionary which :class:`RobotAutoDriver` executes over
real simulated time, so a Java command such as ``driveInches(24, 0.6)``
actually drives the 3D chassis 24 inches.
"""

from __future__ import annotations

import math
import os
import re
import textwrap
from dataclasses import dataclass, field
from typing import Dict, Iterable, Optional

from ursina import scene

import config

# ---------------------------------------------------------------------------
# Java subset -> Python transpiler
# ---------------------------------------------------------------------------
MOTION_API = {
    "driveInches", "strafeInches", "turnDegrees", "driveToPose", "sleep",
    "waitForStart", "shoot", "aimAtHive", "park", "intakeOn", "intakeOff",
    "stopRobot", "waitForStartAndRun",
}
PLAIN_API = {"getAlliance", "opModeIsActive", "isStopRequested", "getRuntime",
             "log", "fmt", "isAutonomous"}
JAVA_TYPES = (
    "final", "public", "private", "protected", "static", "volatile", "transient",
    "int", "double", "float", "long", "boolean", "byte", "short", "char",
    "String", "DcMotor", "DcMotorEx", "Servo", "CRServo", "Motor", "Pose",
    "ElapsedTime", "Telemetry", "Gamepad", "IMU", "ColorSensor", "DistanceSensor",
    "LinearOpMode", "void",
)


class JavaSourceError(Exception):
    """Raised when the pasted Java cannot be understood."""


def strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"),
                    source, flags=re.S)
    source = re.sub(r"//[^\n]*", "", source)
    return source


def _scan_statements(text: str):
    """Split Java-ish text into statement / block-open / block-close events."""
    buffer: list[str] = []
    i = 0
    length = len(text)
    quote: Optional[str] = None
    parens = 0
    while i < length:
        char = text[i]
        if quote:
            buffer.append(char)
            if char == "\\" and i + 1 < length:
                buffer.append(text[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue
        if char in "\"'":
            quote = char
            buffer.append(char)
            i += 1
            continue
        if char == "(":
            parens += 1
            buffer.append(char)
            i += 1
            continue
        if char == ")":
            parens = max(0, parens - 1)
            buffer.append(char)
            i += 1
            continue
        if parens:
            buffer.append(char)
            i += 1
            continue
        if char == "{":
            statement = "".join(buffer).strip()
            if statement:
                yield ("stmt", statement)
            buffer = []
            yield ("open", "")
            i += 1
            continue
        if char == "}":
            statement = "".join(buffer).strip()
            if statement:
                yield ("stmt", statement)
            buffer = []
            yield ("close", "")
            i += 1
            continue
        if char == ";":
            statement = "".join(buffer).strip()
            if statement:
                yield ("stmt", statement)
            buffer = []
            i += 1
            continue
        buffer.append(char)
        i += 1
    tail = "".join(buffer).strip()
    if tail:
        yield ("stmt", tail)


def _convert_expression(expression: str, user_methods: Iterable[str]) -> str:
    text = expression
    # Java boolean / null literals
    text = re.sub(r"\btrue\b", "True", text)
    text = re.sub(r"\bfalse\b", "False", text)
    text = re.sub(r"\bnull\b", "None", text)
    # operators
    text = text.replace("&&", " and ").replace("||", " or ")
    text = re.sub(r"!(?!=)", " not ", text)
    # Class literals used by hardwareMap.get(DcMotor.class, "left")
    text = re.sub(r"\b([A-Z]\w*)\.class\b", r"'\1'", text)
    # casts
    text = re.sub(r"\((?:int|double|float|long|short|byte)\)\s*", "", text)
    # constructors
    text = re.sub(r"\bnew\s+Pose\s*\(", "_api.Pose(", text)
    text = re.sub(r"\bnew\s+", "", text)
    # java.lang.Math
    text = re.sub(r"\bMath\.(abs|max|min|sqrt|pow|sin|cos|toRadians|toDegrees)\s*\(",
                  lambda m: f"{'sqrt_' if m.group(1) == 'sqrt' else m.group(1)}(", text)
    # library objects
    for attribute in ("telemetry", "hardwareMap", "gamepad1", "gamepad2"):
        text = re.sub(rf"(?<![\w.]){attribute}\b", f"_api.{attribute}", text)
    text = re.sub(r"\bSystem\.out\.println\s*\(", "_api.log(", text)
    text = re.sub(r"\bString\.format\s*\(", "_api.fmt(", text)
    # BIOBUZZ helper API -------------------------------------------------
    for name in MOTION_API:
        text = re.sub(rf"(?<![\w.]){name}\s*\(", f"yield from _api.{name}(", text)
    for name in PLAIN_API:
        text = re.sub(rf"(?<![\w.]){name}\s*\(", f"_api.{name}(", text)
    for name in sorted(user_methods, key=len, reverse=True):
        text = re.sub(rf"(?<![\w.]){name}\s*\(", f"yield from {name}(", text)
    # post-increment / decrement
    text = re.sub(r"\b(\w+)\+\+", r"\1 += 1", text)
    text = re.sub(r"\b(\w+)--", r"\1 -= 1", text)
    return text.strip()


def _strip_declaration(statement: str) -> Optional[str]:
    """Turn "double x = 1" into "x = 1"; return None for a bare declaration."""
    match = re.match(r"^(?:(?:final|static|public|private|protected)\s+)*"
                     r"(?:int|double|float|long|boolean|byte|short|char|String|"
                     r"DcMotor|DcMotorEx|Servo|CRServo|Motor|Pose|ElapsedTime|"
                     r"Telemetry|Gamepad)\s+(?:\[\])?\s*(\w+)\s*(.*)$",
                     statement, re.S)
    if not match:
        return None
    name, rest = match.group(1), match.group(2).strip()
    if rest.startswith("="):
        return f"{name} {rest}".strip()
    return f"{name} = None"


def _translate_statement(statement: str, user_methods: Iterable[str],
                         indent: str) -> list[str]:
    statement = statement.strip()
    if not statement:
        return []
    if statement.startswith("@"):
        return []

    # single-statement if / while without braces
    match = re.match(r"^(if|while)\s*\((.*)\)\s+(.+)$", statement, re.S)
    if match:
        header = _convert_expression(match.group(2), user_methods)
        inner = _translate_statement(match.group(3), user_methods, indent + "    ")
        keyword = "if" if match.group(1) == "if" else "while"
        return [f"{indent}{keyword} {header}:"] + inner

    # for loops: for (int i = 0; i < 5; i++)
    match = re.match(r"^for\s*\((?:int|long|double)\s+(\w+)\s*=\s*([^;]+);\s*"
                     r"\1\s*[<]=?\s*([^;]+);\s*\1(?:\+\+|\s*\+=\s*1)\s*\)$", statement)
    if match:
        variable, start, end = match.groups()
        return [f"{indent}for {variable} in range(int({start}), int({end})):"]
    match = re.match(r"^for\s*\((?:int|long|double)\s+(\w+)\s*:\s*(.+)\)$", statement)
    if match:
        return [f"{indent}for {match.group(1)} in {match.group(2)}:"]

    if statement.startswith("return"):
        rest = statement[6:].strip()
        if not rest:
            return [f"{indent}return"]
        return [f"{indent}return {_convert_expression(rest, user_methods)}"]

    # local variable declarations
    stripped = _strip_declaration(statement)
    if stripped is not None:
        expression = stripped
        if "=" in stripped:
            name, _, rhs = stripped.partition("=")
            expression = f"{name.strip()} = {_convert_expression(rhs, user_methods)}"
        return [f"{indent}{expression}"]

    # multi declaration: int a = 1, b = 2
    expression = _convert_expression(statement, user_methods)
    return [f"{indent}{expression}"]


def _translate_block(body: str, user_methods: Iterable[str], indent: str = "    ") -> list[str]:
    """Convert one Java block (a method body) into indented Python lines."""
    lines: list[str] = []
    depth = 0
    pending: Optional[str] = None

    def pad() -> str:
        return indent + "    " * depth

    def flush(statement: str) -> None:
        nonlocal depth
        if statement.startswith(("switch", "try", "catch", "synchronized", "do")):
            raise JavaSourceError(f"Unsupported Java construct: '{statement[:24]}...'")
        lines.extend(_translate_statement(statement, user_methods, pad()))

    for kind, text in _scan_statements(body):
        if kind == "stmt":
            if pending is not None:
                flush(pending)
            pending = text
        elif kind == "open":
            header = (pending if pending is not None else text).strip()
            pending = None
            if header.startswith("if"):
                condition = re.match(r"^if\s*\((.*)\)$", header, re.S)
                if not condition:
                    raise JavaSourceError(f"Bad if header: {header[:50]}")
                lines.append(f"{pad()}if {_convert_expression(condition.group(1), user_methods)}:")
            elif header.startswith("else if"):
                condition = re.match(r"^else\s+if\s*\((.*)\)$", header, re.S)
                if not condition:
                    raise JavaSourceError(f"Bad else-if header: {header[:50]}")
                lines.append(f"{pad()}elif {_convert_expression(condition.group(1), user_methods)}:")
            elif header == "else":
                lines.append(f"{pad()}else:")
            elif header.startswith("while"):
                condition = re.match(r"^while\s*\((.*)\)$", header, re.S)
                if not condition:
                    raise JavaSourceError(f"Bad while header: {header[:50]}")
                lines.append(f"{pad()}while {_convert_expression(condition.group(1), user_methods)}:")
            elif header.startswith("for"):
                lines.extend(_translate_statement(header, user_methods, pad()))
            else:
                raise JavaSourceError(f"Unsupported block header: {header[:50]}")
            depth += 1
        else:  # close
            if pending is not None:
                flush(pending)
                pending = None
            depth = max(0, depth - 1)
    if pending is not None:
        flush(pending)
    return lines


@dataclass
class TranslatedProgram:
    class_name: str
    python_source: str
    java_source: str
    methods: list[str] = field(default_factory=list)


_METHOD_RE = re.compile(
    r"(?P<header>(?:@\w+(?:\([^)]*\))?\s*)*"
    r"(?:(?:public|private|protected|static|final|synchronized)\s+)*"
    r"(?:void|int|double|float|long|boolean|String|[A-Z]\w*(?:<[^>]+>)?)\s+"
    r"(?P<name>\w+)\s*\((?P<params>[^)]*)\)\s*(?:throws\s+[\w, ]+)?)$",
    re.S,
)


def translate_java(source: str) -> TranslatedProgram:
    """Translate a LinearOpMode class into runnable Python generators."""
    cleaned = strip_comments(source)
    class_match = re.search(r"class\s+(\w+)(?:\s+extends\s+\w+)?\s*\{", cleaned)
    if not class_match:
        raise JavaSourceError("No Java class found. Paste a class that extends LinearOpMode.")

    class_name = class_match.group(1)
    body_start = class_match.end()
    depth = 1
    index = body_start
    while index < len(cleaned) and depth:
        if cleaned[index] == "{":
            depth += 1
        elif cleaned[index] == "}":
            depth -= 1
        index += 1
    class_body = cleaned[body_start:index - 1]

    members = _split_members(class_body)
    methods: dict[str, tuple[str, str]] = {}
    fields: list[str] = []
    for header, member_body in members:
        header_clean = " ".join(line for line in header.splitlines()
                                if not line.strip().startswith("@")).strip()
        method_match = _METHOD_RE.match(header_clean)
        if method_match and member_body is not None:
            method_name = method_match.group("name")
            params = _clean_params(method_match.group("params"))
            methods[method_name] = (params, member_body)
            continue
        if member_body is None:
            # class field / constant
            declaration = header_clean.rstrip(";").strip()
            if "=" in declaration:
                stripped = _strip_declaration(declaration)
                if stripped:
                    fields.append(stripped)
            field_match = re.search(r"(\w+)\s*(?:=|;|$)", declaration)
            if field_match:
                fields.append(f"__decl__{field_match.group(1)}")

    method_names = [name for name in methods if name != "runOpMode"]
    field_names = sorted({f[len("__decl__"):] for f in fields if f.startswith("__decl__")})
    global_line = ""
    if field_names:
        global_line = "    global " + ", ".join(field_names) + "\n"

    python_lines: list[str] = ["# Auto-generated by onbot_java.translate_java", ""]
    for field_line in fields:
        if field_line.startswith("__decl__"):
            python_lines.append(f"{field_line[len('__decl__'):]} = None")
    python_lines.append("")
    for field_line in fields:
        if not field_line.startswith("__decl__"):
            name, _, rhs = field_line.partition("=")
            python_lines.append(f"{name.strip()} = {_convert_expression(rhs, method_names)}")
    python_lines.append("")

    for name, (params, method_body) in methods.items():
        python_lines.append(f"def {name}({params}):")
        python_lines.append(global_line.rstrip("\n") if global_line else "    pass")
        translated = _translate_block(method_body, method_names)
        python_lines.extend(translated)
        # every method is a generator so helper calls can `yield from`
        python_lines.append("    if False:")
        python_lines.append("        yield None")
        python_lines.append("")

    if "runOpMode" not in methods:
        raise JavaSourceError("The class has no runOpMode() method.")

    python_lines.append("def __sim_entry(_api_instance):")
    python_lines.append("    global _api")
    python_lines.append("    _api = _api_instance")
    python_lines.append("    yield from runOpMode()")
    python_lines.append("")

    return TranslatedProgram(
        class_name=class_name,
        python_source="\n".join(python_lines) + "\n",
        java_source=source,
        methods=list(methods),
    )


def _split_members(class_body: str):
    """Split a class body into (header, body-or-None) members."""
    members = []
    buffer: list[str] = []
    i = 0
    quote: Optional[str] = None
    while i < len(class_body):
        char = class_body[i]
        if quote:
            buffer.append(char)
            if char == "\\" and i + 1 < len(class_body):
                buffer.append(class_body[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue
        if char in "\"'":
            quote = char
            buffer.append(char)
            i += 1
            continue
        if char == ";":
            members.append(("".join(buffer).strip(), None))
            buffer = []
            i += 1
            continue
        if char == "{":
            header = "".join(buffer).strip()
            buffer = []
            depth = 1
            body_start = i + 1
            j = body_start
            quote2 = None
            while j < len(class_body) and depth:
                c = class_body[j]
                if quote2:
                    if c == "\\":
                        j += 2
                        continue
                    if c == quote2:
                        quote2 = None
                elif c in "\"'":
                    quote2 = c
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                j += 1
            members.append((header, class_body[body_start:j - 1]))
            i = j
            continue
        buffer.append(char)
        i += 1
    tail = "".join(buffer).strip()
    if tail:
        members.append((tail, None))
    return members


def _clean_params(params: str) -> str:
    cleaned = []
    for part in params.split(","):
        part = part.strip()
        if not part:
            continue
        tokens = part.split()
        name = tokens[-1].replace("[]", "")
        cleaned.append(name)
    return ", ".join(cleaned)


# ---------------------------------------------------------------------------
# runtime stubs handed to the translated program
# ---------------------------------------------------------------------------
class JString(str):
    def equals(self, other) -> bool:
        return str(self).upper() == str(other).upper()

    def equalsIgnoreCase(self, other) -> bool:
        return self.equals(other)

    def length(self) -> int:
        return len(self)

    def contains(self, other) -> bool:
        return str(other) in str(self)


class Telemetry:
    def __init__(self) -> None:
        self.pending: list[str] = []
        self.lines: list[str] = []

    def addData(self, key, value=None, *fmt) -> None:  # noqa: N802 (Java API)
        if value is None:
            self.pending.append(str(key))
        else:
            self.pending.append(f"{key}: {value}")

    def addLine(self, text) -> None:  # noqa: N802
        self.pending.append(str(text))

    def update(self) -> None:  # noqa: N802
        if self.pending:
            self.lines = self.pending[-8:]
            self.pending = []


class Pose:
    """Minimal FTC Pose helper for the Java sandbox."""

    def __init__(self, x=0.0, y=0.0, heading=0.0):
        self.x = float(x)
        self.y = float(y)
        self.heading = float(heading)

    def __repr__(self) -> str:
        return f"Pose({self.x:.1f}, {self.y:.1f}, {self.heading:.1f})"


class _MotorStub:
    def __init__(self, name: str, driver: "RobotAutoDriver", servo: bool = False):
        self.name = name
        self.driver = driver
        self.servo = servo
        self.power = 0.0
        self.position = 0.0

    def setPower(self, power) -> None:  # noqa: N802
        self.power = max(-1.0, min(1.0, float(power)))
        if self.servo:
            self.driver.set_servo(self.name, self.power)
        else:
            self.driver.set_motor(self.name, self.power)

    def getPower(self):  # noqa: N802
        return self.power

    def setPosition(self, position) -> None:  # noqa: N802
        self.position = float(position)
        self.driver.set_servo(self.name, self.position)

    def getPosition(self):  # noqa: N802
        return self.position

    def setDirection(self, direction) -> None:  # noqa: N802
        self.driver.set_direction(self.name, direction)

    def setMode(self, mode) -> None:  # noqa: N802
        pass

    def setZeroPowerBehavior(self, behaviour) -> None:  # noqa: N802
        pass

    def getCurrentPosition(self):  # noqa: N802
        return 0


class _HardwareMap:
    def __init__(self, driver: "RobotAutoDriver"):
        self.driver = driver
        self._devices: dict[str, _MotorStub] = {}

    def get(self, *args):
        name = str(args[-1]) if args else "device"
        if name not in self._devices:
            servo = "servo" in name.lower()
            self._devices[name] = _MotorStub(name, self.driver, servo=servo)
        return self._devices[name]


class RobotJavaAPI:
    """The object the translated Java sees as the FTC SDK + BIOBUZZ helpers."""

    def __init__(self, driver: "RobotAutoDriver"):
        self.driver = driver
        self.telemetry = Telemetry()
        self.hardwareMap = _HardwareMap(driver)  # noqa: N815 (Java API name)
        self.Pose = Pose
        self.DcMotor = "DcMotor"
        self.Servo = "Servo"

    # plain getters ------------------------------------------------------
    def getAlliance(self) -> JString:  # noqa: N802
        return JString(self.driver.alliance.upper())

    def isAutonomous(self) -> bool:  # noqa: N802
        return True

    def opModeIsActive(self) -> bool:  # noqa: N802
        return self.driver.opmode_active

    def isStopRequested(self) -> bool:  # noqa: N802
        return not self.driver.opmode_active

    def getRuntime(self) -> float:  # noqa: N802
        return self.driver.elapsed

    def log(self, *values) -> None:
        self.driver.log(" ".join(str(v) for v in values))

    def fmt(self, template, *values) -> str:
        try:
            return str(template) % values
        except TypeError:
            return str(template) + " " + " ".join(str(v) for v in values)

    # generator commands -------------------------------------------------
    def driveInches(self, inches, power=0.6):  # noqa: N802
        yield {"type": "drive", "inches": float(inches), "power": float(power)}

    def strafeInches(self, inches, power=0.6):  # noqa: N802
        yield {"type": "strafe", "inches": float(inches), "power": float(power)}

    def turnDegrees(self, degrees, power=0.5):  # noqa: N802
        yield {"type": "turn", "degrees": float(degrees), "power": float(power)}

    def driveToPose(self, x, y=None, heading=None, power=0.7):  # noqa: N802
        if isinstance(x, Pose):
            pose = x
        else:
            pose = Pose(x, y if y is not None else 0.0,
                        heading if heading is not None else 0.0)
        yield {"type": "pose", "x": pose.x, "y": pose.y,
               "heading": pose.heading, "power": float(power)}

    def sleep(self, milliseconds):  # noqa: N802
        yield {"type": "sleep", "seconds": max(0.0, float(milliseconds) / 1000.0)}

    def waitForStart(self):  # noqa: N802
        while not self.driver.started:
            yield {"type": "wait_until_start"}

    def shoot(self):  # noqa: N802
        yield {"type": "shoot"}

    def aimAtHive(self):  # noqa: N802
        yield {"type": "aim"}

    def park(self):  # noqa: N802
        yield {"type": "park"}

    def intakeOn(self):  # noqa: N802
        yield {"type": "intake", "on": True}

    def intakeOff(self):  # noqa: N802
        yield {"type": "intake", "on": False}

    def stopRobot(self):  # noqa: N802
        yield {"type": "stop"}


# ---------------------------------------------------------------------------
# command execution on the 3D robot
# ---------------------------------------------------------------------------
class RobotAutoDriver:
    """Executes yielded command dictionaries against a Robot3D over time."""

    def __init__(self, robot, sim):
        self.robot = robot
        self.sim = sim
        self.alliance = robot.alliance
        self.active: Optional[dict] = None
        self.busy = False
        self.started = False
        self.opmode_active = True
        self.elapsed = 0.0
        self.controls = None
        self.motors: dict[str, float] = {}
        self.servos: dict[str, float] = {}
        self.directions: dict[str, float] = {}
        self._start_position = None
        self._start_yaw = 0.0
        self._consumed = 0.0
        self._timer = 0.0
        self._pose_phase = 0
        self._pose_heading = 0.0
        self.logs: list[str] = []
        self.telemetry_snapshot: list[str] = []

    # -- devices -----------------------------------------------------------
    def set_motor(self, name: str, power: float) -> None:
        self.motors[name.lower()] = power

    def set_servo(self, name: str, value: float) -> None:
        self.servos[name.lower()] = value
        if "hood" in name.lower() or "pitch" in name.lower() or "servo" in name.lower():
            self.robot.config.launch_pitch = 10.0 + max(0.0, min(1.0, abs(value))) * 55.0
            self.robot.set_config(self.robot.config)

    def set_direction(self, name: str, direction) -> None:
        value = -1.0 if str(direction).upper().endswith("REVERSE") else 1.0
        self.directions[name.lower()] = value

    def log(self, message: str) -> None:
        self.logs.append(str(message))
        self.logs = self.logs[-12:]

    # -- lifecycle ---------------------------------------------------------
    def reset(self) -> None:
        self.active = None
        self.busy = False
        self.started = False
        self.opmode_active = True
        self.elapsed = 0.0
        self.controls = None
        self.motors.clear()
        self.servos.clear()
        self.logs.clear()
        self.telemetry_snapshot.clear()
        self._pose_phase = 0

    def start(self) -> None:
        self.reset()
        self.started = True

    def stop(self) -> None:
        self.opmode_active = False
        self.active = None
        self.busy = False

    # -- commands ----------------------------------------------------------
    def push(self, command: dict) -> None:
        self.active = command
        self.busy = True
        self._start_position = tuple(self.robot.position)
        self._start_yaw = self.robot.yaw
        self._consumed = 0.0
        self._timer = 0.0
        self._pose_phase = 0

    def current_controls(self):
        from robot_3d import Controls

        controls = Controls()
        if not self.active:
            # direct DcMotor.setPower() control, if the program uses it
            if self.motors:
                left = 0.0
                right = 0.0
                for name, power in self.motors.items():
                    if "left" in name or name.endswith("l"):
                        left += power
                    elif "right" in name or name.endswith("r"):
                        right += power
                    else:
                        left += power
                        right += power
                controls.forward = max(-1.0, min(1.0, (left + right) * 0.5))
                controls.turn = max(-1.0, min(1.0, (right - left) * 0.5))
            return controls

        command = self.active
        kind = command["type"]
        if kind == "drive":
            remaining = command["inches"] - self._consumed
            direction = 1.0 if command["inches"] >= 0 else -1.0
            controls.forward = max(-1.0, min(1.0, abs(remaining) / 12.0)) * direction * \
                max(0.12, min(1.0, command["power"]))
        elif kind == "strafe":
            remaining = command["inches"] - self._consumed
            direction = 1.0 if command["inches"] >= 0 else -1.0
            controls.strafe = max(-1.0, min(1.0, abs(remaining) / 12.0)) * direction * \
                max(0.12, min(1.0, command["power"]))
            # alliance mirroring: +strafe is field-east for BLUE and field-west
            # for RED, so the same autonomous works from either wall.
            if self.alliance == "red":
                controls.strafe *= -1.0
        elif kind == "turn":
            error = (self._start_yaw + command["degrees"] - self.robot.yaw + 180.0) % 360.0 - 180.0
            controls.turn = max(-1.0, min(1.0, error / 8.0)) * max(0.15, command["power"])
        elif kind == "pose":
            target = _field_vec(command["x"], command["y"])
            distance = (target - self.robot.position).length()
            if self._pose_phase == 0 and distance > 6.0:
                wanted = self.robot.heading_to(target)
                error = (wanted - self.robot.yaw + 180.0) % 360.0 - 180.0
                controls.turn = max(-1.0, min(1.0, error / 22.0))
                controls.forward = max(-1.0, min(1.0, distance / 18.0)) * command["power"]
            else:
                wanted = command["heading"]
                error = (wanted - self.robot.yaw + 180.0) % 360.0 - 180.0
                controls.turn = max(-1.0, min(1.0, error / 18.0))
        return controls

    def update(self, dt: float) -> bool:
        """Advance timers; returns True when the command just finished."""
        self.elapsed += dt
        if not self.active:
            return False
        command = self.active
        kind = command["type"]
        self._timer += dt
        current = tuple(self.robot.position)
        moved = math.dist(current, self._start_position) if self._start_position else 0.0
        finished = False

        if kind == "drive":
            finished = moved >= abs(command["inches"]) - 0.6 or self._timer > 12.0
        elif kind == "strafe":
            finished = moved >= abs(command["inches"]) - 0.6 or self._timer > 12.0
        elif kind == "turn":
            error = abs((self._start_yaw + command["degrees"] - self.robot.yaw + 180.0) % 360.0 - 180.0)
            finished = error < 2.0 or self._timer > 8.0
        elif kind == "pose":
            target = _field_vec(command["x"], command["y"])
            distance = (target - self.robot.position).length()
            if self._pose_phase == 0:
                if distance < 5.0:
                    self._pose_phase = 1
                    self._start_yaw = self.robot.yaw
                elif self._timer > 20.0:
                    finished = True
            else:
                error = abs((command["heading"] - self.robot.yaw + 180.0) % 360.0 - 180.0)
                finished = error < 3.0 or self._timer > 24.0
        elif kind == "sleep":
            finished = self._timer >= command["seconds"]
        elif kind == "wait_until_start":
            finished = True
        elif kind == "shoot":
            if self._timer >= 0.02:
                self.robot.shoot()
                self.sim.register_shot(self.robot)
                finished = True
        elif kind == "aim":
            hive = self.sim.field.hives[self.alliance]
            target = hive.cell_roots[hive.up_side].getPos(scene)
            finished = self.robot.aim_at(target) or self._timer > 2.5
        elif kind == "park":
            self.sim.notify_park(self.alliance)
            finished = True
        elif kind == "intake":
            self.robot.intake_active = bool(command.get("on"))
            finished = True
        elif kind == "stop":
            self.motors.clear()
            self.robot.velocity = self.robot.velocity * 0.0
            finished = True
        else:
            finished = True

        if finished:
            self.active = None
            self.busy = False
        return finished


def _field_vec(field_x: float, field_z: float):
    from panda3d.core import Vec3
    return Vec3(*config.field_to_world(field_x, field_z, 0.0))


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------
class OpModeRunner:
    def __init__(self, sim):
        self.sim = sim
        self.driver = RobotAutoDriver(sim.robot, sim)
        self.api = RobotJavaAPI(self.driver)
        self.generator = None
        self.running = False
        self.finished = False
        self.error: Optional[str] = None
        self.program: Optional[TranslatedProgram] = None
        self.name = "untitled"
        self.namespace: dict = {}

    def load(self, java_source: str, name: str = "opmode") -> str:
        program = translate_java(java_source)
        namespace = {
            "__name__": "onbot_java_program",
            "_api": self.api,
            "abs": abs, "max": max, "min": min, "round": round,
            "sqrt_": math.sqrt, "pow": pow, "sin": math.sin, "cos": math.cos,
            "toRadians": math.radians, "toDegrees": math.degrees,
            "Pose": Pose,
        }
        try:
            code = compile(program.python_source, f"<onbot:{name}>", "exec")
        except SyntaxError as error:
            raise JavaSourceError(
                f"Java could not be translated: {error.msg} (line {error.lineno})") from error
        exec(code, namespace)  # noqa: S102 - sandboxed user program, by design
        self.program = program
        self.namespace = namespace
        self.name = name
        return program.python_source

    def start(self, alliance: Optional[str] = None) -> None:
        if self.program is None:
            raise JavaSourceError("No program loaded")
        if alliance:
            self.driver.alliance = alliance
            self.sim.set_alliance(alliance)
        self.driver.start()
        self.error = None
        self.finished = False
        entry = self.namespace.get("__sim_entry")
        if entry is None:
            raise JavaSourceError("Program has no entry point")
        self.generator = entry(self.api)
        self.running = True
        self._pump()

    def stop(self) -> None:
        self.running = False
        self.finished = True
        self.driver.stop()
        self.generator = None

    def controls(self):
        return self.driver.current_controls()

    def _pump(self) -> None:
        if self.generator is None:
            return
        if self.driver.busy:
            return
        try:
            command = next(self.generator)
        except StopIteration:
            self.running = False
            self.finished = True
            self.generator = None
            return
        except Exception as error:  # user program error
            self.error = f"{type(error).__name__}: {error}"
            self.running = False
            self.finished = True
            self.generator = None
            return
        if isinstance(command, dict):
            self.driver.push(command)

    def update(self, dt: float) -> None:
        if self.running:
            self.driver.update(dt)
            self._pump()
        self.api.telemetry.update()
        self.driver.telemetry_snapshot = list(self.api.telemetry.lines)

    def telemetry_text(self) -> str:
        lines = self.driver.telemetry_snapshot or self.api.telemetry.pending
        if self.error:
            return "ERROR " + self.error
        return "\n".join(lines[-5:]) if lines else ""


# ---------------------------------------------------------------------------
# editable buffer for the in-game Java editor
# ---------------------------------------------------------------------------
class JavaBuffer:
    def __init__(self, text: str = ""):
        self.lines: list[str] = [""]
        self.row = 0
        self.column = 0
        self.set_text(text)

    def set_text(self, text: str) -> None:
        self.lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if not self.lines:
            self.lines = [""]
        self.row = min(self.row, len(self.lines) - 1)
        self.column = min(self.column, len(self.lines[self.row]))

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def insert(self, text: str) -> None:
        line = self.lines[self.row]
        self.lines[self.row] = line[:self.column] + text + line[self.column:]
        self.column += len(text)

    def newline(self) -> None:
        line = self.lines[self.row]
        head, tail = line[:self.column], line[self.column:]
        indent = re.match(r"\s*", head).group(0)
        if head.rstrip().endswith(("{", ":", "(")):
            indent += "    "
        self.lines[self.row] = head
        self.lines.insert(self.row + 1, indent + tail)
        self.row += 1
        self.column = len(indent)

    def backspace(self) -> None:
        if self.column > 0:
            line = self.lines[self.row]
            self.lines[self.row] = line[:self.column - 1] + line[self.column:]
            self.column -= 1
        elif self.row > 0:
            previous = self.lines[self.row - 1]
            current = self.lines.pop(self.row)
            self.row -= 1
            self.column = len(previous)
            self.lines[self.row] = previous + current

    def delete(self) -> None:
        line = self.lines[self.row]
        if self.column < len(line):
            self.lines[self.row] = line[:self.column] + line[self.column + 1:]
        elif self.row < len(self.lines) - 1:
            self.lines[self.row] = line + self.lines.pop(self.row + 1)

    def move(self, drow: int, dcolumn: int = 0) -> None:
        self.row = max(0, min(len(self.lines) - 1, self.row + drow))
        self.column = max(0, min(len(self.lines[self.row]), self.column + dcolumn))

    def home(self) -> None:
        self.column = 0

    def end(self) -> None:
        self.column = len(self.lines[self.row])

    def paste(self, text: str) -> None:
        chunks = text.replace("\r\n", "\n").split("\n")
        self.insert(chunks[0])
        for chunk in chunks[1:]:
            self.newline()
            self.insert(chunk)

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self.text)

    def load(self, path: str) -> None:
        with open(path, "r", encoding="utf-8") as handle:
            self.set_text(handle.read())


# ---------------------------------------------------------------------------
# sample opmodes
# ---------------------------------------------------------------------------
DEFAULT_PROGRAM = """package org.firstinspires.ftc.teamcode;

import com.qualcomm.robotcore.eventloop.opmode Autonomous;
import com.qualcomm.robotcore.eventloop.opmode.LinearOpMode;
import com.qualcomm.robotcore.hardware.DcMotor;
import com.qualcomm.robotcore.hardware.Servo;

@Autonomous(name = "Blue Hive Auto", group = "BIOBUZZ")
public class BlueHiveAuto extends LinearOpMode {

    private DcMotor leftDrive;
    private DcMotor rightDrive;
    private Servo hood;

    @Override
    public void runOpMode() throws InterruptedException {
        leftDrive = hardwareMap.get(DcMotor.class, "leftDrive");
        rightDrive = hardwareMap.get(DcMotor.class, "rightDrive");
        hood = hardwareMap.get(Servo.class, "hood");

        telemetry.addData("Status", "Initialized");
        telemetry.addData("Alliance", getAlliance());
        telemetry.update();

        waitForStart();

        // grab the preloaded pollen and back away from the wall
        hood.setPosition(0.45);
        driveInches(10, 0.6);
        strafeInches(-4, 0.5);

        // line up and empty all four preloaded pollen into the open hive cell
        aimAtHive();
        for (int shot = 0; shot < 4; shot++) {
            if (!opModeIsActive()) {
                break;
            }
            shoot();
            sleep(420);
        }

        driveInches(-6, 0.5);
        turnDegrees(180, 0.5);
        park();
        telemetry.addData("Status", "Parked");
        telemetry.update();
    }
}
"""

SAMPLE_OPMODES = {
    "BlueHiveAuto.java": DEFAULT_PROGRAM,
    "RedHiveAuto.java": """package org.firstinspires.ftc.teamcode;

@Autonomous(name = "Red Hive Auto")
public class RedHiveAuto extends LinearOpMode {
    @Override
    public void runOpMode() throws InterruptedException {
        waitForStart();
        boolean red = getAlliance().equals("RED");
        if (red) {
            telemetry.addLine("Red alliance confirmed");
        } else {
            telemetry.addLine("Running as BLUE");
        }
        telemetry.update();

        driveInches(8, 0.7);
        aimAtHive();
        shoot();
        sleep(300);
        shoot();
        sleep(300);
        strafeInches(6, 0.5);
        park();
    }
}
""",
    "TournamentAuto.java": """package org.firstinspires.ftc.teamcode;

@Autonomous(name = "Tournament Auto")
public class TournamentAuto extends LinearOpMode {

    static final double DRIVE_POWER = 0.7;

    @Override
    public void runOpMode() {
        waitForStart();
        driveToPose(56, 64, 180, DRIVE_POWER);
        aimAtHive();
        shoot();
        sleep(500);
        driveToPose(30, 30, 90, 0.5);
        turnDegrees(45, 0.4);
        park();
    }
}
""",
}


def ensure_sample_opmodes() -> list[str]:
    os.makedirs(config.OPMODE_DIR, exist_ok=True)
    created = []
    for name, source in SAMPLE_OPMODES.items():
        path = os.path.join(config.OPMODE_DIR, name)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(source)
            created.append(path)
    return created


def list_opmodes() -> list[str]:
    ensure_sample_opmodes()
    try:
        names = sorted(name for name in os.listdir(config.OPMODE_DIR)
                       if name.endswith(".java"))
    except OSError:
        names = []
    return [os.path.join(config.OPMODE_DIR, name) for name in names]


def load_opmode(path: str) -> str:
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()
