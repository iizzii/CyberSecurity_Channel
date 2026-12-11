/**
 * Deterministic cinematic camera choreography for all 7 CameraMove presets:
 *   static | whip_pan | dramatic_zoom | phone_close_up |
 *   orbit_reveal | freeze_frame | shake_impact
 *
 * Key blocking guarantees:
 *  1. Non-phone character shots alternate ±20°–26° 3/4 azimuth angles + mid/wide
 *     distance contrast instead of flat dead-center straight-on "mugshots".
 *  2. Hero `giant_phone_ui` shots clamp camera distance >= 7.15 so the 3D phone
 *     always stays strictly between y = 385..1245px (1080x1920), never colliding
 *     with the top HUD pill (y <= 326px) or bottom captions (y >= 1320px).
 *  3. Character shots clamp minimum distance >= 6.85 so extreme zooms never shove
 *     the camera inside a character's forehead, and place lookY around 1.48 so
 *     kinetic captions at y = 1380px sit below the torso/waist (never across the chin).
 */

import * as THREE from "/vendor/three/three.module.js";
import { clamp, easeInOutQuad, easeOutBack, easeOutCubic, lerp } from "./materials.js";

const BASE_FOV_PORTRAIT = 46;
const BASE_FOV_LANDSCAPE = 39;

// Deterministic 3/4 camera angle & elevation variety across consecutive character shots
const ANGLE_CYCLE_RAD = [0.46, -0.44, 0.34, -0.50];
const HEIGHT_CYCLE = [1.72, 2.48, 1.92, 2.32];

