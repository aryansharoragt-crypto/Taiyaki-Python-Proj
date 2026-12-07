// Robot model, driving, hopper and flywheel shooting for the web arena.
import * as THREE from 'three';
import * as CANNON from 'cannon-es';
import { CFG, fw } from './world.js';

const boxGeo = new THREE.BoxGeometry(1, 1, 1);
const cylGeo = new THREE.CylinderGeometry(0.5, 0.5, 1, 18);
const sphereGeo = new THREE.SphereGeometry(0.5, 14, 10);

const DEFAULTS = {
  width: 15, length: 15, drivetrain: 'mecanum', maxSpeed: 60, accel: 150,
  flywheel: 305, pitch: 26, capacity: 6,
};

export class Robot {
  constructor(arena, alliance, label, cfg = {}) {
    this.arena = arena;
    this.alliance = alliance;
    this.label = label;
    this.cfg = { ...DEFAULTS, ...cfg };
    this.role = 'human';
    this.hopper = [];              // captured pollen (visual only)
    this.group = new THREE.Group();
    arena.root.add(this.group);
    this.yaw = alliance === 'blue' ? 270 : 90;
    this.intake = false;
    this.auto = null;              // active Java command
    this.velocity = new THREE.Vector3();
    this._buildModel();
    this._buildBody();
    this.setPose(...this.defaultPose());
    this._buildArc();
  }

  defaultPose() {
    // 9.5in from the wall keeps a 15in chassis clear of the perimeter wall.
    return this.alliance === 'red' ? [9.5, 128, 90] : [134.5, 16, 270];
  }

