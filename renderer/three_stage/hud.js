/**
 * Crisp 2D HUD overlay renderer (brand style guide, reference A) for 9:16 Shorts:
 *   - Top-left brand badge:   `● TRAPBLOCK | SHORT` dark translucent pill with a glowing red dot (y ~ 3.3%)
 *   - Top-center status pill: crimson-bordered dark pill (CRITICAL THREAT, PHISHING ATTACK, SIM BROADCAST,
 *                             AUTH BYPASSED, DATA DRAIN) or cyan-bordered DEFENSE ACTION, y = 10.4%..13.3%
 *                             (always below the top 10% margin, above the floating phone at >= 16%)
 *   - 2D phone UI band:       PIP y = 16%..51% / takeover y = 16.5%..72% (drawn by graphics.js)
 *   - Karaoke captions:       y = 74%..80% (burned by FFmpeg/ASS; never under the Shorts / Reels buttons)
 * No green is ever used on threat HUD elements (crimson = threat, cyan = defense / neutral).
 *
 * v2 LONG-FORM layer (only when storyboard.longform === true on a 16:9 canvas; the Shorts and
 * v1 paths below are unchanged):
 *   - Top-left brand pill + measured, auto-fit chapter breadcrumb (never squashed or cut).
 *   - Top hairline shows GLOBAL documentary progress with tick marks at chapter_marks.
 *   - Top-right compact animated THREAT meter (trap) or DEFENSE MODE pill (defense); hidden on
 *     title cards and the end screen, slides in once after the title card.
 *   - No top-center label pill; 3D shots get a subtle auto-hiding beat_label lower-third.
 *   - freeze_frame shots keep the red vignette + white flash plus a short FREEZE stamp.
 */

import {
  FONT_STACK,
  clamp,
  drawRoundedRect,
  easeOutBack,
  easeOutCubic,
  formatCurrency,
  lerp,
} from "./materials.js";
import { drawIcon, fitText, normalizeText, resolvePalette, rgba, threatSegmentColor } from "./graphics.js";

const DEFAULT_SAFE_9X16 = {
  top: 220,
  bottom: 384,
  left: 60,
  right: 160,
};

// Brand HUD geometry (fractions of the 9:16 frame; mirrors config/style_guide.json -> hud)
const BRAND_BADGE_X_9X16 = 0.042;
const BRAND_BADGE_Y_9X16 = 0.033;
const STATUS_PILL_TOP_9X16 = 0.104;
const STATUS_PILL_HEIGHT_9X16 = 0.029;
const CRIMSON = "#FF0033";
const CYAN = "#00E5FF";

const LONGFORM_METER_SLIDE_SEC = 0.55;
const revealStartCache = new WeakMap();

function posMod(value, mod) {
  const r = value % mod;
  return r < 0 ? r + mod : r;
}

function isTitleOrEndShot(shot) {
  if (!shot) return false;
  const type = shot.graphic && typeof shot.graphic === "object" ? shot.graphic.type : null;
  return shot.kind === "card" || shot.kind === "end_screen" || type === "title_card" || type === "end_screen";
}

function isEndScreenShot(shot) {
  if (!shot) return false;
  const type = shot.graphic && typeof shot.graphic === "object" ? shot.graphic.type : null;
  return shot.kind === "end_screen" || type === "end_screen";
}

function shotDurationSec(shot) {
  const raw =
    shot.actual_duration_sec !== undefined && shot.actual_duration_sec !== null
      ? shot.actual_duration_sec
      : shot.duration_sec || 2.0;
  return Number(raw) || 0;
}

function longformChapterKind(storyboard) {
  const kind = storyboard ? storyboard.chapter_kind : null;
  if (kind === "intro" || kind === "trap" || kind === "defense") return kind;
  const lvl = storyboard ? storyboard.threat_level : null;
  return lvl !== null && lvl !== undefined && Number.isFinite(Number(lvl)) ? "trap" : "intro";
}

/** Chapter time at which the top-right status badge slides in (first non-card shot). */
function threatRevealStartSec(storyboard, explicitSec) {
  if (Number.isFinite(explicitSec)) return explicitSec;
  if (!storyboard || typeof storyboard !== "object") return 0;
  if (revealStartCache.has(storyboard)) return revealStartCache.get(storyboard);
  let cursor = 0;
  let start = 0;
  for (const s of storyboard.shots || []) {
    if (s && !isTitleOrEndShot(s)) {
      start = cursor;
      break;
    }
    cursor += s ? shotDurationSec(s) : 0;
  }
  revealStartCache.set(storyboard, start);
  return start;
}

function moodAccent(shot, pal) {
  const mood = String(shot.mood || shot.music_mood || "").toLowerCase();
  if (/defen|resolve|safe/.test(mood)) return pal.safe;
  if (/tension|tense|impact|freeze|silence|danger|alarm/.test(mood)) return pal.danger;
  return pal.secondary;
}

function fitBreadcrumb(ctx, text, scale) {
  return fitText(ctx, String(text).toUpperCase(), {
    maxWidth: 760 * scale,
    maxFont: 20 * scale,
    minFont: 16 * scale,
    weight: 700,
    maxLines: 1,
    lineHeight: 1.1,
    shotId: "hud",
    field: "chapter_label",
  });
}