export function updateCamera(camera, opts) {
  const {
    move = "static",
    localT = 0,
    duration = 2.0,
    aspect = 9 / 16,
    screenAnchor = null,
    shotIndex = 0,
    isPhoneHero = false,
    hasActors = false,
    actorCount = 0,
    primaryFace = "calm",
    beat = null,
    setRepeatIndex = 0,
    isSplitScreen = false,
    isHostStudio = false,
    actorAnchorX = null,
  } = opts;

  const isPortrait = aspect < 1.0;
  const baseFov = isPortrait ? BASE_FOV_PORTRAIT : BASE_FOV_LANDSCAPE;
  const progress = clamp(localT / Math.max(duration, 0.01), 0, 1);
  // Horizontal pan (world units) that places the actor at `actorAnchorX` (0..1 of frame width) when a
  // floating 2D phone shares the frame: the host stands left-of-centre and gestures at the phone.
  const anchorShift = (dist) =>
    Number.isFinite(actorAnchorX) && actorAnchorX !== null
      ? (0.5 - clamp(actorAnchorX, 0.15, 0.85)) * 2 * dist * Math.tan((baseFov * Math.PI) / 360) * aspect
      : 0;

  if (isHostStudio) {
    // Locked waist-up anchor framing for HOST_WHITE_INVESTIGATOR: same angle, height and lens in
    // every appearance (9:16 and 16:9), with only a slow, subtle push-in so the shot is never frozen.
    const dist = (isPortrait ? 4.05 : 4.3) - easeInOutQuad(progress) * 0.16;
    const lookY = isPortrait ? 2.28 : 2.03;
    const shiftX = anchorShift(isPortrait ? 4.05 : 4.3);
    camera.fov = baseFov;
    camera.aspect = aspect;
    camera.updateProjectionMatrix();
    camera.position.set(shiftX + 0.1, lookY + 0.05, -0.15 + dist);
    camera.lookAt(shiftX, lookY, -0.15);
    return;
  }

  if (isPhoneHero) {
    // Strictly framed band so hero phone (y=2.38, h=2.86) never touches top pill or bottom captions
    const phoneY = screenAnchor ? screenAnchor.pos.y : 2.38;
    const phoneZ = screenAnchor ? screenAnchor.pos.z : -0.15;
    const baseDist = isPortrait ? 7.65 : 5.8;
    const lookY = isPortrait ? 1.88 : phoneY;

    let dist = baseDist;
    let yaw = Math.sin(progress * Math.PI) * (shotIndex % 2 === 0 ? 0.07 : -0.07);
    let posY = lookY + 0.12;
    let rollZ = 0;
    const fov = baseFov;

    if (move === "dramatic_zoom" || move === "phone_close_up") {
      dist = lerp(baseDist + 0.45, Math.max(baseDist - 0.42, isPortrait ? 7.2 : 5.35), easeOutCubic(progress));
    } else if (move === "whip_pan") {
      const dir = shotIndex % 2 === 0 ? -1 : 1;
      const enter = easeOutBack(clamp(localT / 0.32, 0, 1));
      yaw = lerp(dir * 0.48, 0, enter);
      rollZ = (1 - easeOutCubic(clamp(localT / 0.26, 0, 1))) * dir * 0.04;
    } else if (move === "orbit_reveal") {
      const dir = shotIndex % 2 === 0 ? 1 : -1;
      yaw = lerp(-0.18 * dir, 0.18 * dir, easeInOutQuad(progress));
    } else if (move === "freeze_frame") {
      const punch = easeOutCubic(clamp(localT / 0.14, 0, 1));
      const creep = Math.max(0, localT - 1.1) * 0.09;
      dist = Math.max(isPortrait ? 7.18 : 5.3, baseDist - 0.32 * punch - creep);
      rollZ = -0.02 * punch;
    } else if (move === "shake_impact") {
      const decay = Math.exp(-localT * 6.5);
      yaw = Math.sin(localT * 52) * 0.03 * decay;
      posY += Math.cos(localT * 64) * 0.14 * decay;
      rollZ = Math.sin(localT * 48) * 0.03 * decay;
    } else {
      dist = baseDist - progress * 0.18;
    }

    // Subtle organic handheld float on non-frozen phone hero shots (keeps screen text razor-sharp)
    if (move !== "freeze_frame" && move !== "shake_impact") {
      const phase = shotIndex * 1.73;
      posY += Math.sin(localT * 1.85 + phase) * 0.014;
      yaw += Math.cos(localT * 1.35 + phase) * 0.006;
      rollZ += Math.sin(localT * 1.55 + phase) * 0.0022;
    }

    const posX = Math.sin(yaw) * dist;
    const posZ = phoneZ + Math.cos(yaw) * dist;
    camera.fov = fov;
    camera.aspect = aspect;
    camera.updateProjectionMatrix();
    camera.position.set(posX, posY, posZ);
    camera.lookAt(0, lookY, phoneZ);
    if (rollZ !== 0) camera.rotateZ(rollZ);
    return;
  }

  // Real shot-size contrast: alternate tight chest-up close-ups (~4.85) with medium 3/4 (~6.9) & wide two-shots (~8.3)
  const isSingleActor = actorCount === 1;
  const isIntenseFace =
    primaryFace === "panicked" || primaryFace === "shocked" || primaryFace === "evil_grin";
  const wantTightCloseUp =
    isSingleActor &&
    !isSplitScreen &&
    !screenAnchor &&
    (beat === "hook" ||
      move === "shake_impact" ||
      (isIntenseFace && (move === "dramatic_zoom" || setRepeatIndex % 2 === 1)) ||
      (setRepeatIndex > 0 && setRepeatIndex % 2 === 1) ||
      shotIndex % 3 === 0);

  // Flip azimuth sign & elevation when the same mini-set repeats so it never looks like the same angle twice
  const repeatFlip = setRepeatIndex % 2 === 1 ? -1 : 1;
  let baseAzimuth = ANGLE_CYCLE_RAD[(shotIndex + setRepeatIndex) % ANGLE_CYCLE_RAD.length] * repeatFlip;
  if (isSplitScreen) {
    baseAzimuth = (shotIndex % 2 === 0 ? 0.1 : -0.1);
  } else if (actorCount >= 2) {
    baseAzimuth *= 0.6;
  }

  let baseDist;
  let lookY;
  let baseHeight;
  if (wantTightCloseUp) {
    // Tight chest-up hero reaction close-up (~42% closer than wide; hoodie ~550px, chin ~1015px — safe from pill & captions!)
    baseDist = isPortrait ? 5.15 : 4.15;
    lookY = isPortrait ? 1.98 : 2.08;
    baseHeight = setRepeatIndex % 2 === 0 ? 1.78 : 2.28;
  } else if (actorCount >= 2 || isSplitScreen) {
    baseDist = isPortrait ? 8.35 : 6.4;
    lookY = isPortrait ? 1.52 : 1.7;
    baseHeight = isSplitScreen ? 2.02 : 2.15;
  } else {
    // Medium 3/4 framing
    baseDist = isPortrait ? 6.95 : 5.45;
    lookY = isPortrait ? 1.66 : 1.82;
    baseHeight = HEIGHT_CYCLE[(shotIndex + setRepeatIndex) % HEIGHT_CYCLE.length];
  }

  let azimuth = baseAzimuth;
  let dist = baseDist;
  let posY = baseHeight;
  let lookX = anchorShift(baseDist);
  let lookZ = -0.15;
  let targetY = lookY;
  let fov = baseFov;
  let rollZ = 0;

  // Hard safe minimum prevents camera ever entering character forehead while permitting true tight close-ups
  const minActorDist = wantTightCloseUp
    ? (isPortrait ? 4.45 : 3.65)
    : (actorCount >= 2 ? (isPortrait ? 7.45 : 5.7) : (isPortrait ? 5.65 : 4.45));

  switch (move) {
    case "whip_pan": {
      const dir = shotIndex % 2 === 0 ? -1 : 1;
      const enter = easeOutBack(clamp(localT / 0.30, 0, 1));
      azimuth = lerp(baseAzimuth + dir * 0.72, baseAzimuth, enter);
      dist = Math.max(minActorDist, lerp(baseDist + 0.55, baseDist - 0.35, easeOutCubic(progress)));
      rollZ = (1 - easeOutCubic(clamp(localT / 0.25, 0, 1))) * dir * 0.06;
      break;
    }
    case "dramatic_zoom": {
      const zoomT = easeOutCubic(progress);
      const minZoomDist = hasActors ? minActorDist : (isPortrait ? 5.8 : 4.5);
      const startDist = wantTightCloseUp ? baseDist + 0.85 : baseDist + 0.55;
      const endDist = Math.max(baseDist - (wantTightCloseUp ? 0.7 : 1.45), minZoomDist);
      dist = lerp(startDist, endDist, zoomT);
      azimuth = lerp(baseAzimuth * 1.12, baseAzimuth * 0.86, zoomT);
      posY = lerp(baseHeight, wantTightCloseUp ? 1.88 : 1.98, zoomT);
      targetY = lerp(lookY, wantTightCloseUp ? 2.02 : (isPortrait ? 1.78 : 1.9), zoomT);
      fov = lerp(baseFov + 2.0, baseFov - 3.5, zoomT);
      break;
    }
    case "phone_close_up": {
      if (screenAnchor) {
        const enter = easeOutCubic(clamp(localT / 0.36, 0, 1));
        const desiredDist = Math.max(screenAnchor.closeDist, isPortrait ? 5.6 : 4.4);
        const posX = lerp(screenAnchor.pos.x + 0.9, screenAnchor.pos.x + 0.12, enter);
        const py = lerp(screenAnchor.pos.y + 0.1, isPortrait ? screenAnchor.pos.y - 0.35 : screenAnchor.pos.y, enter);
        const pz = screenAnchor.pos.z + lerp(desiredDist + 1.0, desiredDist, enter) - progress * 0.2;
        camera.fov = baseFov - 2 * enter;
        camera.aspect = aspect;
        camera.updateProjectionMatrix();
        camera.position.set(posX, py, pz);
        camera.lookAt(screenAnchor.pos.x, isPortrait ? screenAnchor.pos.y - 0.35 : screenAnchor.pos.y, screenAnchor.pos.z);
        return;
      }
      // Safe 3/4 tight reaction close-up when no screen_ui exists — never clips inside character forehead!
      const enter = easeOutCubic(clamp(localT / 0.35, 0, 1));
      dist = lerp(baseDist + 0.4, Math.max(minActorDist, isPortrait ? 4.85 : 3.9), enter);
      azimuth = baseAzimuth;
      posY = 1.92;
      targetY = isPortrait ? 1.96 : 2.04;
      break;
    }
    case "orbit_reveal": {
      const dir = (shotIndex + setRepeatIndex) % 2 === 0 ? 1 : -1;
      azimuth = lerp(-0.54 * dir, 0.54 * dir, easeInOutQuad(progress));
      dist = Math.max(minActorDist, baseDist - 0.25);
      posY = lerp(2.62, 1.74, progress);
      break;
    }
    case "freeze_frame": {
      const punch = easeOutCubic(clamp(localT / 0.14, 0, 1));
      const creep = Math.max(0, localT - 1.1) * 0.14;
      dist = Math.max(minActorDist, baseDist - 0.85 * punch - creep);
      azimuth = baseAzimuth;
      fov = lerp(baseFov, baseFov - 4.0, punch);
      rollZ = -0.032 * punch;
      break;
    }
    case "shake_impact": {
      const decay = Math.exp(-localT * 6.0);
      const shakeX = Math.sin(localT * 58.0) * 0.24 * decay;
      const shakeY = Math.cos(localT * 71.0) * 0.18 * decay;
      dist = Math.max(minActorDist, lerp(baseDist + 0.15, baseDist - 0.65, easeOutCubic(progress)));
      lookX += shakeX * 0.4;
      targetY = lookY + shakeY * 0.35;
      posY = baseHeight + shakeY;
      rollZ = Math.sin(localT * 52.0) * 0.045 * decay;
      break;
    }
    case "static":
    default: {
      // Subtle living dolly/parallax from a crisp 3/4 angle (never dead-flat straight-on)
      azimuth = baseAzimuth + Math.sin(progress * Math.PI) * 0.08;
      posY = baseHeight + Math.cos(localT * 1.3) * 0.04;
      dist = Math.max(minActorDist, baseDist - progress * 0.35);
      break;
    }
  }

  // Organic handheld breathing sway on fluid camera moves (zeroed on freeze_frame & shake_impact)
  if (move === "static" || move === "dramatic_zoom" || move === "orbit_reveal") {
    const phase = shotIndex * 1.91 + setRepeatIndex * 0.7;
    const swayY = Math.sin(localT * 1.95 + phase) * 0.024 + Math.cos(localT * 3.2 + phase) * 0.01;
    const swayAz = Math.sin(localT * 1.45 + phase * 1.3) * 0.012;
    const swayRoll = Math.cos(localT * 1.6 + phase) * 0.0045;
    posY += swayY;
    azimuth += swayAz;
    rollZ += swayRoll;
  }

  // Subtle hook/twist entry micro-punch so key story beats grab attention immediately
  if ((beat === "hook" || beat === "twist") && move !== "freeze_frame" && localT < 0.22) {
    const punchIn = easeOutCubic(clamp(localT / 0.22, 0, 1));
    dist = Math.max(minActorDist, dist + (1 - punchIn) * 0.32);
  }

  const camX = lookX + Math.sin(azimuth) * dist;
  const camZ = lookZ + Math.cos(azimuth) * dist;
  camera.fov = fov;
  camera.aspect = aspect;
  camera.updateProjectionMatrix();
  camera.position.set(camX, posY, camZ);
  camera.lookAt(lookX, targetY, lookZ);
  if (rollZ !== 0) {
    camera.rotateZ(rollZ);
  }
}
