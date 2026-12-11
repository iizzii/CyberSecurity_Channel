/**
 * Main TrapBlock Three.js + HUD stage orchestrator.
 *
 * Exposes a pure deterministic frame-stepping API on `window`:
 *   - window.initScene(storyboard, options) -> Promise<summary>
 *   - window.renderFrame(timeSeconds) -> frameInfo
 *   - window.getSceneStats() -> diagnostic stats
 *   - window.getOverflowReport() -> [{shot_id, field, text, detail}] text that could not fit
 *
 * v2 long-form: shots carrying `graphic` are 2D documentary motion graphics painted opaquely on
 * the HUD canvas by graphics.js (no 3D set is mounted and WebGL rendering is skipped).
 */

import * as THREE from "/vendor/three/three.module.js";
import { updateCamera } from "./camera.js";
import {
  HOST_WHITE_INVESTIGATOR,
  applyGradeToSet,
  buildEpisodeCast,
  ensureSplitScreenCast,
  pickEpisodeGrade,
  resolveAccessory,
} from "./cast.js";
import { createBlockyCharacter, updateBlockyCharacter } from "./characters.js";
import {
  PHONE_OVERLAY_LAYOUT,
  drawPhoneOverlay,
  getOverflowReport,
  layoutStoryboardGraphics,
  prepassPhoneOverlays,
  registerOverflow,
  renderGraphic,
  resetOverflowReport,
} from "./graphics.js";
import { prepassHudText, renderHud } from "./hud.js";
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
  extraLights: [],
  phoneUiReport: [],
  floatingPhone: null,
  screenSurface: null,
  activeGraphic: null,
  hudMeta: { threatRevealSec: null },
  options: {
    showWatermark: true,
    showDebugSetTag: false,
    chapterLabel: null,
  },
  roleContinuity: new Map(),
  cast: null,
  grade: null,
  framesRendered: 0,
};

const LEGACY_ROLE_ACCESSORY = {
  victim: "glasses",
  scammer: "hoodie",
  authority: "badge",
  bystander: "cap",
};

