// BIOBUZZ 2026-2027 web arena: 1:1 field geometry + cannon-es rigid bodies.
// 1 unit = 1 inch. Field coords: X 0..144 (RED west -> BLUE east),
// Z 0..144 (audience/front -> rear).  world = (x-72, y, z-72).
import * as THREE from 'three';
import * as CANNON from 'cannon-es';

export const CFG = {
  FIELD: 144, HALF: 72, TILE: 24, TILE_GRID: 6,
  WALL_H: 12, WALL_T: 1.5, TAPE: 2,
  HIVE: { x: 72, z: 72, width: 49.6, depth: 38.85, height: 58, pivot: 31.5,
          crossY: 54, legTopInset: 11.0, redX: 58, blueX: 86 },
  CELL: { w: 20, d: 14, wallH: 7, wall: 1, floor: 0.8, tilt: 22, sag: 0,
          gap: 1.4 },
  FLOWERS: [
    { x: 4.25, z: 36, fx: 1, fz: 0, tag: 1 },
    { x: 48, z: 139.75, fx: 0, fz: -1, tag: 2 },
    { x: 96, z: 4.25, fx: 0, fz: 1, tag: 3 },
    { x: 139.75, z: 108, fx: -1, fz: 0, tag: 4 },
  ],
  FLOWER_H: 21.5, FLOWER_RING: 8.5, FLOWER_R: 3.4, FLOWER_OPEN: 3.55, FLOWER_POLLEN: 4,
  ZONES: {
    red:  { loading: [0, 11, 121, 144], garden: [0, 23, 0, 2] },
    blue: { loading: [133, 144, 0, 23], garden: [121, 144, 142, 144] },
  },
  POLLEN_R: 1.4, NECTAR_R: 1.8, GRAVITY: 386.09,
  COLORS: {
    pollen: 0xf7c948, nectar: 0xff8a3d, blue: 0x2f6df6, red: 0xe03a3a,
    up: 0x39ff9e, down: 0xff5c5c, truss: 0x9aa4b1, dark: 0x3a4048,
    poly: 0xbfe9ff, tile: [0x4a505a, 0x525963, 0x454b55, 0x4f565f], line: 0xd9dee6,
  },
};

export const fw = (x, z, y = 0) => [x - CFG.HALF, y, z - CFG.HALF];
export const wf = (v) => [v.x + CFG.HALF, v.z + CFG.HALF];
export const inRect = (x, z, r) => x >= r[0] && x <= r[1] && z >= r[2] && z <= r[3];
export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// ---------------------------------------------------------------- helpers
const M = {};
function mat(color, opts = {}) {
  // `shadow` is a build hint for addBox/addCyl, not a material property.
  const { shadow, ...materialOpts } = opts;
  const key = 'm' + color + JSON.stringify(materialOpts);
  if (!M[key]) M[key] = new THREE.MeshStandardMaterial({ color, ...materialOpts });
  return M[key];
}
const boxGeo = new THREE.BoxGeometry(1, 1, 1);
const cylGeo = new THREE.CylinderGeometry(0.5, 0.5, 1, 20);
const sphereGeo = new THREE.SphereGeometry(0.5, 18, 12);

export function addBox(parent, size, pos, color, opts = {}) {
  const m = new THREE.Mesh(boxGeo, mat(color, opts));
  m.scale.set(size[0], size[1], size[2]);
  m.position.set(pos[0], pos[1], pos[2]);
  m.castShadow = opts.shadow !== false;
  m.receiveShadow = true;
  parent.add(m);
  return m;
}
export function addCyl(parent, r, h, pos, color, opts = {}) {
  const m = new THREE.Mesh(cylGeo, mat(color, opts));
  m.scale.set(r * 2, h, r * 2);
  m.position.set(pos[0], pos[1], pos[2]);
  m.castShadow = opts.shadow !== false;
  m.receiveShadow = true;
  parent.add(m);
  return m;
}

export function makeLabel(text, color = '#e8eef7', height = 8, bg = 'rgba(6,11,17,0.0)') {
  const pad = 16;
  const c = document.createElement('canvas');
  const ctx = c.getContext('2d');
  const font = 'bold 64px Inter, system-ui, sans-serif';
  ctx.font = font;
  const w = Math.ceil(ctx.measureText(text).width) + pad * 2;
  c.width = Math.max(2, w);
  c.height = 96;
  const g = c.getContext('2d');
  if (bg !== 'rgba(6,11,17,0.0)') {
    g.fillStyle = bg;
    g.fillRect(0, 0, c.width, c.height);
  }
  g.font = font;
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.fillStyle = color;
  g.fillText(text, c.width / 2, c.height / 2);
  const tex = new THREE.CanvasTexture(c);
  tex.anisotropy = 4;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
    map: tex, transparent: true, depthWrite: false,
  }));
  sprite.scale.set((c.width / c.height) * height, height, 1);
  return sprite;
}

