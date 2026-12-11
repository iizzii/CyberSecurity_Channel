/**
 * Articulated Roblox-inspired blocky humanoid character rig.
 *
 * - 5 modular roles: victim | scammer | authority | bystander | host
 * - 6 accessories: none | hoodie | glasses | cap | badge | headset
 * - Procedural 512x512 2D Canvas face textures:
 *     calm | shocked | smug | panicked | suspicious | evil_grin
 *     + the locked host's presenter states: alert | explaining | warning | confident
 *   with deterministic periodic blinking and stylized blocky speech-mouth bounce
 *   (NEVER uncanny realistic human teeth).
 * - 11 deterministic animations driven purely by localT = t - shotStart:
 *     idle | typing | staring_at_phone | answering_call | panic_wave |
 *     cash_flying | running | pointing | door_kick | smug_nod | presenting
 * - Brand registry outfits (cast.js): HOST_WHITE_INVESTIGATOR (white suit, red tie, tie bar, pocket
 *   square, clear glasses) and the four black & red ATTACKER_POOL archetypes with signature props.
 */

import * as THREE from "/vendor/three/three.module.js";
import {
  clamp,
  createBeveledBoxGeometry,
  drawRoundedRect,
  makeGlowMaterial,
  makeOutlinedBox,
  makeToonMaterial,
} from "./materials.js";

export const SLOT_X = {
  left: -1.02,
  center: 0.0,
  right: 1.02,
};

const ROLE_PRESETS = {
  victim: {
    headHex: "#FFD166",
    headColor: 0xffd166,
    torsoColor: 0x2563eb,
    stripeColor: 0x38bdf8,
    legColor: 0x1e293b,
    shoeColor: 0xe2e8f0,
    defaultAccessory: "glasses",
  },
  scammer: {
    headHex: "#D9A066",
    headColor: 0xd9a066,
    torsoColor: 0x111318,
    stripeColor: 0xff0033,
    legColor: 0x0c0d11,
    shoeColor: 0x111318,
    defaultAccessory: "hoodie",
  },
  authority: {
    headHex: "#FCD34D",
    headColor: 0xfcd34d,
    torsoColor: 0x1e3a8a,
    stripeColor: 0xfacc15,
    legColor: 0x172554,
    shoeColor: 0x090d16,
    defaultAccessory: "badge",
  },
  bystander: {
    headHex: "#FDBA74",
    headColor: 0xfdba74,
    torsoColor: 0x0d9488,
    stripeColor: 0xfde047,
    legColor: 0x334155,
    shoeColor: 0xf8fafc,
    defaultAccessory: "cap",
  },
  // Locked channel host / narrator (cast.js HOST_WHITE_INVESTIGATOR supplies the full white-suit look).
  host: {
    headHex: "#E3A77B",
    headColor: 0xe3a77b,
    torsoColor: 0xf5f7fa,
    stripeColor: 0xf5f7fa,
    legColor: 0xf5f7fa,
    shoeColor: 0xdde2ea,
    defaultAccessory: "none",
  },
};

const CRIMSON = 0xff0033;
const ATTACKER_BLACK = 0x111318;
// Matte-black attacker gear gets a small emissive lift + lighter edge lines so it reads as charcoal
// cloth (reference B) instead of a black void on the dark, crimson-lit attacker sets.
const VILLAIN_LIFT = Object.freeze({ emissive: 0x3a3f4d, emissiveIntensity: 0.45 });
const VILLAIN_EDGE = Object.freeze({ outlineColor: 0x596075, outlineOpacity: 0.7 });

// Presenter states fall back to the classic expressions for every non-host character.
const FACE_ALIAS = {
  alert: "suspicious",
  explaining: "calm",
  warning: "suspicious",
  confident: "smug",
};

const HOST_FACE = {
  calm: { tilt: 0.0, lift: 0, eyeH: 62, pupil: [4, 2], mouth: "smile" },
  explaining: { tilt: -0.05, lift: 8, eyeH: 66, pupil: [10, 0], mouth: "talk" },
  alert: { tilt: -0.1, lift: 18, eyeH: 78, pupil: [8, -2], mouth: "open" },
  warning: { tilt: 0.26, lift: -2, eyeH: 60, pupil: [9, 4], mouth: "talk" },
  confident: { tilt: 0.12, lift: 4, eyeH: 56, pupil: [6, 4], mouth: "grin" },
  shocked: { tilt: -0.14, lift: 22, eyeH: 84, pupil: [0, 0], mouth: "open" },
  panicked: { tilt: -0.16, lift: 22, eyeH: 84, pupil: [0, 0], mouth: "open" },
  suspicious: { tilt: 0.2, lift: -4, eyeH: 44, pupil: [12, 2], mouth: "flat" },
  smug: { tilt: 0.12, lift: 4, eyeH: 54, pupil: [6, 4], mouth: "grin" },
  evil_grin: { tilt: 0.12, lift: 4, eyeH: 54, pupil: [6, 4], mouth: "grin" },
};

/**
 * Host face (reference A): white eye blocks with dark pupils framed by clear glasses, thick dark
 * angled brows ABOVE the frames, and an animated talking mouth. Eyes sit at x = 151 / 361 so they
 * line up with the 3D glasses frames (lens centres at +/-0.14 head units).
 */
function drawHostFace(ctx, face, headHex, blinkClosed, mouthOpen) {
  const s = 512;
  const p = HOST_FACE[face] || HOST_FACE.explaining;
  ctx.fillStyle = headHex;
  ctx.fillRect(0, 0, s, s);
  const eyeY = 226;
  const eyes = [
    [151, 1],
    [361, -1],
  ];
  const open = clamp(mouthOpen, 0, 1);

  for (const [ex] of eyes) {
    if (blinkClosed && p.eyeH < 80) {
      ctx.strokeStyle = "#1B120E";
      ctx.lineWidth = 12;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(ex - 36, eyeY + 4);
      ctx.lineTo(ex + 36, eyeY + 4);
      ctx.stroke();
      continue;
    }
    ctx.fillStyle = "#FFFFFF";
    ctx.strokeStyle = "#1B120E";
    ctx.lineWidth = 6;
    drawRoundedRect(ctx, ex - 40, eyeY - p.eyeH / 2, 80, p.eyeH, 10);
    ctx.fill();
    ctx.stroke();
    const pw = 34;
    const ph = Math.min(38, p.eyeH - 14);
    ctx.fillStyle = "#14100D";
    drawRoundedRect(ctx, ex - pw / 2 + p.pupil[0], eyeY - ph / 2 + p.pupil[1], pw, ph, 7);
    ctx.fill();
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(ex - pw / 2 + p.pupil[0] + 6, eyeY - ph / 2 + p.pupil[1] + 5, 9, 9);
  }

  // Brows: thick dark bars above the glasses frame; positive tilt lowers the inner ends.
  ctx.fillStyle = "#2A1D17";
  for (const [ex, dir] of eyes) {
    ctx.save();
    ctx.translate(ex, 120 - p.lift);
    ctx.rotate(dir * p.tilt);
    drawRoundedRect(ctx, -50, -11, 100, 22, 7);
    ctx.fill();
    ctx.restore();
  }

  // Mouth
  const mx = 256;
  const my = 372;
  if (p.mouth === "flat") {
    ctx.strokeStyle = "#3A1512";
    ctx.lineWidth = 16;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(mx - 62, my + 4);
    ctx.lineTo(mx + 62, my - 4);
    ctx.stroke();
  } else if (p.mouth === "smile" && open < 0.3) {
    ctx.strokeStyle = "#3A1512";
    ctx.lineWidth = 16;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(mx - 70, my - 8);
    ctx.quadraticCurveTo(mx, my + 40, mx + 70, my - 8);
    ctx.stroke();
  } else {
    const base = p.mouth === "open" ? 62 : p.mouth === "grin" ? 40 : 34;
    const w = p.mouth === "grin" ? 164 : p.mouth === "open" ? 112 : 136;
    const h = base + open * (p.mouth === "open" ? 34 : 46);
    const top = my - h * 0.42;
    ctx.fillStyle = "#3A1512";
    drawRoundedRect(ctx, mx - w / 2, top, w, h, Math.min(22, h / 2));
    ctx.fill();
    // Stylized block tongue + a single flat upper-teeth strip (never realistic teeth)
    ctx.save();
    drawRoundedRect(ctx, mx - w / 2, top, w, h, Math.min(22, h / 2));
    ctx.clip();
    ctx.fillStyle = "#E26A72";
    drawRoundedRect(ctx, mx - w * 0.3, top + h * 0.58, w * 0.6, h * 0.6, 14);
    ctx.fill();
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(mx - w / 2, top, w, Math.min(13, h * 0.26));
    ctx.restore();
  }
}