function buildRoleContinuity(shots) {
  const map = new Map();
  for (const shot of shots || []) {
    for (const actor of shot.actors || []) {
      const role = actor.role || "victim";
      const explicit =
        actor.accessory && actor.accessory !== "none" && actor.accessory !== LEGACY_ROLE_ACCESSORY[role]
          ? actor.accessory
          : null;
      if (!map.has(role)) {
        // null accessory => the episode cast decides (see cast.js resolveAccessory)
        map.set(role, { accessory: explicit, color_hex: actor.color_hex || null });
      } else {
        const existing = map.get(role);
        if (!existing.color_hex && actor.color_hex) {
          existing.color_hex = actor.color_hex;
        }
        if (!existing.accessory && explicit && explicit !== "headset") {
          existing.accessory = explicit;
        }
      }
    }
  }
  return map;
}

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

  for (const light of state.extraLights) {
    state.scene.remove(light);
  }
  state.extraLights = [];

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

  // v2 long-form 2D documentary graphic: nothing 3D to mount (set_id is null).
  if (shot.graphic) {
    state.activeGraphic = shot.graphic;
    return;
  }
  state.activeGraphic = null;

  // Determine if split_screen_call represents an actual phone call so audio wave bars don't appear on non-call stories
  const rawActors = Array.isArray(shot.actors) ? shot.actors : [];
  // Never render an empty half: split screens always bind a victim (left) AND an attacker (right).
  const actors = shot.set_id === "split_screen_call" ? ensureSplitScreenCast(rawActors) : rawActors;
  const isCallShot =
    (shot.screen_ui && shot.screen_ui.type === "caller_id") ||
    actors.some((a) => a.anim === "answering_call");

  // Brand 2D phone UI (HUD layer): replaces every in-world / floating 3D phone screen for this shot.
  const hasPhoneUi = Boolean(shot.phone_ui && typeof shot.phone_ui === "object");
  const phonePip = hasPhoneUi && shot.phone_ui.mode !== "takeover";

  // Build mini-set & lights
  const miniSet = createMiniSet(shot.set_id, state.screenSurface.texture, { isCallShot, hidePhone: hasPhoneUi });
  applyGradeToSet(miniSet, state.grade, shot.set_id);
  state.activeSet = miniSet;
  state.scene.background = new THREE.Color(miniSet.background);
  state.scene.fog = miniSet.fog;
  state.scene.add(miniSet.group);
  for (const light of miniSet.lights) {
    state.scene.add(light);
  }

  // Spawn modular blocky characters with locked episode-wide accessory & outfit continuity
  const hasSingleCenter = actors.length === 1 && actors[0].slot === "center";
  const repeatIdx = state.timeline
    .slice(0, shotIdx)
    .filter((item) => item.shot.set_id === shot.set_id).length;
  actors.forEach((actorSpec, idx) => {
    const role = actorSpec.role || "victim";
    const locked = state.roleContinuity.get(role);
    const look = state.cast ? state.cast[role] || null : null;
    // Brand-locked roles: the host and every ATTACKER_POOL archetype ignore Director outfit overrides.
    const lockedRole = role === "host" || role === "scammer";
    const effectiveSpec = {
      ...actorSpec,
      look,
      accessory: resolveAccessory(role, locked ? locked.accessory : actorSpec.accessory, look),
      color_hex: lockedRole ? null : locked && locked.color_hex ? locked.color_hex : actorSpec.color_hex,
    };
    // If single center actor stands right in front of an active embedded screen, shift right for clean sightline
    if (
      hasSingleCenter &&
      shot.screen_ui &&
      !hasPhoneUi &&
      miniSet.hasEmbeddedScreen &&
      shot.set_id !== "giant_phone_ui"
    ) {
      effectiveSpec.slot = "right";
    }
    const rig = createBlockyCharacter(effectiveSpec, idx);
    rig.root.position.z = shot.set_id === "giant_phone_ui" ? 0.95 : -0.15;
    // Widen split-screen left/right separation so swinging arms NEVER clip through the center divider
    if (shot.set_id === "split_screen_call") {
      if (effectiveSpec.slot === "left") {
        rig.baseX = -1.28;
        rig.root.position.x = -1.28;
        rig.baseRotY = 0.22;
        rig.root.rotation.y = 0.22;
      } else if (effectiveSpec.slot === "right") {
        rig.baseX = 1.28;
        rig.root.position.x = 1.28;
        rig.baseRotY = -0.22;
        rig.root.rotation.y = -0.22;
      }
    } else if (shot.set_id === "host_studio") {
      // Locked anchor framing: the host always faces camera squarely (waist-up, no desk).
      rig.baseRotY = 0;
      rig.root.rotation.y = 0;
      rig.baseX = 0;
      rig.root.position.x = 0;
    } else if (phonePip && actors.length === 1) {
      // Solo character sharing the frame with the floating phone: stand on the mark so the camera
      // can place them left-of-centre, turned slightly toward the phone.
      rig.baseX = 0;
      rig.root.position.x = 0;
      rig.baseRotY = 0.14;
      rig.root.rotation.y = 0.14;
    } else if (effectiveSpec.slot === "center") {
      // Counter-turn slightly AGAINST camera azimuth so the 3/4 blocky profile truly reads (instead of cancelling out!)
      const sign = (shotIdx + repeatIdx) % 2 === 0 ? -1 : 1;
      rig.baseRotY = sign * 0.16;
      rig.root.rotation.y = rig.baseRotY;
    }
    state.scene.add(rig.root);
    state.activeActors.push(rig);
  });

  // Split-screen layout assertion: a `Victim | Attacker` scene must render a character on BOTH panels.
  if (shot.set_id === "split_screen_call") {
    const slots = new Set(state.activeActors.map((rig) => rig.spec.slot));
    if (!(slots.has("left") && slots.has("right"))) {
      registerOverflow(shot.shot_id, "split_screen", "", "split-screen scene is missing a character on one panel");
    }
  }

  // Lighting discipline: ominous crimson rim light on attackers (the host studio owns the cyan/white key).
  const attackers = state.activeActors.filter((rig) => rig.spec.role === "scammer");
  if (attackers.length > 0 && shot.set_id !== "host_studio") {
    for (const rig of attackers) {
      const side = rig.root.position.x >= 0 ? 1 : -1;
      const rim = new THREE.PointLight(0xff0033, 2.6, 9, 0.9);
      rim.position.set(rig.root.position.x + side * 1.5, 2.9, rig.root.position.z - 1.5);
      const kicker = new THREE.PointLight(0xff0033, 1.1, 7, 1.0);
      kicker.position.set(rig.root.position.x - side * 1.3, 1.4, rig.root.position.z - 0.9);
      // Crimson side key + a dim cool fill from the front so black gear keeps its shape
      const key = new THREE.PointLight(0xff3355, 3.0, 10, 0.8);
      key.position.set(rig.root.position.x + side * 2.0, 2.7, rig.root.position.z + 2.3);
      const fill = new THREE.PointLight(0xb8c4ff, 1.2, 9, 0.9);
      fill.position.set(rig.root.position.x - side * 1.8, 2.2, rig.root.position.z + 2.6);
      state.scene.add(rim, kicker, key, fill);
      state.extraLights.push(rim, kicker, key, fill);
    }
  }

  // If shot includes a screen_ui on a set WITHOUT an embedded screen, place a compact floating phone
  // (never when the brand 2D phone_ui is present: that one is drawn on the HUD layer instead).
  if (shot.screen_ui && !miniSet.hasEmbeddedScreen && !hasPhoneUi) {
    const phone = createHeroPhoneMesh(state.screenSurface.texture, 0.56);
    const hasCenterActor = actors.some((a) => a.slot === "center");
    phone.position.set(hasCenterActor ? 1.15 : 0.0, 2.38, -0.78);
    phone.rotation.y = hasCenterActor ? -0.2 : 0.0;
    state.scene.add(phone);
    state.floatingPhone = phone;
  }

  // Spawn collision-safe animated storytelling props (skip bezel-anchored red_arrow when no screen_ui exists)
  const propIds = Array.isArray(shot.props) ? shot.props : [];
  for (const propId of propIds) {
    if (propId === "red_arrow" && (!shot.screen_ui || hasPhoneUi)) {
      continue;
    }
    const inst = createPropInstance(propId);
    if (inst) {
      state.scene.add(inst.group);
      state.activeProps.push(inst);
    }
  }
}

