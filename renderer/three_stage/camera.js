/**
 * Deterministic camera choreography for all 7 CameraMove presets:
 *   static | whip_pan | dramatic_zoom | phone_close_up |
 *   orbit_reveal | freeze_frame | shake_impact
 *
 * Automatically adjusts framing distance for 9:16 portrait Shorts vs 16:9 long-form.
 */

import * as THREE from "/vendor/three/three.module.js";
import { clamp, easeInOutQuad, easeOutBack, easeOutCubic, lerp } from "./materials.js";

const BASE_FOV_PORTRAIT = 48;
const BASE_FOV_LANDSCAPE = 39;

export function updateCamera(camera, opts) {
  const {
    move = "static",
    localT = 0,
    duration = 2.0,
    aspect = 9 / 16,
    screenAnchor = null,
    shotIndex = 0,
  } = opts;

  const isPortrait = aspect < 1.0;
  const baseFov = isPortrait ? BASE_FOV_PORTRAIT : BASE_FOV_LANDSCAPE;
  const baseDist = isPortrait ? 8.6 : 6.6;
  const baseTarget = new THREE.Vector3(0, 1.65, 0);
  const progress = clamp(localT / Math.max(duration, 0.01), 0, 1);

  let posX = 0;
  let posY = 2.15;
  let posZ = baseDist;
  let lookX = baseTarget.x;
  let lookY = baseTarget.y;
  let lookZ = baseTarget.z;
  let fov = baseFov;
  let rollZ = 0;

  switch (move) {
    case "whip_pan": {
      const dir = shotIndex % 2 === 0 ? -1 : 1;
      const enter = easeOutBack(clamp(localT / 0.34, 0, 1));
      const drift = Math.sin(progress * Math.PI) * 0.22;
      posX = lerp(dir * 5.2, 0, enter) + drift * -dir;
      lookX = lerp(dir * 2.1, 0, easeOutCubic(clamp(localT / 0.28, 0, 1)));
      posY = 2.1 + Math.sin(progress * Math.PI) * 0.1;
      posZ = lerp(baseDist + 0.6, baseDist - 0.35, easeOutCubic(progress));
      rollZ = (1 - easeOutCubic(clamp(localT / 0.28, 0, 1))) * dir * 0.07;
      break;
    }
    case "dramatic_zoom": {
      const zoomT = easeOutCubic(progress);
      posZ = lerp(baseDist + 0.9, baseDist - 2.35, zoomT);
      posY = lerp(2.25, 2.02, zoomT);
      lookY = lerp(1.7, 1.98, zoomT);
      fov = lerp(baseFov + 3, baseFov - 6, zoomT);
      break;
    }
    case "phone_close_up": {
      const anchor = screenAnchor || {
        pos: new THREE.Vector3(0, 2.05, 0.2),
        closeDist: isPortrait ? 5.15 : 4.25,
      };
      const enter = easeOutCubic(clamp(localT / 0.38, 0, 1));
      posX = lerp(anchor.pos.x + 1.0, anchor.pos.x, enter);
      posY = lerp(anchor.pos.y + 0.3, anchor.pos.y, enter);
      posZ = lerp(anchor.pos.z + anchor.closeDist + 1.6, anchor.pos.z + anchor.closeDist, enter);
      // Slight gentle hold breathing
      posZ -= progress * 0.28;
      lookX = anchor.pos.x;
      lookY = anchor.pos.y;
      lookZ = anchor.pos.z;
      fov = lerp(baseFov, baseFov - 4, enter);
      break;
    }
    case "orbit_reveal": {
      const dir = shotIndex % 2 === 0 ? 1 : -1;
      const angle = lerp(-0.36 * dir, 0.36 * dir, easeInOutQuad(progress));
      const radius = baseDist - 0.15;
      posX = Math.sin(angle) * radius;
      posZ = Math.cos(angle) * radius;
      posY = lerp(2.55, 2.05, progress);
      lookY = 1.72;
      break;
    }
    case "freeze_frame": {
      // Dramatic instant punch-in lock (characters freeze <= 1.5s, subtle post-hold drift avoids QA dead-frame)
      const punch = easeOutCubic(clamp(localT / 0.14, 0, 1));
      const creep = Math.max(0, localT - 1.1) * 0.18;
      posZ = lerp(baseDist, baseDist - 1.55, punch) - creep;
      posY = 2.08;
      lookY = 1.88;
      fov = lerp(baseFov, baseFov - 5, punch);
      rollZ = -0.032 * punch;
      break;
    }
    case "shake_impact": {
      const decay = Math.exp(-localT * 6.2);
      const shakeX = Math.sin(localT * 58.0) * 0.34 * decay;
      const shakeY = Math.cos(localT * 71.0) * 0.26 * decay;
      const zoom = easeOutCubic(progress);
      posX = shakeX;
      posY = 2.12 + shakeY;
      posZ = lerp(baseDist - 0.4, baseDist - 1.15, zoom);
      lookX = shakeX * 0.45;
      lookY = 1.78 + shakeY * 0.45;
      rollZ = Math.sin(localT * 52.0) * 0.045 * decay;
      break;
    }
    case "static":
    default: {
      posX = Math.sin(localT * 1.15) * 0.12;
      posY = 2.15 + Math.cos(localT * 1.4) * 0.05;
      posZ = baseDist - progress * 0.22;
      break;
    }
  }

  camera.fov = fov;
  camera.aspect = aspect;
  camera.updateProjectionMatrix();
  camera.position.set(posX, posY, posZ);
  camera.lookAt(lookX, lookY, lookZ);
  if (rollZ !== 0) {
    camera.rotateZ(rollZ);
  }
}
