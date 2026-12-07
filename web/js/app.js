// BIOBUZZ web app: renderer, cameras, input, HUD, setup, builder, Java runner.
import * as THREE from 'three';
import { Arena, CFG, fw, wf, inRect, clamp } from './world.js';
import { Robot } from './robot.js';

// ---------------------------------------------------------------- renderer
const canvas = document.getElementById('view');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.outputColorSpace = THREE.SRGBColorSpace;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0a1017);
scene.fog = new THREE.Fog(0x0a1017, 300, 620);

const camera = new THREE.PerspectiveCamera(60, 1, 0.5, 2000);
const hemi = new THREE.HemisphereLight(0xbcd2ff, 0x22303f, 0.75);
scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff3e2, 2.1);
sun.position.set(90, 160, 70);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.camera.left = -130;
sun.shadow.camera.right = 130;
sun.shadow.camera.top = 130;
sun.shadow.camera.bottom = -130;
sun.shadow.camera.far = 500;
sun.shadow.bias = -0.0006;
scene.add(sun);
const fill = new THREE.DirectionalLight(0x6f8dff, 0.35);
fill.position.set(-80, 60, -90);
scene.add(fill);

// ---------------------------------------------------------------- arena
const arena = new Arena(scene);

const robots = [
  new Robot(arena, 'red', 'RED 1'),
  new Robot(arena, 'red', 'RED 2'),
  new Robot(arena, 'blue', 'BLUE 1'),
  new Robot(arena, 'blue', 'BLUE 2'),
];
robots.forEach((r) => arena.robots.push(r));
robots.forEach((r) => { for (let i = 0; i < 4; i++) r.addBall('pollen'); });

// ---------------------------------------------------------------- state
const state = {
  alliance: 'blue',
  camera: 'orbit',
  firstPerson: false,
  mode: 'free',
  phase: 'free',
  phaseTimer: 0,
  matchRunning: false,
  league: { red: 0, blue: 0 },
  hp: { red: 5, blue: 5 },
  toast: '',
  toastT: 0,
  builderOpen: false,
  setupOpen: false,
  javaOpen: false,
  fps: 60,
  javaRunning: false,
};

// Free-orbit rig: pivot is the field centre at hive height (72", 18", 72").
const ORBIT_MIN = 25, ORBIT_MAX = 260;
const orbit = {
  target: new THREE.Vector3(0, 18, 0),
  yaw: 0.55, pitch: 0.62, dist: 250,
  dragging: false, lastX: 0, lastY: 0,
};

// Look rig shared by the first-person, driver-station and chase cameras.
// yaw/pitch are offsets in degrees; pitch is clamped per mode.
const FP_PITCH_MIN = -35, FP_PITCH_MAX = 75;
const FOV_MIN = 30, FOV_MAX = 85;
const view = {
  fp: { yaw: 0, pitch: 0 },
  driver: { yaw: 0, pitch: 0 },
  chase: { yaw: 0, pitch: 0 },
  fov: { fp: 70, driver: 50, chase: 60, orbit: 60 },
  dragging: false, panning: false, lastX: 0, lastY: 0, lastDown: 0,
};

function activeLook() {
  if (state.firstPerson && state.camera === 'chase') return view.fp;
  if (state.camera === 'driver') return view.driver;
  if (state.camera === 'chase') return view.chase;
  return null;
}

function clampLookPitch(look, value) {
  if (look === view.fp) return clamp(value, FP_PITCH_MIN, FP_PITCH_MAX);
  return clamp(value, -70, 45);
}

function recenterLook() {
  const look = activeLook();
  if (look) { look.yaw = 0; look.pitch = 0; }
  toast('LOOK RECENTRED');
}

const player = () => robots.find((r) => r.role === 'human') || robots[0];

// ---------------------------------------------------------------- setup
const setup = {
  count: 4,
  selected: 0,
  rows: [
    { role: 'human', x: 9.5, z: 128, heading: 90 },
    { role: 'ai', x: 9.5, z: 112, heading: 90 },
    { role: 'ai', x: 134.5, z: 16, heading: 270 },
    { role: 'off', x: 134.5, z: 32, heading: 270 },
  ],
};

const WALL_PRESETS = {
  'red-30': { x: 9.5, z: 30, heading: 90 },
  'red-72': { x: 9.5, z: 72, heading: 90 },
  'red-110': { x: 9.5, z: 110, heading: 90 },
  'blue-30': { x: 134.5, z: 30, heading: 270 },
  'blue-72': { x: 134.5, z: 72, heading: 270 },
  'blue-110': { x: 134.5, z: 110, heading: 270 },
};

function legalSpawn(x, z) {
  const hx = CFG.HIVE.halfW || 24.8, hd = CFG.HIVE.halfD || 19.4;
  const nearHive = Math.abs(x - CFG.HIVE.x) < hx + 4 && Math.abs(z - CFG.HIVE.z) < hd + 4;
  const nearFlower = CFG.FLOWERS.some((f) => Math.hypot(f.x - x, f.z - z) < 9);
  return !nearHive && !nearFlower;
}

function applySetup(restart = true) {
  setup.rows.forEach((row, i) => {
    const robot = robots[i];
    const active = i < setup.count && row.role !== 'off';
    robot.role = active ? row.role : 'off';
    robot.group.visible = active;
    if (robot.body) robot.body.collisionResponse = active;
    robot.setPose(row.x, row.z, row.heading);
    robot.auto = null;
  });
  if (restart) {
    arena.resetScores();
    state.league.red = 0; state.league.blue = 0;
    state.hp = { red: 5, blue: 5 };
    state.phase = 'free';
    state.phaseTimer = 0;
    state.matchRunning = false;
    toast('SETUP APPLIED - robots spawned');
  }
  renderSetup();
}