/** True when this shot shows the same phone message as the previous shot (so it must not re-animate in). */
function phoneUiContinues(idx) {
  if (idx <= 0) return false;
  const prev = state.timeline[idx - 1].shot.phone_ui;
  const cur = state.timeline[idx].shot.phone_ui;
  if (!prev || !cur) return false;
  return (
    (prev.mode || "pip") === (cur.mode || "pip") &&
    prev.template === cur.template &&
    prev.sender === cur.sender &&
    prev.body === cur.body &&
    prev.url === cur.url
  );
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

function hasFrameExactShots(storyboard) {
  const shots = Array.isArray(storyboard.shots) ? storyboard.shots : [];
  const fps = Number(storyboard.fps);
  return (
    storyboard.longform === true &&
    Number.isInteger(fps) &&
    fps > 0 &&
    shots.length > 0 &&
    shots.every((s) => s && Number.isInteger(s.frame_count) && s.frame_count > 0)
  );
}

function isTitleOrEndScreenShot(shot) {
  const type = shot.graphic && typeof shot.graphic === "object" ? shot.graphic.type : null;
  return shot.kind === "card" || shot.kind === "end_screen" || type === "title_card" || type === "end_screen";
}

/** Chapter time at which the long-form HUD threat badge slides in (first non-card shot). */
function computeThreatRevealSec(timeline) {
  for (const entry of timeline) {
    if (entry.shot && !isTitleOrEndScreenShot(entry.shot)) return entry.start;
  }
  return 0;
}

async function initScene(storyboard, options = {}) {
  const width = Number(options.width) || 360;
  const height = Number(options.height) || 640;
  const isLongform = Boolean(storyboard) && storyboard.longform === true;
  state.width = width;
  state.height = height;
  state.brand = options.brand || null;
  state.storyboard = storyboard;
  state.roleContinuity = buildRoleContinuity(storyboard.shots || []);
  state.cast = buildEpisodeCast(storyboard);
  state.grade = pickEpisodeGrade(storyboard);
  state.options = {
    showWatermark: options.showWatermark !== false,
    showDebugSetTag: Boolean(options.showDebugSetTag),
    chapterLabel: options.chapterLabel
      ? String(options.chapterLabel)
      : isLongform && storyboard.chapter_label
        ? String(storyboard.chapter_label)
        : null,
  };
  state.framesRendered = 0;
  state.activeGraphic = null;
  resetOverflowReport();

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
      antialias: true,
      alpha: false,
      powerPreference: "default",
      preserveDrawingBuffer: false,
    });
    renderer.setPixelRatio(1);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.10;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    state.renderer = renderer;
  }
  state.renderer.setSize(width, height, false);

  if (!state.camera) {
    state.camera = new THREE.PerspectiveCamera(46, width / height, 0.1, 60);
  }
  state.camera.aspect = width / height;
  state.camera.updateProjectionMatrix();

  if (!state.scene) {
    state.scene = new THREE.Scene();
  }

  if (!state.screenSurface) {
    state.screenSurface = createScreenSurface(540, 800);
  }

  state.timeline = [];
  if (hasFrameExactShots(storyboard)) {
    // v2 long-form: frame-exact shot boundaries so cuts land on the exact quantized frames.
    const fps = Number(storyboard.fps);
    let frameCursor = 0;
    for (const shot of storyboard.shots) {
      const start = frameCursor / fps;
      frameCursor += shot.frame_count;
      const end = frameCursor / fps;
      state.timeline.push({
        shot,
        start,
        end,
        duration: end - start,
      });
    }
    state.totalDurationSec = frameCursor / fps;
  } else {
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
  }
  state.activeShotIdx = -1;
  state.hudMeta = { threatRevealSec: isLongform ? computeThreatRevealSec(state.timeline) : null };

  // Layout pre-pass: every graphic (and long-form HUD text) is measured BEFORE any frame renders,
  // so text that cannot fit is reported in the summary and the render job can fail fast.
  let graphicShotCount = 0;
  if (state.timeline.some((entry) => entry.shot && entry.shot.graphic)) {
    graphicShotCount = layoutStoryboardGraphics(state.hudCtx, width, height, storyboard, state.brand).graphicShots;
  }
  if (isLongform) {
    prepassHudText(state.hudCtx, width, height, storyboard, {
      chapterLabel: state.options.chapterLabel,
      showWatermark: state.options.showWatermark,
    });
  }

  // Brand style build-time assertions (registered as blocking layout errors before any frame renders):
  //   - every phone_ui stays inside the safe zone with readable, fitting text and a valid red-flag target
  //   - the locked host only ever appears alone in host_studio
  state.phoneUiReport = prepassPhoneOverlays(state.hudCtx, width, height, storyboard, state.brand);
  for (const entry of state.timeline) {
    const actors = Array.isArray(entry.shot.actors) ? entry.shot.actors : [];
    if (actors.some((a) => a && a.role === "host") && (entry.shot.set_id !== "host_studio" || actors.length !== 1)) {
      registerOverflow(
        entry.shot.shot_id,
        "host_lock",
        "",
        `${HOST_WHITE_INVESTIGATOR.id} may only appear alone in set 'host_studio'`
      );
    }
  }

  if (state.timeline.length > 0) {
    renderFrame(0);
  }

  return {
    totalDurationSec: state.totalDurationSec,
    shotCount: state.timeline.length,
    distinctSets: Array.from(
      new Set(state.timeline.map((s) => s.shot.set_id).filter((id) => id !== null && id !== undefined))
    ),
    availableSetsCount: ALL_SET_IDS.length,
    width,
    height,
    loadedFonts: document.fonts ? document.fonts.size : 0,
    graphicShotCount,
    styleGuide: styleGuideSummary(),
    overflow: getOverflowReport(),
  };
}