function drawFaceCanvas(ctx, face, headHex, blinkClosed, mouthOpen, role = "victim", faceStyle = "classic") {
  if (faceStyle === "host") {
    drawHostFace(ctx, face, headHex, blinkClosed, mouthOpen);
    return;
  }
  face = FACE_ALIAS[face] || face;
  const s = 512;
  const isScammer = role === "scammer";
  const effectiveFace = isScammer && face === "calm" ? "smug" : face;
  ctx.fillStyle = headHex;
  ctx.fillRect(0, 0, s, s);

  // Subtle stylized cheek blocks ONLY for friendly calm non-villain characters (never smug or scammer!)
  if (effectiveFace === "calm" && !isScammer) {
    ctx.fillStyle = "rgba(255, 110, 120, 0.16)";
    drawRoundedRect(ctx, 56, 286, 78, 42, 16);
    ctx.fill();
    drawRoundedRect(ctx, s - 134, 286, 78, 42, 16);
    ctx.fill();
  }

  const eyeY = 226;
  const leftX = 166;
  const rightX = 346;

  // --- EYES ---
  if (blinkClosed && effectiveFace !== "shocked" && effectiveFace !== "panicked") {
    ctx.strokeStyle = "#0B0F1A";
    ctx.lineWidth = 18;
    ctx.lineCap = "round";
    for (const ex of [leftX, rightX]) {
      ctx.beginPath();
      ctx.moveTo(ex - 42, eyeY);
      ctx.lineTo(ex + 42, eyeY);
      ctx.stroke();
    }
  } else if (effectiveFace === "shocked" || effectiveFace === "panicked") {
    const jitter = effectiveFace === "panicked" ? 4 : 0;
    for (const ex of [leftX, rightX]) {
      ctx.fillStyle = "#FFFFFF";
      ctx.strokeStyle = "#0B0F1A";
      ctx.lineWidth = 12;
      ctx.beginPath();
      ctx.arc(ex, eyeY, effectiveFace === "panicked" ? 56 : 52, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#0B0F1A";
      ctx.beginPath();
      ctx.arc(ex + jitter, eyeY, effectiveFace === "panicked" ? 16 : 20, 0, Math.PI * 2);
      ctx.fill();
    }
  } else if (effectiveFace === "evil_grin") {
    for (const [ex, dir] of [
      [leftX, 1],
      [rightX, -1],
    ]) {
      ctx.save();
      ctx.translate(ex, eyeY);
      ctx.rotate(dir * 0.16);
      ctx.fillStyle = "#0B0F1A";
      drawRoundedRect(ctx, -44, -22, 88, 44, 14);
      ctx.fill();
      ctx.fillStyle = "#FF0033";
      ctx.beginPath();
      ctx.arc(dir * 8, 2, 14, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#FFD0D8";
      ctx.beginPath();
      ctx.arc(dir * 12, -2, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  } else if (effectiveFace === "suspicious") {
    for (const ex of [leftX, rightX]) {
      ctx.fillStyle = "#FFFFFF";
      ctx.strokeStyle = "#0B0F1A";
      ctx.lineWidth = 10;
      drawRoundedRect(ctx, ex - 44, eyeY - 14, 88, 30, 10);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#0B0F1A";
      ctx.beginPath();
      ctx.arc(ex + 18, eyeY + 1, 12, 0, Math.PI * 2);
      ctx.fill();
    }
  } else if (effectiveFace === "smug") {
    for (const [ex, dir] of [
      [leftX, 1],
      [rightX, -1],
    ]) {
      ctx.save();
      ctx.translate(ex, eyeY);
      ctx.rotate(isScammer ? dir * 0.12 : 0);
      ctx.fillStyle = "#0B0F1A";
      drawRoundedRect(ctx, -40, -16, 80, 38, 14);
      ctx.fill();
      // Sharp half-lid mask
      ctx.fillStyle = headHex;
      ctx.fillRect(-46, -26, 92, 18);
      if (isScammer) {
        // Keep hacker eyes consistently menacing crimson instead of soft cute shine
        ctx.fillStyle = "#FF0033";
        ctx.beginPath();
        ctx.arc(dir * 8, 4, 11, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#FFD0D8";
        ctx.beginPath();
        ctx.arc(dir * 10, 1, 4, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.fillStyle = "#FFFFFF";
        ctx.beginPath();
        ctx.arc(12, 4, 7, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
  } else {
    // calm
    for (const ex of [leftX, rightX]) {
      ctx.fillStyle = "#0B0F1A";
      drawRoundedRect(ctx, ex - 28, eyeY - 38, 56, 76, 26);
      ctx.fill();
      ctx.fillStyle = "#FFFFFF";
      ctx.beginPath();
      ctx.arc(ex + 10, eyeY - 16, 11, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  // --- EYEBROWS ---
  ctx.strokeStyle = "#0B0F1A";
  ctx.lineWidth = 20;
  ctx.lineCap = "round";
  if (effectiveFace === "shocked") {
    ctx.beginPath();
    ctx.arc(leftX, eyeY - 40, 56, Math.PI * 1.15, Math.PI * 1.85);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(rightX, eyeY - 40, 56, Math.PI * 1.15, Math.PI * 1.85);
    ctx.stroke();
  } else if (effectiveFace === "panicked") {
    ctx.beginPath();
    ctx.moveTo(leftX - 50, eyeY - 56);
    ctx.lineTo(leftX + 44, eyeY - 94);
    ctx.moveTo(rightX - 44, eyeY - 94);
    ctx.lineTo(rightX + 50, eyeY - 56);
    ctx.stroke();
  } else if (effectiveFace === "evil_grin") {
    ctx.strokeStyle = "#111827";
    ctx.lineWidth = 24;
    ctx.beginPath();
    ctx.moveTo(leftX - 54, eyeY - 76);
    ctx.lineTo(leftX + 48, eyeY - 36);
    ctx.moveTo(rightX - 48, eyeY - 36);
    ctx.lineTo(rightX + 54, eyeY - 76);
    ctx.stroke();
  } else if (effectiveFace === "suspicious") {
    ctx.beginPath();
    ctx.moveTo(leftX - 48, eyeY - 40);
    ctx.lineTo(leftX + 46, eyeY - 32);
    ctx.moveTo(rightX - 46, eyeY - 46);
    ctx.lineTo(rightX + 48, eyeY - 58);
    ctx.stroke();
  } else if (effectiveFace === "smug") {
    ctx.lineWidth = isScammer ? 24 : 20;
    ctx.beginPath();
    if (isScammer) {
      // Sharp scheming villain brows
      ctx.moveTo(leftX - 52, eyeY - 66);
      ctx.lineTo(leftX + 46, eyeY - 34);
      ctx.moveTo(rightX - 46, eyeY - 36);
      ctx.lineTo(rightX + 52, eyeY - 68);
    } else {
      ctx.moveTo(leftX - 42, eyeY - 44);
      ctx.lineTo(leftX + 42, eyeY - 40);
      ctx.moveTo(rightX - 40, eyeY - 52);
      ctx.quadraticCurveTo(rightX, eyeY - 78, rightX + 44, eyeY - 48);
    }
    ctx.stroke();
  } else {
    ctx.lineWidth = 16;
    ctx.beginPath();
    ctx.moveTo(leftX - 38, eyeY - 64);
    ctx.lineTo(leftX + 38, eyeY - 64);
    ctx.moveTo(rightX - 38, eyeY - 64);
    ctx.lineTo(rightX + 38, eyeY - 64);
    ctx.stroke();
  }

  // --- SWEAT DROPS (shocked / panicked) ---
  if (effectiveFace === "shocked" || effectiveFace === "panicked") {
    const drawDrop = (dx, dy, scale) => {
      ctx.fillStyle = "#38BDF8";
      ctx.strokeStyle = "#0369A1";
      ctx.lineWidth = 6;
      ctx.beginPath();
      ctx.moveTo(dx, dy - 36 * scale);
      ctx.quadraticCurveTo(dx + 28 * scale, dy + 10 * scale, dx, dy + 28 * scale);
      ctx.quadraticCurveTo(dx - 28 * scale, dy + 10 * scale, dx, dy - 36 * scale);
      ctx.fill();
      ctx.stroke();
    };
    drawDrop(442, 146, 1.0);
    if (effectiveFace === "panicked") {
      drawDrop(72, 168, 0.8);
    }
  }

  // --- STYLIZED BLOCKY MOUTH (simple expressive vector, speech-energy bounce) ---
  const mouthY = 362;
  const openH = clamp(mouthOpen, 0, 1);
  ctx.fillStyle = "#0B0F1A";
  ctx.strokeStyle = "#0B0F1A";
  ctx.lineWidth = 18;
  ctx.lineCap = "round";

  if (effectiveFace === "shocked") {
    const h = 64 + openH * 36;
    drawRoundedRect(ctx, 256 - 46, mouthY - h / 2, 92, h, 36);
    ctx.fill();
  } else if (effectiveFace === "panicked") {
    const h = 48 + openH * 38;
    drawRoundedRect(ctx, 256 - 78, mouthY - h / 2, 156, h, 22);
    ctx.fill();
    // Stylized simple coral tongue block
    ctx.fillStyle = "#FB7185";
    drawRoundedRect(ctx, 256 - 40, mouthY + h * 0.08, 80, h * 0.34, 12);
    ctx.fill();
  } else if (effectiveFace === "evil_grin") {
    const h = 38 + openH * 28;
    ctx.beginPath();
    ctx.moveTo(148, mouthY - 12);
    ctx.quadraticCurveTo(256, mouthY + 46 + h, 364, mouthY - 12);
    ctx.quadraticCurveTo(256, mouthY + 12, 148, mouthY - 12);
    ctx.closePath();
    ctx.fillStyle = "#0B0F1A";
    ctx.fill();
    ctx.strokeStyle = "#FF0033";
    ctx.lineWidth = 7;
    ctx.stroke();
  } else if (effectiveFace === "smug") {
    if (isScammer) {
      // Cold crooked villain smirk (matches evil_grin continuity)
      const h = 16 + openH * 22;
      ctx.beginPath();
      ctx.moveTo(174, mouthY + 8);
      ctx.quadraticCurveTo(268, mouthY + 26 + h, 348, mouthY - 22);
      ctx.quadraticCurveTo(264, mouthY + 4, 174, mouthY + 8);
      ctx.closePath();
      ctx.fillStyle = "#0B0F1A";
      ctx.fill();
      ctx.strokeStyle = "#FF0033";
      ctx.lineWidth = 6;
      ctx.stroke();
    } else if (openH > 0.35) {
      drawRoundedRect(ctx, 206, mouthY - 10, 114, 24 + openH * 20, 12);
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.moveTo(188, mouthY + 8);
      ctx.quadraticCurveTo(266, mouthY + 16, 332, mouthY - 20);
      ctx.stroke();
    }
  } else if (effectiveFace === "suspicious") {
    if (openH > 0.4) {
      drawRoundedRect(ctx, 198, mouthY - 8, 116, 18 + openH * 18, 9);
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.moveTo(184, mouthY + 8);
      ctx.lineTo(328, mouthY - 6);
      ctx.stroke();
    }
  } else {
    // calm
    if (openH > 0.3) {
      drawRoundedRect(ctx, 200, mouthY - 12, 112, 24 + openH * 28, 14);
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.moveTo(184, mouthY - 6);
      ctx.quadraticCurveTo(256, mouthY + 46, 328, mouthY - 6);
      ctx.stroke();
    }
  }
}

/** Blocky hood (back, top and side panels) with an optional rim trim across the brow. */
function addHood(headGroup, hoodHex, rimMat = null) {
  const villain = hoodHex === ATTACKER_BLACK;
  const part = (w, h, d, x, y, z) => {
    const m = villain
      ? makeOutlinedBox(w, h, d, hoodHex, { ...VILLAIN_LIFT, ...VILLAIN_EDGE })
      : new THREE.Mesh(new THREE.BoxGeometry(w, h, d), makeToonMaterial(hoodHex));
    m.position.set(x, y, z);
    m.castShadow = true;
    headGroup.add(m);
  };
  part(0.92, 0.92, 0.72, 0, 0.04, -0.14);
  part(0.94, 0.2, 0.96, 0, 0.44, 0.02);
  part(0.14, 0.88, 0.9, -0.42, 0.02, 0.0);
  part(0.14, 0.88, 0.9, 0.42, 0.02, 0.0);
  if (rimMat) {
    const neonTrim = new THREE.Mesh(new THREE.BoxGeometry(0.96, 0.05, 0.05), rimMat);
    neonTrim.position.set(0, 0.4, 0.48);
    headGroup.add(neonTrim);
  }
}

function addAccessory(headGroup, torso, accessory, preset, colors = {}) {
  if (!accessory || accessory === "none") return;

  if (accessory === "hoodie") {
    // Villains get the matte-black hood with a crimson rim; everyone else a friendly hood matching their top.
    const villain = colors.role === "scammer" || colors.role === undefined;
    const hoodHex = villain
      ? ATTACKER_BLACK
      : new THREE.Color(colors.torsoColor ?? 0x334155).multiplyScalar(0.78).getHex();
    const rimMat = villain ? makeGlowMaterial(CRIMSON, 0.9) : makeToonMaterial(colors.stripeColor ?? 0xe2e8f0);
    addHood(headGroup, hoodHex, rimMat);
  } else if (accessory === "glasses") {
    const frameMat = makeToonMaterial(0x0f172a);
    const lensMat = makeGlowMaterial(0x38bdf8, 0.28);
    for (const sx of [-0.18, 0.18]) {
      const frame = new THREE.Mesh(new THREE.BoxGeometry(0.27, 0.18, 0.06), frameMat);
      frame.position.set(sx, 0.04, 0.41);
      headGroup.add(frame);
      const lens = new THREE.Mesh(new THREE.PlaneGeometry(0.21, 0.12), lensMat);
      lens.position.set(sx, 0.04, 0.445);
      headGroup.add(lens);
    }
    const bridge = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.04, 0.06), frameMat);
    bridge.position.set(0, 0.06, 0.41);
    headGroup.add(bridge);
  } else if (accessory === "cap") {
    const capColor = preset.torsoColor === 0x1e3a8a ? 0x172554 : 0xef4444;
    const crown = makeOutlinedBox(0.84, 0.24, 0.84, capColor, { outlineOpacity: 0.4 });
    crown.position.set(0, 0.45, 0);
    headGroup.add(crown);
    const brim = makeOutlinedBox(0.82, 0.07, 0.45, 0x0f172a, { outlineOpacity: 0.35 });
    brim.position.set(0, 0.35, 0.5);
    headGroup.add(brim);
  } else if (accessory === "badge") {
    // Officer cap + gold chest shield badge
    const crown = makeOutlinedBox(0.86, 0.26, 0.86, 0x0f172a, { outlineOpacity: 0.4 });
    crown.position.set(0, 0.46, 0);
    headGroup.add(crown);
    const brim = makeOutlinedBox(0.84, 0.07, 0.44, 0x020617);
    brim.position.set(0, 0.36, 0.5);
    headGroup.add(brim);
    const capStar = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.14, 0.06), makeGlowMaterial(0xfacc15));
    capStar.position.set(0, 0.46, 0.44);
    headGroup.add(capStar);
    const badge = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.22, 0.06), makeGlowMaterial(0xfacc15));
    badge.position.set(-0.22, 0.2, 0.31);
    torso.add(badge);
  } else if (accessory === "headset") {
    const bandMat = makeToonMaterial(0x1f2937);
    const arc = new THREE.Mesh(new THREE.BoxGeometry(0.92, 0.1, 0.14), bandMat);
    arc.position.set(0, 0.44, 0);
    headGroup.add(arc);
    for (const sx of [-0.43, 0.43]) {
      const cup = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.28, 0.26), bandMat);
      cup.position.set(sx, 0.02, 0);
      headGroup.add(cup);
      const led = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.14, 0.14), makeGlowMaterial(0x00e5ff));
      led.position.set(sx + Math.sign(sx) * 0.07, 0.02, 0);
      headGroup.add(led);
    }
    const boom = new THREE.Mesh(new THREE.BoxGeometry(0.4, 0.04, 0.04), bandMat);
    boom.position.set(-0.28, -0.16, 0.38);
    headGroup.add(boom);
  }
}

const HAT_ACCESSORIES = new Set(["hoodie", "cap", "badge"]);
// Registry extras that cover the top of the head (hair only shows at the back / sides).
const HAT_EXTRAS = new Set(["black_hood", "red_brim_cap", "red_stripe_beanie"]);

/**
 * Blocky hair styles (episode cast). Head cube is 0.76 (top y=0.38, face plane z=0.386); every
 * piece stays above the brow line (y > 0.2) or behind the face so expressions always read.
 */
function addHair(headGroup, look, accessory) {
  if (!look || !look.hair || look.hair === "bald") return;
  const mat = makeToonMaterial(new THREE.Color(look.hairHex || "#1F2937").getHex());
  const add = (w, h, d, x, y, z, rotZ = 0) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.set(x, y, z);
    if (rotZ) m.rotation.z = rotZ;
    m.castShadow = true;
    headGroup.add(m);
    return m;
  };
  const style = look.hair;
  const hatted =
    HAT_ACCESSORIES.has(accessory) || (Array.isArray(look.extras) && look.extras.some((e) => HAT_EXTRAS.has(e)));

  if (style === "investigator") {
    // Locked host hair (reference A): short, dark, blocky volume with a swept fringe, sideburns
    // and a few raised pixel tufts. Stays above the brows / behind the face plane.
    const tuftMat = makeToonMaterial(new THREE.Color(look.hairHex || "#3B2A21").multiplyScalar(1.5).getHex());
    add(0.84, 0.15, 0.84, 0, 0.455, -0.01);
    add(0.86, 0.5, 0.14, 0, 0.2, -0.39);
    add(0.07, 0.34, 0.5, -0.41, 0.24, -0.1);
    add(0.07, 0.34, 0.5, 0.41, 0.24, -0.1);
    add(0.6, 0.085, 0.12, -0.1, 0.345, 0.37, 0.05);
    add(0.2, 0.075, 0.12, 0.3, 0.352, 0.37);
    for (const [w, h, d, x, y, z] of [
      [0.24, 0.06, 0.22, 0.2, 0.555, 0.12],
      [0.22, 0.055, 0.22, -0.2, 0.552, -0.14],
      [0.2, 0.05, 0.18, -0.04, 0.55, 0.26],
      [0.18, 0.05, 0.2, 0.24, 0.55, -0.2],
      [0.16, 0.05, 0.16, -0.3, 0.55, 0.2],
    ]) {
      const tuft = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), tuftMat);
      tuft.position.set(x, y, z);
      headGroup.add(tuft);
    }
    return;
  }

  // Back / sides first (still visible under caps & hoods)
  if (style === "long") {
    add(0.84, 0.86, 0.16, 0, -0.06, -0.38);
    add(0.1, 0.62, 0.64, -0.42, -0.02, -0.05);
    add(0.1, 0.62, 0.64, 0.42, -0.02, -0.05);
  } else if (style !== "buzz" && style !== "mohawk") {
    add(0.8, 0.42, 0.12, 0, 0.14, -0.38);
  }
  if (hatted) return;

  switch (style) {
    case "buzz":
      add(0.79, 0.06, 0.79, 0, 0.405, 0);
      break;
    case "mohawk":
      add(0.79, 0.04, 0.79, 0, 0.4, 0);
      add(0.16, 0.28, 0.76, 0, 0.53, -0.02);
      break;
    case "spiky":
      add(0.8, 0.12, 0.8, 0, 0.43, 0);
      for (const [sx, sz, rz] of [
        [-0.26, 0.12, 0.35],
        [0.0, 0.16, 0.0],
        [0.26, 0.12, -0.35],
        [-0.14, -0.18, 0.2],
        [0.16, -0.18, -0.2],
      ]) {
        add(0.17, 0.24, 0.17, sx, 0.56, sz, rz);
      }
      break;
    case "bun":
      add(0.8, 0.13, 0.8, 0, 0.43, 0);
      add(0.3, 0.26, 0.3, 0, 0.6, -0.14);
      break;
    case "afro":
      // Front kept at z <= 0.37 so it frames (never covers) the face plane.
      add(1.0, 0.44, 0.86, 0, 0.45, -0.06);
      add(0.14, 0.4, 0.7, -0.47, 0.18, -0.08);
      add(0.14, 0.4, 0.7, 0.47, 0.18, -0.08);
      break;
    case "fringe":
      add(0.8, 0.14, 0.8, 0, 0.43, 0);
      add(0.8, 0.14, 0.1, 0, 0.31, 0.37, 0.06);
      break;
    case "long":
    case "short":
    default:
      add(0.8, 0.14, 0.8, 0, 0.43, 0);
      add(0.8, 0.08, 0.1, 0, 0.34, 0.37);
      break;
  }
}