// ---------------------------------------------------------------- HUD
const $ = (id) => document.getElementById(id);
function toast(msg, ms = 1700) {
  state.toast = msg;
  state.toastT = ms / 1000;
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
}

function updateHud() {
  const red = arena.score.red, blue = arena.score.blue;
  $('red-total').textContent = arena.total('red');
  $('blue-total').textContent = arena.total('blue');
  $('red-sub').innerHTML = `hive ${red.hive} &middot; garden ${red.garden} &middot; park ${red.park} &middot; tips ${red.tips}`;
  $('blue-sub').innerHTML = `hive ${blue.hive} &middot; garden ${blue.garden} &middot; park ${blue.park} &middot; tips ${blue.tips}`;
  const clock = state.mode === 'timed' && state.matchRunning
    ? `${state.phase.toUpperCase()}  ${Math.max(0, state.phaseTimer).toFixed(1)}s`
    : (state.mode === 'onbot' ? 'SANDBOX' : 'FREE PLAY');
  $('pill-clock').textContent = clock;
  $('phase-clock').textContent = clock;
  $('pill-mode').innerHTML = `MODE <b>${state.mode.toUpperCase()}</b>`;
  $('pill-cam').innerHTML = `CAM <b>${state.camera.toUpperCase()}</b>`;
  $('pill-alliance').innerHTML = `ALLIANCE <b>${state.alliance.toUpperCase()}</b>`;
  $('pill-fps').textContent = `${Math.round(state.fps)} fps`;
  const hr = arena.hives.red, hb = arena.hives.blue;
  $('hive-status').innerHTML =
    `RED hive: ${hr ? hr.up.toUpperCase() : '-'} (${hr ? hr.load.pollen + hr.load.nectar : 0}) &nbsp; ` +
    `BLUE hive: ${hb ? hb.up.toUpperCase() : '-'} (${hb ? hb.load.pollen + hb.load.nectar : 0})`;
  const r = player();
  $('hopper').textContent = `hopper ${r.hopper.length}/${r.cfg.capacity}`;
  $('pose').textContent = `x ${r.x.toFixed(1)} \u00b7 z ${r.z.toFixed(1)} \u00b7 ${r.yaw.toFixed(0)}\u00b0`;
  $('intake').textContent = `intake ${r.intake ? 'ON' : 'OFF'}`;
  $('arm').textContent = `pitch ${r.cfg.pitch.toFixed(0)}\u00b0 \u00b7 fly ${r.cfg.flywheel.toFixed(0)}`;
}

// ---------------------------------------------------------------- input
const held = { w: 0, a: 0, s: 0, d: 0, q: 0, e: 0, shift: 0 };
const KEYS = { KeyW: 'w', KeyA: 'a', KeyS: 's', KeyD: 'd', KeyQ: 'q', KeyE: 'e',
  ShiftLeft: 'shift', ShiftRight: 'shift' };

window.addEventListener('keydown', (ev) => {
  if (ev.target instanceof HTMLInputElement || ev.target instanceof HTMLTextAreaElement) return;
  const mapped = KEYS[ev.code];
  if (mapped) { held[mapped] = 1; ev.preventDefault(); return; }
  const k = ev.key.toLowerCase();
  switch (k) {
    case ' ': ev.preventDefault(); fire(); break;
    case 'c': cycleCamera(); break;
    case 'v': state.firstPerson = !state.firstPerson; state.camera = 'chase';
      toast(`CAMERA ${state.firstPerson ? 'FIRST PERSON' : 'CHASE'}`); break;
    case 'm': cycleMode(); break;
    case 't': toggleAlliance(); break;
    case 'g': togglePanel('setup'); break;
    case 'b': togglePanel('builder'); break;
    case 'o': togglePanel('java'); break;
    case 'j': runJava(); break;
    case 'escape': closePanels(); break;
    case 'r': {
      // In a look camera R recentres the view; otherwise it toggles intake.
      if (activeLook()) { recenterLook(); break; }
      const r = player(); r.intake = !r.intake;
      toast(`INTAKE ${r.intake ? 'ON' : 'OFF'}`); break;
    }
    case 'i': { const look = activeLook();
      if (look) { look.pitch = clampLookPitch(look, look.pitch + 4); }
      else { orbit.pitch = clamp(orbit.pitch + 0.06, 0.08, 1.45); }
      break; }
    case 'k': { const look = activeLook();
      if (look) { look.pitch = clampLookPitch(look, look.pitch - 4); }
      else { orbit.pitch = clamp(orbit.pitch - 0.06, 0.08, 1.45); }
      break; }
    case 'arrowup': case 'arrowdown': case 'arrowleft': case 'arrowright': {
      ev.preventDefault();
      const look = activeLook();
      if (look) {
        if (k === 'arrowup') look.pitch = clampLookPitch(look, look.pitch + 4);
        else if (k === 'arrowdown') look.pitch = clampLookPitch(look, look.pitch - 4);
        else if (k === 'arrowleft') look.yaw += 4;
        else look.yaw -= 4;
      } else {
        if (k === 'arrowup') orbit.pitch = clamp(orbit.pitch + 0.06, 0.08, 1.45);
        else if (k === 'arrowdown') orbit.pitch = clamp(orbit.pitch - 0.06, 0.08, 1.45);
        else if (k === 'arrowleft') orbit.yaw += 0.06;
        else orbit.yaw -= 0.06;
      }
      break;
    }
    case 'f': extractFlower(); break;
    case 'h': feedNectar(); break;
    case 'p': requestPark(); break;
    case 'z': { const r = player(); r.cfg.pitch = clamp(r.cfg.pitch - 2, 5, 75);
      r.setConfig({}); toast(`PITCH ${r.cfg.pitch}\u00b0`); break; }
    case 'x': { const r = player(); r.cfg.pitch = clamp(r.cfg.pitch + 2, 5, 75);
      r.setConfig({}); toast(`PITCH ${r.cfg.pitch}\u00b0`); break; }
    default: break;
  }
});
window.addEventListener('keyup', (ev) => {
  const mapped = KEYS[ev.code];
  if (mapped) held[mapped] = 0;
});

