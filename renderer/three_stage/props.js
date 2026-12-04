/**
 * Eight reusable animated low-poly 3D storytelling metaphor props matching PropId:
 *   glowing_cable | cash_stacks | ai_voice_box | red_arrow |
 *   warning_stamp | lock_icon | wifi_waves | data_packets
 *
 * Collision-safe layout invariant:
 *   - Background props (`glowing_cable`, `data_packets`, `wifi_waves`, `ai_voice_box`)
 *     stay strictly at z <= -0.55 or y >= 3.25 so they NEVER cross faces or phone text.
 *   - `cash_stacks` arc exclusively behind subjects (z <= -1.15) along upper/outer lanes,
 *     never covering a character's face or the hero phone screen.
 *   - `red_arrow` sits in the left side margin pointing horizontally toward the phone edge,
 *     never floating over center screen text.
 *   - `warning_stamp` and `lock_icon` sit compactly inside safe horizontal margins
 *     (|x| <= 1.18, y = 3.58) so they never clip screen edges or touch phone bezels.
 *   - Rainbow confetti cubes are permanently removed; `data_packets` uses clean
 *     recessed monochrome fiber-optic signal dashes along a high background track.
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
  // Recessed high background arc behind characters & desk (never slashes across chest/face)
  const curve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-2.3, 1.05, -1.18),
    new THREE.Vector3(-1.1, 3.35, -1.22),
    new THREE.Vector3(1.1, 3.35, -1.22),
    new THREE.Vector3(2.3, 1.05, -1.18),
  ]);
  const tube = new THREE.Mesh(
    new THREE.TubeGeometry(curve, 28, 0.048, 8, false),
    makeGlowMaterial(0xff2e4c, 0.85)
  );
  group.add(tube);

  const pulses = [];
  for (let i = 0; i < 4; i++) {
    const bead = new THREE.Mesh(
      new THREE.SphereGeometry(0.09, 10, 10),
      makeGlowMaterial(0xffe600, 0.95)
    );
    group.add(bead);
    pulses.push(bead);
  }

  return {
    group,
    update(t) {
      for (let i = 0; i < pulses.length; i++) {
        const u = (t * 0.72 + i / pulses.length) % 1;
        pulses[i].position.copy(curve.getPointAt(u));
      }
    },
    dispose() {},
  };
}

function buildCashStacks() {
  const group = new THREE.Group();
  const stacks = [];
  // Two clean background peripheral fountain lanes (left & right flanks, behind actors/phone)
  for (let i = 0; i < 8; i++) {
    const billGroup = new THREE.Group();
    const bill = makeOutlinedBox(0.46, 0.11, 0.22, 0x16a34a, { outlineOpacity: 0.3 });
    const band = new THREE.Mesh(
      new THREE.BoxGeometry(0.11, 0.125, 0.24),
      makeToonMaterial(0xfacc15, { emissive: 0xfacc15, emissiveIntensity: 0.2 })
    );
    billGroup.add(bill, band);
    group.add(billGroup);
    stacks.push({
      mesh: billGroup,
      seed: i * 1.17,
      side: i % 2 === 0 ? -1 : 1,
      highArc: i >= 4,
    });
  }

  return {
    group,
    update(t) {
      for (let i = 0; i < stacks.length; i++) {
        const s = stacks[i];
        const u = (t * 0.52 + (i % 4) / 4) % 1;
        // Keep bills strictly behind subjects (z = -1.35..-1.65) and clear of center face/phone box
        const x = s.highArc
          ? -1.85 + u * 3.7
          : s.side * (1.28 + Math.sin(u * Math.PI) * 0.65);
        const y = s.highArc
          ? 3.45 + Math.sin(u * Math.PI) * 0.65
          : 0.55 + u * 3.15;
        const z = -1.35 - (i % 2) * 0.25;
        s.mesh.position.set(x, y, z);
        s.mesh.rotation.set(t * 2.2 + s.seed, t * 2.8, Math.sin(t * 3 + s.seed) * 0.5);
      }
    },
    dispose() {},
  };
}

function buildAiVoiceBox() {
  const group = new THREE.Group();
  // Positioned cleanly above characters/shoulders so it never occludes faces
  group.position.set(0.0, 3.42, -0.55);
  group.scale.setScalar(0.76);

  const chassis = new THREE.Mesh(
    createBeveledBoxGeometry(1.48, 0.72, 0.36, 0.08, 0.03),
    makeToonMaterial(0x111827)
  );
  group.add(chassis);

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
    new THREE.PlaneGeometry(1.3, 0.42),
    new THREE.MeshBasicMaterial({ map: labelTex, toneMapped: false })
  );
  label.position.set(0, 0.04, 0.19);
  group.add(label);

  const bars = [];
  for (let i = 0; i < 7; i++) {
    const bar = new THREE.Mesh(
      new THREE.BoxGeometry(0.11, 0.24, 0.08),
      makeGlowMaterial(i % 2 === 0 ? 0x00e5ff : 0xff2e4c)
    );
    bar.position.set(-0.54 + i * 0.18, 0.48, 0);
    group.add(bar);
    bars.push(bar);
  }

  return {
    group,
    update(t) {
      group.position.y = 3.42 + Math.sin(t * 3.6) * 0.06;
      group.rotation.y = Math.sin(t * 1.8) * 0.1;
      for (let i = 0; i < bars.length; i++) {
        const sy = 0.35 + Math.abs(Math.sin(t * 12 + i * 0.9)) * 1.3;
        bars[i].scale.y = sy;
        bars[i].position.y = 0.38 + sy * 0.12;
      }
    },
    dispose() {
      labelTex.dispose();
    },
  };
}

function buildRedArrow() {
  // Side-margin horizontal pointer pointing RIGHT toward the phone bezel — never covers screen text!
  const group = new THREE.Group();
  group.position.set(-1.38, 2.75, -0.05);
  group.scale.setScalar(0.62);

  const arrowMat = makeGlowMaterial(0xff2e4c, 0.98);
  const rimMat = makeGlowMaterial(0xffe600, 0.95);

  const shaft = new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.22, 0.14), arrowMat);
  shaft.position.x = -0.24;
  const tip = new THREE.Mesh(new THREE.ConeGeometry(0.32, 0.48, 4), arrowMat);
  tip.rotation.z = -Math.PI / 2;
  tip.rotation.x = Math.PI / 4;
  tip.position.x = 0.24;
  const collar = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.3, 0.18), rimMat);
  collar.position.x = 0.0;
  group.add(shaft, tip, collar);

  return {
    group,
    update(t) {
      // Gentle horizontal nudge toward edge of phone (stays strictly <= -1.28, outside phone bezel -0.97)
      group.position.x = -1.36 + Math.sin(t * 8.5) * 0.08;
    },
    dispose() {},
  };
}

function buildWarningStamp() {
  // Compact upper-right badge strictly inside viewport margin (never clips right screen edge or phone bezel)
  const group = new THREE.Group();
  group.position.set(1.06, 3.86, -0.45);
  group.scale.setScalar(0.56);

  const tri = new THREE.Mesh(
    new THREE.ConeGeometry(0.54, 0.82, 3),
    makeGlowMaterial(0xffe600, 0.95)
  );
  tri.rotation.y = Math.PI / 6;
  const border = new THREE.Mesh(
    new THREE.ConeGeometry(0.62, 0.9, 3),
    makeGlowMaterial(0xff2e4c, 0.92)
  );
  border.rotation.y = Math.PI / 6;
  border.position.z = -0.05;
  const bar = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.32, 0.16), makeToonMaterial(0x0b0f1a));
  bar.position.set(0, 0.04, 0.24);
  const dot = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.11, 0.16), makeToonMaterial(0x0b0f1a));
  dot.position.set(0, -0.22, 0.24);
  group.add(border, tri, bar, dot);

  return {
    group,
    update(t) {
      const pulse = 0.56 * (1.0 + Math.sin(t * 9.0) * 0.08);
      group.scale.setScalar(pulse);
      group.rotation.z = Math.sin(t * 4.5) * 0.09;
    },
    dispose() {},
  };
}

function buildLockIcon() {
  // Compact upper-left offset padlock (clears both phone top-left edge and character heads)
  const group = new THREE.Group();
  group.position.set(-1.12, 3.82, -0.5);
  group.scale.setScalar(0.58);

  const body = new THREE.Mesh(
    createBeveledBoxGeometry(0.76, 0.64, 0.26, 0.08, 0.03),
    makeToonMaterial(0x10b981, { emissive: 0x059669, emissiveIntensity: 0.25 })
  );
  const keyhole = new THREE.Mesh(
    new THREE.BoxGeometry(0.12, 0.24, 0.06),
    makeToonMaterial(0x0b0f1a)
  );
  keyhole.position.z = 0.135;
  const shackle = new THREE.Mesh(
    new THREE.TorusGeometry(0.24, 0.07, 8, 16, Math.PI),
    makeToonMaterial(0xe2e8f0)
  );
  shackle.position.y = 0.32;
  group.add(body, keyhole, shackle);

  return {
    group,
    update(t) {
      group.position.y = 3.82 + Math.sin(t * 3.8) * 0.06;
      group.rotation.y = Math.sin(t * 2.0) * 0.24;
    },
    dispose() {},
  };
}

function buildWifiWaves() {
  const group = new THREE.Group();
  // Cleanly recessed high background arc behind characters
  group.position.set(0, 3.45, -0.75);
  group.scale.setScalar(0.78);

  const arcs = [];
  for (let i = 0; i < 3; i++) {
    const arc = new THREE.Mesh(
      new THREE.TorusGeometry(0.42 + i * 0.3, 0.055, 8, 22, Math.PI * 0.65),
      makeGlowMaterial(i === 2 ? 0xff2e4c : 0x00e5ff, 0.82)
    );
    arc.rotation.z = Math.PI * 0.175;
    group.add(arc);
    arcs.push(arc);
  }
  const core = new THREE.Mesh(new THREE.SphereGeometry(0.09, 10, 10), makeGlowMaterial(0xffe600));
  group.add(core);

  return {
    group,
    update(t) {
      for (let i = 0; i < arcs.length; i++) {
        const wave = 0.9 + 0.14 * Math.sin(t * 7.5 - i * 1.1);
        arcs[i].scale.setScalar(wave);
      }
    },
    dispose() {},
  };
}

function buildDataPackets() {
  // Subtle recessed background fiber-optic signal dashes (NO rainbow confetti cubes!)
  const group = new THREE.Group();
  const rail = new THREE.Mesh(
    new THREE.BoxGeometry(5.4, 0.03, 0.03),
    makeGlowMaterial(0x00e5ff, 0.3)
  );
  rail.position.set(0, 3.68, -1.45);
  group.add(rail);

  const dashes = [];
  for (let i = 0; i < 6; i++) {
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(0.32, 0.055, 0.055),
      makeGlowMaterial(i % 3 === 0 ? 0xff2e4c : 0x00e5ff, 0.72)
    );
    group.add(mesh);
    dashes.push({ mesh, i, lane: i % 2 === 0 ? 3.68 : 3.48 });
  }

  return {
    group,
    update(t) {
      for (const { mesh, i, lane } of dashes) {
        const u = (t * 0.7 + i / dashes.length) % 1;
        mesh.position.set(-2.5 + u * 5.0, lane, -1.45);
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