function fitBeatLabel(ctx, text, scale, shotId) {
  return fitText(ctx, String(text).toUpperCase(), {
    maxWidth: 760 * scale,
    maxFont: 26 * scale,
    minFont: 20 * scale,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    shotId: shotId === undefined ? null : shotId,
    field: "beat_label",
  });
}

function fitThreatBadge(ctx, text, scale) {
  return fitText(ctx, String(text).toUpperCase(), {
    maxWidth: 200 * scale,
    maxFont: 15 * scale,
    minFont: 12 * scale,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    shotId: "hud",
    field: "threat_label",
  });
}

/**
 * Long-form HUD text pre-pass (breadcrumb, threat badge, every 3D beat_label) so HUD overflow is
 * registered during initScene, before any frame is rendered. No-op outside 16:9 long-form.
 */
export function prepassHudText(ctx, width, height, storyboard, options = {}) {
  if (!storyboard || storyboard.longform !== true || height >= width) return;
  const scale = height / 1080;
  const label = options.chapterLabel ? String(options.chapterLabel) : "";
  if (label && options.showWatermark !== false) fitBreadcrumb(ctx, label, scale);
  if (longformChapterKind(storyboard) === "trap" && normalizeText(storyboard.threat_label)) {
    fitThreatBadge(ctx, normalizeText(storyboard.threat_label), scale);
  }
  for (const shot of storyboard.shots || []) {
    if (shot && !shot.graphic && normalizeText(shot.beat_label)) {
      fitBeatLabel(ctx, normalizeText(shot.beat_label), scale, shot.shot_id);
    }
  }
}

function drawDocumentaryProgress(ctx, width, scale, storyboard, chapterTimeSec, accent) {
  const total = Number(storyboard.documentary_total_sec);
  if (!Number.isFinite(total) || total <= 0) return false;
  const offset = Number(storyboard.global_offset_sec);
  const base = Number.isFinite(offset) ? Math.max(0, offset) : 0;
  const frac = clamp((base + Math.max(0, chapterTimeSec)) / total, 0, 1);
  const barH = Math.max(3, Math.round(4 * scale));
  ctx.save();
  ctx.fillStyle = "rgba(148, 163, 184, 0.22)";
  ctx.fillRect(0, 0, width, barH);
  ctx.fillStyle = accent;
  ctx.fillRect(0, 0, Math.round(width * frac), barH);
  const marks = Array.isArray(storyboard.chapter_marks) ? storyboard.chapter_marks : [];
  const tickW = Math.max(2, Math.round(2 * scale));
  const tickH = barH + Math.max(2, Math.round(3 * scale));
  for (const raw of marks) {
    const m = Number(raw);
    if (!Number.isFinite(m) || m <= 0.0005 || m >= 0.9995) continue;
    const x = Math.round(width * m - tickW / 2);
    ctx.fillStyle = "rgba(11, 15, 26, 0.9)";
    ctx.fillRect(x - 1, 0, tickW + 2, barH);
    ctx.fillStyle = m <= frac ? "rgba(255, 255, 255, 0.85)" : "rgba(255, 255, 255, 0.45)";
    ctx.fillRect(x, 0, tickW, tickH);
  }
  ctx.restore();
  return true;
}

function drawLongformBreadcrumb(ctx, label, x, y, h, scale) {
  const fit = fitBreadcrumb(ctx, label, scale);
  if (!fit.lines.length) return;
  const text = fit.lines.join(" ");
  ctx.save();
  ctx.font = fit.font;
  const textW = ctx.measureText(text).width;
  const padX = 15 * scale;
  const w = textW + padX * 2;
  ctx.fillStyle = "rgba(11, 15, 26, 0.78)";
  drawRoundedRect(ctx, x, y, w, h, 10 * scale);
  ctx.fill();
  ctx.strokeStyle = "rgba(0, 229, 255, 0.52)";
  ctx.lineWidth = Math.max(1.2, 1.8 * scale);
  ctx.stroke();
  ctx.fillStyle = "#E2E8F0";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(text, x + padX, y + h / 2 + 0.5 * scale);
  ctx.restore();
}