// Right-drag looks around in every camera; middle / Shift+left pans the orbit.
canvas.addEventListener('contextmenu', (ev) => ev.preventDefault());
canvas.addEventListener('pointerdown', (ev) => {
  try { canvas.setPointerCapture(ev.pointerId); } catch (err) { /* synthetic event */ }
  if (state.setupOpen && ev.button === 0) {
    placeRobotAtPointer(ev);
    return;
  }
  if (ev.button === 2) {
    const now = performance.now();
    if (now - view.lastDown < 320) recenterLook();
    view.lastDown = now;
    view.dragging = true;
  } else if (ev.button === 1 || (ev.button === 0 && ev.shiftKey && !state.firstPerson)) {
    view.panning = true;
  } else if (ev.button === 0 && !state.setupOpen) {
    view.dragging = true;
  } else {
    return;
  }
  view.lastX = ev.clientX;
  view.lastY = ev.clientY;
});
canvas.addEventListener('pointermove', (ev) => {
  if (state.setupOpen && ev.buttons && ev.button === -1) { placeRobotAtPointer(ev); return; }
  if (view.panning) {
    const dx = ev.clientX - view.lastX;
    const dy = ev.clientY - view.lastY;
    view.lastX = ev.clientX;
    view.lastY = ev.clientY;
    const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0);
    const up = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 1);
    orbit.target.addScaledVector(right, -dx * orbit.dist * 0.0016);
    orbit.target.addScaledVector(up, dy * orbit.dist * 0.0016);
    return;
  }
  if (!view.dragging) return;
  const dx = ev.clientX - view.lastX;
  const dy = ev.clientY - view.lastY;
  view.lastX = ev.clientX;
  view.lastY = ev.clientY;
  const look = activeLook();
  if (look) {
    // Drag right looks right, drag down looks down.
    look.yaw = (look.yaw - dx * 0.18) % 360;
    look.pitch = clampLookPitch(look, look.pitch - dy * 0.16);
  } else {
    orbit.yaw -= dx * 0.005;
    orbit.pitch = clamp(orbit.pitch + dy * 0.005, 0.08, 1.45);
  }
});
const endDrag = () => { view.dragging = false; view.panning = false; orbit.dragging = false; };
canvas.addEventListener('pointerup', endDrag);
canvas.addEventListener('pointercancel', endDrag);
window.addEventListener('wheel', (ev) => {
  // Panels scroll normally; the 3D view zooms wherever the pointer is.
  if (ev.target && ev.target.closest && ev.target.closest('.panel')) return;
  ev.preventDefault();
  const look = activeLook();
  if (look) {
    const key = state.firstPerson ? 'fp' : state.camera;
    view.fov[key] = clamp(view.fov[key] + (ev.deltaY > 0 ? 3 : -3), FOV_MIN, FOV_MAX);
  } else {
    orbit.dist = clamp(orbit.dist * (ev.deltaY > 0 ? 1.09 : 0.92), ORBIT_MIN, ORBIT_MAX);
  }
}, { passive: false });

const ray = new THREE.Raycaster();
const groundPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
const pointer = new THREE.Vector2();

function pointerToField(ev) {
  const rect = canvas.getBoundingClientRect();
  pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
  ray.setFromCamera(pointer, camera);
  const hit = new THREE.Vector3();
  if (!ray.ray.intersectPlane(groundPlane, hit)) return null;
  const [x, z] = wf(hit);
  return { x: clamp(x, 10, 134), z: clamp(z, 10, 134) };
}

function placeRobotAtPointer(ev) {
  const p = pointerToField(ev);
  if (!p) return;
  const row = setup.rows[setup.selected];
  row.x = Math.round(p.x * 2) / 2;
  row.z = Math.round(p.z * 2) / 2;
  const robot = robots[setup.selected];
  robot.group.visible = true;
  robot.setPose(row.x, row.z, row.heading);
  renderSetup();
}

// ---------------------------------------------------------------- actions
function fire() {
  const r = player();
  const ball = r.shoot();
  if (!ball) { toast('hopper empty - press R and drive over pollen'); return; }
  toast('shot away');
}

function extractFlower() {
  const r = player();
  const f = arena.flowers.find((fl) => fl.stack.length &&
    Math.hypot(fl.position.x - r.position.x, fl.position.z - r.position.z) < 15);
  if (!f) { toast('no flower within 15 inches'); return; }
  const ball = arena.extractFromFlower(f);
  if (!ball) { toast('that flower is empty'); return; }
  toast('pollen extracted');
  setTimeout(() => {
    if (ball.free) {
      arena.physics.removeBody(ball.body);
      ball.free = false;
      arena.root.remove(ball.mesh);
      const idx = arena.balls.indexOf(ball);
      if (idx >= 0) arena.balls.splice(idx, 1);
      r.addBall('pollen');
    }
  }, 320);
}

function feedNectar() {
  const side = state.alliance;
  if (state.hp[side] <= 0) { toast('HP tray empty'); return; }
  const rect = CFG.ZONES[side].loading;
  const x = (rect[0] + rect[1]) / 2 + (Math.random() * 8 - 4);
  const z = (rect[2] + rect[3]) / 2;
  const p = fw(x, z, 6);
  arena.spawnBall('nectar', p, [0, 4, 0], 'field');
  state.hp[side] -= 1;
  toast(`nectar fed (${state.hp[side]} left)`);
}

function requestPark() {
  const r = player();
  const rect = CFG.ZONES[state.alliance].loading;
  if (inRect(r.x, r.z, rect)) {
    arena.score[state.alliance].park += 5;
    toast(`${state.alliance.toUpperCase()} PARK +5`);
  } else {
    toast('park requires the alliance loading zone');
  }
}