  // ---------------------------------------------------------------- model
  _buildModel() {
    const g = this.group;
    while (g.children.length) g.remove(g.children[0]);
    const c = this.cfg;
    const col = this.alliance === 'blue' ? CFG.COLORS.blue : CFG.COLORS.red;
    const metal = new THREE.MeshStandardMaterial({ color: 0x2b3038, roughness: 0.7 });
    const rail = new THREE.MeshStandardMaterial({ color: 0x9aa4b1, roughness: 0.5,
      metalness: 0.4 });
    const bumper = new THREE.MeshStandardMaterial({ color: col, roughness: 0.85 });
    const W = c.width, L = c.length;

    const add = (geo, m, size, pos, rot) => {
      const mesh = new THREE.Mesh(geo, m);
      if (size) mesh.scale.set(size[0], size[1], size[2]);
      mesh.position.set(pos[0], pos[1], pos[2]);
      if (rot) mesh.rotation.set(rot[0], rot[1], rot[2]);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      g.add(mesh);
      return mesh;
    };

    add(boxGeo, metal, [W, 2.6, L], [0, 2.5, 0]);            // chassis plate
    add(boxGeo, rail, [W * 0.86, 2.0, L * 0.8], [0, 4.4, 0]);
    for (const sx of [-1, 1]) {                               // side rails
      add(boxGeo, rail, [0.6, 2.0, L * 0.95], [sx * W * 0.5, 4.2, 0]);
    }
    for (const [sx, sz] of [[0, 1], [0, -1], [1, 0], [-1, 0]]) {  // bumpers
      if (sx) add(boxGeo, bumper, [0.9, 3.0, L * 0.92], [sx * (W * 0.5 + 0.35), 2.9, 0]);
      else add(boxGeo, bumper, [W * 0.92, 3.0, 0.9], [0, 2.9, sz * (L * 0.5 + 0.35)]);
    }
    // wheels
    this.wheels = [];
    for (const sx of [-1, 1]) {
      for (const sz of [-1, 1]) {
        const wheel = add(cylGeo, new THREE.MeshStandardMaterial({ color: 0x2c323a,
          roughness: 0.85 }), [5.2, 2.8, 5.2],
        [sx * (W * 0.5 + 0.1), 2.6, sz * (L * 0.5 - 2.4)], [0, 0, Math.PI / 2]);
        const hub = new THREE.Mesh(cylGeo, rail);
        hub.scale.set(3.0, 3.0, 3.0);
        hub.rotation.z = Math.PI / 2;
        hub.position.x = sx * 1.5;
        wheel.add(hub);
        this.wheels.push(wheel);
      }
    }
    // intake rollers at the front (+Z local)
    for (const y of [2.2, 4.4]) {
      add(cylGeo, new THREE.MeshStandardMaterial({ color: 0x5b6470, roughness: 0.7 }),
        [W * 0.6, 2.4, 2.4], [0, y, L * 0.5 + 1.2], [0, 0, Math.PI / 2]);
    }
    // hopper: 4 pockets
    this.slots = [];
    const pot = CFG.POLLEN_R * 2.6;
    for (let i = 0; i < 4; i++) {
      const sx = (i % 2 === 0 ? -1 : 1) * W * 0.22;
      const sz = (i < 2 ? -1 : 1) * L * 0.18;
      add(boxGeo, new THREE.MeshStandardMaterial({ color: 0x171b21 }),
        [pot, 0.4, pot], [sx, 7.4, sz]);
      const tube = new THREE.Mesh(cylGeo, new THREE.MeshStandardMaterial({
        color: CFG.COLORS.poly, transparent: true, opacity: 0.16 }));
      tube.scale.set(pot, 5.6, pot);
      tube.position.set(sx, 10.3, sz);
      g.add(tube);
      const rim = new THREE.Mesh(cylGeo, new THREE.MeshStandardMaterial({ color: col }));
      rim.scale.set(pot * 1.03, 0.5, pot * 1.03);
      rim.position.set(sx, 13.1, sz);
      g.add(rim);
      this.slots.push(new THREE.Vector3(sx, 10.0, sz));
    }
    // angled flywheel hood + barrel
    this.hood = new THREE.Group();
    this.hood.position.set(0, 13.4, -L * 0.1);
    this.hood.rotation.x = -THREE.MathUtils.degToRad(c.pitch);
    g.add(this.hood);
    add(boxGeo, metal, [W * 0.7, 0.8, 7.5], [0, 0.4, 0]);
    for (const sx of [-1, 1]) {
      add(boxGeo, rail, [0.5, 3.0, 7.0], [sx * W * 0.3, 1.9, 0]);
    }
    const fly = new THREE.Mesh(cylGeo, new THREE.MeshStandardMaterial({ color: 0xc9d2dd,
      metalness: 0.6, roughness: 0.35 }));
    fly.scale.set(3.6, W * 0.58, 3.6);
    fly.rotation.z = Math.PI / 2;
    fly.position.set(0, 2.2, -0.6);
    this.hood.add(fly);
    this.flywheel = fly;
    add(boxGeo, bumper, [W * 0.34, 1.2, 4.2], [0, 2.6, 3.4]);
    // number plate
    const plate = new THREE.Mesh(new THREE.PlaneGeometry(7, 3),
      new THREE.MeshBasicMaterial({ color: col }));
    plate.position.set(0, 3.2, -L * 0.5 - 0.9);
    plate.rotation.y = Math.PI;
    g.add(plate);
    this._refreshHopper();
  }

  _refreshHopper() {
    for (const b of this.hopperBalls || []) this.group.remove(b);
    this.hopperBalls = [];
    this.hopper.forEach((kind, i) => {
      if (i >= this.slots.length) return;
      const mesh = new THREE.Mesh(sphereGeo,
        new THREE.MeshStandardMaterial({ color: kind === 'pollen'
          ? CFG.COLORS.pollen : CFG.COLORS.nectar, roughness: 0.55 }));
      mesh.scale.setScalar((kind === 'pollen' ? CFG.POLLEN_R : CFG.NECTAR_R) * 2);
      mesh.position.copy(this.slots[i]);
      this.group.add(mesh);
      this.hopperBalls.push(mesh);
    });
  }

  _buildBody() {
    const c = this.cfg;
    if (this.body) this.arena.physics.removeBody(this.body);
    this.body = new CANNON.Body({
      mass: 6,
      shape: new CANNON.Box(new CANNON.Vec3(c.width / 2, CFG.CELL.wallH, c.length / 2)),
      material: this.arena.robotMat,
      fixedRotation: true,
      linearDamping: 0.0,
      allowSleep: false,   // a sleeping chassis ignores new velocities
    });
    this.body.position.set(this.group.position.x, 8.6, this.group.position.z);
    this.arena.physics.addBody(this.body);
  }

