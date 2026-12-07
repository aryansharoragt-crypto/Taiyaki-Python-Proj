// BIOBUZZ web app: 50-check Playwright end-to-end suite (Category F).
//
// Run:  node web/test_suite.mjs
// Prints one [PASS]/[FAIL] line per check, writes /tmp/web_tests.log (plain
// lines) and /tmp/web_tests.json ({id,name,pass,cause}[]), exits 0 only if
// all 50 checks pass.
//
// The suite needs Chromium's system libraries. They are staged in .qa-libs/ and
// .sysroot/ inside the repo, so LD_LIBRARY_PATH is extended before launch.
import { chromium } from 'playwright';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { PNG } from 'pngjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..');
const PORT = 3100;
const URL = `http://127.0.0.1:${PORT}/`;

const libDirs = [
  path.join(REPO, '.qa-libs'),
  path.join(REPO, '.sysroot/lib/usr/lib/x86_64-linux-gnu'),
].filter((d) => fs.existsSync(d));
process.env.LD_LIBRARY_PATH = [...libDirs, process.env.LD_LIBRARY_PATH || '']
  .filter(Boolean).join(':');
const fontConf = path.join(REPO, '.qa-libs/fonts.conf');
if (fs.existsSync(fontConf)) process.env.FONTCONFIG_FILE = fontConf;

// ------------------------------------------------------------------ server
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.json': 'application/json' };

function startServer() {
  const server = http.createServer((req, res) => {
    let rel = decodeURIComponent(req.url.split('?')[0]);
    if (rel === '/') rel = '/index.html';
    const file = path.join(HERE, path.normalize(rel).replace(/^([/\\])+/, ''));
    if (!file.startsWith(HERE)) { res.writeHead(403); res.end('forbidden'); return; }
    fs.readFile(file, (err, data) => {
      if (err) { res.writeHead(404, { 'content-type': 'text/plain' }); res.end('not found'); return; }
      res.writeHead(200, { 'content-type': MIME[path.extname(file)] || 'application/octet-stream' });
      res.end(data);
    });
  });
  return new Promise((resolve) => {
    server.on('error', () => resolve(null));  // port already served: reuse it
    server.listen(PORT, '127.0.0.1', () => resolve(server));
  });
}

// ------------------------------------------------------------------ results
const results = [];
function record(id, name, pass, cause) {
  results.push({ id, name, pass, cause: cause || '' });
  const line = pass ? `[PASS] ${id} ${name}` : `[FAIL] ${id} ${name} \u2014 ${cause}`;
  console.log(line);
}
async function T(id, name, fn) {
  try {
    const r = await fn();
    if (r === true) return record(id, name, true);
    if (r && typeof r === 'object') return record(id, name, !!r.pass, r.cause || 'assertion failed');
    record(id, name, false, String(r || 'assertion failed'));
  } catch (err) {
    record(id, name, false, `exception: ${err && err.message ? err.message : err}`);
  }
}
const fail = (cause) => ({ pass: false, cause });
const near = (a, b, tol) => Math.abs(a - b) <= tol;

