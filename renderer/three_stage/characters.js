/**
 * Articulated Roblox-inspired blocky humanoid character rig.
 *
 * - 4 modular roles: victim | scammer | authority | bystander
 * - 6 accessories: none | hoodie | glasses | cap | badge | headset
 * - 6 procedural 512x512 2D Canvas face textures:
 *     calm | shocked | smug | panicked | suspicious | evil_grin
 *   with deterministic periodic blinking and stylized blocky speech-mouth bounce
 *   (NEVER uncanny realistic human teeth).
 * - 10 deterministic animations driven purely by localT = t - shotStart:
 *     idle | typing | staring_at_phone | answering_call | panic_wave |
 *     cash_flying | running | pointing | door_kick | smug_nod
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
    headHex: "#DCE4F0",
    headColor: 0xdce4f0,
    torsoColor: 0x18181b,
    stripeColor: 0xff2e4c,
    legColor: 0x0f172a,
    shoeColor: 0x991b1b,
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
};

function drawFaceCanvas(ctx, face, headHex, blinkClosed, mouthOpen, role = "victim") {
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
      ctx.fillStyle = "#FF2E4C";
      ctx.beginPath();
      ctx.arc(dir * 8, 2, 14, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#FFE600";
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
        ctx.fillStyle = "#FF2E4C";
        ctx.beginPath();
        ctx.arc(dir * 8, 4, 11, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#FFE600";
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
    ctx.strokeStyle = "#FF2E4C";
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
      ctx.strokeStyle = "#FF2E4C";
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

function addAccessory(headGroup, torso, accessory, preset) {
  if (!accessory || accessory === "none") return;

  if (accessory === "hoodie") {
    const hoodMat = makeToonMaterial(0x111827);
    const rimMat = makeGlowMaterial(0xff2e4c, 0.9);
    const back = new THREE.Mesh(new THREE.BoxGeometry(0.92, 0.92, 0.72), hoodMat);
    back.position.set(0, 0.04, -0.14);
    back.castShadow = true;
    headGroup.add(back);
    const top = new THREE.Mesh(new THREE.BoxGeometry(0.94, 0.2, 0.96), hoodMat);
    top.position.set(0, 0.44, 0.02);
    headGroup.add(top);
    const leftSide = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.88, 0.9), hoodMat);
    leftSide.position.set(-0.42, 0.02, 0.0);
    headGroup.add(leftSide);
    const rightSide = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.88, 0.9), hoodMat);
    rightSide.position.set(0.42, 0.02, 0.0);
    headGroup.add(rightSide);
    const neonTrim = new THREE.Mesh(new THREE.BoxGeometry(0.96, 0.05, 0.05), rimMat);
    neonTrim.position.set(0, 0.4, 0.48);
    headGroup.add(neonTrim);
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

/**
 * Create an articulated blocky character rig ready to animate deterministically.
 */
