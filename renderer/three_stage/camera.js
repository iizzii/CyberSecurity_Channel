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

// Deterministic 3/4 camera angle variety cycling across consecutive character shots
const ANGLE_CYCLE_RAD = [0.36, -0.34, 0.24, -0.4];
const HEIGHT_CYCLE = [2.15, 1.85, 2.42, 1.98];
const DIST_OFFSET_CYCLE = [0.0, -0.55, 0.35, -0.35];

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
  } = opts;

  const isPortrait = aspect < 1.0;
  const baseFov = isPortrait ? BASE_FOV_PORTRAIT : BASE_FOV_LANDSCAPE;
  const progress = clamp(localT / Math.max(duration, 0.01), 0, 1);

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
    let fov = baseFov;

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

  // Non-hero-phone stage: cinematic 3/4 angle blocking & safe vertical composition
  const baseAzimuth = ANGLE_CYCLE_RAD[shotIndex % ANGLE_CYCLE_RAD.length];
  const baseHeight = HEIGHT_CYCLE[shotIndex % HEIGHT_CYCLE.length];
  const baseDist = (isPortrait ? 8.35 : 6.45) + DIST_OFFSET_CYCLE[shotIndex % DIST_OFFSET_CYCLE.length];
  const lookY = isPortrait ? 1.48 : 1.68;

  let azimuth = baseAzimuth;
  let dist = baseDist;
  let posY = baseHeight;
  let lookX = 0;
  let lookZ = -0.25;
  let targetY = lookY;
  let fov = baseFov;
  let rollZ = 0;

  switch (move) {
    case "whip_pan": {
      const dir = shotIndex % 2 === 0 ? -1 : 1;
      const enter = easeOutBack(clamp(localT / 0.34, 0, 1));
      azimuth = lerp(baseAzimuth + dir * 0.65, baseAzimuth, enter);
      dist = lerp(baseDist + 0.45, baseDist - 0.25, easeOutCubic(progress));
      rollZ = (1 - easeOutCubic(clamp(localT / 0.28, 0, 1))) * dir * 0.055;
      break;
    }
    case "dramatic_zoom": {
      const zoomT = easeOutCubic(progress);
      const minZoomDist = hasActors ? (isPortrait ? 6.95 : 5.3) : (isPortrait ? 6.2 : 4.8);
      dist = lerp(baseDist + 0.4, Math.max(baseDist - 1.35, minZoomDist), zoomT);
      azimuth = lerp(baseAzimuth, baseAzimuth * 0.72, zoomT);
      posY = lerp(baseHeight + 0.12, 1.98, zoomT);
      targetY = lerp(lookY, isPortrait ? 1.62 : 1.82, zoomT);
      fov = lerp(baseFov + 1.5, baseFov - 2.5, zoomT);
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
      // Safe 3/4 medium close-up when no screen_ui exists — never clips inside character forehead!
      const enter = easeOutCubic(clamp(localT / 0.38, 0, 1));
      dist = lerp(baseDist, isPortrait ? 6.95 : 5.4, enter);
      azimuth = baseAzimuth * 0.9;
      posY = 2.02;
      targetY = isPortrait ? 1.62 : 1.8;
      break;
    }
    case "orbit_reveal": {
      const dir = shotIndex % 2 === 0 ? 1 : -1;
      azimuth = lerp(-0.42 * dir, 0.42 * dir, easeInOutQuad(progress));
      dist = baseDist - 0.1;
      posY = lerp(2.55, 1.92, progress);
      break;
    }
    case "freeze_frame": {
      const punch = easeOutCubic(clamp(localT / 0.14, 0, 1));
      const creep = Math.max(0, localT - 1.1) * 0.14;
      dist = Math.max(isPortrait ? 6.9 : 5.2, baseDist - 0.95 * punch - creep);
      azimuth = baseAzimuth * 0.85;
      fov = lerp(baseFov, baseFov - 3.5, punch);
      rollZ = -0.028 * punch;
      break;
    }
    case "shake_impact": {
      const decay = Math.exp(-localT * 6.2);
      const shakeX = Math.sin(localT * 58.0) * 0.28 * decay;
      const shakeY = Math.cos(localT * 71.0) * 0.22 * decay;
      dist = Math.max(isPortrait ? 7.0 : 5.3, lerp(baseDist - 0.15, baseDist - 0.75, easeOutCubic(progress)));
      lookX = shakeX * 0.45;
      targetY = lookY + shakeY * 0.4;
      posY = baseHeight + shakeY;
      rollZ = Math.sin(localT * 52.0) * 0.04 * decay;
      break;
    }
    case "static":
    default: {
      // Subtle living dolly/parallax from a dynamic 3/4 angle (never dead-flat straight-on)
      azimuth = baseAzimuth + Math.sin(progress * Math.PI) * 0.05;
      posY = baseHeight + Math.cos(localT * 1.3) * 0.04;
      dist = baseDist - progress * 0.25;
      break;
    }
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