export function makeTagTexture(seed = 1) {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = '#fff';
  g.fillRect(0, 0, 128, 128);
  g.fillStyle = '#000';
  g.fillRect(0, 0, 128, 12);
  g.fillRect(0, 116, 128, 12);
  g.fillRect(0, 0, 12, 128);
  g.fillRect(116, 0, 12, 128);
  let s = seed * 2654435761 % 2147483647;
  for (let y = 0; y < 6; y++) {
    for (let x = 0; x < 6; x++) {
      s = (s * 1103515245 + 12345) % 2147483647;
      if ((s >> 16) & 1) g.fillRect(16 + x * 16, 16 + y * 16, 13, 13);
    }
  }
  return new THREE.CanvasTexture(c);
}

// ---------------------------------------------------------------- world
export class Arena {
  constructor(scene) {
    this.scene = scene;
    this.root = new THREE.Group();
    scene.add(this.root);
    this.balls = [];
    this.hives = {};
    this.flowers = [];
    this.robots = [];
    this.score = { red: { hive: 0, garden: 0, park: 0, tips: 0 },
                   blue: { hive: 0, garden: 0, park: 0, tips: 0 } };
    this.hp = { red: 5, blue: 5 };
    this.events = [];
    this._initPhysics();
    this._buildField();
    this._buildHives();
    this._buildFlowers();
    this._prestage();
  }

  _initPhysics() {
    const world = new CANNON.World({ gravity: new CANNON.Vec3(0, -CFG.GRAVITY, 0) });
    world.broadphase = new CANNON.SAPBroadphase(world);
    world.allowSleep = true;
    world.solver.iterations = 12;
    world.defaultContactMaterial.friction = 0.28;
    world.defaultContactMaterial.restitution = 0.55;
    this.groundMat = new CANNON.Material('field');
    this.ballMat = new CANNON.Material('ball');
    this.robotMat = new CANNON.Material('robot');
    world.addContactMaterial(new CANNON.ContactMaterial(this.groundMat, this.ballMat,
      { friction: 0.28, restitution: 0.62 }));
    world.addContactMaterial(new CANNON.ContactMaterial(this.ballMat, this.ballMat,
      { friction: 0.2, restitution: 0.6 }));
    // Traction is modelled in Robot.drive(), so the chassis must not be held
    // back by floor friction: any non-zero value here pins the robot in place.
    world.addContactMaterial(new CANNON.ContactMaterial(this.groundMat, this.robotMat,
      { friction: 0.0, restitution: 0.0 }));
    world.addContactMaterial(new CANNON.ContactMaterial(this.ballMat, this.robotMat,
      { friction: 0.2, restitution: 0.25 }));
    this.physics = world;

    const ground = new CANNON.Body({ mass: 0, shape: new CANNON.Plane(),
      material: this.groundMat });
    ground.quaternion.setFromEuler(-Math.PI / 2, 0, 0);
    world.addBody(ground);
  }

  addStaticBox(size, pos, opts = {}) {
    const body = new CANNON.Body({
      mass: 0,
      shape: new CANNON.Box(new CANNON.Vec3(size[0] / 2, size[1] / 2, size[2] / 2)),
      material: this.groundMat,
      ...(opts.quat ? { quaternion: opts.quat } : {}),
    });
    body.position.set(pos[0], pos[1], pos[2]);
    this.physics.addBody(body);
    return body;
  }

  addStaticCylinder(radius, height, pos) {
    const shape = new CANNON.Cylinder(radius, radius, height, 14);
    const body = new CANNON.Body({ mass: 0, shape, material: this.groundMat });
    body.position.set(pos[0], pos[1], pos[2]);
    this.physics.addBody(body);
    return body;
  }

