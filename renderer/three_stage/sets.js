/**
 * Sixteen distinct reusable Roblox-inspired low-poly 3D mini-sets matching SetId:
 *   1. living_room_night    7. atm_street          13. gamer_bedroom
 *   2. hacker_den           8. crypto_tunnel       14. checkout_counter
 *   3. giant_phone_ui       9. courtroom_jail      15. parking_lot_qr
 *   4. bank_vault          10. office_hr_desk      16. cyber_ops_center
 *   5. server_rack_room    11. front_door_delivery
 *   6. cafe_wifi           12. split_screen_call
 *
 * Per-episode lighting grades are applied on top by cast.js (applyGradeToSet).
 *
 * Each set returns:
 *   { group, background, fog, lights, screenAnchor, hasEmbeddedScreen, update(t), dispose() }
 */

import * as THREE from "/vendor/three/three.module.js";
import {
  FONT_STACK,
  createBeveledBoxGeometry,
  createRng,
  makeGlowMaterial,
  makeGridFloorTexture,
  makeOutlinedBox,
  makeToonMaterial,
} from "./materials.js";
import { createHeroPhoneMesh } from "./screen_ui.js";

function addBaseFloor(group, colorA, colorB, lineColor, width = 14, depth = 12, y = 0) {
  const tex = makeGridFloorTexture(colorA, colorB, lineColor, 8);
  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(width, depth),
    new THREE.MeshToonMaterial({ map: tex })
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = y;
  floor.receiveShadow = true;
  group.add(floor);
  return tex;
}

function addBackdropWalls(group, backColor, sideColor, accentStripColor = null) {
  const backWall = new THREE.Mesh(
    new THREE.BoxGeometry(14, 9, 0.35),
    makeToonMaterial(backColor)
  );
  backWall.position.set(0, 4.3, -3.2);
  backWall.receiveShadow = true;
  group.add(backWall);

  for (const sx of [-5.2, 5.2]) {
    const side = new THREE.Mesh(
      new THREE.BoxGeometry(0.35, 9, 10),
      makeToonMaterial(sideColor)
    );
    side.position.set(sx, 4.3, 1.0);
    side.receiveShadow = true;
    group.add(side);
  }

  if (accentStripColor !== null) {
    const baseboard = new THREE.Mesh(
      new THREE.BoxGeometry(13.6, 0.14, 0.12),
      makeGlowMaterial(accentStripColor, 0.9)
    );
    baseboard.position.set(0, 0.1, -3.0);
    group.add(baseboard);
  }
}

function makeStandardLighting(opts) {
  const {
    sky = 0xdbeafe,
    ground = 0x1e293b,
    hemiIntensity = 1.25,
    keyColor = 0xffffff,
    keyIntensity = 2.0,
    keyPos = [3.5, 6.5, 5.0],
    rimColor = 0x00e5ff,
    rimIntensity = 1.6,
    rimPos = [-3.5, 3.6, -1.6],
    extraLights = [],
  } = opts;

  const hemi = new THREE.HemisphereLight(sky, ground, hemiIntensity);
  const key = new THREE.DirectionalLight(keyColor, keyIntensity);
  key.position.set(...keyPos);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.camera.near = 1;
  key.shadow.camera.far = 20;
  key.shadow.camera.left = -5;
  key.shadow.camera.right = 5;
  key.shadow.camera.top = 6;
  key.shadow.camera.bottom = -2;
  key.shadow.bias = -0.0008;
  key.shadow.normalBias = 0.025;
  key.shadow.radius = 2.0;

  const rim = new THREE.PointLight(rimColor, rimIntensity, 16, 0.8);
  rim.position.set(...rimPos);

  return [hemi, key, rim, ...extraLights];
}

