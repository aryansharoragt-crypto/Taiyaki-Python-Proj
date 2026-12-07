"""Browser preview harness for the BIOBUZZ 3D simulator.

This VM cannot give Panda3D a GLX/EGL context (no GPU, no root, and the X
server here has no GLX), so the windowed app cannot run.  Instead the
simulator runs on Panda3D's offscreen software pipe, JPEG frames are served
over plain HTTP, and the HUD is drawn as real HTML text in the browser.
Keyboard, orbit-drag and wheel events are forwarded into the simulation.

    python web_preview.py [port]        # default 7080

Open the printed URL, click the view, then drive with W/A/S/D.
"""
from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

if "BIOBUZZ_HEADLESS" not in os.environ:
    os.environ["BIOBUZZ_HEADLESS"] = "1"
os.environ.setdefault("BIOBUZZ_SHADERS", "0")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image  # noqa: E402
from panda3d.core import Filename  # noqa: E402

import main  # noqa: E402
from ursina import held_keys  # noqa: E402

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 7080
FRAME_PATH = "/dev/shm/biobuzz_frame.ppm"

app = main.BioBuzzApp(headless=True)
sim = app.sim
# The software pipe cannot rasterise Ursina's text shader, so the in-game HUD
# would show as white blocks.  The browser page draws it as real HTML instead.
sim.hud.set_visible(False)
try:                                     # belt and braces: hide every UI node
    from ursina import camera as _ucamera
    _ucamera.ui.enabled = False
except Exception:
    pass

HOLD_KEYS = {"w", "a", "s", "d", "q", "e", "shift"}
DISCRETE_KEYS = {"space", "c", "v", "m", "t", "b", "o", "j", "h", "f", "r", "p",
                 "z", "x", "f1", "f2", "f5", "escape", "enter", "backspace",
                 "up arrow", "down arrow", "left arrow", "right arrow",
                 "1", "2", "3", "4", "5", "6", "7", "8", "9"}

_frame_lock = threading.Lock()
_latest = {"jpeg": b"", "stamp": 0.0, "clients": 0}
_start = time.time()


def _status() -> dict:
    snap = sim.snapshot()
    snap["hive"] = {
        side: {"up": hive.up_side, "load": dict(hive.load), "tipping": hive.tipping,
               "tips": hive.tip_count}
        for side, hive in sim.field.hives.items()
    }
    snap["uptime"] = round(time.time() - _start, 1)
    snap["window"] = [app.app.win.getXSize(), app.app.win.getYSize()]
    return snap


def _apply_key(key: str, down: bool) -> None:
    key = key.lower()
    if key in HOLD_KEYS:
        held_keys[key] = 1 if down else 0
        return
    if down and key in DISCRETE_KEYS:
        sim.on_input(key)