  // ------------------------------------------------------------- field
  _buildField() {
    const { FIELD, TILE, TILE_GRID, WALL_H, WALL_T } = CFG;
    // substrate + tiles
    addBox(this.root, [FIELD + 6, 1.2, FIELD + 6], [0, -0.9, 0], 0x0d1014, { shadow: false });
    for (let gx = 0; gx < TILE_GRID; gx++) {
      for (let gz = 0; gz < TILE_GRID; gz++) {
        const cx = gx * TILE + TILE / 2;
        const cz = gz * TILE + TILE / 2;
        const p = fw(cx, cz, -0.225);
        const c = CFG.COLORS.tile[(gx + gz * 2) % 4];
        addBox(this.root, [TILE - 0.1, 0.45, TILE - 0.1], [p[0], p[1], p[2]], c,
          { shadow: false });
      }
    }
    // tape: centre line
    const lineMat = new THREE.MeshBasicMaterial({ color: CFG.COLORS.line, transparent: true,
      opacity: 0.35 });
    const centre = new THREE.Mesh(new THREE.PlaneGeometry(CFG.FIELD, 2), lineMat);
    centre.rotation.x = -Math.PI / 2;
    centre.position.y = 0.02;
    this.root.add(centre);

    // walls (physics keeps balls + robots inside)
    const glass = new THREE.MeshStandardMaterial({ color: CFG.COLORS.poly, transparent: true,
      opacity: 0.16, roughness: 0.1, metalness: 0.0, side: THREE.DoubleSide });
    const frame = mat(0x8f98a3);
    const h = WALL_H;
    const walls = [
      { size: [FIELD + 3, h, WALL_T], pos: [0, h / 2, -CFG.HALF - WALL_T / 2], axis: 'x' },
      { size: [FIELD + 3, h, WALL_T], pos: [0, h / 2, CFG.HALF + WALL_T / 2], axis: 'x' },
      { size: [WALL_T, h, FIELD], pos: [-CFG.HALF - WALL_T / 2, h / 2, 0], axis: 'z' },
      { size: [WALL_T, h, FIELD], pos: [CFG.HALF + WALL_T / 2, h / 2, 0], axis: 'z' },
    ];
    for (const w of walls) {
      const mesh = new THREE.Mesh(boxGeo, glass);
      mesh.scale.set(...w.size);
      mesh.position.set(...w.pos);
      this.root.add(mesh);
      this.addStaticBox(w.size, w.pos);
      // rails
      for (const y of [0.45, h - 0.45]) {
        addBox(this.root, w.axis === 'x' ? [w.size[0], 0.9, WALL_T + 0.3]
          : [WALL_T + 0.3, 0.9, w.size[2]], [w.pos[0], y, w.pos[2]], 0x8f98a3,
        { shadow: false });
      }
      for (let i = -3; i <= 3; i++) {
        const off = i * 24;
        const p = w.axis === 'x' ? [off, h / 2, w.pos[2]] : [w.pos[0], h / 2, off];
        addBox(this.root, w.axis === 'x' ? [0.9, h, WALL_T + 0.3] : [WALL_T + 0.3, h, 0.9],
          p, 0x8f98a3, { shadow: false });
      }
    }
    // tall invisible containment so misses stay on the field
    const C = 70;
    for (const [sx, sz, px, pz] of [
      [FIELD + 4, 1, 0, -CFG.HALF - 1], [FIELD + 4, 1, 0, CFG.HALF + 1],
      [1, FIELD + 4, -CFG.HALF - 1, 0], [1, FIELD + 4, CFG.HALF + 1, 0],
    ]) {
      this.addStaticBox([sx, C - h, sz], [px, h + (C - h) / 2, pz]);
    }
    // corner gussets
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
      addBox(this.root, [9, h, 1.2],
        [sx * (CFG.HALF + 3), h / 2, sz * (CFG.HALF + 3)], 0x8f98a3,
        { shadow: false });
    }
    // alliance driver walls (short coloured panels behind each loading zone)
    addBox(this.root, [1.2, 16, 34], fw(-0.8, 132.5, 8), CFG.COLORS.red,
      { shadow: false, transparent: true, opacity: 0.5 });
    addBox(this.root, [1.2, 16, 34], fw(144.8, 11.5, 8), CFG.COLORS.blue,
      { shadow: false, transparent: true, opacity: 0.5 });

    const redLabel = makeLabel('RED ALLIANCE  \u2190 WEST', '#ff8b8b', 7);
    redLabel.position.set(...fw(3.0, 72, 15));
    redLabel.rotation.y = Math.PI / 2;
    this.root.add(redLabel);
    const blueLabel = makeLabel('BLUE ALLIANCE  EAST \u2192', '#8db2ff', 7);
    blueLabel.position.set(...fw(141.0, 72, 15));
    blueLabel.rotation.y = -Math.PI / 2;
    this.root.add(blueLabel);
    const audLabel = makeLabel('AUDIENCE SIDE', '#9fb3c8', 6);
    audLabel.position.set(...fw(72, 8, 15));
    this.root.add(audLabel);

    // tape zones
    this._tapeRect(CFG.ZONES.red.loading, 0xe03a3a, 0.85, 0.2);
    this._tapeRect(CFG.ZONES.blue.loading, 0x2f6df6, 0.85, 0.2);
    this._tapeRect(CFG.ZONES.red.garden, 0xe03a3a, 0.9, 0.3);
    this._tapeRect(CFG.ZONES.blue.garden, 0x2f6df6, 0.9, 0.3);
    const zl = (text, color, rect) => {
      const cx = (rect[0] + rect[1]) / 2, cz = (rect[2] + rect[3]) / 2;
      const s = makeLabel(text, color, 4.2);
      s.position.set(...fw(cx, cz, 2.4));
      this.root.add(s);
    };
    zl('RED LOADING ZONE', '#ff9d9d', CFG.ZONES.red.loading);
    zl('BLUE LOADING ZONE', '#9dbcff', CFG.ZONES.blue.loading);
    zl('RED GARDEN', '#ff9d9d', CFG.ZONES.red.garden);
    zl('BLUE GARDEN', '#9dbcff', CFG.ZONES.blue.garden);