export function createBlockyCharacter(actorSpec, slotIndex = 0) {
  const role = actorSpec.role || "victim";
  const preset = ROLE_PRESETS[role] || ROLE_PRESETS.victim;
  const torsoColor = actorSpec.color_hex
    ? new THREE.Color(actorSpec.color_hex).getHex()
    : preset.torsoColor;
  const accessory =
    actorSpec.accessory !== undefined && actorSpec.accessory !== null
      ? actorSpec.accessory
      : preset.defaultAccessory;

  const root = new THREE.Group();
  const hips = new THREE.Group();
  hips.position.y = 0.92;
  root.add(hips);

  // Torso (chunky beveled block)
  const torso = new THREE.Mesh(
    createBeveledBoxGeometry(0.92, 1.04, 0.54, 0.08, 0.04),
    makeToonMaterial(torsoColor)
  );
  torso.position.y = 0.54;
  torso.castShadow = true;
  torso.receiveShadow = true;
  hips.add(torso);

  // Accent chest stripe / collar
  const stripe = new THREE.Mesh(
    new THREE.BoxGeometry(0.94, 0.14, 0.56),
    makeToonMaterial(preset.stripeColor, {
      emissive: preset.stripeColor,
      emissiveIntensity: role === "scammer" ? 0.35 : 0.08,
    })
  );
  stripe.position.set(0, -0.05, 0);
  torso.add(stripe);

  // Head group
  const headGroup = new THREE.Group();
  headGroup.position.y = 1.48;
  hips.add(headGroup);

  const headMesh = new THREE.Mesh(
    createBeveledBoxGeometry(0.76, 0.76, 0.76, 0.12, 0.04),
    makeToonMaterial(preset.headColor)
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

  addAccessory(headGroup, torso, accessory, preset);

  // Arms (pivoted at shoulder)
  const leftArmPivot = new THREE.Group();
  leftArmPivot.position.set(-0.66, 0.94, 0);
  hips.add(leftArmPivot);
  const leftArm = makeOutlinedBox(0.32, 0.88, 0.36, torsoColor, { outlineOpacity: 0.32 });
  leftArm.position.y = -0.36;
  leftArmPivot.add(leftArm);
  const leftHand = makeOutlinedBox(0.3, 0.22, 0.32, preset.headColor, { outlineOpacity: 0.28 });
  leftHand.position.y = -0.82;
  leftArmPivot.add(leftHand);

  const rightArmPivot = new THREE.Group();
  rightArmPivot.position.set(0.66, 0.94, 0);
  hips.add(rightArmPivot);
  const rightArm = makeOutlinedBox(0.32, 0.88, 0.36, torsoColor, { outlineOpacity: 0.32 });
  rightArm.position.y = -0.36;
  rightArmPivot.add(rightArm);
  const rightHand = makeOutlinedBox(0.3, 0.22, 0.32, preset.headColor, { outlineOpacity: 0.28 });
  rightHand.position.y = -0.82;
  rightArmPivot.add(rightHand);

  // Small held smartphone attached to right hand (toggled on phone animations)
  const heldPhone = new THREE.Group();
  const phoneBody = new THREE.Mesh(
    new THREE.BoxGeometry(0.24, 0.42, 0.05),
    makeToonMaterial(0x0f172a)
  );
  const phoneScreen = new THREE.Mesh(
    new THREE.PlaneGeometry(0.2, 0.36),
    makeGlowMaterial(role === "scammer" ? 0xff2e4c : 0x38bdf8)
  );
  phoneScreen.position.z = 0.028;
  heldPhone.add(phoneBody, phoneScreen);
  heldPhone.position.set(0, -0.92, 0.12);
  heldPhone.visible = false;
  rightArmPivot.add(heldPhone);

  // Legs (pivoted at hip)
  const leftLegPivot = new THREE.Group();
  leftLegPivot.position.set(-0.23, 0.02, 0);
  hips.add(leftLegPivot);
  const leftLeg = makeOutlinedBox(0.38, 0.78, 0.44, preset.legColor, { outlineOpacity: 0.35 });
  leftLeg.position.y = -0.4;
  leftLegPivot.add(leftLeg);
  const leftShoe = makeOutlinedBox(0.4, 0.18, 0.54, preset.shoeColor, { outlineOpacity: 0.3 });
  leftShoe.position.set(0, -0.84, 0.05);
  leftLegPivot.add(leftShoe);

  const rightLegPivot = new THREE.Group();
  rightLegPivot.position.set(0.23, 0.02, 0);
  hips.add(rightLegPivot);
  const rightLeg = makeOutlinedBox(0.38, 0.78, 0.44, preset.legColor, { outlineOpacity: 0.35 });
  rightLeg.position.y = -0.4;
  rightLegPivot.add(rightLeg);
  const rightShoe = makeOutlinedBox(0.4, 0.18, 0.54, preset.shoeColor, { outlineOpacity: 0.3 });
  rightShoe.position.set(0, -0.84, 0.05);
  rightLegPivot.add(rightShoe);

  // Place at slot with subtle theatrical inward angle
  const slotX = SLOT_X[actorSpec.slot] ?? 0;
  root.position.set(slotX, 0, 0);
  if (actorSpec.slot === "left") root.rotation.y = 0.24;
  else if (actorSpec.slot === "right") root.rotation.y = -0.24;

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
    faceCanvas,
    faceCtx,
    faceTex,
    headHex: preset.headHex,
    spec: actorSpec,
    slotIndex,
    baseX: slotX,
    baseRotY: root.rotation.y,
    dispose() {
      faceTex.dispose();
    },
  };

  updateBlockyCharacter(rig, 0, 0, false);
  return rig;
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
  rig.headGroup.rotation.set(0, 0, 0);
  rig.leftArmPivot.rotation.set(0, 0, 0);
  rig.rightArmPivot.rotation.set(0, 0, 0);
  rig.leftLegPivot.rotation.set(0, 0, 0);
  rig.rightLegPivot.rotation.set(0, 0, 0);
  rig.root.position.x = rig.baseX;
  rig.root.rotation.y = rig.baseRotY;
  rig.heldPhone.visible = false;
  rig.heldPhone.rotation.set(0, 0, 0);

  switch (anim) {
    case "typing": {
      rig.hips.rotation.x = 0.16;
      rig.hips.position.y = 0.90 + Math.sin(t * 14) * 0.015;
      rig.headGroup.rotation.x = 0.18 + Math.sin(t * 9) * 0.04;
      rig.leftArmPivot.rotation.set(-1.05 + Math.sin(t * 24) * 0.18, 0, 0.15);
      rig.rightArmPivot.rotation.set(-1.05 - Math.sin(t * 24) * 0.18, 0, -0.15);
      break;
    }
    case "staring_at_phone": {
      rig.heldPhone.visible = true;
      rig.heldPhone.rotation.set(-0.85, Math.PI, 0);
      rig.hips.position.y = 0.92 + Math.sin(t * 3.5) * 0.02;
      rig.headGroup.rotation.x = 0.22 + Math.sin(t * 2.8) * 0.04;
      rig.rightArmPivot.rotation.set(-1.08 + Math.sin(t * 6) * 0.04, 0.35, -0.18);
      rig.leftArmPivot.rotation.set(-0.98, -0.35, 0.18);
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
    case "idle":
    default: {
      rig.hips.position.y = 0.92 + Math.sin(t * 3.2 + rig.slotIndex) * 0.028;
      rig.headGroup.rotation.y = Math.sin(t * 1.9 + rig.slotIndex) * 0.08;
      rig.leftArmPivot.rotation.z = -0.08 - Math.sin(t * 3.2) * 0.04;
      rig.rightArmPivot.rotation.z = 0.08 + Math.sin(t * 3.2) * 0.04;
      break;
    }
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

  drawFaceCanvas(rig.faceCtx, face, rig.headHex, blinkClosed, mouthOpen, rig.spec.role || "victim");
  rig.faceTex.needsUpdate = true;
}