function luminance(hex) {
  const c = new THREE.Color(hex);
  return 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b;
}

/**
 * Outfit extras (episode cast + brand registry): tie, jacket, lanyard, apron, backpack, hi-vis, mask,
 * shades, robe, plus the HOST_WHITE_INVESTIGATOR suit pieces and the black & red ATTACKER_POOL gear.
 */
function addOutfitExtras(headGroup, torso, look, torsoColor, accessory, parts = {}) {
  if (!look || !Array.isArray(look.extras) || look.extras.length === 0) return;
  const accent = new THREE.Color(look.stripeHex || "#FF0033").getHex();
  const darkTorso = luminance(torsoColor) < 0.25;
  const hexOr = (value, fallback) => (value ? new THREE.Color(value).getHex() : fallback);
  const arms = [
    [parts.leftArmPivot, -1],
    [parts.rightArmPivot, 1],
  ].filter(([pivot]) => Boolean(pivot));
  const villainGear = Boolean(look.locked && look.archetypeId);
  const box = (parent, w, h, d, color, x, y, z, opts = {}) => {
    const lift = villainGear && luminance(color) < 0.03 ? { ...VILLAIN_LIFT, ...VILLAIN_EDGE } : {};
    const m = makeOutlinedBox(w, h, d, color, { outlineOpacity: 0.3, ...lift, ...opts });
    m.position.set(x, y, z);
    parent.add(m);
    return m;
  };
  const glow = (parent, w, h, d, color, x, y, z, opacity = 0.95) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), makeGlowMaterial(color, opacity));
    m.position.set(x, y, z);
    parent.add(m);
    return m;
  };
  for (const extra of look.extras) {
    switch (extra) {
      case "jacket":
        if (darkTorso) {
          // Suit: light shirt V-panel under a dark jacket (torso + arms stay jacket-coloured)
          box(torso, 0.26, 0.92, 0.03, 0xf8fafc, 0, 0.02, 0.282, { outline: false });
        } else {
          const lapel = new THREE.Color(torsoColor).multiplyScalar(0.55).getHex();
          box(torso, 0.3, 1.0, 0.04, lapel, -0.31, 0.0, 0.285);
          box(torso, 0.3, 1.0, 0.04, lapel, 0.31, 0.0, 0.285);
        }
        break;
      case "tie": {
        const tieColor = darkTorso ? accent : 0x7f1d1d;
        box(torso, 0.16, 0.1, 0.05, tieColor, 0, 0.42, 0.3, { outline: false });
        box(torso, 0.12, 0.5, 0.04, tieColor, 0, 0.12, 0.3, { outline: false });
        break;
      }
      case "lanyard": {
        const strap = makeToonMaterial(accent);
        for (const sx of [-0.12, 0.12]) {
          const s = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.42, 0.02), strap);
          s.position.set(sx, 0.26, 0.29);
          s.rotation.z = sx < 0 ? -0.3 : 0.3;
          torso.add(s);
        }
        box(torso, 0.2, 0.24, 0.03, 0xf8fafc, 0, -0.02, 0.3, { outlineOpacity: 0.5 });
        box(torso, 0.2, 0.06, 0.035, accent, 0, 0.07, 0.302, { outline: false });
        break;
      }
      case "apron":
        box(torso, 0.72, 0.86, 0.04, accent, 0, -0.1, 0.29);
        box(torso, 0.08, 0.2, 0.03, accent, -0.22, 0.42, 0.29, { outline: false });
        box(torso, 0.08, 0.2, 0.03, accent, 0.22, 0.42, 0.29, { outline: false });
        break;
      case "backpack":
        box(torso, 0.66, 0.74, 0.28, darkTorso ? accent : 0x1e293b, 0, 0.04, -0.42);
        box(torso, 0.08, 0.92, 0.03, 0x111827, -0.25, 0.04, 0.285, { outline: false });
        box(torso, 0.08, 0.92, 0.03, 0x111827, 0.25, 0.04, 0.285, { outline: false });
        break;
      case "hivis":
        for (const sy of [0.2, -0.28]) {
          const band = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.07, 0.57), makeGlowMaterial(0xe5e7eb, 0.95));
          band.position.set(0, sy, 0);
          torso.add(band);
        }
        break;
      case "mask":
        box(headGroup, 0.8, 0.28, 0.06, 0x111827, 0, -0.2, 0.41, { outlineOpacity: 0.5 });
        break;
      case "sunglasses":
        if (accessory === "glasses") break;
        for (const sx of [-0.18, 0.18]) {
          box(headGroup, 0.28, 0.16, 0.05, 0x020617, sx, 0.05, 0.42, { outline: false, emissive: 0x1e293b, emissiveIntensity: 0.3 });
        }
        box(headGroup, 0.12, 0.04, 0.05, 0x020617, 0, 0.08, 0.42, { outline: false });
        break;
      case "robe":
        box(torso, 0.14, 0.2, 0.04, 0xf8fafc, -0.09, 0.4, 0.29, { outline: false });
        box(torso, 0.14, 0.2, 0.04, 0xf8fafc, 0.09, 0.4, 0.29, { outline: false });
        break;

      // ---- HOST_WHITE_INVESTIGATOR (reference A) ----
      case "white_suit": {
        const shirt = hexOr(look.shirtHex, 0xffffff);
        const lapel = 0xe3e7ee;
        const seam = 0xbfc6d2;
        // Shirt V panel + collar points
        box(torso, 0.24, 0.58, 0.03, shirt, 0, 0.22, 0.282, { outlineOpacity: 0.2 });
        box(torso, 0.13, 0.11, 0.04, shirt, -0.085, 0.46, 0.3, { outlineOpacity: 0.3 }).rotation.z = -0.35;
        box(torso, 0.13, 0.11, 0.04, shirt, 0.085, 0.46, 0.3, { outlineOpacity: 0.3 }).rotation.z = 0.35;
        // Tailored lapels forming a V down to the jacket button
        box(torso, 0.16, 0.66, 0.045, lapel, -0.18, 0.2, 0.292, { outlineOpacity: 0.42 }).rotation.z = 0.22;
        box(torso, 0.16, 0.66, 0.045, lapel, 0.18, 0.2, 0.292, { outlineOpacity: 0.42 }).rotation.z = -0.22;
        // Jacket closure seam, buttons and hip pocket welts
        box(torso, 0.014, 0.4, 0.02, seam, 0.0, -0.3, 0.279, { outline: false });
        box(torso, 0.05, 0.05, 0.03, seam, 0.035, -0.16, 0.285, { outlineOpacity: 0.4 });
        box(torso, 0.05, 0.05, 0.03, seam, 0.035, -0.31, 0.285, { outlineOpacity: 0.4 });
        box(torso, 0.22, 0.022, 0.02, seam, -0.27, -0.3, 0.279, { outline: false });
        box(torso, 0.22, 0.022, 0.02, seam, 0.27, -0.3, 0.279, { outline: false });
        // Crisp white shirt cuffs peeking out of both sleeves
        for (const [pivot] of arms) {
          box(pivot, 0.335, 0.055, 0.375, shirt, 0, -0.775, 0, { outlineOpacity: 0.35 });
        }
        break;
      }
      case "red_tie": {
        const tie = hexOr(look.tieHex, 0xd90429);
        box(torso, 0.13, 0.095, 0.05, tie, 0, 0.44, 0.31, { outlineOpacity: 0.35 });
        box(torso, 0.115, 0.5, 0.04, tie, 0, 0.155, 0.305, { outlineOpacity: 0.3 });
        box(torso, 0.082, 0.082, 0.04, tie, 0, -0.095, 0.305, { outline: false }).rotation.z = Math.PI / 4;
        break;
      }
      case "tie_bar":
        box(torso, 0.17, 0.03, 0.03, hexOr(look.tieBarHex, 0xc9ced6), 0, 0.13, 0.332, {
          outlineOpacity: 0.5,
          emissive: 0xffffff,
          emissiveIntensity: 0.12,
        });
        break;
      case "pocket_square": {
        // Crimson two-peak pocket square on the chest pocket (viewer's right)
        const shape = new THREE.Shape();
        shape.moveTo(-0.085, 0);
        shape.lineTo(-0.03, 0.09);
        shape.lineTo(0.0, 0.035);
        shape.lineTo(0.04, 0.08);
        shape.lineTo(0.085, 0);
        shape.closePath();
        const square = new THREE.Mesh(
          new THREE.ShapeGeometry(shape),
          makeToonMaterial(hexOr(look.pocketSquareHex, 0xd90429), { side: THREE.DoubleSide })
        );
        square.position.set(0.345, 0.225, 0.288);
        torso.add(square);
        box(torso, 0.2, 0.02, 0.02, 0xbfc6d2, 0.345, 0.221, 0.282, { outline: false });
        break;
      }
      case "clear_glasses": {
        // Thick dark rectangular frames with CLEAR lenses: eyes and brows always stay visible.
        const frame = makeToonMaterial(hexOr(look.glassesFrameHex, 0x15171c));
        const bar = (w, h, d, x, y, z) => {
          const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), frame);
          m.position.set(x, y, z);
          headGroup.add(m);
        };
        for (const sx of [-0.14, 0.14]) {
          bar(0.25, 0.035, 0.05, sx, 0.133, 0.415);
          bar(0.25, 0.035, 0.05, sx, -0.053, 0.415);
          bar(0.035, 0.22, 0.05, sx - 0.1075, 0.04, 0.415);
          bar(0.035, 0.22, 0.05, sx + 0.1075, 0.04, 0.415);
          bar(0.035, 0.04, 0.42, sx < 0 ? -0.392 : 0.392, 0.115, 0.2);
        }
        bar(0.035, 0.035, 0.05, 0, 0.1, 0.415);
        bar(0.14, 0.035, 0.05, -0.325, 0.115, 0.415);
        bar(0.14, 0.035, 0.05, 0.325, 0.115, 0.415);
        break;
      }

      // ---- ATTACKER_POOL gear (reference B): matte black + crimson red only ----
      case "black_hood":
        addHood(headGroup, ATTACKER_BLACK, null);
        break;
      case "balaclava_red_band":
        box(headGroup, 0.8, 0.37, 0.06, 0x0d0e12, 0, -0.205, 0.405, { outlineOpacity: 0.45 });
        box(headGroup, 0.8, 0.13, 0.06, 0x0d0e12, 0, 0.315, 0.405, { outline: false });
        box(headGroup, 0.83, 0.075, 0.075, CRIMSON, 0, 0.217, 0.412, {
          outlineOpacity: 0.4,
          emissive: CRIMSON,
          emissiveIntensity: 0.35,
        });
        break;
      case "tactical_vest":
        box(torso, 0.975, 0.8, 0.6, 0x17191f, 0, 0.02, 0, { outlineOpacity: 0.5 });
        for (const sx of [-0.27, 0.27]) {
          box(torso, 0.12, 0.34, 0.05, CRIMSON, sx, 0.36, 0.3, { outlineOpacity: 0.4, emissive: CRIMSON, emissiveIntensity: 0.25 });
        }
        for (const px of [-0.3, 0, 0.3]) {
          box(torso, 0.24, 0.22, 0.1, 0x0c0d11, px, -0.17, 0.34, { outlineOpacity: 0.55 });
          box(torso, 0.24, 0.05, 0.105, CRIMSON, px, -0.075, 0.342, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.25 });
        }
        box(torso, 0.985, 0.08, 0.61, 0x0a0b0e, 0, -0.44, 0, { outlineOpacity: 0.5 });
        box(torso, 0.12, 0.09, 0.03, CRIMSON, 0, -0.44, 0.31, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.3 });
        break;
      case "red_brim_cap":
        box(headGroup, 0.84, 0.24, 0.84, ATTACKER_BLACK, 0, 0.45, 0, { outlineOpacity: 0.45 });
        box(headGroup, 0.82, 0.07, 0.45, CRIMSON, 0, 0.35, 0.5, { outlineOpacity: 0.4, emissive: CRIMSON, emissiveIntensity: 0.25 });
        glow(headGroup, 0.32, 0.05, 0.02, CRIMSON, 0, 0.48, 0.425);
        break;
      case "red_visor": {
        // Red-tinted rectangular visor glasses (translucent so the eyes still read)
        const frame = makeToonMaterial(0x0a0b0e);
        for (const sx of [-0.14, 0.14]) {
          const lens = new THREE.Mesh(new THREE.PlaneGeometry(0.25, 0.15), makeGlowMaterial(CRIMSON, 0.42));
          lens.position.set(sx, 0.045, 0.44);
          headGroup.add(lens);
        }
        for (const [w, h, x, y] of [
          [0.56, 0.03, 0, 0.135],
          [0.56, 0.025, 0, -0.04],
          [0.03, 0.2, -0.28, 0.045],
          [0.03, 0.2, 0.28, 0.045],
          [0.03, 0.2, 0, 0.045],
        ]) {
          const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.05), frame);
          m.position.set(x, y, 0.42);
          headGroup.add(m);
        }
        break;
      }
      case "red_headset":
        box(headGroup, 0.94, 0.07, 0.14, 0x15161b, 0, 0.6, 0, { outlineOpacity: 0.4 });
        for (const sx of [-0.45, 0.45]) {
          box(headGroup, 0.14, 0.3, 0.28, 0x15161b, sx, 0.04, 0, { outlineOpacity: 0.45 });
          box(headGroup, 0.06, 0.56, 0.08, 0x15161b, sx, 0.34, 0, { outline: false });
          glow(headGroup, 0.04, 0.18, 0.18, CRIMSON, sx + Math.sign(sx) * 0.075, 0.04, 0);
        }
        box(headGroup, 0.36, 0.04, 0.04, 0x15161b, -0.3, -0.17, 0.42, { outline: false });
        glow(headGroup, 0.07, 0.07, 0.07, CRIMSON, -0.12, -0.17, 0.44);
        break;
      case "red_stripe_beanie":
        box(headGroup, 0.84, 0.3, 0.84, ATTACKER_BLACK, 0, 0.46, 0, { outlineOpacity: 0.45 });
        box(headGroup, 0.87, 0.1, 0.87, 0x0a0b0e, 0, 0.335, 0, { outlineOpacity: 0.4 });
        box(headGroup, 0.875, 0.06, 0.875, CRIMSON, 0, 0.47, 0, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.3 });
        break;
      case "respirator":
        // Black-and-red half-face cyber respirator (covers nose and mouth, eyes stay visible)
        box(headGroup, 0.6, 0.3, 0.16, ATTACKER_BLACK, 0, -0.2, 0.44, { outlineOpacity: 0.55 });
        box(headGroup, 0.22, 0.15, 0.05, CRIMSON, 0, -0.2, 0.535, { outlineOpacity: 0.4, emissive: CRIMSON, emissiveIntensity: 0.35 });
        for (const sx of [-0.36, 0.36]) {
          box(headGroup, 0.17, 0.21, 0.15, 0x1a1c22, sx, -0.22, 0.4, { outlineOpacity: 0.5 });
          glow(headGroup, 0.1, 0.1, 0.03, CRIMSON, sx, -0.22, 0.49);
          box(headGroup, 0.04, 0.05, 0.72, 0x0a0b0e, sx < 0 ? -0.4 : 0.4, -0.12, 0, { outline: false });
        }
        break;
      case "red_piping":
        // Tactical jacket: crimson collar piping, centre zip and sleeve piping
        box(torso, 0.04, 0.52, 0.03, CRIMSON, -0.15, 0.25, 0.286, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.3 }).rotation.z = 0.26;
        box(torso, 0.04, 0.52, 0.03, CRIMSON, 0.15, 0.25, 0.286, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.3 }).rotation.z = -0.26;
        box(torso, 0.024, 0.56, 0.02, 0x0a0b0e, 0, -0.22, 0.28, { outline: false });
        box(torso, 0.935, 0.05, 0.555, CRIMSON, 0, -0.47, 0, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.25 });
        for (const [pivot, side] of arms) {
          box(pivot, 0.03, 0.82, 0.12, CRIMSON, side * 0.165, -0.36, 0, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.3 });
          box(pivot, 0.335, 0.05, 0.375, CRIMSON, 0, -0.74, 0, { outline: false, emissive: CRIMSON, emissiveIntensity: 0.3 });
        }
        break;
      case "glow_visor":
        // Glowing red cyber visor band (translucent so the scowl still reads through it)
        glow(headGroup, 0.76, 0.15, 0.07, CRIMSON, 0, 0.05, 0.425, 0.62);
        box(headGroup, 0.8, 0.03, 0.09, 0x0a0b0e, 0, 0.14, 0.425, { outline: false });
        box(headGroup, 0.8, 0.025, 0.09, 0x0a0b0e, 0, -0.038, 0.425, { outline: false });
        for (const sx of [-0.4, 0.4]) {
          box(headGroup, 0.04, 0.15, 0.5, 0x0a0b0e, sx, 0.05, 0.19, { outline: false });
        }
        break;
      case "neon_seams":
        // Black bomber jacket with glowing crimson neon seam lines
        for (const sx of [-0.075, 0.075]) glow(torso, 0.022, 1.0, 0.02, CRIMSON, sx, 0, 0.283);
        glow(torso, 0.935, 0.035, 0.555, CRIMSON, 0, 0.47, 0);
        glow(torso, 0.935, 0.045, 0.555, CRIMSON, 0, -0.47, 0);
        glow(torso, 0.3, 0.022, 0.02, CRIMSON, -0.27, 0.16, 0.283).rotation.z = -0.5;
        glow(torso, 0.3, 0.022, 0.02, CRIMSON, 0.27, 0.16, 0.283).rotation.z = 0.5;
        for (const [pivot, side] of arms) {
          glow(pivot, 0.022, 0.84, 0.1, CRIMSON, side * 0.166, -0.36, 0);
          glow(pivot, 0.335, 0.035, 0.375, CRIMSON, 0, -0.2, 0);
          glow(pivot, 0.335, 0.045, 0.375, CRIMSON, 0, -0.74, 0);
        }
        break;
      default:
        break;
    }
  }
}