// 1. living_room_night
function buildLivingRoomNight() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#2b2540", "#221d33", "#181426"));
  addBackdropWalls(group, 0x1e2444, 0x171c36, 0x3b82f6);

  // Cozy rug
  const rug = new THREE.Mesh(
    new THREE.BoxGeometry(4.6, 0.04, 2.5),
    makeToonMaterial(0x0f766e)
  );
  rug.position.set(0, 0.02, 0.2);
  rug.receiveShadow = true;
  group.add(rug);

  // Chunky teal couch
  const couchBase = makeOutlinedBox(3.6, 0.65, 1.2, 0x2563eb);
  couchBase.position.set(0, 0.35, -1.85);
  const couchBack = makeOutlinedBox(3.6, 1.05, 0.32, 0x1d4ed8);
  couchBack.position.set(0, 0.95, -2.35);
  group.add(couchBase, couchBack);
  for (const ax of [-1.72, 1.72]) {
    const arm = makeOutlinedBox(0.32, 0.95, 1.25, 0x1e40af);
    arm.position.set(ax, 0.52, -1.85);
    group.add(arm);
  }
  const pillowLeft = makeOutlinedBox(0.56, 0.36, 0.2, 0x1e3a8a);
  pillowLeft.position.set(-1.32, 0.78, -2.08);
  const pillowRight = makeOutlinedBox(0.56, 0.36, 0.2, 0x1e3a8a);
  pillowRight.position.set(1.32, 0.78, -2.08);
  group.add(pillowLeft, pillowRight);

  // Glowing floor lamp on right
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.08, 3.1, 8), makeToonMaterial(0x94a3b8));
  pole.position.set(2.35, 1.55, -2.1);
  const shade = new THREE.Mesh(
    new THREE.CylinderGeometry(0.28, 0.52, 0.55, 8),
    makeGlowMaterial(0xfde68a, 0.96)
  );
  shade.position.set(2.35, 3.2, -2.1);
  group.add(pole, shade);

  // Night window with moon & stars
  const winFrame = makeOutlinedBox(2.2, 1.7, 0.16, 0x0f172a);
  winFrame.position.set(-1.3, 3.35, -3.0);
  const winSky = new THREE.Mesh(new THREE.PlaneGeometry(1.9, 1.4), makeGlowMaterial(0x0c1e42));
  winSky.position.set(-1.3, 3.35, -2.9);
  const moon = new THREE.Mesh(new THREE.CircleGeometry(0.24, 14), makeGlowMaterial(0xfef08a));
  moon.position.set(-1.85, 3.65, -2.88);
  group.add(winFrame, winSky, moon);

  // Subtle glowing TV bounce bar on wall
  const tvGlow = new THREE.PointLight(0x38bdf8, 1.4, 10, 0.7);
  tvGlow.position.set(0, 1.8, 3.4);
  const lampLight = new THREE.PointLight(0xfbbf24, 2.1, 10, 0.7);
  lampLight.position.set(2.2, 2.9, -1.8);

  return {
    group,
    background: 0x11162b,
    fog: new THREE.Fog(0x11162b, 11, 22),
    lights: makeStandardLighting({
      sky: 0x64748b,
      ground: 0x1e1b4b,
      hemiIntensity: 1.05,
      keyColor: 0x93c5fd,
      keyIntensity: 1.5,
      rimColor: 0xfbbf24,
      rimIntensity: 1.2,
      extraLights: [tvGlow, lampLight],
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      tvGlow.intensity = 1.25 + Math.sin(t * 7.5) * 0.25 + Math.cos(t * 13.0) * 0.12;
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 2. hacker_den
function buildHackerDen(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#141923", "#0e121a", "#261224"));
  addBackdropWalls(group, 0x111620, 0x0b0e15, 0xff0033);

  // Brick accent blocks on dark wall
  const rng = createRng(102);
  for (let i = 0; i < 16; i++) {
    const brick = new THREE.Mesh(
      new THREE.BoxGeometry(0.75, 0.28, 0.08),
      makeToonMaterial(i % 4 === 0 ? 0x261522 : 0x1a2232)
    );
    brick.position.set(-3.6 + rng() * 7.2, 1.2 + rng() * 4.2, -3.0);
    group.add(brick);
  }

  // Heavy hacker desk
  const desk = makeOutlinedBox(4.4, 0.18, 1.4, 0x1f2937);
  desk.position.set(0, 1.05, -1.65);
  group.add(desk);
  for (const lx of [-1.95, 1.95]) {
    const leg = makeOutlinedBox(0.22, 1.05, 1.25, 0x111827);
    leg.position.set(lx, 0.52, -1.65);
    group.add(leg);
  }

  // 3 glowing monitors (center portrait-friendly vertical code/UI monitor + two angled wings)
  const centerFrame = makeOutlinedBox(1.5, 2.35, 0.14, 0x090d16);
  centerFrame.position.set(0, 2.45, -2.05);
  const centerScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(1.26, 2.18),
    new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false })
  );
  centerScreen.position.set(0, 2.45, -1.96);
  group.add(centerFrame, centerScreen);

  const wingMeshes = [];
  for (const [wx, rot, col] of [
    [-1.65, 0.38, 0xb3001f],
    [1.65, -0.38, 0xff0033],
  ]) {
    const wf = makeOutlinedBox(1.35, 0.95, 0.12, 0x090d16);
    wf.position.set(wx, 1.82, -1.75);
    wf.rotation.y = rot;
    const ws = new THREE.Mesh(new THREE.PlaneGeometry(1.18, 0.78), makeGlowMaterial(col, 0.88));
    ws.position.z = 0.068;
    wf.add(ws);
    group.add(wf);
    wingMeshes.push(ws);
  }

  // Vertical crimson LED strip bars flanking desk
  for (const sx of [-2.85, 2.85]) {
    const bar = new THREE.Mesh(new THREE.BoxGeometry(0.1, 4.6, 0.1), makeGlowMaterial(0xff0033));
    bar.position.set(sx, 2.4, -2.95);
    group.add(bar);
  }

  // Attacker lair lighting is strictly crimson (brand colour discipline: no green on attackers)
  const greenGlow = new THREE.PointLight(0xff3355, 1.3, 9, 0.8);
  greenGlow.position.set(-1.5, 2.2, -0.6);
  const redGlow = new THREE.PointLight(0xff0033, 1.8, 10, 0.7);
  redGlow.position.set(1.6, 2.8, -0.8);

  return {
    group,
    background: 0x080b12,
    fog: new THREE.Fog(0x080b12, 10, 20),
    lights: makeStandardLighting({
      sky: 0x334155,
      ground: 0x0f172a,
      hemiIntensity: 0.95,
      keyColor: 0xe2e8f0,
      keyIntensity: 1.55,
      rimColor: 0xff0033,
      rimIntensity: 2.0,
      extraLights: [greenGlow, redGlow],
    }),
    screenAnchor: { pos: new THREE.Vector3(0, 2.45, -1.96), closeDist: 4.55 },
    hasEmbeddedScreen: true,
    update(t) {
      wingMeshes[0].material.opacity = 0.72 + 0.25 * Math.sin(t * 9.0);
      wingMeshes[1].material.opacity = 0.72 + 0.25 * Math.cos(t * 11.5);
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 3. giant_phone_ui
function buildGiantPhoneUI(screenTexture, options = {}) {
  const group = new THREE.Group();
  const disposables = [];
  const showHeroPhone = options.hidePhone !== true;
  disposables.push(addBaseFloor(group, "#1b1440", "#130e2f", "#00e5ff"));

  // Subtle glowing rings recessed behind hero smartphone (no floating cube clutter)
  const ringA = new THREE.Mesh(
    new THREE.TorusGeometry(2.35, 0.045, 8, 36),
    makeGlowMaterial(0x00e5ff, 0.55)
  );
  ringA.position.set(0, 2.38, -1.85);
  const ringB = new THREE.Mesh(
    new THREE.TorusGeometry(2.95, 0.038, 8, 36),
    makeGlowMaterial(0x6366f1, 0.45)
  );
  ringB.position.set(0, 2.38, -2.25);
  group.add(ringA, ringB);

  // Hero floating 3D smartphone sized strictly for safe band y = 385..1245px (1080x1920).
  // Hidden when the shot carries a brand 2D phone_ui (the readable phone is drawn on the HUD layer).
  const phone = createHeroPhoneMesh(screenTexture, 0.8);
  phone.position.set(0, 2.38, -0.15);
  phone.visible = showHeroPhone;
  group.add(phone);

  return {
    group,
    background: 0x0e0a24,
    fog: new THREE.Fog(0x0e0a24, 11, 24),
    lights: makeStandardLighting({
      sky: 0x818cf8,
      ground: 0x1e1b4b,
      hemiIntensity: 1.3,
      keyColor: 0xffffff,
      keyIntensity: 2.1,
      rimColor: 0x00e5ff,
      rimIntensity: 2.0,
    }),
    screenAnchor: { pos: new THREE.Vector3(0, 2.38, -0.15), closeDist: 7.45 },
    hasEmbeddedScreen: true,
    update(t) {
      phone.position.y = 2.38 + Math.sin(t * 2.5) * 0.04;
      phone.rotation.y = Math.sin(t * 1.3) * 0.06;
      ringA.rotation.z = t * 0.45;
      ringB.rotation.z = -t * 0.32;
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 4. bank_vault
function buildBankVault() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#334155", "#1e293b", "#475569"));
  addBackdropWalls(group, 0x334155, 0x1e293b, 0xfacc15);

  // Giant circular metallic vault door
  const doorGroup = new THREE.Group();
  doorGroup.position.set(0, 2.45, -2.92);
  const outerRing = new THREE.Mesh(
    new THREE.CylinderGeometry(1.95, 1.95, 0.28, 20),
    makeToonMaterial(0x64748b)
  );
  outerRing.rotation.x = Math.PI / 2;
  const innerDisc = new THREE.Mesh(
    new THREE.CylinderGeometry(1.55, 1.55, 0.34, 20),
    makeToonMaterial(0x94a3b8)
  );
  innerDisc.rotation.x = Math.PI / 2;
  doorGroup.add(outerRing, innerDisc);

  const wheel = new THREE.Group();
  wheel.position.z = 0.24;
  const wheelRim = new THREE.Mesh(
    new THREE.TorusGeometry(0.68, 0.08, 8, 18),
    makeToonMaterial(0xfacc15, { emissive: 0xd97706, emissiveIntensity: 0.2 })
  );
  wheel.add(wheelRim);
  for (let i = 0; i < 4; i++) {
    const spoke = new THREE.Mesh(
      new THREE.BoxGeometry(1.36, 0.09, 0.09),
      makeToonMaterial(0xfacc15)
    );
    spoke.rotation.z = (i * Math.PI) / 4;
    wheel.add(spoke);
  }
  doorGroup.add(wheel);
  group.add(doorGroup);

  // Stacked green cash pallets on sides
  for (const px of [-2.4, 2.4]) {
    const pallet = makeOutlinedBox(1.15, 0.16, 0.9, 0x92400e);
    pallet.position.set(px, 0.08, -1.9);
    group.add(pallet);
    for (let row = 0; row < 4; row++) {
      const pile = makeOutlinedBox(0.96, 0.26, 0.72, 0x16a34a);
      pile.position.set(px, 0.3 + row * 0.27, -1.9);
      const strap = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.28, 0.75), makeGlowMaterial(0xfacc15));
      pile.add(strap);
      group.add(pile);
    }
  }

  // Crimson laser grid lines
  const lasers = [];
  for (let i = 0; i < 3; i++) {
    const laser = new THREE.Mesh(
      new THREE.BoxGeometry(7.2, 0.04, 0.04),
      makeGlowMaterial(0xff0033, 0.85)
    );
    laser.position.set(0, 1.1 + i * 1.15, -1.05);
    laser.rotation.z = (i % 2 === 0 ? 1 : -1) * 0.12;
    group.add(laser);
    lasers.push(laser);
  }

  // Rotating alarm beacon
  const beacon = new THREE.Mesh(
    new THREE.CylinderGeometry(0.22, 0.26, 0.34, 10),
    makeGlowMaterial(0xff0033)
  );
  beacon.position.set(0, 4.65, -2.5);
  group.add(beacon);
  const alarmLight = new THREE.PointLight(0xff0033, 2.0, 12, 0.7);
  alarmLight.position.set(0, 4.3, -2.0);

  return {
    group,
    background: 0x18202c,
    fog: new THREE.Fog(0x18202c, 11, 22),
    lights: makeStandardLighting({
      sky: 0xcbd5e1,
      ground: 0x0f172a,
      hemiIntensity: 1.25,
      keyColor: 0xf8fafc,
      keyIntensity: 2.0,
      rimColor: 0x00e676,
      rimIntensity: 1.4,
      extraLights: [alarmLight],
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      wheel.rotation.z = t * 1.6;
      const flash = 0.5 + 0.5 * Math.sin(t * 14.0);
      alarmLight.intensity = 1.0 + flash * 2.2;
      beacon.scale.setScalar(0.95 + flash * 0.14);
      lasers.forEach((l, idx) => {
        l.material.opacity = 0.45 + 0.5 * Math.abs(Math.sin(t * 8 + idx));
      });
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 5. server_rack_room
function buildServerRackRoom() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#0f172a", "#172554", "#00e5ff"));
  addBackdropWalls(group, 0x0b1120, 0x090d16, 0x00e5ff);

  const leds = [];
  const rackXs = [-2.55, -1.25, 1.25, 2.55];
  for (const rx of rackXs) {
    const rack = makeOutlinedBox(1.05, 4.2, 1.0, 0x1e293b);
    rack.position.set(rx, 2.1, -2.25);
    group.add(rack);
    for (let row = 0; row < 8; row++) {
      const slot = new THREE.Mesh(
        new THREE.BoxGeometry(0.86, 0.22, 0.08),
        makeToonMaterial(0x090d16)
      );
      slot.position.set(rx, 0.55 + row * 0.46, -1.73);
      group.add(slot);
      for (let col = 0; col < 3; col++) {
        const isRed = (row + col) % 4 === 0;
        const led = new THREE.Mesh(
          new THREE.BoxGeometry(0.11, 0.08, 0.06),
          makeGlowMaterial(isRed ? 0xff0033 : col === 0 ? 0x00e5ff : 0x7dd3fc, 1.0)
        );
        led.position.set(rx - 0.25 + col * 0.25, 0.55 + row * 0.46, -1.68);
        group.add(led);
        leds.push({ mesh: led, phase: rx * 2 + row * 0.9 + col * 1.7 });
      }
    }
  }

  // Glowing floor cables converging down center aisle
  for (const [cx, col] of [
    [-0.35, 0x00e5ff],
    [0, 0xff0033],
    [0.35, 0x00e5ff],
  ]) {
    const cable = new THREE.Mesh(
      new THREE.BoxGeometry(0.12, 0.05, 7.5),
      makeGlowMaterial(col, 0.9)
    );
    cable.position.set(cx, 0.03, 0.6);
    group.add(cable);
  }

  const strobe = new THREE.PointLight(0xff0033, 1.5, 14, 0.7);
  strobe.position.set(0, 4.5, -1.0);

  return {
    group,
    background: 0x060b18,
    fog: new THREE.Fog(0x060b18, 10, 22),
    lights: makeStandardLighting({
      sky: 0x38bdf8,
      ground: 0x0f172a,
      hemiIntensity: 1.15,
      keyColor: 0xbae6fd,
      keyIntensity: 1.8,
      rimColor: 0x00e5ff,
      rimIntensity: 2.0,
      extraLights: [strobe],
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      for (const l of leds) {
        l.mesh.visible = Math.sin(t * 10 + l.phase) > -0.25;
      }
      strobe.intensity = 0.6 + 1.8 * Math.pow(Math.max(0, Math.sin(t * 7.0)), 2);
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 6. cafe_wifi
function buildCafeWifi() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#78350f", "#5c2a0d", "#451a03"));
  addBackdropWalls(group, 0x92400e, 0x78350f, 0xf59e0b);

  // Chalkboard menu sign
  const board = makeOutlinedBox(3.0, 1.65, 0.14, 0x14532d);
  board.position.set(0, 3.45, -3.0);
  const frame = new THREE.Mesh(new THREE.BoxGeometry(3.16, 1.8, 0.08), makeToonMaterial(0xd97706));
  frame.position.set(0, 3.45, -3.04);
  group.add(frame, board);
  for (let i = 0; i < 3; i++) {
    const chalk = new THREE.Mesh(
      new THREE.BoxGeometry(1.8 - i * 0.28, 0.1, 0.04),
      makeGlowMaterial(i === 0 ? 0xfef08a : 0xffffff, 0.85)
    );
    chalk.position.set(0, 3.82 - i * 0.36, -2.9);
    group.add(chalk);
  }

  // Round cafe table + laptop + coffee cup
  const ped = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.42, 1.0, 10), makeToonMaterial(0x1f2937));
  ped.position.set(0, 0.5, -1.35);
  const top = new THREE.Mesh(new THREE.CylinderGeometry(1.15, 1.15, 0.14, 16), makeToonMaterial(0xf59e0b));
  top.position.set(0, 1.05, -1.35);
  top.castShadow = true;
  top.receiveShadow = true;
  group.add(ped, top);

  const laptopBase = makeOutlinedBox(0.85, 0.06, 0.56, 0xcbd5e1);
  laptopBase.position.set(-0.15, 1.15, -1.35);
  const laptopLid = makeOutlinedBox(0.85, 0.54, 0.06, 0x94a3b8);
  laptopLid.position.set(-0.15, 1.42, -1.62);
  laptopLid.rotation.x = -0.15;
  const lapScreen = new THREE.Mesh(new THREE.PlaneGeometry(0.74, 0.44), makeGlowMaterial(0x38bdf8));
  lapScreen.position.z = 0.036;
  laptopLid.add(lapScreen);
  group.add(laptopBase, laptopLid);

  const cup = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.1, 0.24, 10), makeToonMaterial(0xfef3c7));
  cup.position.set(0.55, 1.24, -1.25);
  group.add(cup);

  // Warm hanging cafe pendant lamps (Wi-Fi arcs only appear when `wifi_waves` prop is explicitly spawned)
  const lamps = [];
  for (const lx of [-1.25, 1.25]) {
    const cord = new THREE.Mesh(
      new THREE.CylinderGeometry(0.02, 0.02, 1.35, 6),
      makeToonMaterial(0x1f2937)
    );
    cord.position.set(lx, 4.95, -1.65);
    const shade = new THREE.Mesh(
      new THREE.ConeGeometry(0.36, 0.28, 12),
      makeToonMaterial(0x1f2937)
    );
    shade.position.set(lx, 4.24, -1.65);
    const bulb = new THREE.Mesh(
      new THREE.SphereGeometry(0.14, 10, 8),
      makeGlowMaterial(0xfef08a, 0.95)
    );
    bulb.position.set(lx, 4.08, -1.65);
    group.add(cord, shade, bulb);
    lamps.push(bulb);
  }

  return {
    group,
    background: 0x3b1d0a,
    fog: new THREE.Fog(0x3b1d0a, 12, 24),
    lights: makeStandardLighting({
      sky: 0xfde68a,
      ground: 0x451a03,
      hemiIntensity: 1.35,
      keyColor: 0xffedd5,
      keyIntensity: 2.1,
      rimColor: 0xf59e0b,
      rimIntensity: 1.5,
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      lamps.forEach((b, idx) => {
        b.scale.setScalar(0.95 + 0.06 * Math.sin(t * 2.8 + idx * 1.4));
      });
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 7. atm_street
function buildAtmStreet(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#334155", "#273449", "#1e293b"));
  addBackdropWalls(group, 0x475569, 0x334155, 0x38bdf8);

  // Yellow street curb stripe
  const curb = new THREE.Mesh(new THREE.BoxGeometry(12, 0.12, 0.35), makeToonMaterial(0xfacc15));
  curb.position.set(0, 0.06, 1.55);
  group.add(curb);

  // Chunky ATM kiosk
  const kiosk = makeOutlinedBox(2.05, 3.85, 1.25, 0x1d4ed8);
  kiosk.position.set(0, 1.92, -2.2);
  const topSign = makeOutlinedBox(2.18, 0.56, 1.32, 0x0f172a);
  topSign.position.set(0, 3.92, -2.2);
  const atmBar = new THREE.Mesh(new THREE.BoxGeometry(1.72, 0.24, 0.08), makeGlowMaterial(0x00e5ff));
  atmBar.position.set(0, 3.92, -1.52);
  group.add(kiosk, topSign, atmBar);

  // ATM embedded dynamic screen
  const atmScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(1.05, 1.72),
    new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false })
  );
  atmScreen.position.set(-0.22, 2.55, -1.56);
  group.add(atmScreen);

  // Glowing RED card skimmer slot on right of ATM
  const skimmer = makeOutlinedBox(0.46, 0.32, 0.26, 0xff0033, {
    emissive: 0xff0033,
    emissiveIntensity: 0.6,
  });
  skimmer.position.set(0.62, 2.15, -1.48);
  const slotGlow = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.06, 0.08), makeGlowMaterial(0xffe600));
  slotGlow.position.set(0.62, 2.15, -1.32);
  group.add(skimmer, slotGlow);

  // Streetlamp on left
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.11, 5.2, 8), makeToonMaterial(0x1f2937));
  post.position.set(-2.6, 2.6, -1.6);
  const bulb = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.2, 0.35), makeGlowMaterial(0xfef08a));
  bulb.position.set(-2.2, 5.1, -1.6);
  group.add(post, bulb);
  const lamp = new THREE.PointLight(0xfef08a, 2.0, 14, 0.7);
  lamp.position.set(-2.1, 4.7, -1.2);

  return {
    group,
    background: 0x0f172a,
    fog: new THREE.Fog(0x0f172a, 11, 22),
    lights: makeStandardLighting({
      sky: 0x64748b,
      ground: 0x0f172a,
      hemiIntensity: 1.15,
      keyColor: 0xfde68a,
      keyIntensity: 1.7,
      rimColor: 0xff0033,
      rimIntensity: 1.8,
      extraLights: [lamp],
    }),
    screenAnchor: { pos: new THREE.Vector3(-0.1, 2.45, -1.56), closeDist: 5.2 },
    hasEmbeddedScreen: true,
    update(t) {
      const pulse = 1 + 0.15 * Math.sin(t * 12);
      skimmer.scale.setScalar(pulse);
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 8. crypto_tunnel
function buildCryptoTunnel() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#1e0b36", "#140724", "#c084fc"));

  // Octagonal neon vortex tunnel rings racing toward the viewer
  const rings = [];
  for (let i = 0; i < 10; i++) {
    const col = i % 2 === 0 ? 0xa855f7 : 0x00e5ff;
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(3.6, 0.09, 6, 8),
      makeGlowMaterial(col, 0.9)
    );
    ring.position.set(0, 2.1, 3.0 - i * 1.45);
    ring.rotation.z = i * 0.2;
    group.add(ring);
    rings.push({ mesh: ring, idx: i });
  }

  // Crimson drain vortex core at far end
  const vortex = new THREE.Mesh(
    new THREE.CircleGeometry(1.5, 16),
    makeGlowMaterial(0xff0033, 0.85)
  );
  vortex.position.set(0, 2.1, -9.8);
  group.add(vortex);

  // Floating gold coin cubes spiraling into vortex
  const coins = [];
  for (let i = 0; i < 12; i++) {
    const coin = new THREE.Mesh(
      new THREE.CylinderGeometry(0.28, 0.28, 0.1, 10),
      makeToonMaterial(0xfacc15, { emissive: 0xf59e0b, emissiveIntensity: 0.45 })
    );
    coin.rotation.x = Math.PI / 2;
    group.add(coin);
    coins.push({ mesh: coin, seed: i });
  }

  return {
    group,
    background: 0x0e0520,
    fog: new THREE.Fog(0x0e0520, 9, 20),
    lights: makeStandardLighting({
      sky: 0xc084fc,
      ground: 0x083344,
      hemiIntensity: 1.35,
      keyColor: 0xe0f2fe,
      keyIntensity: 1.9,
      rimColor: 0xa855f7,
      rimIntensity: 2.2,
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      for (const r of rings) {
        const z = ((r.idx * 1.45 + t * 4.2) % 14.5) - 10.5;
        r.mesh.position.z = z;
        r.mesh.rotation.z = t * 0.7 + r.idx * 0.25;
      }
      for (const c of coins) {
        const u = (t * 0.45 + c.seed / coins.length) % 1;
        const rad = 2.4 * (1 - u * 0.75);
        const ang = u * Math.PI * 4 + c.seed * 1.3;
        c.mesh.position.set(Math.cos(ang) * rad, 2.1 + Math.sin(ang) * rad * 0.8, 1.5 - u * 10.5);
        c.mesh.rotation.z = t * 5 + c.seed;
      }
      vortex.scale.setScalar(0.92 + 0.16 * Math.sin(t * 9));
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 9. courtroom_jail
function buildCourtroomJail() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#3f2e21", "#2e2118", "#1f1610"));
  addBackdropWalls(group, 0x334155, 0x1e293b, 0xfacc15);

  // Rear judge mahogany bench on elevated dais
  const bench = makeOutlinedBox(3.4, 1.45, 0.95, 0x78350f);
  bench.position.set(0, 0.72, -2.35);
  const trim = makeOutlinedBox(3.55, 0.16, 1.05, 0xf59e0b);
  trim.position.set(0, 1.5, -2.35);
  group.add(bench, trim);

  // Chunky gavel animated on bench
  const gavel = new THREE.Group();
  gavel.position.set(0.65, 1.78, -2.1);
  const handle = makeOutlinedBox(0.55, 0.08, 0.08, 0xb45309);
  const head = makeOutlinedBox(0.18, 0.24, 0.18, 0x451a03);
  head.position.x = -0.24;
  gavel.add(handle, head);
  group.add(gavel);

  // Crisp metallic prison bars framing backdrop sides
  for (let i = -4; i <= 4; i++) {
    if (Math.abs(i) < 2) continue;
    const bar = new THREE.Mesh(
      new THREE.CylinderGeometry(0.06, 0.06, 5.2, 8),
      makeToonMaterial(0xcbd5e1)
    );
    bar.position.set(i * 0.62, 2.6, -1.65);
    group.add(bar);
  }
  for (const hy of [1.2, 3.6]) {
    for (const sx of [-1.86, 1.86]) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.1, 0.14), makeToonMaterial(0x94a3b8));
      rail.position.set(sx, hy, -1.65);
      group.add(rail);
    }
  }

  return {
    group,
    background: 0x1e293b,
    fog: new THREE.Fog(0x1e293b, 12, 24),
    lights: makeStandardLighting({
      sky: 0xf8fafc,
      ground: 0x334155,
      hemiIntensity: 1.35,
      keyColor: 0xfef3c7,
      keyIntensity: 2.1,
      rimColor: 0x38bdf8,
      rimIntensity: 1.4,
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      gavel.rotation.z = -0.35 + Math.abs(Math.sin(t * 4.5)) * 0.75;
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 10. office_hr_desk
function buildOfficeHrDesk(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#cbd5e1", "#94a3b8", "#64748b"));
  addBackdropWalls(group, 0xe2e8f0, 0xcbd5e1, 0x0284c7);

  // Cubicle frosted divider panel
  const divider = makeOutlinedBox(4.8, 2.35, 0.14, 0x38bdf8);
  divider.position.set(0, 1.18, -2.55);
  group.add(divider);

  // Light wood corporate desk
  const deskTop = makeOutlinedBox(4.0, 0.16, 1.25, 0xfbbf24);
  deskTop.position.set(0, 1.05, -1.75);
  group.add(deskTop);
  for (const lx of [-1.8, 1.8]) {
    const leg = makeOutlinedBox(0.16, 1.05, 1.0, 0x475569);
    leg.position.set(lx, 0.52, -1.75);
    group.add(leg);
  }

  // Portrait vertical corporate monitor accepting screen_ui
  const stand = makeOutlinedBox(0.2, 0.5, 0.2, 0x334155);
  stand.position.set(0, 1.36, -2.0);
  const mon = makeOutlinedBox(1.36, 2.15, 0.12, 0x1e293b);
  mon.position.set(0, 2.48, -2.0);
  const monScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(1.16, 1.98),
    new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false })
  );
  monScreen.position.set(0, 2.48, -1.92);
  group.add(stand, mon, monScreen);

  // Blocky potted plant
  const pot = makeOutlinedBox(0.44, 0.42, 0.44, 0xea580c);
  pot.position.set(1.55, 1.34, -1.6);
  const leaf = makeOutlinedBox(0.62, 0.62, 0.62, 0x16a34a);
  leaf.position.set(1.55, 1.85, -1.6);
  leaf.rotation.y = 0.45;
  group.add(pot, leaf);

  return {
    group,
    background: 0xdbeafe,
    fog: new THREE.Fog(0xdbeafe, 13, 26),
    lights: makeStandardLighting({
      sky: 0xffffff,
      ground: 0x94a3b8,
      hemiIntensity: 1.5,
      keyColor: 0xffffff,
      keyIntensity: 2.1,
      rimColor: 0x38bdf8,
      rimIntensity: 0.9,
    }),
    screenAnchor: { pos: new THREE.Vector3(0, 2.48, -1.92), closeDist: 4.2 },
    hasEmbeddedScreen: true,
    update(t) {
      leaf.rotation.y = 0.45 + Math.sin(t * 1.8) * 0.05;
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 11. front_door_delivery
function buildFrontDoorDelivery() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#57534e", "#44403c", "#292524"));
  addBackdropWalls(group, 0x3b82f6, 0x1d4ed8, 0xfef08a);

  // Horizontal siding planks accent
  for (let y = 0.6; y <= 4.8; y += 0.6) {
    const strip = new THREE.Mesh(
      new THREE.BoxGeometry(11, 0.04, 0.05),
      makeToonMaterial(0x1e40af)
    );
    strip.position.set(0, y, -3.0);
    group.add(strip);
  }

  // Painted front door with trim + gold doorknob
  const doorFrame = makeOutlinedBox(2.3, 4.1, 0.22, 0xf8fafc);
  doorFrame.position.set(0, 2.05, -2.98);
  const door = makeOutlinedBox(1.96, 3.85, 0.26, 0xdc2626);
  door.position.set(0, 1.95, -2.92);
  const knob = new THREE.Mesh(new THREE.SphereGeometry(0.11, 10, 10), makeGlowMaterial(0xfacc15));
  knob.position.set(0.68, 1.78, -2.72);
  const doorWin = new THREE.Mesh(new THREE.PlaneGeometry(1.1, 0.65), makeGlowMaterial(0xfde68a, 0.92));
  doorWin.position.set(0, 3.1, -2.76);
  group.add(doorFrame, door, knob, doorWin);

  // Welcome mat
  const mat = makeOutlinedBox(1.85, 0.06, 0.95, 0xb45309);
  mat.position.set(0, 0.03, -1.8);
  group.add(mat);

  // Cardboard delivery parcel with packing tape & shipping label
  const parcel = new THREE.Group();
  parcel.position.set(0.68, 0.36, -1.25);
  parcel.rotation.y = -0.25;
  const box = new THREE.Mesh(
    createBeveledBoxGeometry(0.86, 0.72, 0.72, 0.04, 0.02),
    makeToonMaterial(0xd97706)
  );
  box.castShadow = true;
  const tape = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.74, 0.74), makeToonMaterial(0xfef3c7));
  const label = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.22), makeGlowMaterial(0xffffff));
  label.position.set(-0.18, 0.14, 0.37);
  parcel.add(box, tape, label);
  group.add(parcel);

  // Warm porch lantern
  const lantern = new THREE.Mesh(
    new THREE.BoxGeometry(0.34, 0.48, 0.34),
    makeGlowMaterial(0xfef08a, 0.98)
  );
  lantern.position.set(-1.55, 3.35, -2.8);
  group.add(lantern);
  const porchLight = new THREE.PointLight(0xfde68a, 2.3, 14, 0.7);
  porchLight.position.set(-1.5, 3.3, -2.0);

  return {
    group,
    background: 0x172554,
    fog: new THREE.Fog(0x172554, 12, 24),
    lights: makeStandardLighting({
      sky: 0x93c5fd,
      ground: 0x292524,
      hemiIntensity: 1.25,
      keyColor: 0xfef3c7,
      keyIntensity: 2.0,
      rimColor: 0x38bdf8,
      rimIntensity: 1.4,
      extraLights: [porchLight],
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      parcel.position.y = 0.36 + Math.abs(Math.sin(t * 4.0)) * 0.04;
      porchLight.intensity = 2.1 + Math.sin(t * 5.0) * 0.2;
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 12. split_screen_call
function buildSplitScreenCall(_screenTexture, options = {}) {
  const showWaveBars = options.isCallShot !== false;
  const group = new THREE.Group();
  const disposables = [];

  // Dual-colored floor: warm blue/amber left vs dark crimson right
  const leftFloor = new THREE.Mesh(new THREE.PlaneGeometry(6.5, 12), makeToonMaterial(0x1e3a8a));
  leftFloor.rotation.x = -Math.PI / 2;
  leftFloor.position.set(-3.25, 0, 0);
  leftFloor.receiveShadow = true;
  const rightFloor = new THREE.Mesh(new THREE.PlaneGeometry(6.5, 12), makeToonMaterial(0x450a0a));
  rightFloor.rotation.x = -Math.PI / 2;
  rightFloor.position.set(3.25, 0, 0);
  rightFloor.receiveShadow = true;
  group.add(leftFloor, rightFloor);

  // Dual backdrop walls
  const leftWall = new THREE.Mesh(new THREE.BoxGeometry(6.5, 9, 0.3), makeToonMaterial(0x1d4ed8));
  leftWall.position.set(-3.25, 4.3, -3.1);
  const rightWall = new THREE.Mesh(new THREE.BoxGeometry(6.5, 9, 0.3), makeToonMaterial(0x7f1d1d));
  rightWall.position.set(3.25, 4.3, -3.1);
  group.add(leftWall, rightWall);

  // Glowing electric divider beam down x = 0 (recessed behind actors)
  const divider = new THREE.Mesh(
    new THREE.BoxGeometry(0.1, 8.5, 0.2),
    makeGlowMaterial(0xffe600, 1.0)
  );
  divider.position.set(0, 4.0, -0.85);
  group.add(divider);

  // Animated signal wave bars ONLY on actual phone-call shots (caller_id / answering_call)
  const waveBars = [];
  if (showWaveBars) {
    for (let i = 0; i < 9; i++) {
      const bar = new THREE.Mesh(
        new THREE.BoxGeometry(0.11, 0.34, 0.11),
        makeGlowMaterial(i < 4 ? 0x00e5ff : 0xff0033)
      );
      bar.position.set(-1.04 + i * 0.26, 3.35, -0.75);
      group.add(bar);
      waveBars.push(bar);
    }
  }

  const warmLight = new THREE.PointLight(0x38bdf8, 2.2, 12, 0.7);
  warmLight.position.set(-2.2, 3.2, 1.5);
  const redLight = new THREE.PointLight(0xff0033, 2.4, 12, 0.7);
  redLight.position.set(2.2, 3.2, 1.5);

  return {
    group,
    background: 0x0f172a,
    fog: new THREE.Fog(0x0f172a, 12, 24),
    lights: makeStandardLighting({
      sky: 0xe2e8f0,
      ground: 0x1e293b,
      hemiIntensity: 1.15,
      keyColor: 0xffffff,
      keyIntensity: 1.8,
      rimColor: 0xffe600,
      rimIntensity: 1.0,
      extraLights: [warmLight, redLight],
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      for (let i = 0; i < waveBars.length; i++) {
        waveBars[i].scale.y = 0.4 + Math.abs(Math.sin(t * 11 + i * 0.7)) * 1.8;
      }
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 13. gamer_bedroom (teen / gamer room — Roblox, Discord, Steam, console scams)
function buildGamerBedroom(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#2e1065", "#24094f", "#a855f7"));
  addBackdropWalls(group, 0x1e1b4b, 0x17153b, 0xa855f7);

  // Gaming desk with portrait center monitor (accepts screen_ui) + glowing ultrawide wing
  const desk = makeOutlinedBox(3.8, 0.16, 1.2, 0x111827);
  desk.position.set(0, 1.0, -1.85);
  group.add(desk);
  for (const lx of [-1.7, 1.7]) {
    const leg = makeOutlinedBox(0.14, 1.0, 1.0, 0x0b0f19);
    leg.position.set(lx, 0.5, -1.85);
    group.add(leg);
  }
  const monFrame = makeOutlinedBox(1.42, 2.2, 0.12, 0x090d16);
  monFrame.position.set(0, 2.36, -2.12);
  const monScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(1.22, 2.02),
    new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false })
  );
  monScreen.position.set(0, 2.36, -2.05);
  group.add(monFrame, monScreen);
  const wing = makeOutlinedBox(1.3, 0.8, 0.1, 0x090d16);
  wing.position.set(-1.55, 1.72, -1.95);
  wing.rotation.y = 0.35;
  const wingScreen = new THREE.Mesh(new THREE.PlaneGeometry(1.14, 0.64), makeGlowMaterial(0x22d3ee, 0.9));
  wingScreen.position.z = 0.056;
  wing.add(wingScreen);
  group.add(wing);

  // Console + controller on desk
  const consoleBox = makeOutlinedBox(0.5, 0.12, 0.36, 0xf8fafc);
  consoleBox.position.set(1.15, 1.14, -1.7);
  const pad = makeOutlinedBox(0.34, 0.08, 0.2, 0x1e293b);
  pad.position.set(0.72, 1.12, -1.45);
  pad.rotation.y = -0.4;
  group.add(consoleBox, pad);

  // Bed with blanket (right) & poster frames (left wall)
  const bed = makeOutlinedBox(1.7, 0.6, 2.4, 0x334155);
  bed.position.set(3.25, 0.3, -1.7);
  const blanket = makeOutlinedBox(1.74, 0.16, 1.7, 0x7c3aed);
  blanket.position.set(3.25, 0.66, -1.35);
  const pillow = makeOutlinedBox(1.2, 0.2, 0.5, 0xe2e8f0);
  pillow.position.set(3.25, 0.7, -2.6);
  group.add(bed, blanket, pillow);
  const posterColors = [0xf472b6, 0x22d3ee, 0xfacc15];
  posterColors.forEach((col, i) => {
    const frame = makeOutlinedBox(0.9, 1.2, 0.06, 0x0f172a);
    frame.position.set(-3.3 + i * 1.05, 3.55, -3.0);
    const art = new THREE.Mesh(new THREE.PlaneGeometry(0.76, 1.04), makeGlowMaterial(col, 0.75));
    art.position.z = 0.035;
    frame.add(art);
    group.add(frame);
  });

  // RGB LED strip along the ceiling line (hue cycles)
  const rgbStrip = new THREE.Mesh(new THREE.BoxGeometry(13.4, 0.1, 0.1), makeGlowMaterial(0xa855f7, 1.0));
  rgbStrip.position.set(0, 5.1, -2.95);
  group.add(rgbStrip);
  const rgbLight = new THREE.PointLight(0xa855f7, 2.2, 12, 0.7);
  rgbLight.position.set(0, 3.6, -0.6);
  const monitorGlow = new THREE.PointLight(0x22d3ee, 1.4, 8, 0.8);
  monitorGlow.position.set(-1.2, 2.0, -1.0);
  const tmpColor = new THREE.Color();

  return {
    group,
    background: 0x120a2a,
    fog: new THREE.Fog(0x120a2a, 11, 22),
    lights: makeStandardLighting({
      sky: 0xa78bfa,
      ground: 0x1e1b4b,
      hemiIntensity: 1.1,
      keyColor: 0xe9d5ff,
      keyIntensity: 1.6,
      rimColor: 0x22d3ee,
      rimIntensity: 1.8,
      extraLights: [rgbLight, monitorGlow],
    }),
    screenAnchor: { pos: new THREE.Vector3(0, 2.36, -2.05), closeDist: 4.5 },
    hasEmbeddedScreen: true,
    update(t) {
      tmpColor.setHSL((t * 0.12) % 1, 0.85, 0.55);
      rgbStrip.material.color.copy(tmpColor);
      rgbLight.color.copy(tmpColor);
      wingScreen.material.opacity = 0.75 + 0.2 * Math.sin(t * 6.0);
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 14. checkout_counter (store checkout — gift-card payment scams, card skimming, POS fraud)
function buildCheckoutCounter() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#e5e7eb", "#d1d5db", "#9ca3af"));
  addBackdropWalls(group, 0xfef3c7, 0xfde68a, 0xef4444);

  // Store banner stripe
  const banner = makeOutlinedBox(9.5, 0.6, 0.12, 0xef4444);
  banner.position.set(0, 4.7, -2.95);
  group.add(banner);

  // Checkout counter with conveyor belt, register and card terminal
  const counter = makeOutlinedBox(4.2, 1.1, 1.0, 0x334155);
  counter.position.set(0.2, 0.55, -1.75);
  const counterTop = makeOutlinedBox(4.3, 0.08, 1.06, 0xcbd5e1);
  counterTop.position.set(0.2, 1.14, -1.75);
  const belt = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.03, 0.62), makeToonMaterial(0x111827));
  belt.position.set(-0.55, 1.2, -1.7);
  group.add(counter, counterTop, belt);
  const register = makeOutlinedBox(0.7, 0.5, 0.5, 0x1e293b);
  register.position.set(1.45, 1.43, -1.85);
  const regScreen = new THREE.Mesh(new THREE.PlaneGeometry(0.56, 0.32), makeGlowMaterial(0x22c55e, 0.9));
  regScreen.position.set(1.45, 1.5, -1.59);
  const terminal = makeOutlinedBox(0.26, 0.34, 0.12, 0x0f172a);
  terminal.position.set(0.85, 1.36, -1.42);
  terminal.rotation.x = -0.35;
  const termScreen = new THREE.Mesh(new THREE.PlaneGeometry(0.18, 0.14), makeGlowMaterial(0x38bdf8, 0.95));
  termScreen.position.set(0, 0.06, 0.065);
  terminal.add(termScreen);
  group.add(register, regScreen, terminal);

  // Gift-card spinner rack (left) — rows of bright cards
  const rack = makeOutlinedBox(1.5, 2.6, 0.2, 0x1f2937);
  rack.position.set(-2.75, 1.6, -2.55);
  group.add(rack);
  const cardColors = [0xf97316, 0x22c55e, 0x3b82f6, 0xa855f7, 0xef4444, 0xfacc15, 0x06b6d4];
  const cards = [];
  for (let row = 0; row < 5; row++) {
    for (let col = 0; col < 3; col++) {
      const color = cardColors[(row * 3 + col) % cardColors.length];
      const card = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.42, 0.04), makeGlowMaterial(color, 0.95));
      card.position.set(-3.18 + col * 0.43, 0.65 + row * 0.47, -2.42);
      group.add(card);
      cards.push(card);
    }
  }

  // Product shelves (right)
  for (let s = 0; s < 3; s++) {
    const shelf = makeOutlinedBox(1.7, 0.08, 0.6, 0x94a3b8);
    shelf.position.set(3.1, 0.9 + s * 1.05, -2.6);
    group.add(shelf);
    for (let p = 0; p < 4; p++) {
      const prod = makeOutlinedBox(0.3, 0.42, 0.3, cardColors[(s + p * 2) % cardColors.length]);
      prod.position.set(2.5 + p * 0.4, 1.15 + s * 1.05, -2.6);
      group.add(prod);
    }
  }

  const fluorescent = new THREE.PointLight(0xffffff, 1.6, 14, 0.8);
  fluorescent.position.set(0, 4.6, -0.5);

  return {
    group,
    background: 0xfef9c3,
    fog: new THREE.Fog(0xfef9c3, 13, 26),
    lights: makeStandardLighting({
      sky: 0xffffff,
      ground: 0x9ca3af,
      hemiIntensity: 1.45,
      keyColor: 0xffffff,
      keyIntensity: 2.0,
      rimColor: 0xf59e0b,
      rimIntensity: 1.0,
      extraLights: [fluorescent],
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      termScreen.material.opacity = 0.7 + 0.3 * Math.abs(Math.sin(t * 5.0));
      cards.forEach((c, i) => {
        c.rotation.y = Math.sin(t * 1.6 + i * 0.5) * 0.12;
      });
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 15. parking_lot_qr (street parking pay station with a tampered QR sticker — quishing)
function buildParkingLotQr(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#374151", "#2f3846", "#1f2937"));
  addBackdropWalls(group, 0x1e293b, 0x172033, 0x38bdf8);

  // Painted parking bay lines
  for (const lx of [-3.6, -1.6, 1.9, 3.9]) {
    const line = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.02, 3.6), makeToonMaterial(0xfacc15));
    line.position.set(lx, 0.012, 0.4);
    group.add(line);
  }

  // City building windows on the back wall
  const rng = createRng(1515);
  const windows = [];
  for (let i = 0; i < 22; i++) {
    const w = new THREE.Mesh(
      new THREE.PlaneGeometry(0.42, 0.3),
      makeGlowMaterial(rng() > 0.35 ? 0xfde68a : 0x38bdf8, 0.85)
    );
    w.position.set(-4.6 + (i % 11) * 0.92, 3.4 + Math.floor(i / 11) * 0.9, -3.0);
    group.add(w);
    windows.push({ mesh: w, phase: rng() * 6.28 });
  }

  // Pay station kiosk with an embedded screen (accepts screen_ui) and a QR sticker
  const kiosk = makeOutlinedBox(1.35, 3.1, 0.9, 0x0f766e);
  kiosk.position.set(0, 1.55, -2.25);
  const kioskTop = makeOutlinedBox(1.5, 0.3, 1.0, 0x134e4a);
  kioskTop.position.set(0, 3.2, -2.25);
  const pBadge = makeOutlinedBox(0.5, 0.5, 0.06, 0x2563eb);
  pBadge.position.set(0, 3.2, -1.72);
  const pStem = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.3, 0.02), makeGlowMaterial(0xffffff));
  pStem.position.set(-0.08, 3.2, -1.68);
  const pBowl = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.14, 0.02), makeGlowMaterial(0xffffff));
  pBowl.position.set(0.0, 3.26, -1.68);
  group.add(kiosk, kioskTop, pBadge, pStem, pBowl);
  const kioskScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(0.92, 1.5),
    new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false })
  );
  kioskScreen.position.set(0, 2.15, -1.79);
  group.add(kioskScreen);

  // QR sticker (white plate + deterministic black modules) with pulsing red tamper outline
  const qr = new THREE.Group();
  qr.position.set(0.0, 0.95, -1.79);
  const plate = new THREE.Mesh(new THREE.PlaneGeometry(0.62, 0.62), makeGlowMaterial(0xffffff));
  qr.add(plate);
  const qrRng = createRng(777);
  for (let gy = 0; gy < 7; gy++) {
    for (let gx = 0; gx < 7; gx++) {
      const corner = (gx < 2 && gy < 2) || (gx > 4 && gy < 2) || (gx < 2 && gy > 4);
      if (corner || qrRng() > 0.5) {
        const mod = new THREE.Mesh(new THREE.PlaneGeometry(0.07, 0.07), makeGlowMaterial(0x020617));
        mod.position.set(-0.24 + gx * 0.08, 0.24 - gy * 0.08, 0.002);
        qr.add(mod);
      }
    }
  }
  const tamper = new THREE.Mesh(new THREE.RingGeometry(0.44, 0.5, 4), makeGlowMaterial(0xff0033, 0.9));
  tamper.rotation.z = Math.PI / 4;
  tamper.position.z = 0.004;
  qr.add(tamper);
  group.add(qr);

  // Parked blocky car (right)
  const car = new THREE.Group();
  car.position.set(3.0, 0, -1.6);
  const body = makeOutlinedBox(2.1, 0.7, 1.2, 0xdc2626);
  body.position.y = 0.6;
  const cabin = makeOutlinedBox(1.2, 0.55, 1.1, 0xb91c1c);
  cabin.position.set(-0.1, 1.2, 0);
  const glass = new THREE.Mesh(new THREE.BoxGeometry(1.22, 0.36, 1.12), makeGlowMaterial(0x93c5fd, 0.55));
  glass.position.set(-0.1, 1.22, 0);
  car.add(body, cabin, glass);
  for (const [wx, wz] of [[-0.65, 0.6], [0.65, 0.6], [-0.65, -0.6], [0.65, -0.6]]) {
    const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.26, 0.2, 12), makeToonMaterial(0x111827));
    wheel.rotation.x = Math.PI / 2;
    wheel.position.set(wx, 0.26, wz);
    car.add(wheel);
  }
  const tail = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.14, 0.3), makeGlowMaterial(0xff0033));
  tail.position.set(-1.07, 0.7, 0.4);
  car.add(tail);
  group.add(car);

  // Street lamp (left)
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.11, 5.0, 8), makeToonMaterial(0x1f2937));
  post.position.set(-2.9, 2.5, -2.0);
  const lampHead = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.18, 0.36), makeGlowMaterial(0xfef08a));
  lampHead.position.set(-2.55, 4.95, -2.0);
  group.add(post, lampHead);
  const lamp = new THREE.PointLight(0xfef08a, 2.2, 14, 0.7);
  lamp.position.set(-2.4, 4.5, -1.4);

  return {
    group,
    background: 0x0b1220,
    fog: new THREE.Fog(0x0b1220, 11, 22),
    lights: makeStandardLighting({
      sky: 0x64748b,
      ground: 0x111827,
      hemiIntensity: 1.15,
      keyColor: 0xfde68a,
      keyIntensity: 1.7,
      rimColor: 0x38bdf8,
      rimIntensity: 1.6,
      extraLights: [lamp],
    }),
    screenAnchor: { pos: new THREE.Vector3(0, 2.15, -1.79), closeDist: 4.6 },
    hasEmbeddedScreen: true,
    update(t) {
      tamper.material.opacity = 0.45 + 0.5 * Math.abs(Math.sin(t * 6.0));
      for (const w of windows) {
        w.mesh.material.opacity = 0.6 + 0.3 * Math.sin(t * 0.8 + w.phase);
      }
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 16. cyber_ops_center (investigators / bank fraud team / security analysts — defense & takedowns)
function buildCyberOpsCenter(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#0b1a2e", "#0a1424", "#14b8a6"));
  addBackdropWalls(group, 0x0a1628, 0x081120, 0x14b8a6);

  // Video wall: 3x2 glowing panels around a central portrait screen (accepts screen_ui)
  const panelColors = [0x14b8a6, 0x22c55e, 0x38bdf8, 0x6366f1, 0x0ea5e9, 0x10b981];
  const panels = [];
  let ci = 0;
  for (const px of [-2.75, -1.55, 1.55, 2.75]) {
    for (const py of [1.85, 3.25]) {
      const frame = makeOutlinedBox(1.1, 1.25, 0.1, 0x020617);
      frame.position.set(px, py, -2.9);
      const glow = new THREE.Mesh(new THREE.PlaneGeometry(0.96, 1.1), makeGlowMaterial(panelColors[ci % panelColors.length], 0.7));
      glow.position.z = 0.055;
      frame.add(glow);
      group.add(frame);
      panels.push({ mesh: glow, phase: ci * 0.9 });
      ci += 1;
    }
  }
  const mainFrame = makeOutlinedBox(1.5, 2.45, 0.12, 0x020617);
  mainFrame.position.set(0, 2.55, -2.2);
  const mainScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(1.3, 2.25),
    new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false })
  );
  mainScreen.position.set(0, 2.55, -2.13);
  group.add(mainFrame, mainScreen);

  // Analyst consoles at the edges (clear of actor slots)
  for (const dx of [-3.1, 3.1]) {
    const desk = makeOutlinedBox(1.5, 0.14, 0.9, 0x1e293b);
    desk.position.set(dx, 1.0, -1.4);
    const base = makeOutlinedBox(1.3, 1.0, 0.7, 0x0f172a);
    base.position.set(dx, 0.5, -1.4);
    const mon = makeOutlinedBox(1.0, 0.62, 0.08, 0x020617);
    mon.position.set(dx, 1.45, -1.7);
    mon.rotation.y = dx < 0 ? 0.3 : -0.3;
    const ms = new THREE.Mesh(new THREE.PlaneGeometry(0.88, 0.5), makeGlowMaterial(0x22c55e, 0.85));
    ms.position.z = 0.045;
    mon.add(ms);
    group.add(desk, base, mon);
  }

  // Rotating "shield" emblem above the main screen
  const shield = new THREE.Mesh(new THREE.TorusGeometry(0.34, 0.06, 6, 6), makeGlowMaterial(0x22c55e, 0.95));
  shield.position.set(0, 4.25, -2.2);
  group.add(shield);
  const opsGlow = new THREE.PointLight(0x14b8a6, 1.8, 12, 0.8);
  opsGlow.position.set(0, 3.2, -0.8);

  return {
    group,
    background: 0x06101f,
    fog: new THREE.Fog(0x06101f, 10, 22),
    lights: makeStandardLighting({
      sky: 0x5eead4,
      ground: 0x0f172a,
      hemiIntensity: 1.15,
      keyColor: 0xe0f2fe,
      keyIntensity: 1.8,
      rimColor: 0x22c55e,
      rimIntensity: 1.6,
      extraLights: [opsGlow],
    }),
    screenAnchor: { pos: new THREE.Vector3(0, 2.55, -2.13), closeDist: 4.6 },
    hasEmbeddedScreen: true,
    update(t) {
      for (const p of panels) {
        p.mesh.material.opacity = 0.55 + 0.35 * Math.abs(Math.sin(t * 1.7 + p.phase));
      }
      shield.rotation.y = t * 1.4;
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

// 17. host_studio — the locked narrator's cyber command studio (style guide reference A).
// Dark charcoal server room (#0B0E14) with electric-cyan + crimson neon ceiling / floor grid lines,
// server racks with blinking LEDs and glowing code monitors. Identical lighting in every episode:
// cool white key + cyan rim on the white-suited host. No anchor desk (clean waist-up framing).
function makeBrandTexture(w, h, paint) {
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  paint(ctx, w, h);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  return tex;
}

const STUDIO_CHARCOAL = 0x0b0e14;
const STUDIO_CYAN = 0x00e5ff;
const STUDIO_CRIMSON = 0xff0033;

function buildHostStudio() {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#161c28", "#111620", "#243248"));
  addBackdropWalls(group, 0x141a26, 0x0f141d, null);

  const pulsing = [];
  const strip = (w, h, d, color, x, y, z, opacity = 0.95) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), makeGlowMaterial(color, opacity));
    m.position.set(x, y, z);
    group.add(m);
    return m;
  };

  // Neon floor grid lines (cyan + crimson) converging behind the host
  for (const [z, color] of [
    [-2.55, STUDIO_CYAN],
    [-1.55, STUDIO_CRIMSON],
    [0.9, STUDIO_CYAN],
  ]) {
    pulsing.push(strip(10.2, 0.03, 0.06, color, 0, 0.02, z, 0.9));
  }
  for (const [x, color] of [
    [-3.3, STUDIO_CRIMSON],
    [-1.35, STUDIO_CYAN],
    [1.35, STUDIO_CRIMSON],
    [3.3, STUDIO_CYAN],
  ]) {
    pulsing.push(strip(0.06, 0.03, 9.0, color, x, 0.02, 0.6, 0.9));
  }

  // Ceiling slab + neon ceiling grid lines
  const ceiling = new THREE.Mesh(new THREE.BoxGeometry(14, 0.3, 10), makeToonMaterial(0x090c11));
  ceiling.position.set(0, 4.95, 1.0);
  group.add(ceiling);
  pulsing.push(strip(10.2, 0.07, 0.1, STUDIO_CYAN, 0, 4.72, -2.9, 0.95));
  pulsing.push(strip(10.2, 0.05, 0.08, STUDIO_CYAN, 0, 4.78, -1.2, 0.85));
  pulsing.push(strip(0.08, 0.05, 6.0, STUDIO_CRIMSON, -2.2, 4.78, -0.4, 0.85));
  pulsing.push(strip(0.08, 0.05, 6.0, STUDIO_CRIMSON, 2.2, 4.78, -0.4, 0.85));

  // Wall neon: cyan cove line across the back wall, crimson frame lines on both sides
  pulsing.push(strip(10.2, 0.08, 0.08, STUDIO_CYAN, 0, 3.72, -2.98, 0.95));
  for (const sx of [-4.9, 4.9]) {
    pulsing.push(strip(0.07, 0.07, 5.2, STUDIO_CYAN, sx, 3.72, -0.4, 0.9));
    pulsing.push(strip(0.07, 0.07, 5.2, STUDIO_CRIMSON, sx, 2.2, -0.4, 0.85));
  }
  pulsing.push(strip(0.08, 3.5, 0.08, STUDIO_CRIMSON, -4.4, 1.95, -2.98, 0.9));
  pulsing.push(strip(0.08, 3.5, 0.08, STUDIO_CRIMSON, 0.55, 1.95, -2.98, 0.75));
  pulsing.push(strip(1.5, 0.07, 0.08, STUDIO_CRIMSON, -0.35, 3.1, -2.98, 0.9));
  pulsing.push(strip(1.0, 0.07, 0.08, STUDIO_CRIMSON, -4.9, 1.3, -2.98, 0.8));

  // Server racks with blinking cyan / crimson LEDs (right half of the back wall; the first column
  // sits close enough to centre to stay in frame on the narrow 9:16 crop)
  const leds = [];
  for (const rx of [1.15, 2.2, 3.25, 4.3]) {
    const rack = makeOutlinedBox(0.95, 3.5, 0.8, 0x1b2231, { outlineColor: 0x3b4a63, outlineOpacity: 0.7 });
    rack.position.set(rx, 1.75, -2.5);
    group.add(rack);
    for (let row = 0; row < 7; row++) {
      const slot = new THREE.Mesh(new THREE.BoxGeometry(0.8, 0.26, 0.06), makeToonMaterial(0x0b0f16));
      slot.position.set(rx, 0.5 + row * 0.44, -2.08);
      group.add(slot);
      for (let col = 0; col < 4; col++) {
        const crimson = (row + col + Math.round(rx * 4)) % 3 === 0;
        const led = new THREE.Mesh(
          new THREE.BoxGeometry(0.13, 0.08, 0.04),
          makeGlowMaterial(crimson ? STUDIO_CRIMSON : STUDIO_CYAN, 1.0)
        );
        led.position.set(rx - 0.27 + col * 0.18, 0.5 + row * 0.44, -2.04);
        group.add(led);
        leds.push({ mesh: led, phase: rx * 2.1 + row * 0.9 + col * 1.7 });
      }
    }
  }

  // Glowing code monitors on a console (back left)
  const codeTex = makeBrandTexture(256, 160, (ctx, w, h) => {
    ctx.fillStyle = "#07101A";
    ctx.fillRect(0, 0, w, h);
    const widths = [0.72, 0.5, 0.86, 0.38, 0.64, 0.8, 0.46, 0.7, 0.34, 0.6, 0.78, 0.42];
    for (let i = 0; i < widths.length; i++) {
      ctx.fillStyle = i % 5 === 3 ? "#FF0033" : i % 2 === 0 ? "#00E5FF" : "#9FB3C8";
      ctx.fillRect(12 + (i % 3) * 8, 10 + i * 12, (w - 40) * widths[i], 5);
    }
  });
  disposables.push(codeTex);
  const consoleDesk = makeOutlinedBox(3.6, 0.14, 0.9, 0x1e2535, { outlineColor: 0x3b4a63, outlineOpacity: 0.7 });
  consoleDesk.position.set(-2.7, 1.0, -2.35);
  const consoleBase = makeOutlinedBox(3.4, 0.95, 0.7, 0x161c29, { outlineColor: 0x3b4a63, outlineOpacity: 0.6 });
  consoleBase.position.set(-2.7, 0.48, -2.4);
  group.add(consoleDesk, consoleBase);
  const monitors = [];
  for (const [mx, my, rot] of [
    [-1.3, 1.75, 0.0],
    [-2.45, 1.75, 0.12],
    [-3.6, 1.75, 0.24],
    [-1.85, 2.72, 0.06],
    [-3.05, 2.72, 0.18],
  ]) {
    const frame = makeOutlinedBox(1.05, 0.72, 0.08, 0x080a0f, { outlineOpacity: 0.5 });
    frame.position.set(mx, my, -2.55);
    frame.rotation.y = rot;
    const screen = new THREE.Mesh(
      new THREE.PlaneGeometry(0.93, 0.6),
      new THREE.MeshBasicMaterial({ map: codeTex, toneMapped: false, transparent: true, opacity: 0.95 })
    );
    screen.position.z = 0.045;
    frame.add(screen);
    group.add(frame);
    monitors.push(screen);
  }

  const fill = new THREE.PointLight(0xeaf6ff, 0.9, 12, 0.8);
  fill.position.set(-2.6, 2.7, 3.2);
  const crimsonWash = new THREE.PointLight(STUDIO_CRIMSON, 0.9, 9, 0.9);
  crimsonWash.position.set(3.4, 1.6, -1.6);
  // Background practicals so the racks / console read as a real room behind the host
  const rackWash = new THREE.PointLight(0xa8e4ff, 2.6, 8, 0.9);
  rackWash.position.set(2.0, 2.6, -0.9);
  const consoleWash = new THREE.PointLight(0x7fd8ff, 2.2, 8, 0.9);
  consoleWash.position.set(-2.2, 2.4, -1.0);

  return {
    group,
    background: STUDIO_CHARCOAL,
    fog: new THREE.Fog(STUDIO_CHARCOAL, 7.5, 19),
    lights: makeStandardLighting({
      sky: 0xe6f4ff,
      ground: 0x0b0e14,
      hemiIntensity: 1.0,
      keyColor: 0xf4fbff,
      keyIntensity: 1.75,
      keyPos: [2.2, 5.6, 6.0],
      rimColor: STUDIO_CYAN,
      rimIntensity: 2.4,
      rimPos: [-3.0, 3.4, -1.8],
      extraLights: [fill, crimsonWash, rackWash, consoleWash],
    }),
    screenAnchor: null,
    hasEmbeddedScreen: false,
    update(t) {
      for (const l of leds) {
        l.mesh.visible = Math.sin(t * 8.0 + l.phase) > -0.35;
      }
      pulsing.forEach((m, i) => {
        m.material.opacity = 0.78 + 0.17 * Math.sin(t * 1.9 + i * 0.8);
      });
      monitors.forEach((m, i) => {
        m.material.opacity = 0.84 + 0.12 * Math.sin(t * 6.5 + i * 2.1);
      });
    },
    dispose() {
      disposables.forEach((d) => d.dispose());
    },
  };
}