function drawCompactThreatMeter(ctx, o) {
  const { storyboard, scale, right, top, timeSec, reveal, pal } = o;
  const level = clamp(Math.round(Number(storyboard.threat_level) || 0), 0, 10);
  const labelRaw = normalizeText(storyboard.threat_label);
  const badge = labelRaw ? fitThreatBadge(ctx, labelRaw, scale) : null;
  const h = 40 * scale;
  const pad = 14 * scale;
  const gap = 10 * scale;
  const segW = 10 * scale;
  const segH = 20 * scale;
  const segGap = 3 * scale;
  const segsW = 10 * segW + 9 * segGap;
  const titleFont = `800 ${15 * scale}px ${FONT_STACK}`;
  const valueFont = `800 ${18 * scale}px ${FONT_STACK}`;
  const valueText = `${level}/10`;
  const topColor = threatSegmentColor(pal, Math.max(0, level - 1));

  ctx.save();
  ctx.font = titleFont;
  const titleW = ctx.measureText("THREAT").width;
  ctx.font = valueFont;
  const valueW = ctx.measureText(valueText).width;
  let badgeText = "";
  let badgeW = 0;
  if (badge && badge.lines.length) {
    badgeText = badge.lines.join(" ");
    ctx.font = badge.font;
    badgeW = ctx.measureText(badgeText).width + 16 * scale;
  }
  const w = pad + titleW + gap + segsW + gap + valueW + (badgeW ? gap + badgeW : 0) + pad;
  const x = right - w + (1 - reveal) * (w + 60 * scale);
  const midY = top + h / 2;
  ctx.globalAlpha *= clamp(reveal * 1.4, 0, 1);

  ctx.fillStyle = "rgba(11, 15, 26, 0.8)";
  drawRoundedRect(ctx, x, top, w, h, h / 2);
  ctx.fill();
  ctx.strokeStyle = rgba(topColor, 0.75);
  ctx.lineWidth = Math.max(1.2, 2 * scale);
  ctx.stroke();

  let cx = x + pad;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.font = titleFont;
  ctx.fillStyle = pal.muted;
  ctx.fillText("THREAT", cx, midY + 0.5 * scale);
  cx += titleW + gap;

  const shimmer = Math.floor(posMod(timeSec * 4, level + 6));
  for (let i = 0; i < 10; i++) {
    const sx = cx + i * (segW + segGap);
    const lit = i < level;
    let a = lit ? 0.95 : 0.12;
    if (lit && i === level - 1) a = 0.7 + 0.3 * (0.5 + 0.5 * Math.sin(timeSec * 5.2));
    if (lit && i === shimmer) a = 1;
    ctx.fillStyle = lit ? rgba(threatSegmentColor(pal, i), a) : `rgba(255, 255, 255, ${a})`;
    drawRoundedRect(ctx, sx, midY - segH / 2, segW, segH, 2.5 * scale);
    ctx.fill();
    if (lit && i === shimmer) {
      ctx.fillStyle = "rgba(255, 255, 255, 0.45)";
      ctx.fill();
    }
  }
  cx += segsW + gap;

  ctx.font = valueFont;
  ctx.fillStyle = rgba(topColor, 1);
  ctx.fillText(valueText, cx, midY + 0.5 * scale);
  cx += valueW;

  if (badgeW) {
    cx += gap;
    const bh = 24 * scale;
    ctx.fillStyle = rgba(topColor, 1);
    drawRoundedRect(ctx, cx, midY - bh / 2, badgeW, bh, bh / 2);
    ctx.fill();
    ctx.font = badge.font;
    ctx.fillStyle = "#0B0F1A";
    ctx.fillText(badgeText, cx + 8 * scale, midY + 0.5 * scale);
  }
  ctx.restore();
}

function drawDefenseModePill(ctx, o) {
  const { scale, right, top, timeSec, reveal, pal } = o;
  const h = 40 * scale;
  const pad = 14 * scale;
  const iconSize = 24 * scale;
  const iconGap = 10 * scale;
  const text = "DEFENSE MODE";
  const font = `800 ${16 * scale}px ${FONT_STACK}`;
  ctx.save();
  ctx.font = font;
  const tw = ctx.measureText(text).width;
  const w = pad + iconSize + iconGap + tw + pad;
  const x = right - w + (1 - reveal) * (w + 60 * scale);
  const glow = 0.5 + 0.5 * Math.sin(timeSec * 3.2);
  ctx.globalAlpha *= clamp(reveal * 1.4, 0, 1);
  ctx.fillStyle = "rgba(11, 15, 26, 0.8)";
  drawRoundedRect(ctx, x, top, w, h, h / 2);
  ctx.fill();
  ctx.fillStyle = rgba(pal.safe, 0.14);
  ctx.fill();
  ctx.strokeStyle = rgba(pal.safe, 0.6 + 0.3 * glow);
  ctx.lineWidth = Math.max(1.2, 2 * scale);
  ctx.stroke();
  drawIcon(ctx, "shield", x + pad + iconSize / 2, top + h / 2, iconSize, pal.safe, { lineWidth: 9 });
  ctx.font = font;
  ctx.fillStyle = pal.safe;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(text, x + pad + iconSize + iconGap, top + h / 2 + 0.5 * scale);
  ctx.restore();
}

function drawLongformStatus(ctx, o) {
  const { storyboard, shot, timeSec, revealSec } = o;
  if (isTitleOrEndShot(shot)) return;
  const kind = longformChapterKind(storyboard);
  if (kind === "intro") return;
  const reveal = easeOutCubic(clamp((timeSec - revealSec) / LONGFORM_METER_SLIDE_SEC, 0, 1));
  if (reveal <= 0) return;
  if (kind === "defense") {
    drawDefenseModePill(ctx, { ...o, reveal });
  } else {
    drawCompactThreatMeter(ctx, { ...o, reveal });
  }
}