function styleGuideSummary() {
  const scammer = state.cast ? state.cast.scammer : null;
  return {
    host: HOST_WHITE_INVESTIGATOR.id,
    hostOutfit: [...HOST_WHITE_INVESTIGATOR.extras],
    attacker: scammer ? scammer.persona : null,
    attackerId: scammer ? scammer.archetypeId : null,
    attackerStatusPill: scammer ? scammer.statusPill : null,
    phoneUi: state.phoneUiReport,
  };
}

function renderGraphicFrame(entry, shot, localT, t) {
  const ctx = state.hudCtx;
  ctx.clearRect(0, 0, state.width, state.height);
  renderGraphic(ctx, state.width, state.height, shot.graphic, {
    localT,
    duration: entry.duration,
    globalT: t,
    brand: state.brand,
    storyboard: state.storyboard,
    shot,
  });
  renderHud(ctx, state.width, state.height, {
    brand: state.brand,
    shot,
    localT,
    duration: entry.duration,
    isFrozen: false,
    storyboard: state.storyboard,
    showWatermark: state.options.showWatermark,
    showDebugSetTag: state.options.showDebugSetTag,
    chapterLabel: state.options.chapterLabel,
    globalTimeSec: t,
    totalDurationSec: state.totalDurationSec,
    skipClear: true,
    isGraphicShot: true,
    threatRevealSec: state.hudMeta.threatRevealSec,
  });
  state.framesRendered += 1;
  return {
    shotId: shot.shot_id,
    setId: null,
    graphicType: typeof shot.graphic.type === "string" ? shot.graphic.type : null,
    localT: Number(localT.toFixed(4)),
    isFrozen: false,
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

  // v2 long-form 2D graphic: skip every 3D update and the WebGL render (big speed win).
  if (shot.graphic) {
    return renderGraphicFrame(entry, shot, localT, t);
  }

  const isFrozen = shot.camera_move === "freeze_frame" && localT <= MAX_FREEZE_HOLD_SEC;
  const animT = isFrozen ? 0.22 : localT;

  updateScreenSurface(state.screenSurface, shot.screen_ui || null, animT, entry.duration);

  if (state.activeSet) {
    state.activeSet.update(isFrozen ? 0.22 : t);
  }

  for (const actor of state.activeActors) {
    updateBlockyCharacter(actor, localT, t, isFrozen);
  }

  if (state.floatingPhone) {
    state.floatingPhone.position.y = 2.38 + Math.sin(animT * 2.6) * 0.04;
  }

  for (const prop of state.activeProps) {
    prop.update(animT);
  }

  const isPhoneHero = shot.set_id === "giant_phone_ui";
  const phoneUi = shot.phone_ui && typeof shot.phone_ui === "object" ? shot.phone_ui : null;
  const isPortraitFrame = state.height >= state.width;
  // ONLY aim phone_close_up directly at a screenAnchor when a real screen_ui is present!
  let screenAnchor = null;
  if (isPhoneHero) {
    screenAnchor = state.activeSet ? state.activeSet.screenAnchor : null;
  } else if (shot.screen_ui && !phoneUi) {
    if (state.activeSet && state.activeSet.screenAnchor) {
      screenAnchor = state.activeSet.screenAnchor;
    } else if (state.floatingPhone) {
      screenAnchor = {
        pos: state.floatingPhone.position.clone(),
        closeDist: state.width < state.height ? 5.6 : 4.2,
      };
    }
  }

  const setRepeatIndex = state.timeline
    .slice(0, idx)
    .filter((item) => item.shot.set_id === shot.set_id).length;
  const primaryFace =
    state.activeActors.length > 0 ? state.activeActors[0].spec.face || "calm" : "calm";

  updateCamera(state.camera, {
    move: shot.camera_move,
    localT,
    duration: entry.duration,
    aspect: state.width / state.height,
    screenAnchor,
    shotIndex: idx,
    isPhoneHero,
    hasActors: state.activeActors.length > 0,
    actorCount: state.activeActors.length,
    primaryFace,
    beat: shot.beat || null,
    setRepeatIndex,
    isSplitScreen: shot.set_id === "split_screen_call",
    isHostStudio: shot.set_id === "host_studio",
    // Mode 1 (host + floating phone): the solo character stands left-of-centre, clear of the phone.
    actorAnchorX:
      phoneUi && phoneUi.mode !== "takeover" && state.activeActors.length === 1
        ? PHONE_OVERLAY_LAYOUT[isPortraitFrame ? "portrait" : "landscape"].actorAnchorX
        : null,
  });

  state.renderer.render(state.scene, state.camera);

  renderHud(state.hudCtx, state.width, state.height, {
    brand: state.brand,
    shot,
    shotIndex: idx,
    localT,
    duration: entry.duration,
    isFrozen,
    storyboard: state.storyboard,
    showWatermark: state.options.showWatermark,
    showDebugSetTag: state.options.showDebugSetTag,
    chapterLabel: state.options.chapterLabel,
    globalTimeSec: t,
    totalDurationSec: state.totalDurationSec,
    threatRevealSec: state.hudMeta.threatRevealSec,
    // The readable 2D phone sits above the scene grade but below the brand badge / status pill.
    drawMidLayer: phoneUi
      ? () =>
          drawPhoneOverlay(state.hudCtx, state.width, state.height, phoneUi, {
            localT,
            duration: entry.duration,
            globalT: t,
            brand: state.brand,
            storyboard: state.storyboard,
            shot,
            continued: phoneUiContinues(idx),
          })
      : null,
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
    grade: state.grade ? state.grade.name : null,
    styleGuide: styleGuideSummary(),
    cast: state.cast
      ? Object.fromEntries(
          Object.entries(state.cast).map(([role, look]) => [
            role,
            `${look.persona || "auto"}:${look.hair}/${look.accessory}/${(look.extras || []).join("+") || "-"}`,
          ])
        )
      : null,
  };
}

window.initScene = initScene;
window.renderFrame = renderFrame;
window.getSceneStats = getSceneStats;
window.getOverflowReport = getOverflowReport;