  setConfig(cfg) {
    this.cfg = { ...this.cfg, ...cfg };
    this._buildModel();
    this._buildBody();
    this.setPose(this.x, this.z, this.yaw);
  }

  setPose(x, z, heading) {
    if (this.body) this.body.wakeUp();
    this.x = x; this.z = z;
    this.yaw = ((heading % 360) + 360) % 360;
    const p = fw(x, z, 0);
    this.group.position.set(p[0], 0, p[2]);
    this.group.rotation.y = -THREE.MathUtils.degToRad(this.yaw);
    if (this.body) {
      this.body.position.set(p[0], 8.6, p[2]);
      this.body.velocity.set(0, 0, 0);
      this.body.quaternion.setFromEuler(0, -THREE.MathUtils.degToRad(this.yaw), 0);
    }
    this.velocity.set(0, 0, 0);
  }

  get position() {
    return this.group.position;
  }

  forward() {
    const a = THREE.MathUtils.degToRad(this.yaw);
    return new THREE.Vector3(Math.sin(a), 0, Math.cos(a));
  }

  // ---------------------------------------------------------------- drive
  drive(dt, input) {
    if (!this.body) return;
    if (this.body.sleepState === 2) this.body.wakeUp();
    const c = this.cfg;
    const speed = c.maxSpeed * (input.boost ? 1.35 : 1);
    const fwd = this.forward();
    const right = new THREE.Vector3(fwd.z, 0, -fwd.x);
    let desired = new THREE.Vector3()
      .addScaledVector(fwd, input.forward * speed)
      .addScaledVector(right, input.strafe * speed *
        (c.drivetrain === 'tank' ? 0 : 0.85));
    if (input.turn) {
      this.yaw = ((this.yaw - input.turn * 190 * dt) % 360 + 360) % 360;
    }
    // accelerate toward the desired velocity (units: in/s)
    const accel = c.accel * dt;
    const dx = desired.x - this.body.velocity.x;
    const dz = desired.z - this.body.velocity.z;
    const dl = Math.hypot(dx, dz);
    if (dl > 0.001) {
      const f = Math.min(1, accel / dl);
      this.body.velocity.x += dx * f;
      this.body.velocity.z += dz * f;
    }
    this.body.velocity.y = Math.min(0, this.body.velocity.y);
    this.body.quaternion.setFromEuler(0, -THREE.MathUtils.degToRad(this.yaw), 0);
    this.group.position.set(this.body.position.x, 0, this.body.position.z);
    this.group.rotation.y = -THREE.MathUtils.degToRad(this.yaw);
    this.x = this.body.position.x + CFG.HALF;
    this.z = this.body.position.z + CFG.HALF;
    this.velocity.set(this.body.velocity.x, 0, this.body.velocity.z);
    // keep the robot inside the arena even if physics is pushed hard
    const lim = CFG.HALF - c.width / 2 - 1;
    if (Math.abs(this.body.position.x) > lim) {
      this.body.position.x = Math.sign(this.body.position.x) * lim;
      this.body.velocity.x = 0;
    }
    if (Math.abs(this.body.position.z) > lim) {
      this.body.position.z = Math.sign(this.body.position.z) * lim;
      this.body.velocity.z = 0;
    }
  }

  // ---------------------------------------------------------------- shoot
  muzzle() {
    const f = this.forward();
    return new THREE.Vector3(
      this.group.position.x + f.x * (this.cfg.length / 2 + 2.5),
      19.5,
      this.group.position.z + f.z * (this.cfg.length / 2 + 2.5),
    );
  }

  launchVelocity() {
    const c = this.cfg;
    const pitch = THREE.MathUtils.degToRad(c.pitch);
    const a = THREE.MathUtils.degToRad(this.yaw);
    const h = Math.cos(pitch) * c.flywheel;
    return new THREE.Vector3(Math.sin(a) * h, Math.sin(pitch) * c.flywheel,
      Math.cos(a) * h);
  }