function drawBeatLowerThird(ctx, o) {
  const { shot, localT, duration, scale, height, pal } = o;
  const raw = normalizeText(shot.beat_label);
  if (!raw) return;
  const inStart = 0.15;
  const inDur = 0.38;
  const outStart = Math.min(duration - 0.35, 3.4);
  const outDur = 0.3;
  if (outStart - (inStart + inDur) < 0.5) return;
  if (localT < inStart || localT >= outStart + outDur) return;
  const pin = easeOutCubic(clamp((localT - inStart) / inDur, 0, 1));
  const pout = clamp((localT - outStart) / outDur, 0, 1);
  const vis = pin * (1 - pout * pout);
  if (vis <= 0.001) return;

  const fit = fitBeatLabel(ctx, raw, scale, shot.shot_id);
  const text = fit.lines.join(" ");
  ctx.save();
  ctx.font = fit.font;
  const tw = ctx.measureText(text).width;
  const barW = 6 * scale;
  const padL = 22 * scale;
  const padR = 26 * scale;
  const h = 58 * scale;
  const w = barW + padL + tw + padR;
  const x = 64 * scale - (1 - pin) * 70 * scale - pout * 40 * scale;
  const y = height - 150 * scale;
  const accent = moodAccent(shot, pal);
  ctx.globalAlpha *= vis;
  ctx.fillStyle = "rgba(11, 15, 26, 0.8)";
  drawRoundedRect(ctx, x, y, w, h, 12 * scale);
  ctx.fill();
  ctx.strokeStyle = "rgba(255, 255, 255, 0.1)";
  ctx.lineWidth = Math.max(1, 1.5 * scale);
  ctx.stroke();
  ctx.fillStyle = accent;
  drawRoundedRect(ctx, x, y, barW, h, Math.min(3 * scale, barW / 2));
  ctx.fill();
  const ul = tw * easeOutCubic(clamp((localT - inStart - 0.1) / 0.5, 0, 1));
  ctx.fillStyle = rgba(accent, 0.85);
  ctx.fillRect(x + barW + padL, y + h - 12 * scale, ul, Math.max(1, 2 * scale));
  ctx.fillStyle = "#FFFFFF";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(text, x + barW + padL, y + h / 2 - 2 * scale);
  ctx.restore();
}

function drawFreezeStamp(ctx, o) {
  const { localT, width, height, scale, pal } = o;
  if (localT > 1.3) return;
  const pin = clamp(localT / 0.2, 0, 1);
  const sc = lerp(1.4, 1, easeOutBack(pin));
  const fade = 1 - clamp((localT - 1.05) / 0.25, 0, 1);
  const alpha = clamp(pin * 1.6, 0, 1) * fade;
  if (alpha <= 0.001) return;
  const text = "FREEZE";
  ctx.save();
  ctx.translate(width / 2, height * 0.46);
  ctx.rotate(-0.07);
  ctx.scale(sc, sc);
  ctx.globalAlpha *= alpha * 0.94;
  ctx.font = `800 ${Math.round(66 * scale)}px ${FONT_STACK}`;
  const tw = ctx.measureText(text).width;
  const w = tw + 70 * scale;
  const h = 104 * scale;
  ctx.fillStyle = "rgba(255, 0, 51, 0.16)";
  drawRoundedRect(ctx, -w / 2, -h / 2, w, h, 14 * scale);
  ctx.fill();
  ctx.strokeStyle = pal.danger;
  ctx.lineWidth = Math.max(2, 7 * scale);
  ctx.stroke();
  ctx.lineWidth = Math.max(1, 2.5 * scale);
  drawRoundedRect(ctx, -w / 2 + 10 * scale, -h / 2 + 10 * scale, w - 20 * scale, h - 20 * scale, 8 * scale);
  ctx.stroke();
  ctx.fillStyle = "#FFFFFF";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, 0, 2 * scale);
  ctx.restore();
}