/**
 * Create an articulated blocky character rig ready to animate deterministically.
 *
 * Optional `actorSpec.look` (from cast.js) overrides the role preset with an episode-specific
 * skin tone, hair, outfit colours, body build and outfit extras so every episode has its own cast.
 */
export function createBlockyCharacter(actorSpec, slotIndex = 0) {
  const role = actorSpec.role || "victim";
  const preset = ROLE_PRESETS[role] || ROLE_PRESETS.victim;
  const look = actorSpec.look || null;
  const hexOf = (value, fallback) =>
    value ? new THREE.Color(value).getHex() : fallback;
  const headHexStr = look && look.skinHex ? look.skinHex : preset.headHex;
  const headColor = hexOf(look && look.skinHex, preset.headColor);
  const stripeColor = hexOf(look && look.stripeHex, preset.stripeColor);
  const legColor = hexOf(look && look.legHex, preset.legColor);
  const shoeColor = hexOf(look && look.shoeHex, preset.shoeColor);
  // Brand-locked looks (host + attackers) never accept a Director colour override.
  const allowTint = Boolean(actorSpec.color_hex) && !(look && look.locked) && role !== "host";
  const torsoColor = allowTint
    ? new THREE.Color(actorSpec.color_hex).getHex()
    : hexOf(look && look.torsoHex, preset.torsoColor);
  const accessory =
    actorSpec.accessory !== undefined && actorSpec.accessory !== null
      ? actorSpec.accessory
      : preset.defaultAccessory;

  const root = new THREE.Group();
  const hips = new THREE.Group();
  hips.position.y = 0.92;
  root.add(hips);

  // Black & red attackers: charcoal emissive lift + lighter edge lines (never a pure-black silhouette)
  const isVillain = role === "scammer";
  const villainBody = isVillain && Boolean(look && look.locked);
  const bodyLift = villainBody ? VILLAIN_LIFT : {};
  const bodyEdge = villainBody ? VILLAIN_EDGE : {};

  // Torso (chunky beveled block)
  const torso = new THREE.Mesh(
    createBeveledBoxGeometry(0.92, 1.04, 0.54, 0.08, 0.04),
    makeToonMaterial(torsoColor, bodyLift)
  );
  torso.position.y = 0.54;
  torso.castShadow = true;
  torso.receiveShadow = true;
  hips.add(torso);

  // Accent chest stripe / collar
  const stripe = new THREE.Mesh(
    new THREE.BoxGeometry(0.94, 0.14, 0.56),
    makeToonMaterial(stripeColor, {
      emissive: stripeColor,
      emissiveIntensity: role === "scammer" ? 0.35 : 0.08,
    })
  );
  stripe.position.set(0, -0.05, 0);
  if (!(look && look.noStripe)) torso.add(stripe);

  // Head group
  const headGroup = new THREE.Group();
  headGroup.position.y = 1.48;
  hips.add(headGroup);

  const headMesh = new THREE.Mesh(
    createBeveledBoxGeometry(0.76, 0.76, 0.76, 0.12, 0.04),
    makeToonMaterial(headColor)
  );
  headMesh.castShadow = true;
  headMesh.receiveShadow = true;
  headGroup.add(headMesh);

  // Dynamic 512x512 face texture plane on front face
  const faceCanvas = document.createElement("canvas");
  faceCanvas.width = 512;
  faceCanvas.height = 512;
  const faceCtx = faceCanvas.getContext("2d");
  const faceTex = new THREE.CanvasTexture(faceCanvas);
  faceTex.colorSpace = THREE.SRGBColorSpace;
  faceTex.minFilter = THREE.LinearFilter;
  faceTex.magFilter = THREE.LinearFilter;
  faceTex.generateMipmaps = false;

  const facePlane = new THREE.Mesh(
    new THREE.PlaneGeometry(0.68, 0.68),
    new THREE.MeshBasicMaterial({ map: faceTex, toneMapped: false })
  );
  facePlane.position.z = 0.386;
  headGroup.add(facePlane);

  addAccessory(headGroup, torso, accessory, preset, { role, torsoColor, stripeColor });
  addHair(headGroup, look, accessory);

  // Compact floating 3D comic reaction markers attached to headGroup (toggled by expression)
  const shockMark = new THREE.Group();
  const shockStem = makeOutlinedBox(0.11, 0.28, 0.08, 0xffe600, {
    emissive: 0xff0033,
    emissiveIntensity: 0.42,
    outlineOpacity: 0.55,
    castShadow: false,
    receiveShadow: false,
  });
  shockStem.position.y = 0.14;
  const shockDot = makeOutlinedBox(0.11, 0.10, 0.08, 0xff0033, {
    emissive: 0xff0033,
    emissiveIntensity: 0.5,
    outlineOpacity: 0.55,
    castShadow: false,
    receiveShadow: false,
  });
  shockDot.position.y = -0.09;
  shockMark.add(shockStem, shockDot);
  shockMark.position.set(0.58, 0.42, 0.12);
  shockMark.visible = false;
  headGroup.add(shockMark);

  const sweatDrop = new THREE.Group();
  const dropBody = makeOutlinedBox(0.12, 0.18, 0.09, 0x38bdf8, {
    emissive: 0x00e5ff,
    emissiveIntensity: 0.35,
    outlineOpacity: 0.45,
    castShadow: false,
    receiveShadow: false,
  });
  const dropTip = new THREE.Mesh(
    new THREE.ConeGeometry(0.065, 0.12, 4),
    makeGlowMaterial(0x7dd3fc, 0.95)
  );
  dropTip.position.y = 0.14;
  sweatDrop.add(dropBody, dropTip);
  sweatDrop.position.set(0.54, 0.34, 0.16);
  sweatDrop.visible = false;
  headGroup.add(sweatDrop);

  const suspiciousMark = new THREE.Group();
  for (let i = 0; i < 2; i++) {
    const bar = new THREE.Mesh(
      new THREE.BoxGeometry(0.16, 0.055, 0.06),
      makeGlowMaterial(0x00e5ff, 0.92)
    );
    bar.position.set(0, i * 0.11, 0);
    bar.rotation.z = i === 0 ? 0.25 : -0.18;
    suspiciousMark.add(bar);
  }
  suspiciousMark.position.set(0.56, 0.40, 0.12);
  suspiciousMark.visible = false;
  headGroup.add(suspiciousMark);

  // Arms (pivoted at shoulder)
  const leftArmPivot = new THREE.Group();
  leftArmPivot.position.set(-0.66, 0.94, 0);
  hips.add(leftArmPivot);
  const leftArm = makeOutlinedBox(0.32, 0.88, 0.36, torsoColor, { outlineOpacity: 0.32, ...bodyLift, ...bodyEdge });
  leftArm.position.y = -0.36;
  leftArmPivot.add(leftArm);
  const leftHand = makeOutlinedBox(0.3, 0.22, 0.32, headColor, { outlineOpacity: 0.28 });
  leftHand.position.y = -0.82;
  leftArmPivot.add(leftHand);

  const rightArmPivot = new THREE.Group();
  rightArmPivot.position.set(0.66, 0.94, 0);
  hips.add(rightArmPivot);
  const rightArm = makeOutlinedBox(0.32, 0.88, 0.36, torsoColor, { outlineOpacity: 0.32, ...bodyLift, ...bodyEdge });
  rightArm.position.y = -0.36;
  rightArmPivot.add(rightArm);
  const rightHand = makeOutlinedBox(0.3, 0.22, 0.32, headColor, { outlineOpacity: 0.28 });
  rightHand.position.y = -0.82;
  rightArmPivot.add(rightHand);

  addOutfitExtras(headGroup, torso, look, torsoColor, accessory, { leftArmPivot, rightArmPivot });

  const accentHex = isVillain ? CRIMSON : 0x38bdf8;
  const deviceShell = isVillain ? ATTACKER_BLACK : 0x334155;

  // Held smartphone attached to right hand (for answering_call against ear)
  const heldPhone = new THREE.Group();
  const phoneBody = makeOutlinedBox(0.28, 0.5, 0.06, 0x0f172a, { outlineOpacity: 0.5 });
  const phoneScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(0.23, 0.43),
    makeGlowMaterial(accentHex)
  );
  phoneScreen.position.z = 0.034;
  const phoneCam = new THREE.Mesh(
    new THREE.BoxGeometry(0.1, 0.12, 0.02),
    makeToonMaterial(0x020617)
  );
  phoneCam.position.set(-0.06, 0.15, -0.036);
  heldPhone.add(phoneBody, phoneScreen, phoneCam);
  heldPhone.position.set(0, -0.92, 0.12);
  heldPhone.visible = false;
  rightArmPivot.add(heldPhone);

  // Two-handed chunky smartphone held in front of chest (for staring_at_phone — unmistakable at 3/4 & close-up!)
  const frontPhone = new THREE.Group();
  const fpBody = makeOutlinedBox(0.4, 0.66, 0.075, deviceShell, { outlineOpacity: 0.55 });
  const fpRim = new THREE.Mesh(
    new THREE.BoxGeometry(0.42, 0.68, 0.03),
    makeGlowMaterial(accentHex, 0.7)
  );
  fpRim.position.z = -0.022;
  // Inner glowing screen faces character (-Z local); visible on every 3/4 side angle
  const fpScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(0.34, 0.58),
    makeGlowMaterial(accentHex, 0.95)
  );
  fpScreen.rotation.y = Math.PI;
  fpScreen.position.z = -0.041;
  // Back camera island & glowing lens rings face camera (+Z local) so phone reads instantly from front
  const fpCamIsland = new THREE.Mesh(
    new THREE.BoxGeometry(0.16, 0.2, 0.025),
    makeToonMaterial(0x090d16)
  );
  fpCamIsland.position.set(-0.08, 0.19, 0.045);
  for (const ly of [0.24, 0.14]) {
    const lens = new THREE.Mesh(
      new THREE.CylinderGeometry(0.036, 0.036, 0.02, 10),
      makeGlowMaterial(0x94a3b8, 0.85)
    );
    lens.rotation.x = Math.PI / 2;
    lens.position.set(-0.08, ly, 0.056);
    frontPhone.add(lens);
  }
  const fpLogo = new THREE.Mesh(
    new THREE.BoxGeometry(0.11, 0.11, 0.015),
    makeGlowMaterial(accentHex, 0.85)
  );
  fpLogo.position.set(0.02, -0.04, 0.042);
  frontPhone.add(fpBody, fpRim, fpScreen, fpCamIsland, fpLogo);
  frontPhone.position.set(0, 1.48, 0.78);
  frontPhone.rotation.x = -0.32;
  frontPhone.visible = false;
  root.add(frontPhone);

  // Chunky backlit laptop placed directly beneath typing hands (stays below chin y=1.88 so face is 100% clear)
  const heldLaptop = new THREE.Group();
  const lapBase = makeOutlinedBox(1.18, 0.08, 0.66, deviceShell, { outlineOpacity: 0.55 });
  const lapKeys = new THREE.Mesh(
    new THREE.BoxGeometry(0.98, 0.02, 0.36),
    makeToonMaterial(0x090d16, { emissive: accentHex, emissiveIntensity: 0.38 })
  );
  lapKeys.position.set(0, 0.046, -0.04);
  // Subtle key row strips so the keyboard clearly reads as keys from 3/4 angles
  for (let row = 0; row < 3; row++) {
    const strip = new THREE.Mesh(
      new THREE.BoxGeometry(0.9, 0.012, 0.055),
      makeGlowMaterial(accentHex, 0.65)
    );
    strip.position.set(0, 0.058, -0.14 + row * 0.1);
    heldLaptop.add(strip);
  }
  const lapTrackpad = new THREE.Mesh(
    new THREE.BoxGeometry(0.28, 0.012, 0.14),
    makeToonMaterial(0x1e293b)
  );
  lapTrackpad.position.set(0, 0.048, -0.24);
  // Hinged screen lid on the far (+Z) edge facing character (-Z), top stays at world y ≈ 1.72 (< chin y=1.88)
  const lapLidPivot = new THREE.Group();
  lapLidPivot.position.set(0, 0.04, 0.31);
  lapLidPivot.rotation.x = 0.24;
  const lapLid = makeOutlinedBox(1.18, 0.54, 0.055, deviceShell, { outlineOpacity: 0.55 });
  lapLid.position.set(0, 0.27, 0);
  const lapInnerScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(1.06, 0.44),
    makeGlowMaterial(accentHex, 0.92)
  );
  lapInnerScreen.rotation.y = Math.PI;
  lapInnerScreen.position.set(0, 0.27, -0.032);
  // Emblem on the outer lid facing the camera (+Z): attackers get the glowing red skull (reference B)
  let skullTex = null;
  let lapOuterBadge;
  if (isVillain) {
    skullTex = makeSkullTexture();
    lapOuterBadge = new THREE.Mesh(
      new THREE.PlaneGeometry(0.4, 0.4),
      new THREE.MeshBasicMaterial({ map: skullTex, toneMapped: false })
    );
    lapOuterBadge.position.set(0, 0.27, 0.031);
  } else {
    lapOuterBadge = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.14, 0.018), makeGlowMaterial(accentHex, 0.95));
    lapOuterBadge.position.set(0, 0.28, 0.032);
  }
  const lapOuterAccent = new THREE.Mesh(
    new THREE.BoxGeometry(isVillain ? 1.06 : 0.62, 0.025, 0.014),
    makeGlowMaterial(isVillain ? CRIMSON : 0xbae6fd, 0.7)
  );
  lapOuterAccent.position.set(0, isVillain ? 0.03 : 0.13, 0.032);
  lapLidPivot.add(lapLid, lapInnerScreen, lapOuterBadge, lapOuterAccent);
  heldLaptop.add(lapBase, lapKeys, lapTrackpad, lapLidPivot);
  heldLaptop.position.set(0, 1.18, 0.8);
  heldLaptop.visible = false;
  root.add(heldLaptop);

  // OTP interceptor's blocky black-and-red interception device (two-handed, antenna + red readouts)
  const heldDevice = new THREE.Group();
  if (look && look.signature === "interceptor_device") {
    const devBody = makeOutlinedBox(0.74, 0.26, 0.3, ATTACKER_BLACK, { outlineOpacity: 0.6 });
    const devFace = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.11, 0.02), makeGlowMaterial(CRIMSON, 0.95));
    devFace.position.set(-0.04, 0.03, 0.152);
    const devTop = new THREE.Mesh(new THREE.BoxGeometry(0.44, 0.02, 0.16), makeGlowMaterial(CRIMSON, 0.8));
    devTop.position.set(-0.06, 0.132, 0.0);
    heldDevice.add(devBody, devFace, devTop);
    for (let i = 0; i < 4; i++) {
      const tick = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.07, 0.022), makeToonMaterial(0x0a0b0e));
      tick.position.set(-0.22 + i * 0.12, 0.03, 0.156);
      heldDevice.add(tick);
    }
    for (const kx of [0.27, 0.33]) {
      const knob = new THREE.Mesh(new THREE.BoxGeometry(0.045, 0.045, 0.03), makeGlowMaterial(CRIMSON, 1.0));
      knob.position.set(kx, -0.05, 0.152);
      heldDevice.add(knob);
    }
    const antenna = makeOutlinedBox(0.035, 0.46, 0.035, 0x0a0b0e, { outlineOpacity: 0.5 });
    antenna.position.set(0.29, 0.34, -0.06);
    const antennaTip = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.07, 0.07), makeGlowMaterial(CRIMSON, 1.0));
    antennaTip.position.set(0.29, 0.6, -0.06);
    heldDevice.add(antenna, antennaTip);
    for (const gx of [-0.41, 0.41]) {
      const grip = makeOutlinedBox(0.08, 0.2, 0.26, 0x0a0b0e, { outlineOpacity: 0.5 });
      grip.position.set(gx, -0.02, 0);
      heldDevice.add(grip);
    }
  }
  heldDevice.position.set(0, 1.34, 0.72);
  heldDevice.rotation.x = 0.18;
  heldDevice.visible = false;
  root.add(heldDevice);

  // Legs (pivoted at hip)
  const leftLegPivot = new THREE.Group();
  leftLegPivot.position.set(-0.23, 0.02, 0);
  hips.add(leftLegPivot);
  const leftLeg = makeOutlinedBox(0.38, 0.78, 0.44, legColor, { outlineOpacity: 0.35, ...bodyLift, ...bodyEdge });
  leftLeg.position.y = -0.4;
  leftLegPivot.add(leftLeg);
  const leftShoe = makeOutlinedBox(0.4, 0.18, 0.54, shoeColor, { outlineOpacity: 0.3, ...bodyLift, ...bodyEdge });
  leftShoe.position.set(0, -0.84, 0.05);
  leftLegPivot.add(leftShoe);

  const rightLegPivot = new THREE.Group();
  rightLegPivot.position.set(0.23, 0.02, 0);
  hips.add(rightLegPivot);
  const rightLeg = makeOutlinedBox(0.38, 0.78, 0.44, legColor, { outlineOpacity: 0.35, ...bodyLift, ...bodyEdge });
  rightLeg.position.y = -0.4;
  rightLegPivot.add(rightLeg);
  const rightShoe = makeOutlinedBox(0.4, 0.18, 0.54, shoeColor, { outlineOpacity: 0.3, ...bodyLift, ...bodyEdge });
  rightShoe.position.set(0, -0.84, 0.05);
  rightLegPivot.add(rightShoe);

  // Place at slot with subtle theatrical inward angle
  const slotX = SLOT_X[actorSpec.slot] ?? 0;
  root.position.set(slotX, 0, 0);
  if (actorSpec.slot === "left") root.rotation.y = 0.24;
  else if (actorSpec.slot === "right") root.rotation.y = -0.24;
  // Episode-cast body build (kids shorter, seniors a touch stockier); scales about the feet.
  if (look && Array.isArray(look.build)) {
    const bw = clamp(Number(look.build[0]) || 1, 0.85, 1.12);
    const bh = clamp(Number(look.build[1]) || 1, 0.82, 1.1);
    root.scale.set(bw, bh, bw);
  }

  // Deterministic ground contact shadow disc
  const shadowDisc = new THREE.Mesh(
    new THREE.CircleGeometry(0.68, 16),
    new THREE.MeshBasicMaterial({
      color: 0x000000,
      transparent: true,
      opacity: 0.32,
      depthWrite: false,
    })
  );
  shadowDisc.rotation.x = -Math.PI / 2;
  shadowDisc.position.y = 0.015;
  root.add(shadowDisc);

  const rig = {
    root,
    hips,
    torso,
    headGroup,
    leftArmPivot,
    rightArmPivot,
    leftLegPivot,
    rightLegPivot,
    heldPhone,
    frontPhone,
    heldLaptop,
    heldDevice,
    signature: look && look.signature ? look.signature : null,
    faceStyle: (look && look.faceStyle) || (role === "host" ? "host" : "classic"),
    shockMark,
    sweatDrop,
    suspiciousMark,
    faceCanvas,
    faceCtx,
    faceTex,
    headHex: headHexStr,
    spec: actorSpec,
    slotIndex,
    baseX: slotX,
    baseRotY: root.rotation.y,
    dispose() {
      faceTex.dispose();
      if (skullTex) skullTex.dispose();
    },
  };

  updateBlockyCharacter(rig, 0, 0, false);
  return rig;
}

