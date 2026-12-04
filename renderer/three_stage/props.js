/**
 * Eight reusable animated low-poly 3D storytelling metaphor props matching PropId:
 *   glowing_cable | cash_stacks | ai_voice_box | red_arrow |
 *   warning_stamp | lock_icon | wifi_waves | data_packets
 */

import * as THREE from "/vendor/three/three.module.js";
import {
  FONT_STACK,
  createBeveledBoxGeometry,
  drawRoundedRect,
  makeGlowMaterial,
  makeOutlinedBox,
  makeToonMaterial,
} from "./materials.js";

function buildGlowingCable() {
  const group = new THREE.Group();
  const curve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-1.85, 1.35, 0.35),
    new THREE.Vector3(-0.75, 2.35, 0.72),
    new THREE.Vector3(0.75, 0.95, 0.78),
    new THREE.Vector3(1.85, 1.45, 0.35),
  ]);
  const tube = new THREE.Mesh(
    new THREE.TubeGeometry(curve, 28, 0.06, 8, false),
    makeGlowMaterial(0xff2e4c, 0.95)
  );
  group.add(tube);

  const pulses = [];
  for (let i = 0; i < 4; i++) {
    const bead = new THREE.Mesh(
      new THREE.SphereGeometry(0.12, 10, 10),
      makeGlowMaterial(0xffe600, 1.0)
    );
    group.add(bead);
    pulses.push(bead);
  }

  return {
    group,
    update(t) {
      for (let i = 0; i < pulses.length; i++) {
        const u = (t * 0.75 + i / pulses.length) % 1;
        pulses[i].position.copy(curve.getPointAt(u));
      }
    },
    dispose() {},
  };
}

function buildCashStacks() {
  const group = new THREE.Group();
  const stacks = [];
  for (let i = 0; i < 9; i++) {
    const billGroup = new THREE.Group();
    const bill = makeOutlinedBox(0.56, 0.14, 0.28, 0x16a34a, { outlineOpacity: 0.35 });
    const band = new THREE.Mesh(
      new THREE.BoxGeometry(0.14, 0.155, 0.3),
      makeToonMaterial(0xfacc15, { emissive: 0xfacc15, emissiveIntensity: 0.2 })
    );
    billGroup.add(bill, band);
    group.add(billGroup);
    stacks.push({
      mesh: billGroup,
      seed: i * 1.13,
      laneY: 1.4 + (i % 3) * 0.62,
      laneZ: 0.4 + ((i % 2) - 0.5) * 0.55,
    });
  }

  return {
    group,
    update(t) {
      for (let i = 0; i < stacks.length; i++) {
        const s = stacks[i];
        const u = (t * 0.62 + i / stacks.length) % 1;
        s.mesh.position.set(
          -2.1 + u * 4.2,
          s.laneY + Math.sin(u * Math.PI) * 1.15 + Math.sin(t * 5 + s.seed) * 0.08,
          s.laneZ
        );
        s.mesh.rotation.set(t * 2.8 + s.seed, t * 3.4, Math.sin(t * 4 + s.seed) * 0.6);
      }
    },
    dispose() {},
  };
}