function toggleAlliance() {
  state.alliance = state.alliance === 'blue' ? 'red' : 'blue';
  toast(`ALLIANCE ${state.alliance.toUpperCase()}`);
}

function cycleCamera() {
  const order = ['orbit', 'driver', 'chase'];
  state.camera = order[(order.indexOf(state.camera) + 1) % order.length];
  // Cycling away from the chase camera leaves first-person mode behind.
  state.firstPerson = false;
  state.firstPerson = false;
  toast(state.camera.toUpperCase());
}

function cycleMode() {
  const order = ['free', 'timed', 'scrimmage', 'onbot'];
  state.mode = order[(order.indexOf(state.mode) + 1) % order.length];
  state.matchRunning = state.mode === 'timed' || state.mode === 'scrimmage';
  state.phase = state.mode === 'timed' ? 'auto' : 'free';
  state.phaseTimer = state.mode === 'timed' ? 30 : 0;
  if (state.mode === 'timed') arena.resetScores();
  toast(`MODE ${state.mode.toUpperCase()}`);
}

function closePanels() {
  for (const which of ['setup', 'builder', 'java']) {
    const open = which === 'setup' ? state.setupOpen
      : which === 'builder' ? state.builderOpen : state.javaOpen;
    if (open) togglePanel(which);
  }
}

function togglePanel(which) {
  if (which === 'setup') {
    state.setupOpen = !state.setupOpen;
    $('setup-panel').classList.toggle('hidden', !state.setupOpen);
    if (state.setupOpen) { renderSetup(); toast('SETUP MODE - click the floor to place robots'); }
  } else if (which === 'builder') {
    state.builderOpen = !state.builderOpen;
    $('builder-panel').classList.toggle('hidden', !state.builderOpen);
    if (state.builderOpen) syncBuilder();
  } else if (which === 'java') {
    state.javaOpen = !state.javaOpen;
    $('java-panel').classList.toggle('hidden', !state.javaOpen);
  }
}

// ---------------------------------------------------------------- setup UI
function renderSetup() {
  const host = $('setup-rows');
  host.innerHTML = '';
  setup.rows.forEach((row, i) => {
    const active = i < setup.count;
    const el = document.createElement('div');
    el.className = 'setup-row' + (i === setup.selected ? ' on' : '');
    el.innerHTML = `
      <span class="dot" style="background:${active ? (i < 2 ? '#e03a3a' : '#2f6df6') : '#33506b'}"></span>
      <span class="name">${i < 2 ? 'RED' : 'BLUE'} ${(i % 2) + 1}
        <small>${active ? 'active' : 'inactive'}</small></span>
      <input type="number" step="0.5" value="${row.x}" data-i="${i}" data-f="x" title="start X (in)" />
      <input type="number" step="0.5" value="${row.z}" data-i="${i}" data-f="z" title="start Z (in)" />
      <input type="number" step="15" value="${Math.round(row.heading)}" data-i="${i}" data-f="heading" title="start heading (deg)" />
      <select data-i="${i}" data-f="role">
        ${['human', 'java', 'ai', 'off'].map((r) =>
          `<option value="${r}" ${row.role === r ? 'selected' : ''}>${r.toUpperCase()}</option>`).join('')}
      </select>`;
    el.addEventListener('click', (ev) => {
      if (ev.target.tagName === 'INPUT' || ev.target.tagName === 'SELECT') return;
      setup.selected = i;
      renderSetup();
    });
    host.appendChild(el);
  });
  host.querySelectorAll('input').forEach((inp) => {
    inp.addEventListener('change', () => {
      const i = +inp.dataset.i;
      const f = inp.dataset.f;
      const v = parseFloat(inp.value);
      if (f === 'heading') {
        setup.rows[i].heading = Number.isFinite(v) ? ((v % 360) + 360) % 360 : setup.rows[i].heading;
      } else {
        setup.rows[i][f] = Number.isFinite(v) ? clamp(v, 4, 140) : setup.rows[i][f];
      }
      setup.selected = i;
      robots[i].setPose(setup.rows[i].x, setup.rows[i].z, setup.rows[i].heading);
      robots[i].group.visible = i < setup.count;
      renderSetup();
    });
  });
  host.querySelectorAll('select').forEach((sel) => {
    sel.addEventListener('change', () => {
      const i = +sel.dataset.i;
      setup.rows[i].role = sel.value;
      if (sel.value !== 'off' && i >= setup.count) setup.count = i + 1;
      renderSetup();
    });
  });
  document.querySelectorAll('#count-seg button').forEach((b) => {
    b.classList.toggle('on', +b.dataset.count === setup.count);
  });
}

document.querySelectorAll('#count-seg button').forEach((b) => {
  b.addEventListener('click', () => {
    setup.count = +b.dataset.count;
    setup.rows.forEach((r, i) => { if (i >= setup.count) r.role = 'off'; });
    for (let i = 0; i < setup.count; i++) {
      if (setup.rows[i].role === 'off') setup.rows[i].role = i === 0 ? 'human'
        : (i < 2 ? 'ai' : 'ai');
    }
    renderSetup();
  });
});
document.querySelectorAll('#preset-seg button').forEach((b) => {
  b.addEventListener('click', () => {
    const p = WALL_PRESETS[b.dataset.preset];
    const row = setup.rows[setup.selected];
    Object.assign(row, p);
    robots[setup.selected].setPose(row.x, row.z, row.heading);
    robots[setup.selected].group.visible = true;
    renderSetup();
  });
});
document.querySelectorAll('[data-act]').forEach((b) => {
  b.addEventListener('click', () => togglePanel(b.dataset.act === 'g' ? 'setup'
    : b.dataset.act === 'b' ? 'builder' : 'java'));
});
$('setup-apply').addEventListener('click', () => { applySetup(true); });
$('setup-reset').addEventListener('click', () => {
  setup.rows = [
    { role: 'human', x: 9.5, z: 128, heading: 90 },
    { role: 'ai', x: 9.5, z: 112, heading: 90 },
    { role: 'ai', x: 134.5, z: 16, heading: 270 },
    { role: 'off', x: 134.5, z: 32, heading: 270 },
  ];
  setup.count = 4;
  applySetup(false);
});