/** Red skull-and-crossbones emblem for attacker laptops (black & red only). */
function makeSkullTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const g = canvas.getContext("2d");
  g.fillStyle = "#0B0C10";
  g.fillRect(0, 0, 128, 128);
  g.fillStyle = "#FF0033";
  for (const angle of [0.62, -0.62]) {
    g.save();
    g.translate(64, 72);
    g.rotate(angle);
    drawRoundedRect(g, -56, -7, 112, 14, 7);
    g.fill();
    g.restore();
  }
  g.beginPath();
  g.arc(64, 54, 32, 0, Math.PI * 2);
  g.fill();
  drawRoundedRect(g, 44, 70, 40, 27, 6);
  g.fill();
  g.fillStyle = "#0B0C10";
  for (const ex of [52, 76]) {
    g.beginPath();
    g.arc(ex, 55, 9, 0, Math.PI * 2);
    g.fill();
  }
  g.fillRect(61, 65, 6, 9);
  for (let i = 0; i < 3; i++) g.fillRect(52 + i * 10, 83, 3, 14);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  return tex;
}

/** Signature attacker stances (reference B) layered over idle / smug_nod. */
function applySignatureStance(rig, t) {
  switch (rig.signature) {
    case "skull_laptop":
      rig.heldLaptop.visible = true;
      rig.heldLaptop.position.set(0, 1.2, 0.8);
      rig.hips.rotation.x = 0.1;
      rig.headGroup.rotation.x = 0.1 + Math.sin(t * 2.4) * 0.03;
      rig.leftArmPivot.rotation.set(-1.02 + Math.sin(t * 9) * 0.05, 0, 0.26);
      rig.rightArmPivot.rotation.set(-1.02 - Math.sin(t * 9) * 0.05, 0, -0.26);
      break;
    case "interceptor_device":
      rig.heldDevice.visible = true;
      rig.heldDevice.position.set(0, 1.34 + Math.sin(t * 3.0) * 0.012, 0.72);
      rig.headGroup.rotation.x = 0.08;
      rig.leftArmPivot.rotation.set(-1.0, 0, 0.3);
      rig.rightArmPivot.rotation.set(-1.0, 0, -0.3);
      break;
    case "arms_crossed":
      rig.hips.rotation.x = -0.06;
      rig.leftArmPivot.rotation.set(-0.95, -0.8, 0.62);
      rig.rightArmPivot.rotation.set(-0.95, 0.8, -0.62);
      rig.headGroup.rotation.z = 0.05 * Math.sin(t * 1.8);
      break;
    case "comms":
      // One hand on the headset, the other working the SIM racks
      rig.rightArmPivot.rotation.set(-2.35, 0.22, -0.28);
      rig.leftArmPivot.rotation.set(-0.55 + Math.sin(t * 5.0) * 0.08, 0, 0.14);
      break;
    default:
      break;
  }
}