  shoot() {
    if (!this.hopper.length) return null;
    const kind = this.hopper.pop();
    this._refreshHopper();
    const m = this.muzzle();
    const v = this.launchVelocity();
    return this.arena.spawnBall(kind, [m.x, m.y, m.z], [v.x, v.y, v.z], 'field');
  }

  addBall(kind = 'pollen') {
    if (this.hopper.length >= this.cfg.capacity) return false;
    this.hopper.push(kind);
    this._refreshHopper();
    return true;
  }

  // ---------------------------------------------------------------- arc
  _buildArc() {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(40 * 3), 3));
    this.arc = new THREE.Line(geo, new THREE.LineBasicMaterial({
      color: this.alliance === 'blue' ? 0x8db2ff : 0xff8b8b, transparent: true,
      opacity: 0.75 }));
    this.arc.frustumCulled = false;
    this.arena.root.add(this.arc);
  }

  updateArc(visible) {
    this.arc.visible = visible && this.hopper.length > 0;
    if (!this.arc.visible) return;
    const m = this.muzzle();
    const v = this.launchVelocity();
    const pos = this.arc.geometry.attributes.position;
    for (let i = 0; i < 40; i++) {
      const t = i * 0.035;
      pos.setXYZ(i, m.x + v.x * t, m.y + v.y * t - 0.5 * CFG.GRAVITY * t * t,
        m.z + v.z * t);
    }
    pos.needsUpdate = true;
    this.arc.geometry.computeBoundingSphere();
  }

  // ---------------------------------------------------------------- auto
  updateAuto(dt) {
    const cmd = this.auto;
    if (!cmd) return;
    const c = this.cfg;
    if (cmd.type === 'drive' || cmd.type === 'strafe') {
      const dir = cmd.type === 'drive' ? this.forward()
        : new THREE.Vector3(this.forward().z, 0, -this.forward().x);
      const remaining = cmd.inches - cmd.done;
      const step = Math.min(Math.abs(remaining), Math.abs(cmd.power) * c.maxSpeed * dt);
      const sign = Math.sign(remaining) || 1;
      this.drive(dt, {
        forward: cmd.type === 'drive' ? sign * Math.abs(cmd.power) : 0,
        strafe: cmd.type === 'strafe' ? sign * Math.abs(cmd.power) : 0,
        turn: 0, boost: false,
      });
      cmd.done += step;
      if (cmd.done >= Math.abs(cmd.inches) - 0.4) {
        this.auto = null;
        this.body.velocity.set(0, 0, 0);
        cmd.resolve();
      }
    } else if (cmd.type === 'turn') {
      const sign = Math.sign(cmd.degrees) || 1;
      const step = 150 * dt;
      this.yaw = ((this.yaw - sign * step) % 360 + 360) % 360;
      this.group.rotation.y = -THREE.MathUtils.degToRad(this.yaw);
      this.body.quaternion.setFromEuler(0, -THREE.MathUtils.degToRad(this.yaw), 0);
      cmd.done += step;
      if (cmd.done >= Math.abs(cmd.degrees)) {
        this.auto = null;
        cmd.resolve();
      }
    } else if (cmd.type === 'pose') {
      const dx = cmd.x - this.x, dz = cmd.z - this.z;
      if (Math.hypot(dx, dz) < 1.2) {
        this.yaw = cmd.heading;
        this.auto = null;
        cmd.resolve();
      } else {
        const ang = Math.atan2(dx, dz);
        this.yaw = (THREE.MathUtils.radToDeg(ang) + 360) % 360;
        this.body.quaternion.setFromEuler(0, -THREE.MathUtils.degToRad(this.yaw), 0);
        this.drive(dt, { forward: 0.55, strafe: 0, turn: 0, boost: false });
      }
    } else if (cmd.type === 'sleep') {
      cmd.done += dt * 1000;
      if (cmd.done >= cmd.ms) {
        this.auto = null;
        cmd.resolve();
      }
    }
  }
}