function buildAiVoiceBox() {
  const group = new THREE.Group();
  group.position.set(0.0, 2.55, 0.55);

  const chassis = new THREE.Mesh(
    createBeveledBoxGeometry(1.5, 0.78, 0.42, 0.09, 0.03),
    makeToonMaterial(0x111827)
  );
  group.add(chassis);

  // Canvas label plate: "AI VOICE CLONER"
  const canvas = document.createElement("canvas");
  canvas.width = 384;
  canvas.height = 128;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#090D16";
  ctx.fillRect(0, 0, 384, 128);
  ctx.strokeStyle = "#00E5FF";
  ctx.lineWidth = 6;
  drawRoundedRect(ctx, 6, 6, 372, 116, 14);
  ctx.stroke();
  ctx.fillStyle = "#FF2E4C";
  ctx.font = `800 34px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("AI VOICE BOX", 192, 54);
  ctx.fillStyle = "#FFE600";
  ctx.font = `700 22px ${FONT_STACK}`;
  ctx.fillText("CLONING ACTIVE", 192, 92);
  const labelTex = new THREE.CanvasTexture(canvas);
  labelTex.colorSpace = THREE.SRGBColorSpace;
  const label = new THREE.Mesh(
    new THREE.PlaneGeometry(1.32, 0.44),
    new THREE.MeshBasicMaterial({ map: labelTex, toneMapped: false })
  );
  label.position.set(0, 0.08, 0.218);
  group.add(label);

  // Animated glowing equalizer bars along top
  const bars = [];
  for (let i = 0; i < 7; i++) {
    const bar = new THREE.Mesh(
      new THREE.BoxGeometry(0.11, 0.28, 0.08),
      makeGlowMaterial(i % 2 === 0 ? 0x00e5ff : 0xff2e4c)
    );
    bar.position.set(-0.54 + i * 0.18, 0.52, 0);
    group.add(bar);
    bars.push(bar);
  }

  return {
    group,
    update(t) {
      group.position.y = 2.6 + Math.sin(t * 3.8) * 0.09;
      group.rotation.y = Math.sin(t * 2.1) * 0.14;
      for (let i = 0; i < bars.length; i++) {
        const sy = 0.35 + Math.abs(Math.sin(t * 12 + i * 0.9)) * 1.45;
        bars[i].scale.y = sy;
        bars[i].position.y = 0.41 + sy * 0.14;
      }
    },
    dispose() {
      labelTex.dispose();
    },
  };
}

function buildRedArrow() {
  const group = new THREE.Group();
  group.position.set(0.0, 3.35, 0.6);

  const arrowMat = makeGlowMaterial(0xff2e4c, 1.0);
  const rimMat = makeGlowMaterial(0xffe600, 1.0);

  const shaft = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.62, 0.18), arrowMat);
  shaft.position.y = 0.28;
  const tip = new THREE.Mesh(new THREE.ConeGeometry(0.36, 0.52, 4), arrowMat);
  tip.rotation.z = Math.PI;
  tip.rotation.y = Math.PI / 4;
  tip.position.y = -0.22;
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.45, 0.04, 6, 16), rimMat);
  ring.rotation.x = Math.PI / 2;
  ring.position.y = -0.34;
  group.add(shaft, tip, ring);

  return {
    group,
    update(t) {
      group.position.y = 3.25 + Math.sin(t * 9.0) * 0.18;
      group.rotation.y = t * 2.2;
      const sc = 0.92 + Math.sin(t * 9.0) * 0.1;
      ring.scale.setScalar(sc);
    },
    dispose() {},
  };
}

function buildWarningStamp() {
  const group = new THREE.Group();
  group.position.set(1.25, 3.05, 0.65);

  const tri = new THREE.Mesh(
    new THREE.ConeGeometry(0.56, 0.86, 3),
    makeGlowMaterial(0xffe600, 0.96)
  );
  tri.rotation.y = Math.PI / 6;
  const border = new THREE.Mesh(
    new THREE.ConeGeometry(0.64, 0.94, 3),
    makeGlowMaterial(0xff2e4c, 0.92)
  );
  border.rotation.y = Math.PI / 6;
  border.position.z = -0.05;
  const bar = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.34, 0.16), makeToonMaterial(0x0b0f1a));
  bar.position.set(0, 0.04, 0.24);
  const dot = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.11, 0.16), makeToonMaterial(0x0b0f1a));
  dot.position.set(0, -0.24, 0.24);
  group.add(border, tri, bar, dot);

  return {
    group,
    update(t) {
      const pulse = 1.0 + Math.sin(t * 10.0) * 0.12;
      group.scale.setScalar(pulse);
      group.rotation.z = Math.sin(t * 5.0) * 0.14;
      group.rotation.y = Math.sin(t * 2.8) * 0.32;
    },
    dispose() {},
  };
}

function buildLockIcon() {
  const group = new THREE.Group();
  group.position.set(-1.15, 2.95, 0.65);

  const body = new THREE.Mesh(
    createBeveledBoxGeometry(0.76, 0.64, 0.28, 0.08, 0.03),
    makeToonMaterial(0xfacc15, { emissive: 0xf59e0b, emissiveIntensity: 0.25 })
  );
  const keyhole = new THREE.Mesh(
    new THREE.BoxGeometry(0.12, 0.24, 0.06),
    makeToonMaterial(0x0b0f1a)
  );
  keyhole.position.z = 0.14;
  const shackle = new THREE.Mesh(
    new THREE.TorusGeometry(0.24, 0.07, 8, 16, Math.PI),
    makeToonMaterial(0xe2e8f0)
  );
  shackle.position.y = 0.32;
  group.add(body, keyhole, shackle);

  return {
    group,
    update(t) {
      group.position.y = 2.95 + Math.sin(t * 4.2) * 0.1;
      group.rotation.y = Math.sin(t * 2.4) * 0.38;
      // Subtle shackle rattle
      shackle.position.y = 0.32 + Math.max(0, Math.sin(t * 7.5)) * 0.12;
    },
    dispose() {},
  };
}

function buildWifiWaves() {
  const group = new THREE.Group();
  group.position.set(0, 2.95, 0.25);

  const arcs = [];
  for (let i = 0; i < 3; i++) {
    const arc = new THREE.Mesh(
      new THREE.TorusGeometry(0.45 + i * 0.34, 0.065, 8, 22, Math.PI * 0.65),
      makeGlowMaterial(i === 2 ? 0xff2e4c : 0x00e5ff, 0.92)
    );
    arc.rotation.z = Math.PI * 0.175;
    group.add(arc);
    arcs.push(arc);
  }
  const core = new THREE.Mesh(new THREE.SphereGeometry(0.11, 10, 10), makeGlowMaterial(0xffe600));
  group.add(core);

  return {
    group,
    update(t) {
      for (let i = 0; i < arcs.length; i++) {
        const wave = 0.88 + 0.18 * Math.sin(t * 8.0 - i * 1.1);
        arcs[i].scale.setScalar(wave);
      }
      group.position.y = 2.9 + Math.sin(t * 3.0) * 0.08;
    },
    dispose() {},
  };
}

function buildDataPackets() {
  const group = new THREE.Group();
  const cubes = [];
  const palette = [0x00e5ff, 0xff2e4c, 0xffe600, 0xa855f7];
  for (let i = 0; i < 12; i++) {
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(0.19, 0.19, 0.19),
      makeGlowMaterial(palette[i % palette.length], 0.95)
    );
    group.add(mesh);
    cubes.push({ mesh, i });
  }

  return {
    group,
    update(t) {
      for (const { mesh, i } of cubes) {
        const u = (t * 0.85 + i / cubes.length) % 1;
        const x = -2.2 + u * 4.4;
        const y = 1.9 + Math.sin(u * Math.PI * 2 + i * 0.5) * 0.55;
        const z = 0.55 + Math.cos(u * Math.PI * 2 + i) * 0.35;
        mesh.position.set(x, y, z);
        mesh.rotation.set(t * 4 + i, t * 3 + i, 0);
      }
    },
    dispose() {},
  };
}

const PROP_FACTORIES = {
  glowing_cable: buildGlowingCable,
  cash_stacks: buildCashStacks,
  ai_voice_box: buildAiVoiceBox,
  red_arrow: buildRedArrow,
  warning_stamp: buildWarningStamp,
  lock_icon: buildLockIcon,
  wifi_waves: buildWifiWaves,
  data_packets: buildDataPackets,
};

export function createPropInstance(propId) {
  const factory = PROP_FACTORIES[propId];
  if (!factory) {
    return null;
  }
  return factory();
}
