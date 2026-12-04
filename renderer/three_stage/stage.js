/**
 * Main TrapBlock Three.js + HUD stage orchestrator.
 *
 * Exposes a pure deterministic frame-stepping API on `window`:
 *   - window.initScene(storyboard, options) -> Promise<summary>
 *   - window.renderFrame(timeSeconds) -> frameInfo
 *   - window.getSceneStats() -> diagnostic stats
 */

import * as THREE from "/vendor/three/three.module.js";
import { updateCamera } from "./camera.js";
import { createBlockyCharacter, updateBlockyCharacter } from "./characters.js";
import { renderHud } from "./hud.js";
import { createPropInstance } from "./props.js";
import { createHeroPhoneMesh, createScreenSurface, updateScreenSurface } from "./screen_ui.js";
import { ALL_SET_IDS, createMiniSet } from "./sets.js";

const MAX_FREEZE_HOLD_SEC = 1.45;

const state = {
  renderer: null,
  camera: null,
  scene: null,
  hudCanvas: null,
  hudCtx: null,
  width: 360,
  height: 640,
  brand: null,
  storyboard: null,
  timeline: [],
  totalDurationSec: 0,
  activeShotIdx: -1,
  activeSet: null,
  activeActors: [],
  activeProps: [],
  floatingPhone: null,
  screenSurface: null,
  options: {
    showWatermark: true,
    showDebugSetTag: false,
  },
  framesRendered: 0,
};

function disposeObjectGeometries(rootObj) {
  rootObj.traverse((node) => {
    if (node.geometry && typeof node.geometry.dispose === "function") {
      node.geometry.dispose();
    }
  });
}

function clearActiveShot() {
  if (!state.scene) return;

  for (const actor of state.activeActors) {
    state.scene.remove(actor.root);
    disposeObjectGeometries(actor.root);
    actor.dispose();
  }
  state.activeActors = [];

  for (const prop of state.activeProps) {
    state.scene.remove(prop.group);
    disposeObjectGeometries(prop.group);
    prop.dispose();
  }
  state.activeProps = [];

  if (state.floatingPhone) {
    state.scene.remove(state.floatingPhone);
    disposeObjectGeometries(state.floatingPhone);
    state.floatingPhone = null;
  }

  if (state.activeSet) {
    state.scene.remove(state.activeSet.group);
    disposeObjectGeometries(state.activeSet.group);
    for (const light of state.activeSet.lights) {
      state.scene.remove(light);
    }
    state.activeSet.dispose();
    state.activeSet = null;
  }
}

function mountShot(shotIdx) {
  clearActiveShot();
  const entry = state.timeline[shotIdx];
  const shot = entry.shot;
  state.activeShotIdx = shotIdx;

  // Build mini-set & lights
  const miniSet = createMiniSet(shot.set_id, state.screenSurface.texture);
  state.activeSet = miniSet;
  state.scene.background = new THREE.Color(miniSet.background);
  state.scene.fog = miniSet.fog;
  state.scene.add(miniSet.group);
  for (const light of miniSet.lights) {
    state.scene.add(light);
  }

  // Spawn modular blocky characters
  const actors = Array.isArray(shot.actors) ? shot.actors : [];
  actors.forEach((actorSpec, idx) => {
    const rig = createBlockyCharacter(actorSpec, idx);
    // Keep characters slightly forward of back furniture
    rig.root.position.z = shot.set_id === "giant_phone_ui" ? 0.95 : -0.15;
    state.scene.add(rig.root);
    state.activeActors.push(rig);
  });

  // If shot includes a screen_ui on a set WITHOUT an embedded screen (and isn't just a drain overlay),
  // place a sleek floating 3D phone prop displaying it so the in-world UI is always visible.
  if (shot.screen_ui && !miniSet.hasEmbeddedScreen) {
    const phone = createHeroPhoneMesh(state.screenSurface.texture, 0.46);
    const hasCenterActor = actors.some((a) => a.slot === "center");
    phone.position.set(hasCenterActor ? 1.35 : 0.0, 2.25, -0.75);
    phone.rotation.y = hasCenterActor ? -0.22 : 0.0;
    state.scene.add(phone);
    state.floatingPhone = phone;
  }

  // Spawn animated storytelling props
  const propIds = Array.isArray(shot.props) ? shot.props : [];
  for (const propId of propIds) {
    const inst = createPropInstance(propId);
    if (inst) {
      state.scene.add(inst.group);
      state.activeProps.push(inst);
    }
  }
}

function findShotIndex(timeSeconds) {
  if (state.timeline.length === 0) return -1;
  const clamped = Math.max(0, Math.min(timeSeconds, state.totalDurationSec - 1e-5));
  for (let i = 0; i < state.timeline.length; i++) {
    const seg = state.timeline[i];
    if (clamped >= seg.start && clamped < seg.end) {
      return i;
    }
  }
  return state.timeline.length - 1;
}

