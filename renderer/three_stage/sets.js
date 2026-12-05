/**
 * Twelve distinct reusable Roblox-inspired low-poly 3D mini-sets matching SetId:
 *   1. living_room_night    7. atm_street
 *   2. hacker_den           8. crypto_tunnel
 *   3. giant_phone_ui       9. courtroom_jail
 *   4. bank_vault          10. office_hr_desk
 *   5. server_rack_room    11. front_door_delivery
 *   6. cafe_wifi           12. split_screen_call
 *
 * Each set returns:
 *   { group, background, fog, lights, screenAnchor, hasEmbeddedScreen, update(t), dispose() }
 */

import * as THREE from "/vendor/three/three.module.js";
import {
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
    rimColor = 0x38bdf8,
    rimIntensity = 1.6,
    rimPos = [-3.5, 3.6, -1.6],
    extraLights = [],
  } = opts;

  const hemi = new THREE.HemisphereLight(sky, ground, hemiIntensity);
  const key = new THREE.DirectionalLight(keyColor, keyIntensity);
  key.position.set(...keyPos);
  key.castShadow = true;
  key.shadow.mapSize.set(512, 512);
  key.shadow.camera.near = 1;
  key.shadow.camera.far = 20;
  key.shadow.camera.left = -5;
  key.shadow.camera.right = 5;
  key.shadow.camera.top = 6;
  key.shadow.camera.bottom = -2;
  key.shadow.bias = -0.002;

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
  addBackdropWalls(group, 0x111620, 0x0b0e15, 0xe04f5f);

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
    [-1.65, 0.38, 0x10b981],
    [1.65, -0.38, 0xe04f5f],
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
    const bar = new THREE.Mesh(new THREE.BoxGeometry(0.1, 4.6, 0.1), makeGlowMaterial(0xe04f5f));
    bar.position.set(sx, 2.4, -2.95);
    group.add(bar);
  }

  const greenGlow = new THREE.PointLight(0x10b981, 1.5, 9, 0.8);
  greenGlow.position.set(-1.5, 2.2, -0.6);
  const redGlow = new THREE.PointLight(0xe04f5f, 1.8, 10, 0.7);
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
      rimColor: 0xe04f5f,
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
function buildGiantPhoneUI(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#0b101b", "#131b2e", "#1e3a5f"));

  // Subtle slate/cyan rings recessed behind hero smartphone (no neon arcade glow)
  const ringA = new THREE.Mesh(
    new THREE.TorusGeometry(2.35, 0.04, 8, 36),
    makeGlowMaterial(0x38bdf8, 0.22)
  );
  ringA.position.set(0, 2.38, -1.85);
  const ringB = new THREE.Mesh(
    new THREE.TorusGeometry(2.95, 0.035, 8, 36),
    makeGlowMaterial(0x334155, 0.18)
  );
  ringB.position.set(0, 2.38, -2.25);
  group.add(ringA, ringB);

  // Hero floating 3D smartphone sized strictly for safe band y = 385..1245px (1080x1920)
  const phone = createHeroPhoneMesh(screenTexture, 0.8);
  phone.position.set(0, 2.38, -0.15);
  group.add(phone);

  return {
    group,
    background: 0x0b101b,
    fog: new THREE.Fog(0x0b101b, 11, 24),
    lights: makeStandardLighting({
      sky: 0x64748b,
      ground: 0x131b2e,
      hemiIntensity: 1.05,
      keyColor: 0xe2e8f0,
      keyIntensity: 1.55,
      rimColor: 0x38bdf8,
      rimIntensity: 1.15,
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
      makeGlowMaterial(0xe04f5f, 0.85)
    );
    laser.position.set(0, 1.1 + i * 1.15, -1.05);
    laser.rotation.z = (i % 2 === 0 ? 1 : -1) * 0.12;
    group.add(laser);
    lasers.push(laser);
  }

  // Rotating alarm beacon
  const beacon = new THREE.Mesh(
    new THREE.CylinderGeometry(0.22, 0.26, 0.34, 10),
    makeGlowMaterial(0xe04f5f)
  );
  beacon.position.set(0, 4.65, -2.5);
  group.add(beacon);
  const alarmLight = new THREE.PointLight(0xe04f5f, 2.0, 12, 0.7);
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
      rimColor: 0x10b981,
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
  disposables.push(addBaseFloor(group, "#0f172a", "#172554", "#38BDF8"));
  addBackdropWalls(group, 0x0b1120, 0x090d16, 0x38bdf8);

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
          makeGlowMaterial(isRed ? 0xe04f5f : col === 0 ? 0x38bdf8 : 0x10b981, 1.0)
        );
        led.position.set(rx - 0.25 + col * 0.25, 0.55 + row * 0.46, -1.68);
        group.add(led);
        leds.push({ mesh: led, phase: rx * 2 + row * 0.9 + col * 1.7 });
      }
    }
  }

  // Glowing floor cables converging down center aisle
  for (const [cx, col] of [
    [-0.35, 0x38bdf8],
    [0, 0xe04f5f],
    [0.35, 0x38bdf8],
  ]) {
    const cable = new THREE.Mesh(
      new THREE.BoxGeometry(0.12, 0.05, 7.5),
      makeGlowMaterial(col, 0.9)
    );
    cable.position.set(cx, 0.03, 0.6);
    group.add(cable);
  }

  const strobe = new THREE.PointLight(0xe04f5f, 1.5, 14, 0.7);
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
      rimColor: 0x38bdf8,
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
  const atmBar = new THREE.Mesh(new THREE.BoxGeometry(1.72, 0.24, 0.08), makeGlowMaterial(0x38bdf8));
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
  const skimmer = makeOutlinedBox(0.46, 0.32, 0.26, 0xe04f5f, {
    emissive: 0xe04f5f,
    emissiveIntensity: 0.6,
  });
  skimmer.position.set(0.62, 2.15, -1.48);
  const slotGlow = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.06, 0.08), makeGlowMaterial(0xf59e0b));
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
      rimColor: 0xe04f5f,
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
  disposables.push(addBaseFloor(group, "#0b101b", "#131b2e", "#1e293b"));

  // Muted slate/cyan octagonal tunnel rings (Tactical Dark, no neon purple)
  const rings = [];
  for (let i = 0; i < 10; i++) {
    const col = i % 2 === 0 ? 0x334155 : 0x38bdf8;
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(3.6, 0.075, 6, 8),
      makeGlowMaterial(col, i % 2 === 0 ? 0.55 : 0.35)
    );
    ring.position.set(0, 2.1, 3.0 - i * 1.45);
    ring.rotation.z = i * 0.2;
    group.add(ring);
    rings.push({ mesh: ring, idx: i });
  }

  // Muted crimson drain core at far end
  const vortex = new THREE.Mesh(
    new THREE.CircleGeometry(1.5, 16),
    makeGlowMaterial(0xe04f5f, 0.65)
  );
  vortex.position.set(0, 2.1, -9.8);
  group.add(vortex);

  // Floating amber coin cylinders spiraling into vortex
  const coins = [];
  for (let i = 0; i < 12; i++) {
    const coin = new THREE.Mesh(
      new THREE.CylinderGeometry(0.28, 0.28, 0.1, 10),
      makeToonMaterial(0xd97706, { emissive: 0x92400e, emissiveIntensity: 0.25 })
    );
    coin.rotation.x = Math.PI / 2;
    group.add(coin);
    coins.push({ mesh: coin, seed: i });
  }

  return {
    group,
    background: 0x0b101b,
    fog: new THREE.Fog(0x0b101b, 9, 20),
    lights: makeStandardLighting({
      sky: 0x64748b,
      ground: 0x131b2e,
      hemiIntensity: 1.05,
      keyColor: 0xcbd5e1,
      keyIntensity: 1.45,
      rimColor: 0x38bdf8,
      rimIntensity: 1.25,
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

// 10. office_hr_desk (Tactical Dark night-office mood matching living_room_night)
function buildOfficeHrDesk(screenTexture) {
  const group = new THREE.Group();
  const disposables = [];
  disposables.push(addBaseFloor(group, "#131b2e", "#0b101b", "#1e293b"));
  addBackdropWalls(group, 0x162033, 0x0f172a, 0x1e3a5f);

  // Cubicle frosted slate divider panel
  const divider = makeOutlinedBox(4.8, 2.35, 0.14, 0x1e3a5f);
  divider.position.set(0, 1.18, -2.55);
  group.add(divider);

  // Muted dark-slate corporate desk (replaces bright yellow bench)
  const deskTop = makeOutlinedBox(4.0, 0.16, 1.25, 0x475569);
  deskTop.position.set(0, 1.05, -1.75);
  group.add(deskTop);
  for (const lx of [-1.8, 1.8]) {
    const leg = makeOutlinedBox(0.16, 1.05, 1.0, 0x1e293b);
    leg.position.set(lx, 0.52, -1.75);
    group.add(leg);
  }

  // Portrait vertical corporate monitor accepting screen_ui
  const stand = makeOutlinedBox(0.2, 0.5, 0.2, 0x334155);
  stand.position.set(0, 1.36, -2.0);
  const mon = makeOutlinedBox(1.36, 2.15, 0.12, 0x0f172a);
  mon.position.set(0, 2.48, -2.0);
  const monScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(1.16, 1.98),
    new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false })
  );
  monScreen.position.set(0, 2.48, -1.92);
  group.add(stand, mon, monScreen);

  // Blocky potted plant (muted terracotta + deep emerald)
  const pot = makeOutlinedBox(0.44, 0.42, 0.44, 0x9a3412);
  pot.position.set(1.55, 1.34, -1.6);
  const leaf = makeOutlinedBox(0.62, 0.62, 0.62, 0x15803d);
  leaf.position.set(1.55, 1.85, -1.6);
  leaf.rotation.y = 0.45;
  group.add(pot, leaf);

  return {
    group,
    background: 0x0b101b,
    fog: new THREE.Fog(0x0b101b, 11, 23),
    lights: makeStandardLighting({
      sky: 0x64748b,
      ground: 0x0b101b,
      hemiIntensity: 1.0,
      keyColor: 0x93c5fd,
      keyIntensity: 1.35,
      rimColor: 0x38bdf8,
      rimIntensity: 0.95,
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

  // Dual-colored floor: muted dark navy left vs desaturated dark crimson right
  const leftFloor = new THREE.Mesh(new THREE.PlaneGeometry(6.5, 12), makeToonMaterial(0x0f172a));
  leftFloor.rotation.x = -Math.PI / 2;
  leftFloor.position.set(-3.25, 0, 0);
  leftFloor.receiveShadow = true;
  const rightFloor = new THREE.Mesh(new THREE.PlaneGeometry(6.5, 12), makeToonMaterial(0x240f16));
  rightFloor.rotation.x = -Math.PI / 2;
  rightFloor.position.set(3.25, 0, 0);
  rightFloor.receiveShadow = true;
  group.add(leftFloor, rightFloor);

  // Dual backdrop walls (muted navy vs desaturated crimson)
  const leftWall = new THREE.Mesh(new THREE.BoxGeometry(6.5, 9, 0.3), makeToonMaterial(0x131b2e));
  leftWall.position.set(-3.25, 4.3, -3.1);
  const rightWall = new THREE.Mesh(new THREE.BoxGeometry(6.5, 9, 0.3), makeToonMaterial(0x3f1821));
  rightWall.position.set(3.25, 4.3, -3.1);
  group.add(leftWall, rightWall);

  // Subtle warm-amber divider beam down x = 0 (recessed behind actors)
  const divider = new THREE.Mesh(
    new THREE.BoxGeometry(0.08, 8.5, 0.16),
    makeGlowMaterial(0xd97706, 0.7)
  );
  divider.position.set(0, 4.0, -0.85);
  group.add(divider);

  // Animated signal wave bars ONLY on actual phone-call shots (caller_id / answering_call)
  const waveBars = [];
  if (showWaveBars) {
    for (let i = 0; i < 9; i++) {
      const bar = new THREE.Mesh(
        new THREE.BoxGeometry(0.11, 0.34, 0.11),
        makeGlowMaterial(i < 4 ? 0x38bdf8 : 0xe04f5f, 0.85)
      );
      bar.position.set(-1.04 + i * 0.26, 3.35, -0.75);
      group.add(bar);
      waveBars.push(bar);
    }
  }

  const warmLight = new THREE.PointLight(0x38bdf8, 1.4, 12, 0.7);
  warmLight.position.set(-2.2, 3.2, 1.5);
  const redLight = new THREE.PointLight(0xe04f5f, 1.5, 12, 0.7);
  redLight.position.set(2.2, 3.2, 1.5);

  return {
    group,
    background: 0x0b101b,
    fog: new THREE.Fog(0x0b101b, 12, 24),
    lights: makeStandardLighting({
      sky: 0x94a3b8,
      ground: 0x131b2e,
      hemiIntensity: 1.0,
      keyColor: 0xe2e8f0,
      keyIntensity: 1.45,
      rimColor: 0xd97706,
      rimIntensity: 0.75,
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
};

export function createMiniSet(setId, screenTexture, options = {}) {
  const builder = SET_BUILDERS[setId] || buildLivingRoomNight;
  return builder(screenTexture, options);
}