// ---------------------------------------------------------------- builder
function syncBuilder() {
  const r = player();
  const c = r.cfg;
  $('s-width').value = c.width; $('v-width').textContent = `${c.width.toFixed(1)}"`;
  $('s-length').value = c.length; $('v-length').textContent = `${c.length.toFixed(1)}"`;
  $('s-speed').value = c.maxSpeed; $('v-speed').textContent = `${c.maxSpeed.toFixed(0)} in/s`;
  $('s-accel').value = c.accel; $('v-accel').textContent = `${c.accel.toFixed(0)} in/s\u00b2`;
  $('s-fly').value = c.flywheel; $('v-fly').textContent = `${c.flywheel.toFixed(0)} in/s`;
  $('s-pitch').value = c.pitch; $('v-pitch').textContent = `${c.pitch.toFixed(0)}\u00b0`;
  document.querySelectorAll('#dt-seg button').forEach((b) => {
    b.classList.toggle('on', b.dataset.dt === c.drivetrain);
  });
}

function bindSlider(id, label, key, fmt) {
  const el = $(id);
  el.addEventListener('input', () => {
    const v = parseFloat(el.value);
    const r = player();
    r.cfg[key] = v;
    $(label).textContent = fmt(v);
    r.setConfig({});
  });
}
bindSlider('s-width', 'v-width', 'width', (v) => `${v.toFixed(1)}"`);
bindSlider('s-length', 'v-length', 'length', (v) => `${v.toFixed(1)}"`);
bindSlider('s-speed', 'v-speed', 'maxSpeed', (v) => `${v.toFixed(0)} in/s`);
bindSlider('s-accel', 'v-accel', 'accel', (v) => `${v.toFixed(0)} in/s\u00b2`);
bindSlider('s-fly', 'v-fly', 'flywheel', (v) => `${v.toFixed(0)} in/s`);
bindSlider('s-pitch', 'v-pitch', 'pitch', (v) => `${v.toFixed(0)}\u00b0`);
document.querySelectorAll('#dt-seg button').forEach((b) => {
  b.addEventListener('click', () => {
    player().cfg.drivetrain = b.dataset.dt;
    syncBuilder();
    toast(`DRIVETRAIN ${b.dataset.dt.toUpperCase()}`);
  });
});

// ---------------------------------------------------------------- java
const SAMPLE = `package org.firstinspires.ftc.teamcode;

import com.qualcomm.robotcore.eventloop.opmode.Autonomous;
import com.qualcomm.robotcore.eventloop.opmode.LinearOpMode;
import com.qualcomm.robotcore.hardware.DcMotor;

@Autonomous(name = "HiveAuto")
public class HiveAuto extends LinearOpMode {
    @Override
    public void runOpMode() {
        telemetry.addData("Status", "Initialized");
        telemetry.addData("Alliance", getAlliance());
        telemetry.update();
        waitForStart();

        // drive off the wall and line up with the hive
        driveInches(34, 0.7);
        turnDegrees(90);
        strafeInches(10, 0.5);
        sleep(400);
        driveInches(22, 0.45);
        turnDegrees(-90);

        for (int i = 0; i < 3; i++) {
            shoot();
            sleep(500);
        }
        telemetry.addLine("auto complete");
        telemetry.update();
    }
}
`;

$('java-code').value = SAMPLE;
$('java-sample').addEventListener('click', () => { $('java-code').value = SAMPLE; });
$('java-run').addEventListener('click', () => runJava());
$('java-stop').addEventListener('click', () => {
  state.javaRunning = false;
  robots.forEach((r) => { r.auto = null; });
  $('java-status').textContent = 'stopped';
});

function braceBlock(src, openIdx) {
  let depth = 0;
  for (let i = openIdx; i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}') {
      depth--;
      if (depth === 0) return { body: src.slice(openIdx + 1, i), end: i };
    }
  }
  return null;
}