export function renderHud(ctx, width, height, state) {
  const {
    brand,
    shot,
    shotIndex = 0,
    localT,
    duration,
    isFrozen,
    storyboard,
    showWatermark = true,
    showDebugSetTag = false,
    chapterLabel = null,
    globalTimeSec = 0,
    totalDurationSec = 0,
    skipClear = false,
    isGraphicShot = false,
    threatRevealSec = null,
    drawMidLayer = null,
  } = state;

  if (!skipClear) {
    ctx.clearRect(0, 0, width, height);
  }
  if (!shot) return;

  const isPortrait = height >= width;
  const isLongform = !isPortrait && storyboard?.longform === true;
  const scale = isPortrait ? width / 1080 : height / 1080;
  const safeCfg = brand?.video?.safe_zone_9x16 || DEFAULT_SAFE_9X16;
  const safeLeft = isPortrait ? Math.max(safeCfg.left, 60) * scale : 48 * scale;
  const safeRight = isPortrait ? width - Math.max(safeCfg.right, 160) * scale : width - 48 * scale;
  const safeTop = isPortrait ? Math.max(safeCfg.top, 220) * scale : 36 * scale;
  const safeBottom = isPortrait ? height - Math.max(safeCfg.bottom, 384) * scale : height - 48 * scale;
  const safeW = Math.max(safeRight - safeLeft, 80 * scale);
  const safeCenterX = safeLeft + safeW / 2;

  const channelName = (brand?.channel?.name || "TRAPBLOCK").toUpperCase();
  const primaryAccent = brand?.colors?.primary_accent || "#FFE600";
  const secondaryAccent = brand?.colors?.secondary_accent || "#00E5FF";
  const dangerRed = brand?.colors?.danger_red || "#FF0033";
  const safeGreen = brand?.colors?.safe_green || "#00E676";
  const pulse = 0.5 + 0.5 * Math.sin(localT * Math.PI * 5.0);

  // 2D documentary graphics paint their own backdrop: never darken them with the vignette/flash.
  if (!isGraphicShot) {
    const moodStr = String(shot.mood || shot.music_mood || shot.beat || "").toLowerCase();
    const isDangerMood =
      isFrozen ||
      shot.camera_move === "shake_impact" ||
      /tension|tense|impact|freeze|danger|alarm|twist/.test(moodStr);
    const isSafeMood =
      !isDangerMood &&
      (shot.screen_ui?.type === "safe_verified_site" || /defen|resolve|safe|protect/.test(moodStr));

    // Mood-aware atmospheric vignette + subtle rim-light contrast grade
    const vig = ctx.createRadialGradient(
      width / 2,
      height * (isPortrait ? 0.46 : 0.5),
      Math.min(width, height) * 0.34,
      width / 2,
      height * (isPortrait ? 0.46 : 0.5),
      Math.max(width, height) * 0.74
    );
    vig.addColorStop(0, "rgba(0,0,0,0)");
    vig.addColorStop(
      0.72,
      isFrozen
        ? "rgba(140,12,36,0.14)"
        : isDangerMood
          ? "rgba(70,8,24,0.09)"
          : isSafeMood
            ? "rgba(4,48,54,0.08)"
            : "rgba(5,9,20,0.08)"
    );
    vig.addColorStop(
      1,
      isFrozen
        ? "rgba(180,10,38,0.38)"
        : isDangerMood
          ? "rgba(92,10,28,0.30)"
          : isSafeMood
            ? "rgba(4,40,48,0.28)"
            : "rgba(5,9,20,0.30)"
    );
    ctx.fillStyle = vig;
    ctx.fillRect(0, 0, width, height);

    // Subtle top/bottom contrast cushions so HUD pills & kinetic captions always pop crisply
    if (isPortrait) {
      const topGrad = ctx.createLinearGradient(0, 0, 0, height * 0.24);
      topGrad.addColorStop(0, "rgba(4, 7, 16, 0.26)");
      topGrad.addColorStop(1, "rgba(4, 7, 16, 0)");
      ctx.fillStyle = topGrad;
      ctx.fillRect(0, 0, width, height * 0.24);

      const botGrad = ctx.createLinearGradient(0, height * 0.66, 0, height);
      botGrad.addColorStop(0, "rgba(4, 7, 16, 0)");
      botGrad.addColorStop(0.45, "rgba(4, 7, 16, 0.16)");
      botGrad.addColorStop(1, "rgba(4, 7, 16, 0.32)");
      ctx.fillStyle = botGrad;
      ctx.fillRect(0, height * 0.66, width, height * 0.34);
    }

    // Snappy directional whip-pan motion streaks & luminance sweep on entry (localT < 0.16s)
    if (shot.camera_move === "whip_pan" && localT < 0.16) {
      const u = clamp(localT / 0.16, 0, 1);
      const fade = (1 - easeOutCubic(u));
      const dir = shotIndex % 2 === 0 ? -1 : 1;
      ctx.save();
      // Subtle directional edge sheen
      const sweepGrad = ctx.createLinearGradient(dir < 0 ? 0 : width, 0, dir < 0 ? width : 0, 0);
      sweepGrad.addColorStop(0, `rgba(0, 229, 255, ${(fade * 0.20).toFixed(3)})`);
      sweepGrad.addColorStop(0.35, `rgba(255, 255, 255, ${(fade * 0.10).toFixed(3)})`);
      sweepGrad.addColorStop(1, "rgba(255, 255, 255, 0)");
      ctx.fillStyle = sweepGrad;
      ctx.fillRect(0, 0, width, height);

      // Crisp horizontal kinetic speed lines
      ctx.strokeStyle = `rgba(255, 255, 255, ${(fade * 0.36).toFixed(3)})`;
      ctx.lineCap = "round";
      const lineCount = 7;
      for (let i = 0; i < lineCount; i++) {
        const yFrac = 0.18 + (i / (lineCount - 1)) * 0.64;
        const ly = height * yFrac;
        const len = width * (0.28 + ((i * 37) % 10) * 0.035) * fade;
        const startX = dir < 0 ? width * (0.04 + u * 0.45) : width * (0.96 - u * 0.45);
        ctx.lineWidth = Math.max(1.5, (2.2 + (i % 3) * 1.1) * scale);
        ctx.beginPath();
        ctx.moveTo(startX, ly);
        ctx.lineTo(startX - dir * len, ly);
        ctx.stroke();
      }
      ctx.restore();
    }

    // Impact punch on shake_impact entry: white pop + crimson shock frame
    if (shot.camera_move === "shake_impact" && localT < 0.22) {
      if (localT < 0.09) {
        const whiteA = (1 - localT / 0.09) * 0.26;
        ctx.fillStyle = `rgba(255, 255, 255, ${whiteA.toFixed(3)})`;
        ctx.fillRect(0, 0, width, height);
      }
      const redFade = 1 - easeOutCubic(clamp(localT / 0.22, 0, 1));
      ctx.save();
      ctx.strokeStyle = `rgba(255, 0, 51, ${(redFade * 0.72).toFixed(3)})`;
      ctx.lineWidth = Math.max(4, 14 * scale * redFade);
      ctx.strokeRect(0, 0, width, height);
      ctx.restore();
    }

    // Freeze-frame entry flash + active alert edge frame while frozen
    if (shot.camera_move === "freeze_frame") {
      if (localT < 0.12) {
        const alpha = (1 - localT / 0.12) * 0.30;
        ctx.fillStyle = `rgba(255, 255, 255, ${alpha.toFixed(3)})`;
        ctx.fillRect(0, 0, width, height);
      }
      if (isFrozen) {
        ctx.save();
        ctx.strokeStyle = `rgba(255, 0, 51, ${(0.42 + 0.18 * pulse).toFixed(3)})`;
        ctx.lineWidth = Math.max(3, 8 * scale);
        ctx.strokeRect(4 * scale, 4 * scale, width - 8 * scale, height - 8 * scale);
        ctx.restore();
      }
    }

    // Subtle crisp beat-entry luminance settle on standard shot cuts (skip first shot & cards)
    if (
      shotIndex > 0 &&
      !isTitleOrEndShot(shot) &&
      shot.camera_move !== "whip_pan" &&
      shot.camera_move !== "shake_impact" &&
      shot.camera_move !== "freeze_frame" &&
      localT < 0.08
    ) {
      const cutFade = (1 - localT / 0.08) * 0.10;
      ctx.fillStyle = `rgba(10, 18, 36, ${cutFade.toFixed(3)})`;
      ctx.fillRect(0, 0, width, height);
    }
  }

  // Mid layer hook: the brand 2D phone UI is painted above the scene grade (vignette, transition
  // flashes) and below the brand badge / status pill so HUD pills are never dimmed by a takeover.
  if (typeof drawMidLayer === "function") {
    ctx.save();
    drawMidLayer();
    ctx.restore();
  }

  // Sleek 16:9 documentary top progress hairline (long-form: GLOBAL documentary progress)
  if (!isPortrait && totalDurationSec > 0) {
    const drewGlobal =
      isLongform && drawDocumentaryProgress(ctx, width, scale, storyboard, globalTimeSec, secondaryAccent);
    if (!drewGlobal) {
      const frac = clamp(globalTimeSec / totalDurationSec, 0, 1);
      const barH = Math.max(3, Math.round(4 * scale));
      ctx.fillStyle = "rgba(148, 163, 184, 0.22)";
      ctx.fillRect(0, 0, width, barH);
      ctx.fillStyle = secondaryAccent;
      ctx.fillRect(0, 0, Math.round(width * frac), barH);
    }
  }

  // Top-left brand badge: subtle dark translucent rounded pill with a glowing red recording dot.
  //   9:16 -> `● TRAPBLOCK | SHORT`   16:9 -> `● TRAPBLOCK`
  const hideTopLeft = isLongform && isEndScreenShot(shot);
  if (showWatermark && !hideTopLeft) {
    const badgeText = isPortrait ? `${channelName} | SHORT` : channelName;
    const badgeFont = `800 ${Math.round((isPortrait ? 21 : 17) * scale)}px ${FONT_STACK}`;
    ctx.save();
    ctx.font = badgeFont;
    const badgeTextW = ctx.measureText(badgeText).width;
    ctx.restore();
    const pillH = (isPortrait ? 44 : 34) * scale;
    const pillW = isPortrait ? badgeTextW + 58 * scale : 186 * scale;
    const px = isPortrait ? BRAND_BADGE_X_9X16 * width : safeLeft;
    const py = isPortrait ? BRAND_BADGE_Y_9X16 * height : safeTop + 2 * scale;
    const dotX = px + (isPortrait ? 22 : 18) * scale;
    ctx.save();
    ctx.fillStyle = "rgba(8, 10, 16, 0.62)";
    drawRoundedRect(ctx, px, py, pillW, pillH, isPortrait ? 11 * scale : 10 * scale);
    ctx.fill();
    ctx.strokeStyle = "rgba(255, 255, 255, 0.36)";
    ctx.lineWidth = Math.max(1.1, 1.7 * scale);
    ctx.stroke();

    ctx.save();
    ctx.shadowColor = CRIMSON;
    ctx.shadowBlur = (8 + 5 * pulse) * scale;
    ctx.fillStyle = CRIMSON;
    ctx.beginPath();
    ctx.arc(dotX, py + pillH / 2, (isPortrait ? 6.5 : 5.5) * scale, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    ctx.fillStyle = "#FFFFFF";
    ctx.font = badgeFont;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(badgeText, px + (isPortrait ? 40 : 32) * scale, py + pillH / 2 + 0.5 * scale);
    ctx.restore();

    // Optional 16:9 chapter badge right beside the brand pill
    if (!isPortrait && chapterLabel) {
      if (isLongform) {
        // Measured + auto-fit (shrinks, never squashes or drops words; overflow is registered).
        drawLongformBreadcrumb(ctx, chapterLabel, px + pillW + 12 * scale, py, pillH, scale);
      } else {
        const chText = String(chapterLabel).toUpperCase().slice(0, 44);
        ctx.save();
        ctx.font = `700 ${Math.round(16 * scale)}px ${FONT_STACK}`;
        const chTextW = ctx.measureText(chText).width;
        const chW = Math.min(620 * scale, chTextW + 30 * scale);
        const chX = px + pillW + 12 * scale;
        ctx.fillStyle = "rgba(11, 15, 26, 0.78)";
        drawRoundedRect(ctx, chX, py, chW, pillH, 10 * scale);
        ctx.fill();
        ctx.strokeStyle = "rgba(0, 229, 255, 0.52)";
        ctx.lineWidth = Math.max(1.2, 1.8 * scale);
        ctx.stroke();

        ctx.fillStyle = "#E2E8F0";
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(chText, chX + 15 * scale, py + pillH / 2 + 0.5 * scale, chW - 24 * scale);
        ctx.restore();
      }
    }
  }

  // Only show floating drain HUD card for genuine >= $10 drains on NON-giant_phone_ui shots
  // (giant_phone_ui already renders the drain counter natively on the phone screen!)
  const ui = shot.screen_ui;
  const isPhoneHero = shot.set_id === "giant_phone_ui";
  const hasRealDrain =
    !isPhoneHero &&
    ui &&
    (ui.type === "bank_balance" || ui.type === "crypto_drain") &&
    typeof ui.amount_start === "number" &&
    typeof ui.amount_end === "number" &&
    ui.amount_start >= 10;

  // Status pill row: 9:16 -> y = 10.4% (just below the top 10% margin); 16:9 -> below the brand badge
  const badgeTopY = isPortrait ? STATUS_PILL_TOP_9X16 * height : safeTop + 52 * scale;

  if (hasRealDrain) {
    const progress = clamp(localT / Math.max(duration, 0.01), 0, 1);
    const val = lerp(ui.amount_start, ui.amount_end, easeOutCubic(clamp(progress * 1.15, 0, 1)));
    const delta = val - ui.amount_start;
    const cardW = Math.min(safeW, 390 * scale);
    const cardH = 74 * scale; // 9:16: y = 200..274px (clear of the floating phone at >= 313px)
    const cx = safeCenterX - cardW / 2;

    ctx.save();
    ctx.fillStyle = "rgba(11, 15, 26, 0.88)";
    drawRoundedRect(ctx, cx, badgeTopY, cardW, cardH, 14 * scale);
    ctx.fill();
    ctx.strokeStyle = dangerRed;
    ctx.lineWidth = Math.max(1.8, 3.5 * scale);
    ctx.stroke();

    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#FF4D6A";
    ctx.font = `800 ${Math.round(34 * scale)}px ${FONT_STACK}`;
    ctx.fillText(formatCurrency(val), safeCenterX, badgeTopY + 28 * scale);

    ctx.fillStyle = primaryAccent;
    ctx.font = `800 ${Math.round(18 * scale)}px ${FONT_STACK}`;
    ctx.fillText(`${formatCurrency(delta)} DRAINED`, safeCenterX, badgeTopY + 56 * scale);
    ctx.restore();
  }

  // Top-center status pill (brand style): glowing crimson-bordered dark pill for threats,
  // cyan-bordered for defense / verified states. Never green, never a solid red block.
  // Long-form never draws this top-center pill (nor the automatic "HOLD UP!" label).
  const labelText = isLongform
    ? null
    : shot.hud_label || (shot.camera_move === "freeze_frame" ? "HOLD UP!" : null);
  if (labelText && !hasRealDrain) {
    const pop = easeOutBack(clamp(localT / 0.2, 0, 1));
    const upper = String(labelText).toUpperCase().slice(0, 32);
    const isSafe =
      ui?.type === "safe_verified_site" ||
      upper.includes("OFFICIAL") ||
      upper.includes("VERIFIED") ||
      upper.includes("SAFE") ||
      upper.includes("DEFENSE") ||
      upper.includes("PROTECT");
    const border = isSafe ? CYAN : CRIMSON;

    ctx.save();
    const fontPx = Math.round(27 * scale);
    const spacing = 1.6 * scale;
    ctx.font = `800 ${fontPx}px ${FONT_STACK}`;
    const canSpace = "letterSpacing" in ctx;
    if (canSpace) ctx.letterSpacing = `${spacing.toFixed(2)}px`;
    const textW = ctx.measureText(upper).width;
    const maxBoxW = (isPortrait ? width * 0.8 : safeW) - 16 * scale;
    const boxW = Math.min(maxBoxW, textW + 52 * scale);
    const boxH = isPortrait ? STATUS_PILL_HEIGHT_9X16 * height : 54 * scale;
    const centerX = isPortrait ? width / 2 : safeCenterX;
    const centerY = badgeTopY + boxH / 2;

    ctx.translate(centerX, centerY);
    const sc = 0.9 + 0.1 * pop + pulse * 0.012;
    ctx.scale(sc, sc);

    ctx.fillStyle = isSafe ? "rgba(6, 16, 22, 0.88)" : "rgba(20, 7, 11, 0.88)";
    drawRoundedRect(ctx, -boxW / 2, -boxH / 2, boxW, boxH, 14 * scale);
    ctx.fill();
    ctx.save();
    ctx.shadowColor = border;
    ctx.shadowBlur = (12 + 8 * pulse) * scale;
    ctx.strokeStyle = border;
    ctx.lineWidth = Math.max(1.6, 3.4 * scale);
    drawRoundedRect(ctx, -boxW / 2, -boxH / 2, boxW, boxH, 14 * scale);
    ctx.stroke();
    ctx.restore();

    ctx.fillStyle = "#FFFFFF";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    if (textW > boxW - 28 * scale) {
      if (canSpace) ctx.letterSpacing = "0px";
      ctx.font = `800 ${Math.round(21 * scale)}px ${FONT_STACK}`;
    }
    ctx.fillText(upper, 0, 1 * scale, boxW - 24 * scale);
    if (canSpace) ctx.letterSpacing = "0px";
    ctx.restore();
  }

  if (isLongform) {
    // v2 long-form: compact top-right status + (3D only) FREEZE stamp and beat lower-third.
    const pal = resolvePalette(brand);
    drawLongformStatus(ctx, {
      storyboard,
      shot,
      scale,
      right: safeRight,
      top: safeTop - 1 * scale,
      timeSec: globalTimeSec,
      revealSec: threatRevealStartSec(storyboard, threatRevealSec),
      pal,
    });
    if (!isGraphicShot) {
      if (shot.camera_move === "freeze_frame") {
        drawFreezeStamp(ctx, { localT, width, height, scale, pal });
      }
      drawBeatLowerThird(ctx, { shot, localT, duration, scale, height, pal });
      // Subtle lower-right source citation badge during 3D documentary shots (never crowds beat lower-third or captions)
      const srcName = normalizeText(storyboard?.source_name);
      if (srcName && !isTitleOrEndShot(shot)) {
        const srcAlpha = clamp(localT / 0.45, 0, 1) * clamp((duration - localT) / 0.3, 0, 1) * 0.88;
        if (srcAlpha > 0.02) {
          const text = `SOURCE: ${srcName.toUpperCase()}`;
          ctx.save();
          ctx.globalAlpha = srcAlpha;
          ctx.font = `700 ${Math.round(14 * scale)}px ${FONT_STACK}`;
          const maxW = 460 * scale;
          const tw = Math.min(ctx.measureText(text).width, maxW - 28 * scale);
          const pillW = tw + 28 * scale;
          const pillH = 28 * scale;
          const sx = safeRight - pillW;
          const sy = safeBottom - pillH;
          ctx.fillStyle = "rgba(8, 12, 22, 0.72)";
          drawRoundedRect(ctx, sx, sy, pillW, pillH, 8 * scale);
          ctx.fill();
          ctx.strokeStyle = rgba(pal.secondary, 0.42);
          ctx.lineWidth = Math.max(1, 1.2 * scale);
          ctx.stroke();
          ctx.fillStyle = "#CBD5E1";
          ctx.textAlign = "left";
          ctx.textBaseline = "middle";
          ctx.fillText(text, sx + 14 * scale, sy + pillH / 2 + 0.5 * scale, maxW - 28 * scale);
          ctx.restore();
        }
      }
    }
    // Smooth documentary dip-to-dark on chapter boundaries (0.30s in/out, 0.45s final end-screen, capped at 0.86 so QA never sees flat black > 0.5s)
    if (totalDurationSec > 1.2) {
      const fadeInSec = 0.30;
      const isFinalChapter =
        Number.isFinite(Number(storyboard?.chapter_index)) &&
        Number.isFinite(Number(storyboard?.chapter_count)) &&
        Number(storyboard.chapter_index) >= Number(storyboard.chapter_count) - 1;
      const fadeOutSec = isFinalChapter && isEndScreenShot(shot) ? 0.45 : 0.30;
      let blackAlpha = 0;
      if (globalTimeSec < fadeInSec) {
        const u = clamp(globalTimeSec / fadeInSec, 0, 1);
        blackAlpha = Math.max(blackAlpha, (1 - easeOutCubic(u)) * 0.86);
      }
      const rem = totalDurationSec - globalTimeSec;
      if (rem < fadeOutSec) {
        const u = clamp(rem / fadeOutSec, 0, 1);
        blackAlpha = Math.max(blackAlpha, (1 - easeOutCubic(u)) * 0.86);
      }
      if (blackAlpha > 0.004) {
        ctx.save();
        ctx.fillStyle = `rgba(4, 7, 14, ${clamp(blackAlpha, 0, 0.86).toFixed(3)})`;
        ctx.fillRect(0, 0, width, height);
        ctx.restore();
      }
    }
  } else if (!isPortrait && storyboard?.threat_level) {
    // Optional 16:9 side telemetry rail
    const railW = 240 * scale;
    const railH = 120 * scale;
    const rx = safeRight - railW;
    const ry = safeTop;
    ctx.save();
    ctx.fillStyle = "rgba(11, 15, 26, 0.82)";
    drawRoundedRect(ctx, rx, ry, railW, railH, 14 * scale);
    ctx.fill();
    ctx.strokeStyle = dangerRed;
    ctx.lineWidth = Math.max(1.5, 2.5 * scale);
    ctx.stroke();
    ctx.fillStyle = "#A9B4CC";
    ctx.font = `700 ${Math.round(18 * scale)}px ${FONT_STACK}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText("THREAT LEVEL", rx + 18 * scale, ry + 16 * scale);
    ctx.fillStyle = primaryAccent;
    ctx.font = `800 ${Math.round(42 * scale)}px ${FONT_STACK}`;
    ctx.fillText(`${storyboard.threat_level}/10`, rx + 18 * scale, ry + 48 * scale);
    ctx.restore();
  }

  // Optional gallery contact-sheet label strictly inside bottom safe margin
  if (showDebugSetTag) {
    const tagH = 52 * scale;
    const tagW = Math.min(safeW, 660 * scale);
    const tx = safeCenterX - tagW / 2;
    const ty = safeBottom - tagH;
    ctx.save();
    ctx.fillStyle = "rgba(11, 15, 26, 0.88)";
    drawRoundedRect(ctx, tx, ty, tagW, tagH, 12 * scale);
    ctx.fill();
    ctx.strokeStyle = primaryAccent;
    ctx.lineWidth = Math.max(1.5, 3 * scale);
    ctx.stroke();
    ctx.fillStyle = "#FFFFFF";
    ctx.font = `800 ${Math.round(26 * scale)}px ${FONT_STACK}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const debugText = String(shot.set_id ?? shot.graphic?.type ?? "");
    ctx.fillText(debugText, safeCenterX, ty + tagH / 2 + 1 * scale, tagW - 20 * scale);
    ctx.restore();
  }
}