async function initScene(storyboard, options = {}) {
  const width = Number(options.width) || 360;
  const height = Number(options.height) || 640;
  state.width = width;
  state.height = height;
  state.brand = options.brand || null;
  state.storyboard = storyboard;
  state.options = {
    showWatermark: options.showWatermark !== false,
    showDebugSetTag: Boolean(options.showDebugSetTag),
  };
  state.framesRendered = 0;

  // Ensure vendored OFL fonts are fully loaded before drawing any 2D canvas textures
  if (document.fonts && document.fonts.ready) {
    await document.fonts.ready;
    await Promise.allSettled([
      document.fonts.load('800 32px "TrapBlockDisplay"'),
      document.fonts.load('700 24px "TrapBlockDisplay"'),
      document.fonts.load('400 24px "TrapBlockSymbols"'),
      document.fonts.load('400 24px "TrapBlockEmoji"'),
    ]);
  }

  const webglCanvas = document.getElementById("webgl-canvas");
  const hudCanvas = document.getElementById("hud-canvas");
  hudCanvas.width = width;
  hudCanvas.height = height;
  state.hudCanvas = hudCanvas;
  state.hudCtx = hudCanvas.getContext("2d");

  if (!state.renderer) {
    const renderer = new THREE.WebGLRenderer({
      canvas: webglCanvas,
      antialias: width < 1000,
      alpha: false,
      powerPreference: "default",
      preserveDrawingBuffer: false,
    });
    renderer.setPixelRatio(1);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.08;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.BasicShadowMap;
    state.renderer = renderer;
  }
  state.renderer.setSize(width, height, false);

  if (!state.camera) {
    state.camera = new THREE.PerspectiveCamera(48, width / height, 0.1, 60);
  }
  state.camera.aspect = width / height;
  state.camera.updateProjectionMatrix();

  if (!state.scene) {
    state.scene = new THREE.Scene();
  }

  if (!state.screenSurface) {
    state.screenSurface = createScreenSurface(512, 896);
  }

  // Build deterministic shot timeline (actual_duration_sec from TTS overrides planned duration_sec)
  state.timeline = [];
  let cursor = 0;
  for (const shot of storyboard.shots || []) {
    const dur = Number(
      shot.actual_duration_sec !== undefined && shot.actual_duration_sec !== null
        ? shot.actual_duration_sec
        : shot.duration_sec || 2.0
    );
    state.timeline.push({
      shot,
      start: cursor,
      end: cursor + dur,
      duration: dur,
    });
    cursor += dur;
  }
  state.totalDurationSec = Number(cursor.toFixed(4));
  state.activeShotIdx = -1;

  if (state.timeline.length > 0) {
    renderFrame(0);
  }

  return {
    totalDurationSec: state.totalDurationSec,
    shotCount: state.timeline.length,
    distinctSets: Array.from(new Set(state.timeline.map((s) => s.shot.set_id))),
    availableSetsCount: ALL_SET_IDS.length,
    width,
    height,
    loadedFonts: document.fonts ? document.fonts.size : 0,
  };
}

function renderFrame(timeSeconds) {
  const t = Math.max(0, Number(timeSeconds) || 0);
  const idx = findShotIndex(t);
  if (idx < 0) {
    throw new Error("No shots loaded in scene timeline.");
  }

  if (idx !== state.activeShotIdx) {
    mountShot(idx);
  }

  const entry = state.timeline[idx];
  const shot = entry.shot;
  const localT = Math.max(0, t - entry.start);
  const isFrozen = shot.camera_move === "freeze_frame" && localT <= MAX_FREEZE_HOLD_SEC;
  const animT = isFrozen ? 0.22 : localT;

  // Update dynamic in-world canvas screen texture
  updateScreenSurface(state.screenSurface, shot.screen_ui || null, animT, entry.duration);

  // Update mini-set ambient motion
  if (state.activeSet) {
    state.activeSet.update(isFrozen ? 0.22 : t);
  }

  // Update characters
  for (const actor of state.activeActors) {
    updateBlockyCharacter(actor, localT, t, isFrozen);
  }

  // Update floating helper phone when present
  if (state.floatingPhone) {
    state.floatingPhone.position.y = 2.25 + Math.sin(animT * 3.0) * 0.06;
  }

  // Update animated storytelling props
  for (const prop of state.activeProps) {
    prop.update(animT);
  }

  // Compute screen anchor for phone_close_up
  let screenAnchor = state.activeSet ? state.activeSet.screenAnchor : null;
  if (!screenAnchor && state.floatingPhone) {
    screenAnchor = {
      pos: state.floatingPhone.position.clone(),
      closeDist: state.width < state.height ? 2.7 : 2.3,
    };
  }

  updateCamera(state.camera, {
    move: shot.camera_move,
    localT,
    duration: entry.duration,
    aspect: state.width / state.height,
    screenAnchor,
    shotIndex: idx,
  });

  state.renderer.render(state.scene, state.camera);

  renderHud(state.hudCtx, state.width, state.height, {
    brand: state.brand,
    shot,
    localT,
    duration: entry.duration,
    isFrozen,
    storyboard: state.storyboard,
    showWatermark: state.options.showWatermark,
    showDebugSetTag: state.options.showDebugSetTag,
  });

  state.framesRendered += 1;
  return {
    shotId: shot.shot_id,
    setId: shot.set_id,
    localT: Number(localT.toFixed(4)),
    isFrozen,
  };
}

function getSceneStats() {
  const info = state.renderer ? state.renderer.info : null;
  return {
    framesRendered: state.framesRendered,
    activeShotIdx: state.activeShotIdx,
    totalDurationSec: state.totalDurationSec,
    width: state.width,
    height: state.height,
    webglCalls: info ? info.render.calls : 0,
    webglTriangles: info ? info.render.triangles : 0,
    geometries: info ? info.memory.geometries : 0,
    textures: info ? info.memory.textures : 0,
  };
}

window.initScene = initScene;
window.renderFrame = renderFrame;
window.getSceneStats = getSceneStats;