/**
 * Update character pose + face texture deterministically for `localT = t - shotStart`.
 */
export function updateBlockyCharacter(rig, localT, globalT, isFrozen) {
  const t = isFrozen ? 0.22 : localT;
  const anim = rig.spec.anim || "idle";
  const face = rig.spec.face || "calm";

  // Reset base transforms cleanly
  rig.hips.position.set(0, 0.92, 0);
  rig.hips.rotation.set(0, 0, 0);
  rig.hips.scale.set(1, 1, 1);
  rig.headGroup.rotation.set(0, 0, 0);
  rig.leftArmPivot.rotation.set(0, 0, 0);
  rig.rightArmPivot.rotation.set(0, 0, 0);
  rig.leftLegPivot.rotation.set(0, 0, 0);
  rig.rightLegPivot.rotation.set(0, 0, 0);
  rig.root.position.x = rig.baseX;
  rig.root.rotation.y = rig.baseRotY;
  rig.heldPhone.visible = false;
  rig.heldPhone.rotation.set(0, 0, 0);
  rig.frontPhone.visible = false;
  rig.heldLaptop.visible = false;
  rig.heldDevice.visible = false;
  rig.shockMark.visible = false;
  rig.sweatDrop.visible = false;
  rig.suspiciousMark.visible = false;

  switch (anim) {
    case "typing": {
      rig.heldLaptop.visible = true;
      rig.heldLaptop.position.set(0, 1.18, 0.8);
      rig.hips.rotation.x = 0.16;
      rig.hips.position.y = 0.90 + Math.sin(t * 14) * 0.015;
      rig.headGroup.rotation.x = 0.18 + Math.sin(t * 9) * 0.04;
      // Angle both arms slightly inward so hands tap directly onto the glowing laptop keyboard
      rig.leftArmPivot.rotation.set(-1.05 + Math.sin(t * 24) * 0.14, 0, 0.26);
      rig.rightArmPivot.rotation.set(-1.05 - Math.sin(t * 24) * 0.14, 0, -0.26);
      break;
    }
    case "staring_at_phone": {
      rig.frontPhone.visible = true;
      rig.frontPhone.position.set(0, 1.52 + Math.sin(t * 3.5) * 0.02, 0.72);
      rig.frontPhone.rotation.set(0.34 + Math.sin(t * 2.8) * 0.03, 0, 0);
      rig.hips.position.y = 0.92 + Math.sin(t * 3.5) * 0.02;
      rig.headGroup.rotation.x = 0.2 + Math.sin(t * 2.8) * 0.04;
      // Both hands grip the left & right bezels of the chunky glowing smartphone (x ≈ ±0.32, y ≈ 1.57, z ≈ 0.70)
      rig.rightArmPivot.rotation.set(-1.18 + Math.sin(t * 6) * 0.03, 0, -0.4);
      rig.leftArmPivot.rotation.set(-1.18, 0, 0.4);
      break;
    }
    case "answering_call": {
      rig.heldPhone.visible = true;
      rig.heldPhone.rotation.set(0, -Math.PI / 2, 0.15);
      rig.hips.position.y = 0.92 + Math.sin(t * 4.2) * 0.025;
      rig.headGroup.rotation.set(Math.sin(t * 5.2) * 0.08, 0, -0.09);
      rig.rightArmPivot.rotation.set(-2.35, 0.22, -0.28);
      rig.leftArmPivot.rotation.set(-0.48 + Math.sin(t * 7.5) * 0.18, 0, 0.12);
      break;
    }
    case "panic_wave": {
      rig.hips.position.y = 0.94 + Math.abs(Math.sin(t * 11)) * 0.16;
      rig.hips.rotation.z = Math.sin(t * 11) * 0.11;
      rig.headGroup.rotation.y = Math.sin(t * 15) * 0.24;
      rig.leftArmPivot.rotation.set(-2.6 + Math.sin(t * 16) * 0.38, 0, -0.32);
      rig.rightArmPivot.rotation.set(-2.6 - Math.sin(t * 16) * 0.38, 0, 0.32);
      rig.leftLegPivot.rotation.x = Math.sin(t * 11) * 0.32;
      rig.rightLegPivot.rotation.x = -Math.sin(t * 11) * 0.32;
      break;
    }
    case "cash_flying": {
      rig.hips.position.y = 0.95 + Math.abs(Math.sin(t * 7.5)) * 0.1;
      rig.hips.rotation.x = -0.16;
      rig.headGroup.rotation.x = -0.2 + Math.sin(t * 8) * 0.08;
      rig.leftArmPivot.rotation.set(-1.4 + Math.sin(t * 9) * 0.2, 0, -0.36);
      rig.rightArmPivot.rotation.set(-1.4 - Math.sin(t * 9) * 0.2, 0, 0.36);
      break;
    }
    case "running": {
      const stride = Math.sin(t * 14);
      rig.hips.position.y = 0.94 + Math.abs(stride) * 0.15;
      rig.hips.rotation.x = 0.22;
      rig.leftLegPivot.rotation.x = stride * 0.82;
      rig.rightLegPivot.rotation.x = -stride * 0.82;
      rig.leftArmPivot.rotation.x = -stride * 0.88;
      rig.rightArmPivot.rotation.x = stride * 0.88;
      rig.headGroup.rotation.x = -0.1;
      break;
    }
    case "pointing": {
      const jab = Math.sin(t * 9) * 0.08;
      rig.hips.rotation.y = -0.18;
      rig.hips.position.y = 0.92 + Math.sin(t * 4) * 0.02;
      rig.rightArmPivot.rotation.set(-1.55 + jab, 0.15, 0.08);
      rig.leftArmPivot.rotation.set(0.12, 0, -0.28);
      rig.headGroup.rotation.y = 0.14;
      break;
    }
    case "door_kick": {
      const phase = clamp(Math.sin(Math.min(t * 4.5, Math.PI)), 0, 1);
      rig.hips.position.y = 0.94 + phase * 0.12;
      rig.hips.rotation.x = -0.25 * phase;
      rig.rightLegPivot.rotation.x = -1.45 * phase;
      rig.leftLegPivot.rotation.x = 0.22 * phase;
      rig.leftArmPivot.rotation.set(-0.9 * phase, 0, -0.38 * phase);
      rig.rightArmPivot.rotation.set(0.45 * phase, 0, 0.38 * phase);
      break;
    }
    case "smug_nod": {
      rig.hips.rotation.x = -0.08;
      rig.hips.position.y = 0.92 + Math.sin(t * 3.5) * 0.02;
      rig.headGroup.rotation.x = 0.14 * Math.sin(t * 5.0);
      rig.headGroup.rotation.z = 0.07 * Math.cos(t * 2.5);
      rig.leftArmPivot.rotation.set(-0.82, -0.55, 0.45);
      rig.rightArmPivot.rotation.set(-0.82, 0.55, -0.45);
      break;
    }
    case "presenting": {
      // Host gesture (reference A): screen-right arm raised toward the floating phone in the
      // upper-right, the other hand open and low; a small torso turn toward the phone.
      const beat = Math.sin(t * 5.2);
      rig.hips.rotation.y = 0.06;
      rig.hips.position.y = 0.92 + Math.sin(t * 3.4) * 0.018;
      rig.headGroup.rotation.set(Math.sin(t * 4.1) * 0.035, -0.04 + Math.sin(t * 1.7) * 0.03, 0.02);
      rig.rightArmPivot.rotation.set(-1.6 + beat * 0.05, 0, 0.1 + beat * 0.02);
      rig.leftArmPivot.rotation.set(-0.55 + Math.sin(t * 5.2 + 1.3) * 0.06, 0, 0.75);
      break;
    }
    case "idle":
    default: {
      rig.hips.position.y = 0.92 + Math.sin(t * 3.2 + rig.slotIndex) * 0.028;
      rig.headGroup.rotation.y = Math.sin(t * 1.9 + rig.slotIndex) * 0.08;
      rig.leftArmPivot.rotation.z = -0.08 - Math.sin(t * 3.2) * 0.04;
      rig.rightArmPivot.rotation.z = 0.08 + Math.sin(t * 3.2) * 0.04;
      break;
    }
  }

  // Brand signature stances: each attacker archetype holds its trademark pose / gear while idling.
  if (rig.signature && (anim === "idle" || anim === "smug_nod")) {
    applySignatureStance(rig, t);
  } else if (rig.signature === "interceptor_device" && anim === "typing") {
    rig.heldLaptop.visible = false;
    applySignatureStance(rig, t);
  }

  // Elastic volume-preserving squash-and-stretch pop on shot entry & reactive emotion beats
  const isIntenseEmotion = face === "shocked" || face === "panicked" || face === "evil_grin";
  if (!isFrozen && localT < 0.24) {
    const u = clamp(localT / 0.24, 0, 1);
    const amp = isIntenseEmotion ? 0.085 : 0.045;
    const wave = Math.sin(u * Math.PI * 1.5) * Math.exp(-u * 3.8) * amp;
    const sy = 1 + wave;
    const sxz = 1 / Math.sqrt(sy);
    rig.hips.scale.set(sxz, sy, sxz);
  }

  // Secondary emotional accents & compact 3D comic reaction markers
  if (face === "shocked") {
    if (t < 0.28) {
      const recoil = Math.sin(clamp(t / 0.28, 0, 1) * Math.PI);
      rig.hips.rotation.x -= 0.09 * recoil;
      rig.headGroup.rotation.x -= 0.08 * recoil;
    }
    rig.shockMark.visible = true;
    const popScale = isFrozen ? 1.0 : 0.88 + 0.16 * Math.abs(Math.sin(t * 9.5));
    rig.shockMark.scale.setScalar(popScale);
    rig.shockMark.position.y = 0.42 + Math.sin(t * 8.0) * 0.045;
    rig.shockMark.rotation.z = -0.14 + Math.sin(t * 11.0) * 0.06;
  } else if (face === "panicked") {
    if (!isFrozen) {
      rig.hips.position.x += Math.sin(t * 42.0 + rig.slotIndex) * 0.018;
      rig.headGroup.rotation.z += Math.cos(t * 36.0 + rig.slotIndex) * 0.045;
    }
    rig.sweatDrop.visible = true;
    const dropCycle = (t * 2.2) % 1;
    rig.sweatDrop.position.y = 0.38 - dropCycle * 0.14;
    rig.sweatDrop.scale.setScalar(0.92 + 0.12 * Math.sin(t * 10.0));
  } else if (face === "suspicious") {
    rig.headGroup.rotation.z += 0.06;
    rig.suspiciousMark.visible = true;
    rig.suspiciousMark.position.y = 0.40 + Math.sin(t * 5.0) * 0.03;
  } else if (face === "evil_grin") {
    rig.headGroup.rotation.x += 0.05;
    rig.headGroup.rotation.z += Math.sin(t * 3.4) * 0.04;
  }

  // Periodic deterministic blink (every ~3.1s for 0.14s, offset by slot)
  const blinkPhase = (globalT + rig.slotIndex * 0.95) % 3.1;
  const blinkClosed = !isFrozen && blinkPhase > 2.94;

  // Deterministic rhythmic speech-energy mouth bounce
  const mouthOpen = isFrozen
    ? 0.65
    : clamp(
        0.5 * Math.abs(Math.sin(t * 11.5 + rig.slotIndex)) +
          0.45 * Math.max(0, Math.sin(t * 6.3 + 0.8)),
        0,
        1
      );

  drawFaceCanvas(
    rig.faceCtx,
    face,
    rig.headHex,
    blinkClosed,
    mouthOpen,
    rig.spec.role || "victim",
    rig.faceStyle || "classic"
  );
  rig.faceTex.needsUpdate = true;
}