def _apply_mouse(dx: float, dy: float, zoom: float) -> None:
    cam = sim.cameras
    if cam.mode != "orbit":
        cam.mode = "orbit"
    cam.orbit_yaw -= dx * 0.35
    cam.orbit_pitch = max(4.0, min(88.0, cam.orbit_pitch + dy * 0.3))
    if zoom:
        cam.orbit_distance = max(55.0, min(480.0, cam.orbit_distance * (1.0 + zoom)))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # keep the console readable
        pass

    def _body(self, code: int, payload: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            self._body(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/frame":
            with _frame_lock:
                data = _latest["jpeg"]
            if not data:
                self._body(503, b"warming up", "text/plain")
            else:
                self._body(200, data, "image/jpeg")
            return
        if path == "/state":
            self._body(200, json.dumps(_status()).encode("utf-8"),
                       "application/json")
            return
        if path == "/key":
            key = (query.get("k") or [""])[0]
            down = (query.get("down") or ["1"])[0] not in ("0", "false")
            if key:
                _apply_key(key, down)
            self._body(200, b"ok", "text/plain")
            return
        if path == "/act":
            key = (query.get("k") or [""])[0]
            if key:
                _apply_key(key, True)
                if key.lower() in HOLD_KEYS:
                    _apply_key(key, False)
            self._body(200, b"ok", "text/plain")
            return
        if path == "/mouse":
            try:
                dx = float((query.get("dx") or ["0"])[0])
                dy = float((query.get("dy") or ["0"])[0])
                zoom = float((query.get("zoom") or ["0"])[0])
            except ValueError:
                dx = dy = zoom = 0.0
            _apply_mouse(dx, dy, zoom)
            self._body(200, b"ok", "text/plain")
            return
        self._body(404, b"not found", "text/plain")


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BIOBUZZ 2026-2027 - live simulator</title>
<style>
  :root { --line:#2a3442; --ink:#e8eef7; --green:#39ff9e; }
  * { box-sizing:border-box; }
  html,body { margin:0; height:100%; background:#070b11; color:var(--ink);
              font-family:"Inter",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
  #wrap { display:flex; flex-direction:column; height:100%; }
  header { display:flex; align-items:center; gap:14px; padding:8px 14px;
           background:linear-gradient(180deg,#0d141d,#0a1017);
           border-bottom:1px solid var(--line); flex-wrap:wrap; }
  header h1 { font-size:15px; letter-spacing:.14em; margin:0; font-weight:700; }
  header h1 span { color:var(--green); }
  .pill { font-size:12px; letter-spacing:.08em; padding:4px 9px; border-radius:999px;
          border:1px solid var(--line); background:#0b131b; white-space:nowrap; }
  .pill b { color:var(--green); font-weight:600; }
  #stage { position:relative; flex:1; min-height:0; background:#05080c; overflow:hidden; }
  canvas { position:absolute; inset:0; width:100%; height:100%; object-fit:contain; }
  #hud { position:absolute; inset:0; pointer-events:none; padding:12px;
         display:flex; flex-direction:column; justify-content:space-between; }
  .scores { display:flex; gap:12px; justify-content:center; }
  .card { background:rgba(7,12,18,.82); border:1px solid var(--line);
          border-radius:10px; padding:8px 12px; min-width:210px; }
  .card h2 { margin:0 0 4px; font-size:11px; letter-spacing:.14em; font-weight:600; }
  .card .big { font-size:26px; font-weight:700; line-height:1; }
  .card small { display:block; font-size:11px; color:#93a4b8; margin-top:4px; }
  .card.blue { border-color:#274a92; } .card.blue h2 { color:#7ea6ff; }
  .card.red { border-color:#7c2a2a; } .card.red h2 { color:#ff8b8b; }
  .bottom { display:flex; justify-content:space-between; align-items:flex-end; gap:12px; }
  #help { background:rgba(7,12,18,.86); border:1px solid var(--line); border-radius:10px;
          padding:8px 11px; font-size:11.5px; line-height:1.55; color:#a9b8c9;
          max-width:300px; }
  #help b { color:#dbe6f4; }
  #keys { display:flex; gap:6px; flex-wrap:wrap; justify-content:flex-end;
          pointer-events:auto; max-width:620px; }
  button { pointer-events:auto; font:inherit; font-size:11px; letter-spacing:.06em;
           padding:6px 10px; border-radius:8px; border:1px solid var(--line);
           background:#111a24; color:#d5e1ef; cursor:pointer; }
  button:hover { background:#182635; border-color:#33465c; }
  #banner { position:absolute; left:50%; top:44%; transform:translate(-50%,-50%);
            font-size:13px; letter-spacing:.2em; color:#8fa3b8; background:rgba(5,9,14,.9);
            padding:12px 18px; border:1px solid var(--line); border-radius:10px; }
  footer { padding:6px 14px; font-size:11px; color:#6f8095; border-top:1px solid var(--line);
           background:#080d13; }
  footer b { color:#9fb3c8; }
  @media (max-width: 980px) {
    #help { display:none; }
    .card { min-width:140px; padding:6px 9px; }
    .card .big { font-size:20px; }
    header { gap:8px; padding:6px 10px; }
    header h1 { font-size:13px; }
    .pill { font-size:10.5px; padding:3px 7px; }
    #keys button { font-size:10px; padding:5px 8px; }
  }
</style>
</head>
<body>
<div id="wrap">
  <header>
    <h1>BIOBUZZ <span>2026-2027</span></h1>
    <div class="pill" id="mode">MODE</div>
    <div class="pill" id="clock">FREE PLAY</div>
    <div class="pill" id="camera">CAMERA</div>
    <div class="pill" id="alliance">ALLIANCE</div>
    <div class="pill" id="perf">-- fps</div>
  </header>
  <div id="stage">
    <canvas id="view" width="1280" height="720"></canvas>
    <div id="hud">
      <div class="scores">
        <div class="card blue"><h2>BLUE</h2><div class="big" id="blueTotal">0</div>
          <small id="blueSub">hive 0 &middot; garden 0 &middot; park 0</small></div>
        <div class="card red"><h2>RED</h2><div class="big" id="redTotal">0</div>
          <small id="redSub">hive 0 &middot; garden 0 &middot; park 0</small></div>
      </div>
      <div class="bottom">
        <div id="help">
          <b>W/S</b> drive &nbsp; <b>A/D</b> turn &nbsp; <b>Q/E</b> strafe &nbsp; <b>Shift</b> boost<br>
          <b>Space</b> shoot &nbsp; <b>Z/X</b> hood pitch &nbsp; <b>R</b> intake<br>
          <b>F</b> flower extract &nbsp; <b>H</b> nectar &nbsp; <b>P</b> park<br>
          <b>C</b> camera &nbsp; <b>V</b> first person &nbsp; <b>M</b> mode &nbsp; <b>T</b> alliance<br>
          <b>B</b> builder &nbsp; <b>O</b> Java editor &nbsp; <b>J</b> run<br>
          drag = orbit &middot; wheel = zoom
        </div>
        <div id="keys">
          <button data-act="c">CAMERA</button>
          <button data-act="v">1ST PERSON</button>
          <button data-act="m">MODE</button>
          <button data-act="t">ALLIANCE</button>
          <button data-act="r">INTAKE</button>
          <button data-act="h">FEED NECTAR</button>
          <button data-act="f">FLOWER</button>
          <button data-act="p">PARK</button>
          <button data-act="z">PITCH -</button>
          <button data-act="x">PITCH +</button>
          <button data-act="b">BUILDER</button>
          <button data-act="o">JAVA</button>
          <button data-act="j">RUN JAVA</button>
        </div>
      </div>
    </div>
    <div id="banner">click the view, then drive with W A S D</div>
  </div>
  <footer>
    Rendered on the VM with Panda3D's software pipe (no GPU/GLX): the 3D scene streams as frames,
    the HUD is real browser text. &middot; <b id="hopper">hopper 4/4</b> &middot;
    <b id="pose">pose</b> &middot; <b id="java"></b>
  </footer>
</div>
<script>
const canvas = document.getElementById('view');
const ctx = canvas.getContext('2d');
const banner = document.getElementById('banner');
let frames = 0, t0 = performance.now();

async function pullFrame() {
  try {
    const r = await fetch('/frame?t=' + Date.now(), {cache: 'no-store'});
    if (!r.ok) return;
    const blob = await r.blob();
    const bmp = await createImageBitmap(blob);
    canvas.width = bmp.width; canvas.height = bmp.height;
    ctx.drawImage(bmp, 0, 0);
    bmp.close();
    frames++;
    banner.style.display = 'none';
  } catch (e) { /* keep trying */ }
}

async function pullState() {
  try {
    const s = await (await fetch('/state?t=' + Date.now(), {cache:'no-store'})).json();
    document.getElementById('mode').innerHTML = 'MODE <b>' + s.mode + '</b>';
    document.getElementById('clock').textContent = s.clock;
    document.getElementById('camera').innerHTML = 'CAM <b>' + s.camera + '</b>';
    document.getElementById('alliance').innerHTML = 'ALLIANCE <b>' + s.alliance.toUpperCase() + '</b>';
    for (const side of ['blue', 'red']) {
      const sc = s.score[side];
      document.getElementById(side + 'Total').textContent = sc.total;
      document.getElementById(side + 'Sub').innerHTML =
        'hive ' + sc.hive + ' &middot; garden ' + sc.garden + ' &middot; park ' + sc.park +
        ' &middot; tips ' + sc.tips;
    }
    document.getElementById('hopper').textContent = 'hopper ' + s.hopper + '/' + s.capacity +
      '  intake ' + (s.intake ? 'ON' : 'off');
    document.getElementById('pose').textContent =
      'x ' + s.pose[0].toFixed(1) + '  y ' + s.pose[1].toFixed(1) + '  ' +
      s.drivetrain + '  ' + s.speed.toFixed(0) + ' in/s  pitch ' + s.pitch.toFixed(0) + '\u00b0';
    document.getElementById('java').textContent =
      s.java || (s.telemetry ? s.telemetry.split('\n')[0] : '');
    const now = performance.now();
    if (now - t0 > 1000) {
      document.getElementById('perf').textContent =
        Math.round(frames * 1000 / (now - t0)) + ' fps';
      frames = 0; t0 = now;
    }
  } catch (e) { /* ignore */ }
}

function key(name, down) {
  fetch('/key?k=' + encodeURIComponent(name) + '&down=' + (down ? 1 : 0),
        {cache:'no-store'}).catch(() => {});
}
function act(name) { fetch('/act?k=' + name, {cache:'no-store'}).catch(() => {}); }

const CODES = { KeyW:'w', KeyA:'a', KeyS:'s', KeyD:'d', KeyQ:'q', KeyE:'e',
  ShiftLeft:'shift', ShiftRight:'shift', Space:'space', KeyC:'c', KeyV:'v',
  KeyM:'m', KeyT:'t', KeyB:'b', KeyO:'o', KeyJ:'j', KeyH:'h', KeyF:'f',
  KeyR:'r', KeyP:'p', KeyZ:'z', KeyX:'x', F1:'f1', F2:'f2', F5:'f5',
  Escape:'escape', Enter:'enter', Backspace:'backspace',
  ArrowUp:'up arrow', ArrowDown:'down arrow', ArrowLeft:'left arrow', ArrowRight:'right arrow',
  Digit1:'1', Digit2:'2', Digit3:'3', Digit4:'4', Digit5:'5', Digit6:'6', Digit7:'7',
  Digit8:'8', Digit9:'9' };

window.addEventListener('keydown', (ev) => {
  const k = CODES[ev.code];
  if (!k) return;
  ev.preventDefault();
  if (ev.repeat) return;
  key(k, true);
}, {passive:false});
window.addEventListener('keyup', (ev) => {
  const k = CODES[ev.code];
  if (!k) return;
  ev.preventDefault();
  key(k, false);
}, {passive:false});

let dragging = false, px = 0, py = 0;
canvas.addEventListener('pointerdown', (ev) => {
  dragging = true; px = ev.clientX; py = ev.clientY;
  canvas.setPointerCapture(ev.pointerId);
  window.focus();
});
canvas.addEventListener('pointermove', (ev) => {
  if (!dragging) return;
  const dx = ev.clientX - px, dy = ev.clientY - py;
  px = ev.clientX; py = ev.clientY;
  if (dx || dy) fetch('/mouse?dx=' + dx + '&dy=' + dy, {cache:'no-store'}).catch(() => {});
});
canvas.addEventListener('pointerup', () => { dragging = false; });
canvas.addEventListener('wheel', (ev) => {
  ev.preventDefault();
  fetch('/mouse?zoom=' + (ev.deltaY > 0 ? 0.08 : -0.08), {cache:'no-store'}).catch(() => {});
}, {passive:false});

document.querySelectorAll('#keys button').forEach((b) => {
  b.addEventListener('click', () => { act(b.dataset.act); b.blur(); });
});

setInterval(pullFrame, 70);
setInterval(pullState, 250);
pullFrame(); pullState();
</script>
</body>
</html>
"""


def main_loop() -> None:
    last = time.time()
    while True:
        now = time.time()
        dt = min(0.05, now - last)
        last = now
        sim.tick(dt)
        app.app.step()
        if _latest["clients"] <= 0:
            continue
        try:
            shot = app.app.win.getScreenshot()
            shot.write(Filename(FRAME_PATH))
            image = Image.open(FRAME_PATH).convert("RGB")
            buf = io.BytesIO()
            image.save(buf, "JPEG", quality=72, optimize=False)
            with _frame_lock:
                _latest["jpeg"] = buf.getvalue()
                _latest["stamp"] = time.time()
        except Exception as exc:  # never kill the loop for one bad frame
            print("frame error:", exc, flush=True)


def serve() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"BIOBUZZ preview listening on http://0.0.0.0:{PORT}", flush=True)


if __name__ == "__main__":
    for _ in range(3):                      # warm up before the first request
        sim.tick(1 / 60)
        app.app.step()
    _latest["clients"] = 1
    serve()
    main_loop()