    this._buildAFrame();
  }

  _tapeRect(rect, color, alpha, fillAlpha) {
    const [x0, x1, z0, z1] = rect;
    const w = x1 - x0, d = z1 - z0;
    const fill = new THREE.Mesh(new THREE.PlaneGeometry(w, d),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity: fillAlpha }));
    fill.rotation.x = -Math.PI / 2;
    fill.position.set(...fw((x0 + x1) / 2, (z0 + z1) / 2, 0.03));
    this.root.add(fill);
    const t = CFG.TAPE;
    const strip = (sx, sz, px, pz) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(sx, sz),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: alpha }));
      m.rotation.x = -Math.PI / 2;
      m.position.set(...fw(px, pz, 0.05));
      this.root.add(m);
    };
    strip(t, d, x0 + t / 2, (z0 + z1) / 2);
    strip(t, d, x1 - t / 2, (z0 + z1) / 2);
    strip(w, t, (x0 + x1) / 2, z0 + t / 2);
    strip(w, t, (x0 + x1) / 2, z1 - t / 2);
  }

  _buildAFrame() {
    const H = CFG.HIVE;
    const c = fw(H.x, H.z, 0);
    const g = new THREE.Group();
    g.position.set(c[0], 0, c[2]);
    this.root.add(g);
    const halfW = H.width / 2, halfD = H.depth / 2;
    const truss = CFG.COLORS.truss;
    const legs = [];
    for (const zs of [-1, 1]) {
      for (const xs of [-1, 1]) {
        const foot = new THREE.Vector3(xs * (halfW - 1.5), 0, zs * (halfD - 1.2));
        const head = new THREE.Vector3(xs * (halfW - H.legTopInset), H.height - 2, zs * (halfD - 1.2));
        legs.push([foot, head]);
        const dir = head.clone().sub(foot);
        const len = dir.length();
        const mid = foot.clone().add(head).multiplyScalar(0.5);
        const leg = new THREE.Mesh(cylGeo, mat(truss));
        leg.scale.set(3.4, len, 3.4);
        leg.position.copy(mid);
        leg.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
        leg.castShadow = true;
        g.add(leg);
        // physics: angled box matching the leg (the ONLY solid leg geometry)
        const q = new CANNON.Quaternion();
        q.setFromVectors(new CANNON.Vec3(0, 1, 0),
          new CANNON.Vec3(dir.x, dir.y, dir.z));
        this.addStaticBox([4, len, 4], [c[0] + mid.x, mid.y, c[2] + mid.z], { quat: q });
      }
    }
    this.legs = legs;

    // overhead crossbar at Y = 54 (the beams the hives hang from)
    addBox(g, [H.width + 1, 4, 5], [0, H.crossY, 0], truss);
    this.addStaticBox([H.width + 1, 4, 5], [c[0], H.crossY, c[2]]);
    // top frame + banner
    for (const zs of [-1, 1]) {
      addBox(g, [H.width, 2.2, 2.2], [0, H.height, zs * (halfD - 1.2)], truss,
        { shadow: false });
    }
    for (const xs of [-1, 1]) {
      addBox(g, [2.2, 2.2, H.depth], [xs * halfW, H.height, 0], truss, { shadow: false });
    }
    addBox(g, [H.width, 1.6, 1.6], [0, H.height - 10, halfD - 0.9], truss, { shadow: false });
    const banner = makeLabel('BIOBUZZ  \u2022  HIVE', '#39ff9e', 7);
    banner.position.set(0, H.height - 5, halfD - 0.6);
    g.add(banner);
    const sub = makeLabel('2026 \u2014 2027  FIRST TECH CHALLENGE', '#d9dee6', 3.4);
    sub.position.set(0, H.height - 8.5, halfD - 0.6);
    g.add(sub);

    // hive support posts down from the crossbar (visual)
    for (const xs of [-1, 1]) {
      for (const zs of [-1, 1]) {
        addBox(g, [1.4, 26, 1.4],
          [xs * 12, H.crossY - 13, zs * 7], 0x6f7c8a, { shadow: false });
      }
    }
  }

  // ------------------------------------------------------------- hives
  _buildHives() {
    const H = CFG.HIVE;
    const cis = (x, z) => Math.hypot(x - H.x, z - H.z);
    // per-hive up side: the cell pointing AWAY from the nearest flower
    const nearestZ = (hx) => {
      let best = null, bd = 1e9;
      for (const f of CFG.FLOWERS) {
        const d = Math.hypot(f.x - hx, f.z - H.z);
        if (d < bd) { bd = d; best = f; }
      }
      return best.z;
    };
    for (const [alliance, hx] of [['red', H.redX], ['blue', H.blueX]]) {
      const flowerZ = nearestZ(hx);
      const up = flowerZ <= H.z ? 'north' : 'south';   // away from the flower
      this.hives[alliance] = this._makeHive(alliance, hx, up);
    }
  }

  _makeHive(alliance, hx, up) {
    const H = CFG.HIVE, C = CFG.CELL;
    const color = alliance === 'blue' ? CFG.COLORS.blue : CFG.COLORS.red;
    const center = new THREE.Vector3(...fw(hx, H.z, H.pivot));
    const group = new THREE.Group();
    group.position.copy(center);
    this.root.add(group);
    // axle
    addCyl(group, 0.9, C.w, [0, 0, 0], 0x2f353d);
    group.children[0].rotation.z = Math.PI / 2;
    // bearing block + hanger struts up to the crossbar, so the seesaw reads as
    // hanging from the A-frame instead of floating in mid air.
    addBox(group, [3.0, 2.2, 3.0], [0, 0, 0], 0x2f353d);
    const hangTop = H.crossY - H.pivot - 2.3;
    for (const hx of [-1, 1]) {
      const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, hangTop, 10),
        new THREE.MeshStandardMaterial({ color: 0x9aa4b1, roughness: 0.45, metalness: 0.5 }));
      rod.position.set(hx * 4.5, hangTop / 2, 0);
      rod.castShadow = true;
      group.add(rod);
      addBox(group, [2.2, 0.9, 2.2], [hx * 4.5, hangTop, 0], 0x2f353d);
    }

    const cells = {};
    for (const [side, sign] of [['north', 1], ['south', -1]]) {
      const cell = new THREE.Group();
      cell.position.set(0, 0.9, sign * (C.d / 2 + C.gap));
      group.add(cell);
      addBox(cell, [C.w, C.floor, C.d], [0, 0, 0], CFG.COLORS.dark);
      addBox(cell, [C.w - 1.6, 0.14, C.d - 1.6], [0, C.floor / 2 + 0.05, 0], color,
        { shadow: false });
      addBox(cell, [C.wall, C.wallH, C.d], [-C.w / 2 - C.wall / 2, C.wallH / 2, 0], color);
      addBox(cell, [C.wall, C.wallH, C.d], [C.w / 2 + C.wall / 2, C.wallH / 2, 0], color);
      addBox(cell, [C.w, C.wallH, C.wall], [0, C.wallH / 2, sign * (C.d / 2 + C.wall / 2)],
        color);
      addBox(cell, [C.w, C.wallH * 0.35, C.wall], [0, C.wallH * 0.18, -sign * (C.d / 2)],
        color);
      // pivot saddle: makes the bucket read as seated on the central axle
      addBox(cell, [C.w + 1.0, 0.9, 2.4], [0, -C.floor / 2 - 0.25, -sign * (C.d / 2 + 0.7)],
        0x2f353d);
      // glowing rim around the open mouth (UP cell only)
      const rimMat = new THREE.MeshBasicMaterial({ color: CFG.COLORS.up, transparent: true,
        opacity: 0.9, depthWrite: false });
      const rim = new THREE.Group();
      const rimY = C.wallH + 0.35;
      const bars = [
        [C.w + 1.4, 0.5, 0.6, 0, rimY, sign * (C.d / 2 + 0.3)],
        [C.w + 1.4, 0.5, 0.6, 0, rimY, -sign * (C.d / 2 + 0.3)],
        [0.6, 0.5, C.d + 1.2, -(C.w / 2 + 0.6), rimY, 0],
        [0.6, 0.5, C.d + 1.2, C.w / 2 + 0.6, rimY, 0],
      ];
      for (const [sx, sy, sz, px, py, pz] of bars) {
        const bar = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), rimMat);
        bar.position.set(px, py, pz);
        rim.add(bar);
      }
      cell.add(rim);
      const glowDisc = new THREE.Mesh(new THREE.CircleGeometry(C.w * 0.42, 24),
        new THREE.MeshBasicMaterial({ color: CFG.COLORS.up, transparent: true,
          opacity: 0.5, depthWrite: false, side: THREE.DoubleSide }));
      glowDisc.renderOrder = 2;
      glowDisc.rotation.x = -Math.PI / 2;
      glowDisc.position.set(0, C.floor / 2 + 0.35, 0);
      cell.add(glowDisc);
      // closed lid for the locked (DOWN) cell so shots visibly bounce off it
      const cover = new THREE.Mesh(new THREE.BoxGeometry(C.w - 0.6, 0.6, C.d - 0.6),
        new THREE.MeshStandardMaterial({ color: 0x1b2027, roughness: 0.85, metalness: 0.2,
          transparent: true, opacity: 0.96 }));
      cover.position.set(0, C.wallH - 0.9, 0);
      cover.castShadow = true;
      cover.visible = false;
      cell.add(cover);
      // nectar load pips on the outer face: readable from the driver station
      const pips = new THREE.Group();
      for (let p = 0; p < 3; p++) {
        const pip = new THREE.Mesh(new THREE.SphereGeometry(1.35, 12, 8),
          new THREE.MeshBasicMaterial({ color: CFG.COLORS.nectar }));
        pip.position.set((p - 1) * 4.6, C.wallH * 0.55, sign * (C.d / 2 + C.wall + 0.5));
        pip.renderOrder = 5;
        pips.add(pip);
      }
      cell.add(pips);
      // AprilTag on the outer face
      const tag = new THREE.Mesh(new THREE.PlaneGeometry(5.6, 5.6),
        new THREE.MeshBasicMaterial({ map: makeTagTexture(side === 'north' ? 11 : 12) }));
      tag.position.set(0, C.wallH * 0.55, sign * (C.d / 2 + C.wall + 0.12));
      if (sign < 0) tag.rotation.y = Math.PI;
      cell.add(tag);
      // beacon
      const beacon = makeLabel('UP \u2022 OPEN', '#39ff9e', 3.2);
      // The two hives line up along the driver sight line, so the far hive's
      // badges ride higher: both sets stay readable from either driver station.
      beacon.position.set(0, C.wallH + (alliance === 'blue' ? 13.5 : 6.5),
        sign * (C.d / 2 + 1.5));
      beacon.material.depthTest = false;
      beacon.renderOrder = 20;
      beacon.userData.text = 'UP \u2022 OPEN';
      cell.add(beacon);
      cells[side] = { group: cell, beacon, rim, cover, glowDisc, pips, sign };
    }
    // only the DOWN cell deflects shots; the UP cell is open for capture
    const downBody = new CANNON.Body({
      mass: 0,
      shape: new CANNON.Box(new CANNON.Vec3((C.w + 2) / 2, 0.5, (C.d + 2) / 2)),
      material: this.groundMat,
    });
    this.physics.addBody(downBody);

    const hive = {
      alliance, center, group, cells, downBody,
      up, tilt: up === 'north' ? -C.tilt : C.tilt,
      targetTilt: up === 'north' ? -C.tilt : C.tilt,
      tipping: false, tipT: 0, tipFrom: 0, tipTo: 0, tipCount: 0,
      load: { pollen: 0, nectar: 0 }, balls: [],
      _applyTilt() {
        group.rotation.x = this.tilt;
        for (const sideName of ['north', 'south']) {
          const cell = this.cells[sideName];
          const open = sideName === this.up && !this.tipping;
          if (cell.rim) cell.rim.visible = open;
          if (cell.cover) cell.cover.visible = !open;
          if (cell.glowDisc) cell.glowDisc.visible = open;
          if (cell.pips) cell.pips.visible = open && this.load.nectar > 0;
        }
        // place the deflection collider under the DOWN cell only
        const down = this.up === 'north' ? 'south' : 'north';
        const c = this.cells[down].group;
        c.updateWorldMatrix(true, false);
        const p = new THREE.Vector3(0, -0.4, 0).applyMatrix4(c.matrixWorld);
        const q = new THREE.Quaternion();
        c.getWorldQuaternion(q);
        this.downBody.position.set(p.x, p.y, p.z);
        this.downBody.quaternion.set(q.x, q.y, q.z, q.w);
      },
    };
    hive._applyTilt();
    this._updateHiveBeacons(hive);
    return hive;
  }

  _updateHiveBeacons(hive) {
    for (const side of ['north', 'south']) {
      const isUp = side === hive.up && !hive.tipping;
      const c = hive.cells[side];
      c.beacon.material.map.dispose();
      const sprite = makeLabel(isUp ? 'UP \u2022 OPEN' : 'DOWN \u2022 LOCKED',
        isUp ? '#39ff9e' : '#ff5c5c', 4.2);
      c.beacon.material.map = sprite.material.map;
      c.beacon.scale.copy(sprite.scale);
      c.beacon.material.needsUpdate = true;
      c.beacon.userData.text = isUp ? 'UP \u2022 OPEN' : 'DOWN \u2022 LOCKED';
      if (c.rim) c.rim.visible = isUp;
      if (c.cover) c.cover.visible = !isUp;
      if (c.glowDisc) c.glowDisc.visible = isUp;
      if (c.pips) c.pips.visible = isUp && hive.load.nectar > 0;
    }
  }

  // ------------------------------------------------------------- flowers
  _buildFlowers() {
    for (let i = 0; i < CFG.FLOWERS.length; i++) {
      const f = CFG.FLOWERS[i];
      const pos = fw(f.x, f.z, 0);
      const g = new THREE.Group();
      g.position.set(pos[0], 0, pos[2]);
      this.root.add(g);
      addCyl(g, CFG.FLOWER_RING / 2, 0.9, [0, 0.45, 0], 0x20252c);
      const col = new THREE.Mesh(cylGeo, new THREE.MeshStandardMaterial({
        color: CFG.COLORS.poly, transparent: true, opacity: 0.22, roughness: 0.15 }));
      col.scale.set(CFG.FLOWER_R * 2, CFG.FLOWER_H, CFG.FLOWER_R * 2);
      col.position.y = CFG.FLOWER_H / 2 + 0.9;
      g.add(col);
      for (let k = 0; k < 4; k++) {
        const a = Math.PI / 4 + k * Math.PI / 2;
        addBox(g, [0.6, CFG.FLOWER_H, 0.6],
          [Math.sin(a) * CFG.FLOWER_R, CFG.FLOWER_H / 2 + 0.9, Math.cos(a) * CFG.FLOWER_R],
          CFG.COLORS.truss, { shadow: false });
      }
      addCyl(g, CFG.FLOWER_RING / 2, 1.1, [0, CFG.FLOWER_H + 1.1, 0], CFG.COLORS.truss);
      addCyl(g, 1.6, 0.5, [0, CFG.FLOWER_H + 1.85, 0], CFG.COLORS.pollen);
      const opening = addBox(g, [5.4, CFG.FLOWER_OPEN, 1.2],
        [f.fx * (CFG.FLOWER_R - 0.3), 0.9 + CFG.FLOWER_OPEN / 2,
          f.fz * (CFG.FLOWER_R - 0.3)], 0x05070a, { shadow: false });
      opening.material = new THREE.MeshBasicMaterial({ color: 0x05070a });
      const label = makeLabel(`FLOWER ${i + 1}  \u2022  EXTRACT`, '#f7c948', 3.4);
      label.position.set(f.fx * 4, 6.5, f.fz * 4);
      g.add(label);
      // true cylindrical collider (8.5" base ring)
      this.addStaticCylinder(CFG.FLOWER_RING / 2, CFG.FLOWER_H + 2,
        [pos[0], (CFG.FLOWER_H + 2) / 2, pos[2]]);
      this.flowers.push({ ...f, group: g, position: new THREE.Vector3(pos[0], 0, pos[2]),
        stack: [] });
    }
    // pre-stage 4 pollen in each flower (visual only until extracted)
    for (const flower of this.flowers) {
      for (let i = 0; i < CFG.FLOWER_POLLEN; i++) {
        const mesh = new THREE.Mesh(sphereGeo, mat(CFG.COLORS.pollen));
        mesh.scale.setScalar(CFG.POLLEN_R * 2);
        mesh.position.copy(flower.group.position);
        mesh.position.y = 0.9 + CFG.POLLEN_R + 0.6 + i * (CFG.POLLEN_R * 2 + 0.25);
        this.root.add(mesh);
        flower.stack.push({ mesh, kind: 'pollen' });
      }
    }
  }

  extractFromFlower(flower) {
    if (!flower.stack.length) return null;
    const item = flower.stack.shift();
    this.root.remove(item.mesh);
    // re-stack the remaining pollen
    flower.stack.forEach((b, i) => {
      b.mesh.position.copy(flower.group.position);
      b.mesh.position.y = 0.9 + CFG.POLLEN_R + 0.6 + i * (CFG.POLLEN_R * 2 + 0.25);
    });
    const out = [flower.fx, flower.fz];
    const pos = flower.group.position.clone();
    pos.x += out[0] * 6;
    pos.z += out[1] * 6;
    pos.y = 3.2;
    return this.spawnBall('pollen', [pos.x, pos.y, pos.z],
      [out[0] * 26, 58, out[1] * 26]);
  }

  // ------------------------------------------------------------- balls
  spawnBall(kind, pos, vel = null, owner = 'field') {
    const r = kind === 'pollen' ? CFG.POLLEN_R : CFG.NECTAR_R;
    const mesh = new THREE.Mesh(sphereGeo,
      mat(kind === 'pollen' ? CFG.COLORS.pollen : CFG.COLORS.nectar,
        { roughness: 0.55, metalness: 0.05 }));
    mesh.scale.setScalar(r * 2);
    mesh.castShadow = true;
    mesh.position.set(pos[0], pos[1], pos[2]);
    this.root.add(mesh);
    const body = new CANNON.Body({
      mass: 0.11, shape: new CANNON.Sphere(r), material: this.ballMat,
      linearDamping: 0.04, angularDamping: 0.2,
    });
    body.position.set(pos[0], pos[1], pos[2]);
    body.allowSleep = true;
    body.sleepSpeedLimit = 1.2;
    body.sleepTimeLimit = 0.6;
    this.physics.addBody(body);
    if (vel) body.velocity.set(vel[0], vel[1], vel[2]);
    const ball = { kind, r, mesh, body, free: true, owner,
      hive: null, gardenScored: false, capturedLocal: null };
    this.balls.push(ball);
    return ball;
  }

  captureBall(ball, hive, local) {
    if (ball.free) {
      this.physics.removeBody(ball.body);
      ball.free = false;
    }
    ball.hive = hive;
    ball.capturedLocal = local;
    hive.balls.push(ball);
    hive.load[ball.kind] += 1;
    this._parkHiveBall(hive, ball, hive.balls.length - 1);
    if (this._threshold(hive) && !hive.tipping) this.tipHive(hive);
  }

  _parkHiveBall(hive, ball, index) {
    const C = CFG.CELL;
    const side = hive.up;
    const sign = side === 'north' ? 1 : -1;
    const perRow = 3;
    const row = Math.floor(index / perRow);
    const col = index % perRow;
    const lx = (col - 1) * (C.w / 3.4);
    const lz = sign * (C.d / 2 - ball.r - 1.4 - row * ball.r * 1.8);
    const lp = new THREE.Vector3(lx, C.floor / 2 + ball.r + 0.2, lz);
    const cell = hive.cells[side].group;
    cell.updateWorldMatrix(true, false);
    cell.localToWorld(lp);
    ball.mesh.position.copy(lp);
  }

  _threshold(hive) {
    const p = hive.load.pollen, n = hive.load.nectar;
    return (n >= 3 && p >= 3) || p >= 8;
  }

  tipHive(hive) {
    if (hive.tipping) return;
    hive.tipping = true;
    hive.tipT = 0;
    hive.tipDuration = 0.35;                 // spec: 0.35 s flip
    hive.tipFrom = hive.tilt;
    hive.tipTo = hive.up === 'north' ? CFG.CELL.tilt + CFG.CELL.sag
      : -(CFG.CELL.tilt + CFG.CELL.sag);
    this._updateHiveBeacons(hive);
    this.events.push({ type: 'tip-start', hive });
  }

  _finishTip(hive) {
    const dumped = hive.balls.slice();
    hive.balls.length = 0;
    hive.load = { pollen: 0, nectar: 0 };
    hive.up = hive.up === 'north' ? 'south' : 'north';
    hive.tipping = false;
    hive.tipCount += 1;
    hive.tilt = hive.up === 'north' ? -CFG.CELL.tilt : CFG.CELL.tilt;
    hive.targetTilt = hive.tilt;
    const cell = hive.cells[hive.up === 'north' ? 'south' : 'north'].group;
    cell.updateWorldMatrix(true, false);
    for (const ball of dumped) {
      const p = ball.mesh.position.clone();
      this.physics.addBody(ball.body);
      ball.body.position.set(p.x, p.y, p.z);
      const dir = new THREE.Vector3(p.x - hive.center.x, 0, p.z - hive.center.z)
        .normalize();
      if (dir.lengthSq() < 0.01) dir.set(0, 0, 1);
      ball.body.velocity.set(dir.x * (14 + Math.random() * 16), -6,
        dir.z * (14 + Math.random() * 16));
      ball.free = true;
      ball.hive = null;
      ball.gardenScored = false;
      ball.owner = 'field';
    }
    this.score[hive.alliance].hive += 20;
    this.score[hive.alliance].tips += 1;
    this.events.push({ type: 'tip', hive, dumped: dumped.length });
    this._updateHiveBeacons(hive);
  }

  // ------------------------------------------------------------- setup
  _prestage() {
    for (const hive of Object.values(this.hives)) {
      for (let i = 0; i < 3; i++) {
        const b = this.spawnBall('nectar', [hive.center.x, hive.center.y + 2, hive.center.z],
          null, 'hive');
        this.captureBall(b, hive, null);
      }
      // three pre-staged nectar count toward the 3 nectar + 3 pollen rule
      hive.balls.forEach((b, i) => this._parkHiveBall(hive, b, i));
    }
    for (const [alliance, z] of Object.entries(CFG.ZONES)) {
      const rect = z.garden;
      const cx = (rect[0] + rect[1]) / 2;
      const cz = (rect[2] + rect[3]) / 2;
      for (const dx of [-6, -2, 2, 6]) {
        const p = fw(cx + dx, cz, CFG.POLLEN_R + 0.6);
        const b = this.spawnBall('pollen', p, null, 'garden');
        b.gardenScored = true;      // pre-staged garden pollen does not score
      }
    }
  }

  // ------------------------------------------------------------- update
  update(dt) {
    const C = CFG.CELL;
    for (const hive of Object.values(this.hives)) {
      if (hive.tipping) {
        hive.tipT += dt;
        const t = Math.min(1, hive.tipT / (hive.tipDuration || 0.35));
        hive.tilt = hive.tipFrom + (hive.tipTo - hive.tipFrom) *
          (t * t * (3 - 2 * t));
        if (t >= 1) this._finishTip(hive);
      } else {
        const sag = CFG.CELL.sag * Math.min(1,
          (hive.load.pollen + hive.load.nectar) / 5);
        const base = hive.up === 'north' ? -C.tilt : C.tilt;
        hive.tilt += (base + (hive.up === 'north' ? -sag : sag) - hive.tilt)
          * Math.min(1, dt * 8);
      }
      hive._applyTilt();
      if (hive.balls.length && !hive.tipping) {
        hive.balls.forEach((b, i) => this._parkHiveBall(hive, b, i));
      }
    }
    // ball <-> up-cell capture
    const tmp = new THREE.Vector3();
    for (const ball of this.balls) {
      if (!ball.free) continue;
      ball.mesh.position.copy(ball.body.position);
      ball.mesh.quaternion.copy(ball.body.quaternion);
      // safety net: never lose a ball
      if (ball.mesh.position.y < -20 || Math.abs(ball.mesh.position.x) > 150) {
        ball.body.position.set(0, 24, 0);
        ball.body.velocity.set(0, 0, 0);
      }
      for (const hive of Object.values(this.hives)) {
        if (hive.tipping) continue;
        const cell = hive.cells[hive.up].group;
        cell.updateWorldMatrix(true, false);
        tmp.copy(ball.mesh.position);
        cell.worldToLocal(tmp);
        if (Math.abs(tmp.x) <= C.w / 2 + 1 && Math.abs(tmp.z) <= C.d / 2 &&
            tmp.y > -2.5 && tmp.y <= 11.5) {
          this.captureBall(ball, hive, null);
          this.events.push({ type: 'capture', hive, ball });
          break;
        }
      }
    }
    // garden scoring (once per ball)
    for (const ball of this.balls) {
      if (!ball.free || ball.gardenScored) continue;
      const [x, z] = wf(ball.mesh.position);
      for (const [alliance, zones] of Object.entries(CFG.ZONES)) {
        if (inRect(x, z, zones.garden)) {
          ball.gardenScored = true;
          this.score[alliance].garden += 1;
          this.events.push({ type: 'garden', alliance });
        }
      }
    }
  }

  total(alliance) {
    const s = this.score[alliance];
    return s.hive + s.garden + s.park;
  }

  resetScores() {
    for (const a of ['red', 'blue']) this.score[a] = { hive: 0, garden: 0, park: 0, tips: 0 };
  }
}