export const ALL_SET_IDS = [
  "living_room_night",
  "hacker_den",
  "giant_phone_ui",
  "bank_vault",
  "server_rack_room",
  "cafe_wifi",
  "atm_street",
  "crypto_tunnel",
  "courtroom_jail",
  "office_hr_desk",
  "front_door_delivery",
  "split_screen_call",
  "gamer_bedroom",
  "checkout_counter",
  "parking_lot_qr",
  "cyber_ops_center",
  "host_studio",
];

const SET_BUILDERS = {
  living_room_night: buildLivingRoomNight,
  hacker_den: buildHackerDen,
  giant_phone_ui: buildGiantPhoneUI,
  bank_vault: buildBankVault,
  server_rack_room: buildServerRackRoom,
  cafe_wifi: buildCafeWifi,
  atm_street: buildAtmStreet,
  crypto_tunnel: buildCryptoTunnel,
  courtroom_jail: buildCourtroomJail,
  office_hr_desk: buildOfficeHrDesk,
  front_door_delivery: buildFrontDoorDelivery,
  split_screen_call: buildSplitScreenCall,
  gamer_bedroom: buildGamerBedroom,
  checkout_counter: buildCheckoutCounter,
  parking_lot_qr: buildParkingLotQr,
  cyber_ops_center: buildCyberOpsCenter,
  host_studio: buildHostStudio,
};

export function createMiniSet(setId, screenTexture, options = {}) {
  const builder = SET_BUILDERS[setId] || buildLivingRoomNight;
  return builder(screenTexture, options);
}