// ------------------------------------------------------------------ main
const server = await startServer();
const browser = await chromium.launch({
  args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
page.setDefaultTimeout(15000);

const consoleErrors = [];
const pageErrors = [];
const responses = [];
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
page.on('pageerror', (e) => pageErrors.push(e.message));
page.on('response', (r) => responses.push({ url: r.url(), status: r.status() }));

const blur = () => page.evaluate(() => document.activeElement && document.activeElement.blur());
const key = async (k, wait = 150) => { await blur(); await page.keyboard.press(k); await page.waitForTimeout(wait); };
const hold = async (keys, ms) => {
  await blur();
  for (const k of keys) await page.keyboard.down(k);
  await page.waitForTimeout(ms);
  for (const k of keys) await page.keyboard.up(k);
};
const poseOf = () => page.evaluate(() => {
  const p = window.__bio.player();
  return { x: p.x, z: p.z, yaw: p.yaw, role: p.role };
});
const setPose = (x, z, h) => page.evaluate(([px, pz, ph]) => {
  const p = window.__bio.player();
  p.setPose(px, pz, ph);
  p.body.velocity.set(0, 0, 0);
}, [x, z, h]);
const isVisible = (sel) => page.evaluate((s) => {
  const el = document.querySelector(s);
  if (!el) return false;
  return !el.classList.contains('hidden') && getComputedStyle(el).display !== 'none';
}, sel);
const textOf = (sel) => page.evaluate((s) => (document.querySelector(s) || {}).textContent || '', sel);

let cameraAtStart = null;

// ================================================================== A. load
await page.goto(URL, { waitUntil: 'load' });
await page.waitForFunction(() => window.__bio && document.getElementById('pill-fps')
  && document.getElementById('pill-fps').textContent !== '-- fps', null, { timeout: 30000 });
await page.waitForTimeout(600);

await T('F-01', 'page title identifies the BIOBUZZ web arena', async () => {
  const title = await page.title();
  return title.includes('BIOBUZZ') ? true : fail(`title was "${title}"`);
});

await T('F-02', 'no console errors during load', async () =>
  (consoleErrors.length === 0 ? true : fail(consoleErrors.slice(0, 3).join(' | '))));

await T('F-03', 'no uncaught page exceptions during load', async () =>
  (pageErrors.length === 0 ? true : fail(pageErrors.slice(0, 3).join(' | '))));

await T('F-04', 'three.js ES module loads from the import map (200)', async () => {
  const hit = responses.find((r) => r.url.includes('three.module.js'));
  if (!hit) return fail('three.module.js was never requested');
  return hit.status === 200 ? true : fail(`three.module.js status ${hit.status}`);
});

await T('F-05', 'cannon-es module loads from the import map (200)', async () => {
  const hit = responses.find((r) => r.url.includes('cannon-es.js'));
  if (!hit) return fail('cannon-es.js was never requested');
  return hit.status === 200 ? true : fail(`cannon-es.js status ${hit.status}`);
});

await T('F-06', 'app module booted and exposed its live state', async () =>
  (await page.evaluate(() => !!window.__bio && !!window.__bio.arena) ? true
    : fail('window.__bio missing (module did not boot)')));

await T('F-07', 'WebGL canvas element exists', async () =>
  (await page.evaluate(() => !!document.getElementById('view')) ? true : fail('#view missing')));

await T('F-08', 'canvas backing store and layout size are non-zero', async () => {
  const size = await page.evaluate(() => {
    const c = document.getElementById('view');
    return { w: c.width, h: c.height, cw: c.clientWidth, ch: c.clientHeight };
  });
  return size.w > 0 && size.h > 0 && size.cw > 0 && size.ch > 0 ? true
    : fail(`canvas ${size.w}x${size.h} css ${size.cw}x${size.ch}`);
});

await T('F-09', 'WebGL context is live and not lost', async () => {
  const state = await page.evaluate(() => {
    const c = document.getElementById('view');
    const gl = c.getContext('webgl2') || c.getContext('webgl');
    return gl ? { lost: gl.isContextLost(), renderer: gl.getParameter(gl.RENDERER) } : null;
  });
  if (!state) return fail('no WebGL context on #view');
  return state.lost ? fail('WebGL context lost') : true;
});

await page.click('#start-btn');
await page.waitForTimeout(900);

await T('F-10', 'scene renders a non-blank frame (>5% non-background pixels)', async () => {
  const shot = await page.evaluate(() => {
    document.getElementById('hud').style.display = 'none';
    document.getElementById('topbar').style.display = 'none';
    return true;
  });
  if (!shot) return fail('could not hide HUD for pixel probe');
  await page.waitForTimeout(250);
  const buf = await page.locator('#view').screenshot();
  await page.evaluate(() => {
    document.getElementById('hud').style.display = '';
    document.getElementById('topbar').style.display = '';
  });
  const png = PNG.sync.read(buf);
  let nonBg = 0, total = 0;
  const colors = new Set();
  for (let y = 0; y < png.height; y += 3) {
    for (let x = 0; x < png.width; x += 3) {
      const i = (png.width * y + x) << 2;
      const r = png.data[i], g = png.data[i + 1], b = png.data[i + 2];
      total += 1;
      if (Math.abs(r - 10) + Math.abs(g - 16) + Math.abs(b - 23) > 24) nonBg += 1;
      if (colors.size < 8000) colors.add((r << 16) | (g << 8) | b);
    }
  }
  const frac = nonBg / Math.max(1, total);
  if (frac < 0.05) return fail(`only ${(frac * 100).toFixed(1)}% of pixels differ from the background`);
  return colors.size > 30 ? true : fail(`only ${colors.size} distinct colours (flat image)`);
});

// Rendering is verified; the rest of the suite runs the simulation without
// software-GL work so interactions are not throttled to a few frames a second.
await page.evaluate(() => { window.__bioSkipRender = true; });

// ================================================================== B. HUD
await T('F-11', 'fps pill reports a positive numeric frame rate', async () => {
  const text = await textOf('#pill-fps');
  const m = /^(\d+) fps$/.exec(text.trim());
  if (!m) return fail(`pill text "${text}"`);
  return Number(m[1]) > 0 ? true : fail(`fps ${m[1]}`);
});

await T('F-12', 'hive status reports both RED and BLUE hives', async () => {
  const text = await textOf('#hive-status');
  return text.includes('RED hive') && text.includes('BLUE hive') ? true
    : fail(`status "${text}"`);
});

await T('F-13', 'RED hive starts NORTH and BLUE hive starts SOUTH (away from flower)', async () => {
  const text = await textOf('#hive-status');
  const m = /RED hive: (\w+).*BLUE hive: (\w+)/.exec(text);
  if (!m) return fail(`status "${text}"`);
  return m[1] === 'NORTH' && m[2] === 'SOUTH' ? true : fail(`RED ${m[1]} / BLUE ${m[2]}`);
});

await T('F-14', 'each hive is pre-staged with 3 nectar', async () => {
  const load = await page.evaluate(() => ({
    red: window.__bio.arena.hives.red.load,
    blue: window.__bio.arena.hives.blue.load,
  }));
  return load.red.nectar === 3 && load.blue.nectar === 3 ? true
    : fail(`red ${JSON.stringify(load.red)} blue ${JSON.stringify(load.blue)}`);
});

await T('F-15', 'scoreboard totals and breakdown are numeric', async () => {
  const hud = await page.evaluate(() => ({
    red: document.getElementById('red-total').textContent,
    blue: document.getElementById('blue-total').textContent,
    redSub: document.getElementById('red-sub').textContent,
    blueSub: document.getElementById('blue-sub').textContent,
  }));
  const numeric = (v) => v.trim() !== '' && Number.isFinite(Number(v));
  if (!numeric(hud.red) || !numeric(hud.blue)) return fail(`totals "${hud.red}"/"${hud.blue}"`);
  const parts = (s) => /hive \d+/.test(s) && /garden \d+/.test(s) && /park \d+/.test(s) && /tips \d+/.test(s);
  return parts(hud.redSub) && parts(hud.blueSub) ? true : fail(`sub "${hud.redSub}" / "${hud.blueSub}"`);
});

await T('F-16', 'pose readout matches the live player pose', async () => {
  await setPose(64, 88, 90);
  await page.waitForTimeout(250);
  const pose = await poseOf();
  const text = await textOf('#pose');
  const m = /x (-?\d+\.\d) \u00b7 z (-?\d+\.\d) \u00b7 (-?\d+)\u00b0/.exec(text);
  if (!m) return fail(`pose text "${text}"`);
  return near(Number(m[1]), pose.x, 0.2) && near(Number(m[2]), pose.z, 0.2)
    && near(Number(m[3]), Math.round(pose.yaw), 1) ? true : fail(`readout "${text}" vs robot ${JSON.stringify(pose)}`);
});

// ============================================================== C. driving
// Park the AI chassis so driving measurements are not disturbed by traffic.
await page.evaluate(() => {
  window.__bio.robots.forEach((r, i) => {
    if (i === 0) return;
    r.role = 'off';
    r.group.visible = false;
    if (r.body) r.body.collisionResponse = false;
  });
});

await T('F-17', 'W drives the robot forward along its heading', async () => {
  await setPose(40, 72, 0);
  await hold(['w'], 900);
  const p = await poseOf();
  return p.z - 72 > 10 ? true : fail(`moved ${(p.z - 72).toFixed(1)}in`);
});

await T('F-18', 'S drives the robot backward', async () => {
  await setPose(40, 72, 0);
  await hold(['s'], 900);
  const p = await poseOf();
  return 72 - p.z > 10 ? true : fail(`moved ${(72 - p.z).toFixed(1)}in`);
});

await T('F-19', 'A and D turn the chassis in opposite directions', async () => {
  await setPose(40, 72, 0);
  await hold(['a'], 500);
  const afterA = (await poseOf()).yaw;
  await setPose(40, 72, 0);
  await hold(['d'], 500);
  const afterD = (await poseOf()).yaw;
  const da = ((afterA - 0 + 540) % 360) - 180;
  const dd = ((afterD - 0 + 540) % 360) - 180;
  if (Math.abs(da) < 20 || Math.abs(dd) < 20) return fail(`A ${da.toFixed(1)}deg D ${dd.toFixed(1)}deg`);
  return Math.sign(da) !== Math.sign(dd) ? true : fail(`A and D both turned ${da.toFixed(1)}deg`);
});

await T('F-20', 'Q and E strafe the mecanum drivetrain sideways', async () => {
  await setPose(40, 72, 0);
  await hold(['e'], 800);
  const right = (await poseOf()).x - 40;
  await setPose(40, 72, 0);
  await hold(['q'], 800);
  const left = (await poseOf()).x - 40;
  if (Math.abs(right) < 8 || Math.abs(left) < 8) return fail(`E ${right.toFixed(1)}in Q ${left.toFixed(1)}in`);
  return Math.sign(right) !== Math.sign(left) ? true : fail(`Q and E both moved ${right.toFixed(1)}in`);
});

await T('F-21', 'Shift boost raises top speed above the cruise setting', async () => {
  const speed = () => page.evaluate(() => {
    const b = window.__bio.player().body;
    return Math.hypot(b.velocity.x, b.velocity.z);
  });
  await setPose(24, 24, 0);
  await blur();
  await page.keyboard.down('w');
  await page.waitForTimeout(1100);
  const cruise = await speed();
  await page.keyboard.up('w');
  await setPose(24, 24, 0);
  await page.waitForTimeout(150);
  await page.keyboard.down('Shift');
  await page.keyboard.down('w');
  await page.waitForTimeout(1100);
  const boost = await speed();
  await page.keyboard.up('w');
  await page.keyboard.up('Shift');
  if (cruise < 20) return fail(`cruise speed only ${cruise.toFixed(1)} in/s`);
  return boost > cruise * 1.12 ? true
    : fail(`cruise ${cruise.toFixed(1)} in/s, boost ${boost.toFixed(1)} in/s`);
});

await T('F-22', 'driving into the +X wall never tunnels out of the arena', async () => {
  await setPose(120, 72, 90);
  await hold(['w'], 2600);
  const p = await poseOf();
  if (p.x > 143) return fail(`x=${p.x.toFixed(1)} is outside the 144in wall`);
  return p.x <= 136.5 && p.x > 124 ? true : fail(`x=${p.x.toFixed(1)} not clamped near the wall`);
});

await T('F-23', 'driving into the -Z wall never tunnels out of the arena', async () => {
  await setPose(72, 40, 180);
  await hold(['w'], 2200);
  const p = await poseOf();
  if (p.z < 1) return fail(`z=${p.z.toFixed(1)} is outside the 0in wall`);
  return p.z >= 7.5 && p.z < 40 ? true : fail(`z=${p.z.toFixed(1)} not clamped near the wall`);
});

await T('F-24', 'four seconds of full-speed driving keeps the robot on the field', async () => {
  await setPose(30, 30, 45);
  await hold(['Shift', 'w'], 2000);
  await hold(['w', 'a'], 2000);
  const p = await poseOf();
  const inside = p.x >= 1 && p.x <= 143 && p.z >= 1 && p.z <= 143;
  return inside ? true : fail(`robot at (${p.x.toFixed(1)}, ${p.z.toFixed(1)})`);
});

// =============================================================== D. camera
await T('F-25', 'C cycles the camera through ORBIT, DRIVER and CHASE', async () => {
  await page.evaluate(() => { window.__bio.state.camera = 'orbit'; });
  const seen = [];
  for (let i = 0; i < 3; i++) {
    await key('c', 220);
    const pill = await textOf('#pill-cam');
    seen.push((/CAM (\w+)/.exec(pill) || [])[1] || pill);
  }
  return seen.join(',') === 'DRIVER,CHASE,ORBIT' ? true : fail(`cycle was ${seen.join(',')}`);
});

await T('F-26', 'V switches to the first-person chase camera', async () => {
  await key('v', 250);
  const cam = await page.evaluate(() => window.__bio.state.camera);
  const pill = await textOf('#pill-cam');
  const first = await page.evaluate(() => window.__bio.state.firstPerson);
  return cam === 'chase' && pill.includes('CHASE') && first === true ? true
    : fail(`camera ${cam}, firstPerson ${first}, pill "${pill}"`);
});

await T('F-27', 'mouse wheel zoom changes the orbit camera distance', async () => {
  await page.evaluate(() => { window.__bio.state.camera = 'orbit'; window.__bio.orbit.dist = 250; });
  await page.mouse.move(640, 420);
  await page.waitForTimeout(1200);
  const before = await page.evaluate(() =>
    window.__bio.camera.position.distanceTo(window.__bio.orbit.target));
  await page.mouse.move(640, 420);
  await page.mouse.wheel(0, -600);
  await page.waitForTimeout(1200);
  const after = await page.evaluate(() =>
    window.__bio.camera.position.distanceTo(window.__bio.orbit.target));
  return Math.abs(after - before) > 8 ? true
    : fail(`camera distance ${before.toFixed(1)} -> ${after.toFixed(1)}`);
});

// ============================================================== E. shooting
const loadHopper = (n) => page.evaluate((count) => {
  const p = window.__bio.player();
  p.hopper = new Array(count).fill('pollen');
  p._refreshHopper();
}, n);

await T('F-28', 'Space fires a shot that becomes a live ball on the field', async () => {
  await setPose(72, 40, 0);
  await loadHopper(4);
  const before = await page.evaluate(() => window.__bio.arena.balls.length);
  await key('Space', 400);
  const after = await page.evaluate(() => window.__bio.arena.balls.length);
  return after === before + 1 ? true : fail(`ball count ${before} -> ${after}`);
});

await T('F-29', 'firing removes exactly one ball from the hopper', async () => {
  await loadHopper(4);
  await key('Space', 300);
  const n = await page.evaluate(() => window.__bio.player().hopper.length);
  return n === 3 ? true : fail(`hopper has ${n} balls`);
});

await T('F-30', 'firing shows the "shot away" confirmation toast', async () => {
  await loadHopper(2);
  await key('Space', 200);
  const toast = await page.evaluate(() => ({
    text: document.getElementById('toast').textContent,
    shown: document.getElementById('toast').classList.contains('show'),
  }));
  return toast.text.includes('shot away') && toast.shown ? true
    : fail(`toast "${toast.text}" shown=${toast.shown}`);
});

await T('F-31', 'an empty hopper refuses to fire and spawns no ball', async () => {
  await loadHopper(0);
  const before = await page.evaluate(() => window.__bio.arena.balls.length);
  await key('Space', 300);
  const after = await page.evaluate(() => window.__bio.arena.balls.length);
  const toast = await textOf('#toast');
  if (after !== before) return fail(`ball count changed ${before} -> ${after}`);
  return toast.includes('hopper empty') ? true : fail(`toast "${toast}"`);
});

// ================================================================ F. setup
await T('F-32', 'G opens the match setup panel', async () => {
  await key('g', 300);
  const open = await page.evaluate(() => window.__bio.state.setupOpen);
  const visible = await isVisible('#setup-panel');
  return open && visible ? true : fail(`setupOpen=${open} visible=${visible}`);
});

await T('F-33', 'setup editor renders four robot rows', async () => {
  const n = await page.evaluate(() => document.querySelectorAll('#setup-rows .setup-row').length);
  return n === 4 ? true : fail(`${n} rows rendered`);
});

await T('F-34', 'robot count buttons set the count and APPLY hides extra robots', async () => {
  await page.click('#count-seg button[data-count="2"]');
  const count = await page.evaluate(() => window.__bio.setup.count);
  if (count !== 2) return fail(`count ${count}`);
  await page.click('#setup-apply');
  await page.waitForTimeout(250);
  const hidden = await page.evaluate(() =>
    window.__bio.robots.slice(2).every((r) => !r.group.visible && r.role === 'off'));
  return hidden ? true : fail('robots 3-4 still active after applying count 2');
});

await T('F-35', 'per-robot role select changes that robot role', async () => {
  await page.selectOption('#setup-rows select[data-i="1"]', 'java');
  await page.click('#setup-apply');
  await page.waitForTimeout(250);
  const role = await page.evaluate(() => window.__bio.robots[1].role);
  const rowRole = await page.evaluate(() => window.__bio.setup.rows[1].role);
  return role === 'java' && rowRole === 'java' ? true : fail(`robot role "${role}", row "${rowRole}"`);
});

await T('F-36', 'typed X/Z coordinates move the selected robot', async () => {
  await page.fill('#setup-rows input[data-i="0"][data-f="x"]', '60');
  await page.locator('#setup-rows input[data-i="0"][data-f="x"]').dispatchEvent('change');
  await page.fill('#setup-rows input[data-i="0"][data-f="z"]', '60');
  await page.locator('#setup-rows input[data-i="0"][data-f="z"]').dispatchEvent('change');
  await page.waitForTimeout(200);
  const p = await poseOf();
  return near(p.x, 60, 0.6) && near(p.z, 60, 0.6) ? true : fail(`robot at (${p.x}, ${p.z})`);
});

await T('F-37', 'typed heading rotates the selected robot', async () => {
  await page.fill('#setup-rows input[data-i="0"][data-f="heading"]', '180');
  await page.locator('#setup-rows input[data-i="0"][data-f="heading"]').dispatchEvent('change');
  await page.waitForTimeout(200);
  const p = await poseOf();
  return near(p.yaw, 180, 0.6) ? true : fail(`yaw ${p.yaw}`);
});

await T('F-38', 'wall preset applies a legal alliance start pose', async () => {
  await page.locator('#setup-rows .setup-row').first().click({ position: { x: 30, y: 12 } });
  await page.click('#preset-seg button[data-preset="blue-72"]');
  await page.waitForTimeout(200);
  const p = await poseOf();
  return near(p.x, 134.5, 0.4) && near(p.z, 72, 0.4) && near(p.yaw, 270, 0.6) ? true
    : fail(`pose (${p.x}, ${p.z}) yaw ${p.yaw}`);
});

await T('F-39', 'clicking the 3D floor places the selected robot there', async () => {
  const before = await poseOf();
  await page.mouse.click(430, 470);
  await page.waitForTimeout(300);
  const after = await poseOf();
  const moved = Math.hypot(after.x - before.x, after.z - before.z);
  if (moved < 3) return fail(`robot did not move (${moved.toFixed(1)}in)`);
  return after.x >= 4 && after.x <= 140 && after.z >= 4 && after.z <= 140 ? true
    : fail(`placed out of bounds at (${after.x}, ${after.z})`);
});

await T('F-40', 'robots are frozen while the setup editor is open', async () => {
  const before = await poseOf();
  await page.waitForTimeout(700);
  const after = await poseOf();
  const drift = Math.hypot(after.x - before.x, after.z - before.z);
  return drift < 0.5 ? true : fail(`robot drifted ${drift.toFixed(2)}in in setup mode`);
});

await T('F-41', 'APPLY & RESTART clears the scoreboard', async () => {
  await page.evaluate(() => { window.__bio.arena.score.red.hive = 20; });
  await page.click('#setup-apply');
  await page.waitForTimeout(400);
  const total = await page.evaluate(() => window.__bio.arena.total('red'));
  const hud = await textOf('#red-total');
  return total === 0 && hud.trim() === '0' ? true : fail(`arena total ${total}, HUD "${hud}"`);
});

// ============================================================== G. builder
await T('F-42', 'B opens the builder and the width slider resizes the robot', async () => {
  await key('b', 350);
  const visible = await isVisible('#builder-panel');
  if (!visible) return fail('builder panel did not open');
  await page.locator('#s-width').evaluate((el) => {
    el.value = '18';
    el.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await page.waitForTimeout(250);
  const cfg = await page.evaluate(() => window.__bio.player().cfg.width);
  return near(cfg, 18, 0.01) ? true : fail(`cfg.width ${cfg}`);
});

await T('F-43', 'drivetrain buttons switch the player drivetrain', async () => {
  await page.click('#dt-seg button[data-dt="swerve"]');
  await page.waitForTimeout(200);
  const dt = await page.evaluate(() => window.__bio.player().cfg.drivetrain);
  return dt === 'swerve' ? true : fail(`drivetrain "${dt}"`);
});

// ================================================================= H. java
await T('F-44', 'O opens the OnBot Java editor and Load sample fills it', async () => {
  await key('Escape', 250);       // close setup/builder: robots only run outside setup
  await key('o', 350);
  const visible = await isVisible('#java-panel');
  if (!visible) return fail('java panel did not open');
  await page.click('#java-sample');
  const code = await page.locator('#java-code').inputValue();
  return code.includes('class HiveAuto') && code.includes('runOpMode') ? true
    : fail('sample code missing from editor');
});

await T('F-45', 'RUN executes the OpMode and reports telemetry', async () => {
  await page.click('#java-run');
  await page.waitForFunction(() => {
    const s = document.getElementById('java-status').textContent;
    return /^finished/.test(s) || /^error/.test(s);
  }, null, { timeout: 60000 });
  const status = await textOf('#java-status');
  const telemetry = await textOf('#java-telemetry');
  if (!/^finished/.test(status)) return fail(`status "${status}"`);
  return telemetry.trim().length > 0 ? true : fail('telemetry pane stayed empty');
});

await T('F-46', 'malformed Java reports a compile error without throwing', async () => {
  const before = pageErrors.length;
  await page.fill('#java-code', 'public class Broken { }');
  await page.click('#java-run');
  await page.waitForFunction(() => /^error/.test(document.getElementById('java-status').textContent),
    null, { timeout: 10000 });
  const status = await textOf('#java-status');
  const thrown = pageErrors.length - before;
  if (thrown > 0) return fail(`${thrown} uncaught page exception(s)`);
  return /error/.test(status) ? true : fail(`status "${status}"`);
});

await T('F-47', 'Stop halts the running OpMode', async () => {
  await page.click('#java-sample');
  await page.click('#java-run');
  await page.waitForTimeout(400);
  await page.click('#java-stop');
  await page.waitForTimeout(200);
  const status = await textOf('#java-status');
  const running = await page.evaluate(() => window.__bio.state.javaRunning);
  return status === 'stopped' && running === false ? true
    : fail(`status "${status}", javaRunning ${running}`);
});

// ================================================================ I. modes
await T('F-48', 'M cycles the game mode pill through all four modes', async () => {
  await key('Escape', 200);       // close the java panel first
  await page.evaluate(() => { window.__bio.state.mode = 'free'; });
  const expected = ['timed', 'scrimmage', 'onbot', 'free'];
  const seen = [];
  for (let i = 0; i < 4; i++) {
    await key('m', 60);
    await page.waitForFunction((want) => window.__bio.state.mode === want, expected[i], { timeout: 4000 });
    await page.waitForFunction((want) =>
      document.getElementById('pill-mode').textContent.toLowerCase().includes(want),
    expected[i], { timeout: 4000 });
    const pill = await textOf('#pill-mode');
    seen.push((/MODE (\w+)/.exec(pill) || [])[1] || pill);
  }
  return seen.join(',') === 'TIMED,SCRIMMAGE,ONBOT,FREE' ? true : fail(`cycle was ${seen.join(',')}`);
});

await T('F-49', 'timed mode starts the Auto clock', async () => {
  await key('m', 300);
  const clock = await textOf('#phase-clock');
  const mode = await page.evaluate(() => window.__bio.state.mode);
  return mode === 'timed' && /AUTO/.test(clock) && /\d/.test(clock) ? true
    : fail(`mode ${mode}, clock "${clock}"`);
});

// ================================================================== J. esc
await T('F-50', 'Escape closes any open editor panel', async () => {
  await key('m', 150);            // back to free play
  await key('m', 150);
  await key('m', 150);
  await key('g', 250);
  await key('o', 250);
  const before = await page.evaluate(() => ({
    setup: window.__bio.state.setupOpen, java: window.__bio.state.javaOpen,
  }));
  if (!before.setup || !before.java) return fail(`panels did not open (${JSON.stringify(before)})`);
  await key('Escape', 300);
  const after = await page.evaluate(() => ({
    setup: window.__bio.state.setupOpen, java: window.__bio.state.javaOpen,
    setupVisible: !document.getElementById('setup-panel').classList.contains('hidden'),
    javaVisible: !document.getElementById('java-panel').classList.contains('hidden'),
  }));
  return !after.setup && !after.java && !after.setupVisible && !after.javaVisible ? true
    : fail(`after Escape ${JSON.stringify(after)}`);
});

// ------------------------------------------------------------------ report
const passed = results.filter((r) => r.pass).length;
console.log(`\nCATEGORY F: ${passed}/${results.length} passed`);
fs.writeFileSync('/tmp/web_tests.log', results.map((r) => (r.pass
  ? `[PASS] ${r.id} ${r.name}` : `[FAIL] ${r.id} ${r.name} \u2014 ${r.cause}`)).join('\n') + '\n');
fs.writeFileSync('/tmp/web_tests.json', JSON.stringify(results, null, 2));

await browser.close();
if (server) await new Promise((r) => server.close(r));
process.exit(passed === results.length && results.length === 50 ? 0 : 1);