function stripTypes(code) {
  let s = code;
  s = s.replace(/\bfinal\s+/g, '');
  s = s.replace(/\b(?:double|float|int|long|boolean)\s+(\w+)\s*=/g, 'let $1 =');
  s = s.replace(/\b(?:double|float|int|long|boolean|String|Pose)\s+(\w+)\s*;/g, 'let $1;');
  s = s.replace(/\b(?:DcMotor|Servo|ElapsedTime)\s+(\w+)\s*;/g, 'let $1;');
  s = s.replace(/for\s*\(\s*(?:int|long|double|float)\s+/g, 'for (let ');
  s = s.replace(/\bnew\s+Pose\s*\(/g, 'api.pose(');
  s = s.replace(/\btelemetry\./g, 'api.telemetry.');
  s = s.replace(/\bgetAlliance\s*\(\s*\)/g, 'api.getAlliance()');
  s = s.replace(/\bopModeIsActive\s*\(\s*\)/g, 'api.opModeIsActive()');
  s = s.replace(/\bisStarted\s*\(\s*\)/g, 'api.isStarted()');
  s = s.replace(/\bisStopRequested\s*\(\s*\)/g, 'api.isStopRequested()');
  s = s.replace(/\bgetRuntime\s*\(\s*\)/g, 'api.getRuntime()');
  s = s.replace(/\bwaitForStart\s*\(\s*\)\s*;/g, 'await api.waitForStart();');
  s = s.replace(/\bsleep\s*\(/g, 'await api.sleep(');
  s = s.replace(/\b(driveInches|strafeInches|turnDegrees|driveToPose|shoot)\s*\(/g,
    'await api.$1(');
  s = s.replace(/(\w+)\.setPower\s*\(/g, 'await api.motor("$1").setPower(');
  s = s.replace(/(\w+)\.setPosition\s*\(/g, 'await api.servo("$1").setPosition(');
  s = s.replace(/while\s*\(\s*true\s*\)/g, 'while (!api.isStopRequested())');
  return s;
}

function javaToJs(source) {
  let src = source.replace(/\r/g, '');
  src = src.replace(/\/\*[\s\S]*?\*\//g, '');
  src = src.replace(/\/\/[^\n]*/g, '');
  const classIdx = src.search(/class\s+\w+/);
  let body = src;
  if (classIdx >= 0) {
    const open = src.indexOf('{', classIdx);
    const blk = open >= 0 ? braceBlock(src, open) : null;
    if (!blk) throw new Error('unbalanced class braces');
    body = blk.body;
  }
  // runOpMode body first, then any helper methods, as async arrow functions
  const runIdx = body.search(/void\s+runOpMode\s*\(/);
  if (runIdx < 0) throw new Error('no runOpMode() found');
  const runOpen = body.indexOf('{', runIdx);
  const runBlk = runOpen >= 0 ? braceBlock(body, runOpen) : null;
  if (!runBlk) throw new Error('unbalanced runOpMode braces');
  const run = stripTypes(runBlk.body);
  body = body.slice(0, runIdx) + body.slice(runBlk.end + 1);

  const helpers = [];
  const helperRe = /(?:public|private|protected)\s*(?:static\s+)?(?:void|double|int|boolean|float|String)\s+(\w+)\s*\(([^)]*)\)\s*(?:throws\s+[\w.,\s]+)?\{/g;
  const matches = [];
  let match;
  while ((match = helperRe.exec(body)) && matches.length < 40) matches.push(match);
  for (const m of matches.reverse()) {
    const open = body.indexOf('{', m.index + m[0].length - 1);
    if (open < 0) continue;
    const blk = braceBlock(body, open);
    if (!blk) continue;
    const args = m[2].trim()
      ? m[2].split(',').map((p) => p.trim().split(/\s+/).pop()).join(', ') : '';
    helpers.unshift(`const ${m[1]} = async (${args}) => {${stripTypes(blk.body)}};`);
    body = body.slice(0, m.index) + body.slice(blk.end + 1);
  }
  return { code: `${helpers.join('\n')}\n${run}`, helpers: helpers.length };
}

function telemetryRender() {
  $('java-telemetry').textContent = apiState.lines.join('\n');
}

const apiState = { lines: [] };

function makeApi(robot) {
  const api = {
    telemetry: {
      addData(k, v) { apiState.lines.push(`${k}: ${v}`); },
      addLine(v) { apiState.lines.push(String(v)); },
      update() { telemetryRender(); },
      clear() { apiState.lines = []; },
    },
    motor: (name) => ({
      setPower(p) { robot.motors = robot.motors || {}; robot.motors[name] = p; },
      getPower() { return (robot.motors && robot.motors[name]) || 0; },
    }),
    servo: (name) => ({
      setPosition(p) { robot.servos = robot.servos || {}; robot.servos[name] = p; },
      getPosition() { return (robot.servos && robot.servos[name]) || 0; },
    }),
    getAlliance: () => robot.alliance.toUpperCase(),
    opModeIsActive: () => state.javaRunning,
    isStarted: () => state.javaRunning,
    isStopRequested: () => !state.javaRunning,
    getRuntime: () => (performance.now() - javaStart) / 1000,
    waitForStart: () => Promise.resolve(),
    sleep: (ms) => new Promise((resolve) => setTimeout(resolve, Math.min(ms, 5000))),
    pose: (x, z, h) => ({ x, z, h }),
    driveInches: (inches, power = 0.6) => command(robot, { type: 'drive', inches, power }),
    strafeInches: (inches, power = 0.6) => command(robot, { type: 'strafe', inches, power }),
    turnDegrees: (deg) => command(robot, { type: 'turn', degrees: deg }),
    driveToPose: (x, z, h = 0) => command(robot, { type: 'pose', x, z, heading: h }),
    shoot: () => { const b = robot.shoot(); return Promise.resolve(!!b); },
  };
  return api;
}

function command(robot, cmd) {
  return new Promise((resolve) => {
    robot.auto = { ...cmd, done: 0, resolve };
  });
}

let javaStart = performance.now();

async function runJava() {
  javaStart = performance.now();
  const src = $('java-code').value;
  const robot = robots.find((r) => r.role === 'java') || player();
  state.javaRunning = true;
  apiState.lines = [];
  telemetryRender();
  $('java-status').textContent = 'compiling';
  try {
    const { code, helpers } = javaToJs(src);
    const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor;
    const fn = new AsyncFunction('api', code);
    $('java-status').textContent = `running (${helpers} helpers)`;
    state.mode = 'onbot';
    await fn(makeApi(robot));
    $('java-status').textContent = 'finished';
  } catch (err) {
    $('java-status').textContent = `error: ${err.message}`;
    apiState.lines.push(String(err.message));
    telemetryRender();
  } finally {
    state.javaRunning = false;
    robot.auto = null;
  }
}

// ---------------------------------------------------------------- AI
function aiUpdate(dt) {
  for (const robot of robots) {
    if (robot.role !== 'ai' || !robot.group.visible) continue;
    robot.aiT = (robot.aiT || 0) + dt;
    if (robot.aiT < 0.25) continue;
    robot.aiT = 0;
    // nearest free pollen
    let best = null, bd = 1e9;
    for (const b of arena.balls) {
      if (!b.free || b.kind !== 'pollen') continue;
      const d = Math.hypot(b.mesh.position.x - robot.position.x,
        b.mesh.position.z - robot.position.z);
      if (d < bd) { bd = d; best = b; }
    }
    if (robot.hopper.length >= 3 || !best) {
      const hive = arena.hives[robot.alliance];
      const dir = robot.alliance === 'red' ? 1 : -1;
      const tx = hive.center.x - dir * 42;
      const tz = hive.center.z;
      const dx = tx - robot.position.x, dz = tz - robot.position.z;
      const dist = Math.hypot(dx, dz);
      robot.yaw = (THREE.MathUtils.radToDeg(Math.atan2(dx, dz)) + 360) % 360;
      if (dist > 30) robot.drive(dt, { forward: 0.5, strafe: 0, turn: 0, boost: false });
      else if (robot.hopper.length) robot.shoot();
    } else {
      const dx = best.mesh.position.x - robot.position.x;
      const dz = best.mesh.position.z - robot.position.z;
      const dist = Math.hypot(dx, dz);
      robot.yaw = (THREE.MathUtils.radToDeg(Math.atan2(dx, dz)) + 360) % 360;
      if (dist > 6) robot.drive(dt, { forward: 0.55, strafe: 0, turn: 0, boost: false });
      else if (robot.intake && best.free) {
        // intake
        arena.physics.removeBody(best.body);
        best.free = false;
        arena.root.remove(best.mesh);
        const idx = arena.balls.indexOf(best);
        if (idx >= 0) arena.balls.splice(idx, 1);
        robot.addBall(best.kind);
      }
    }
  }
}

// ---------------------------------------------------------------- camera
// World-space mount points for the fixed viewpoints (field coords -> world).
const driverEye = (alliance) => new THREE.Vector3(...fw(alliance === 'red' ? -26 : 170, 72, 66));
const HIVE_AIM = new THREE.Vector3(...fw(72, 72, 24));   // driver look-at (72", 24", 72")
const CHASE_BACK = 34, CHASE_UP = 26;

const _dir = new THREE.Vector3();
function lookDir(yawDeg, pitchDeg) {
  const y = THREE.MathUtils.degToRad(yawDeg);
  const p = THREE.MathUtils.degToRad(pitchDeg);
  return _dir.set(Math.sin(y) * Math.cos(p), Math.sin(p), Math.cos(y) * Math.cos(p)).clone();
}

function baseLookAngles(from, to) {
  const dx = to.x - from.x, dy = to.y - from.y, dz = to.z - from.z;
  const yaw = THREE.MathUtils.radToDeg(Math.atan2(dx, dz));
  const flat = Math.hypot(dx, dz);
  const pitch = THREE.MathUtils.radToDeg(Math.atan2(dy, flat));
  return { yaw, pitch };
}

let lastCameraKey = '';
// Pure camera solve: where the active viewpoint wants to be and what it
// wants to look at. Kept separate from updateCamera so __bio.cameraInfo can
// report live values even on a slow frame.
function solveCamera() {
  const r = player();
  let pos, target;
  if (state.firstPerson && state.camera === 'chase') {
    // Mast/driver-cam: 16" up, just ahead of the chassis so the robot's own
    // body and hopper never block the view. Full -35..+75 pitch.
    const f = r.forward();
    pos = r.position.clone().addScaledVector(f, 9).setY(16);
    target = pos.clone().addScaledVector(lookDir(r.yaw + view.fp.yaw, view.fp.pitch), 120);
  } else if (state.camera === 'driver') {
    pos = driverEye(state.alliance);
    const base = baseLookAngles(pos, HIVE_AIM);
    target = pos.clone().addScaledVector(
      lookDir(base.yaw + view.driver.yaw, base.pitch + view.driver.pitch), 200);
  } else if (state.camera === 'chase') {
    const f = r.forward();
    pos = r.position.clone().addScaledVector(f, -CHASE_BACK).setY(CHASE_UP);
    const aim = r.position.clone().addScaledVector(f, 22).setY(10);
    const base = baseLookAngles(pos, aim);
    // Bias the aim down to the spec's -18 deg while keeping the robot and the
    // hive ahead in frame; right-drag adds an orbit offset on top.
    target = pos.clone().addScaledVector(
      lookDir(base.yaw + view.chase.yaw, clamp(base.pitch - 2 + view.chase.pitch, -80, 20)),
      140);
  } else {
    const cp = Math.cos(orbit.pitch);
    pos = new THREE.Vector3(
      Math.sin(orbit.yaw) * orbit.dist * cp,
      Math.sin(orbit.pitch) * orbit.dist,
      Math.cos(orbit.yaw) * orbit.dist * cp,
    ).add(orbit.target);
    target = orbit.target.clone();
  }
  return { pos, target };
}

function updateCamera(dt) {
  const cameraKey = (state.firstPerson ? 'fp' : state.camera) + ':' + state.alliance;
  const modeChanged = cameraKey !== lastCameraKey;
  lastCameraKey = cameraKey;
  const { pos, target } = solveCamera();
  // Fixed viewpoints snap on a mode change; first person never lags (the view
  // would swim inside the robot). Chase/orbit keep their damping.
  if (modeChanged || state.firstPerson) camera.position.copy(pos);
  else camera.position.lerp(pos, Math.min(1, dt * 6));
  camera.lookAt(target);
  const fovKey = state.firstPerson ? 'fp' : (state.camera === 'orbit' ? 'orbit' : state.camera);
  const wantedFov = view.fov[fovKey] || 60;
  if (Math.abs(camera.fov - wantedFov) > 0.01) {
    camera.fov += (wantedFov - camera.fov) * Math.min(1, dt * 8);
    camera.updateProjectionMatrix();
  }
  const look = activeLook();
  window.__bioCamera = {
    mode: state.firstPerson ? 'first-person' : state.camera,
    firstPerson: state.firstPerson,
    yaw: look ? look.yaw : THREE.MathUtils.radToDeg(orbit.yaw),
    pitch: look ? look.pitch : THREE.MathUtils.radToDeg(orbit.pitch),
    dist: orbit.dist,
    fov: camera.fov,
    pos: [camera.position.x, camera.position.y, camera.position.z],
    target: [target.x, target.y, target.z],
  };
}

// ---------------------------------------------------------------- modes
function modeUpdate(dt) {
  if (state.mode !== 'timed' || !state.matchRunning) return;
  state.phaseTimer -= dt;
  if (state.phaseTimer <= 0) {
    if (state.phase === 'auto') {
      scoreParks();
      state.phase = 'transition';
      state.phaseTimer = 8;
    } else if (state.phase === 'transition') {
      state.phase = 'teleop';
      state.phaseTimer = 120;
    } else {
      scoreParks();
      state.matchRunning = false;
      state.phase = 'complete';
      state.phaseTimer = 0;
      toast('MATCH COMPLETE');
    }
  }
}

function scoreParks() {
  for (const robot of robots) {
    if (!robot.group.visible) continue;
    const rect = CFG.ZONES[robot.alliance].loading;
    if (inRect(robot.x, robot.z, rect)) {
      arena.score[robot.alliance].park += 5;
      toast(`${robot.alliance.toUpperCase()} PARK +5`);
    }
  }
}

// ---------------------------------------------------------------- loop
function resize() {
  const w = canvas.clientWidth || 1;
  const h = canvas.clientHeight || 1;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);

let last = performance.now();
let fpsAcc = 0, fpsN = 0;

function frame(now) {
  const raw = (now - last) / 1000;
  const dt = Math.min(0.05, raw);
  last = now;
  // fps must come from the real frame time, not the clamped physics step.
  fpsAcc += raw; fpsN++;
  if (fpsAcc > 0.5) { state.fps = fpsN / fpsAcc; fpsAcc = 0; fpsN = 0; }

  const r = player();
  const human = {
    forward: held.w - held.s,
    strafe: held.e - held.q,
    turn: held.d - held.a,
    boost: !!held.shift,
  };
  if (state.setupOpen) {
    // Setup mode is a placement sandbox: freeze every robot so a spawn stays
    // exactly where it was clicked until APPLY & RESTART.
    for (const robot of robots) {
      if (robot.body) robot.body.velocity.set(0, 0, 0);
    }
  } else {
    // Hand control back to the driver only when no OpMode command owns the robot.
    if (r.role === 'human' && !(state.javaRunning && r.auto)) r.drive(dt, human);
    for (const robot of robots) {
      if (!robot.group.visible) continue;
      if (robot.role === 'human') robot.updateAuto(dt);
      else if (robot.role === 'java') robot.updateAuto(dt);
    }
    aiUpdate(dt);
  }
  arena.physics.step(1 / 240, dt, 8);
  arena.update(dt);

  // intake: pick up nearby free pollen
  if (r.intake) {
    for (const ball of arena.balls) {
      if (!ball.free) continue;
      if (Math.hypot(ball.mesh.position.x - r.position.x,
        ball.mesh.position.z - r.position.z) < 11 &&
        r.hopper.length < r.cfg.capacity) {
        arena.physics.removeBody(ball.body);
        ball.free = false;
        arena.root.remove(ball.mesh);
        const idx = arena.balls.indexOf(ball);
        if (idx >= 0) arena.balls.splice(idx, 1);
        r.addBall(ball.kind);
      }
    }
  }

  // hive + garden toasts
  for (const evt of arena.events.splice(0)) {
    if (evt.type === 'tip') toast(`${evt.hive.alliance.toUpperCase()} HIVE TIPPED +20`, 2200);
    if (evt.type === 'capture') toast(`${evt.hive.alliance.toUpperCase()} hive +1`);
    if (evt.type === 'garden') toast(`${evt.alliance.toUpperCase()} GARDEN +1`);
  }

  modeUpdate(dt);
  for (const robot of robots) robot.updateArc(robot === r);
  updateCamera(dt);
  updateHud();
  if (state.toastT > 0) {
    state.toastT -= dt;
    if (state.toastT <= 0) $('toast').classList.remove('show');
  }
  // __bioSkipRender lets the QA harness run the simulation without GPU work.
  if (!window.__bioSkipRender) renderer.render(scene, camera);
  requestAnimationFrame(frame);
}

// ---------------------------------------------------------------- boot
$('start-btn').addEventListener('click', () => {
  $('start-overlay').classList.add('hidden');
  canvas.focus();
});
document.querySelectorAll('.panel .close').forEach((b) => {
  b.addEventListener('click', () => togglePanel(b.dataset.act));
});
$('start-overlay').addEventListener('click', (ev) => {
  if (ev.target.id === 'start-overlay') $('start-overlay').classList.add('hidden');
});

applySetup(false);
resize();
renderSetup();
syncBuilder();
updateHud();
requestAnimationFrame(frame);

// Read-only handle for the automated QA suite (web/test_suite.mjs). It exposes
// live state and never drives gameplay on its own.
window.__bio = { state, robots, arena, setup, camera, orbit, view, player, applySetup, held,
  CFG,
  // Live view of the camera rig: solved from state on read, so a check never
  // reads a stale frame on a slow GPU.
  get cameraInfo() {
    const { pos, target } = solveCamera();
    const look = activeLook();
    const fovKey = state.firstPerson ? 'fp' : (state.camera === 'orbit' ? 'orbit' : state.camera);
    return { ...window.__bioCamera,
      mode: state.firstPerson ? 'first-person' : state.camera,
      firstPerson: state.firstPerson,
      yaw: look ? look.yaw : THREE.MathUtils.radToDeg(orbit.yaw),
      pitch: look ? look.pitch : THREE.MathUtils.radToDeg(orbit.pitch),
      dist: orbit.dist,
      fov: view.fov[fovKey] || 60,
      pos: [pos.x, pos.y, pos.z],
      target: [target.x, target.y, target.z] };
  } };
