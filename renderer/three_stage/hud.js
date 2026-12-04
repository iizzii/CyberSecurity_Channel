/**
 * Crisp 2D HUD overlay renderer strictly honoring 9:16 platform safe zones:
 *   top >= 220px, bottom >= 420px, left >= 60px, right >= 160px (at 1080x1920)
 *
 * Also supports 16:9 long-form broadcast side-panel chrome.
 * Uses vendored Montserrat + NotoEmoji + NotoSansSymbols2 fonts. Zero raw URLs.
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

const DEFAULT_SAFE_9X16 = {
  top: 220,
  bottom: 420,
  left: 60,
  right: 160,
};

/**
 * Draw safe-zone HUD elements onto the transparent `#hud-canvas` for the current frame.
 */
export function renderHud(ctx, width, height, state) {
  const {
    brand,
    shot,
    localT,
    duration,
    isFrozen,
    storyboard,
    showWatermark = true,
    showDebugSetTag = false,
  } = state;

  ctx.clearRect(0, 0, width, height);
  if (!shot) return;

  const isPortrait = height >= width;
  const scale = isPortrait ? width / 1080 : height / 1080;
  const safeCfg = brand?.video?.safe_zone_9x16 || DEFAULT_SAFE_9X16;
  const safeLeft = isPortrait ? Math.max(safeCfg.left, 60) * scale : 48 * scale;
  const safeRight = isPortrait ? width - Math.max(safeCfg.right, 160) * scale : width - 48 * scale;
  const safeTop = isPortrait ? Math.max(safeCfg.top, 220) * scale : 36 * scale;
  const safeBottom = isPortrait ? height - Math.max(safeCfg.bottom, 420) * scale : height - 48 * scale;
  const safeW = Math.max(safeRight - safeLeft, 80 * scale);
  const safeCenterX = safeLeft + safeW / 2;

  const channelName = (brand?.channel?.name || "TRAPBLOCK").toUpperCase();
  const primaryAccent = brand?.colors?.primary_accent || "#FFE600";
  const secondaryAccent = brand?.colors?.secondary_accent || "#00E5FF";
  const dangerRed = brand?.colors?.danger_red || "#FF2E4C";
  const pulse = 0.5 + 0.5 * Math.sin(localT * Math.PI * 5.0);

  // Subtle dark cinematic edge vignette (keeps center crisp and vivid)
  const vig = ctx.createRadialGradient(
    width / 2,
    height / 2,
    Math.min(width, height) * 0.34,
    width / 2,
    height / 2,
    Math.max(width, height) * 0.72
  );
  vig.addColorStop(0, "rgba(0,0,0,0)");
  vig.addColorStop(1, isFrozen ? "rgba(180,10,38,0.34)" : "rgba(5,9,20,0.28)");
  ctx.fillStyle = vig;
  ctx.fillRect(0, 0, width, height);

  // Brief impact flash on freeze_frame or shake_impact entry
  if ((shot.camera_move === "freeze_frame" || shot.camera_move === "shake_impact") && localT < 0.14) {
    const alpha = (1 - localT / 0.14) * 0.32;
    ctx.fillStyle = `rgba(255, 255, 255, ${alpha.toFixed(3)})`;
    ctx.fillRect(0, 0, width, height);
  }

  // Subtle top brand pill strictly inside safe zone
  if (showWatermark) {
    const pillH = 44 * scale;
    const pillW = 216 * scale;
    const px = safeLeft;
    const py = safeTop;
    ctx.save();
    ctx.fillStyle = "rgba(11, 15, 26, 0.76)";
    drawRoundedRect(ctx, px, py, pillW, pillH, 12 * scale);
    ctx.fill();
    ctx.strokeStyle = secondaryAccent;
    ctx.lineWidth = Math.max(1.5, 2.5 * scale);
    ctx.stroke();

    // Accent dot
    ctx.fillStyle = dangerRed;
    ctx.beginPath();
    ctx.arc(px + 22 * scale, py + pillH / 2, 7 * scale, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = "#FFFFFF";
    ctx.font = `800 ${Math.round(21 * scale)}px ${FONT_STACK}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(channelName, px + 38 * scale, py + pillH / 2 + 1 * scale);
    ctx.restore();
  }

  // Optional live draining bank/crypto counter pill (upper safe zone, never overlaps captions)
  const ui = shot.screen_ui;
  const hasDrain =
    ui &&
    (ui.type === "bank_balance" || ui.type === "crypto_drain") &&
    typeof ui.amount_start === "number" &&
    typeof ui.amount_end === "number";

  let nextTopY = safeTop + 64 * scale;

  if (hasDrain) {
    const progress = clamp(localT / Math.max(duration, 0.01), 0, 1);
    const val = lerp(ui.amount_start, ui.amount_end, easeOutCubic(clamp(progress * 1.15, 0, 1)));
    const delta = val - ui.amount_start;
    const cardW = Math.min(safeW, 430 * scale);
    const cardH = 104 * scale;
    const cx = safeCenterX - cardW / 2;
    const cy = nextTopY;

    ctx.save();
    ctx.fillStyle = "rgba(11, 15, 26, 0.88)";
    drawRoundedRect(ctx, cx, cy, cardW, cardH, 18 * scale);
    ctx.fill();
    ctx.strokeStyle = dangerRed;
    ctx.lineWidth = Math.max(2, 4 * scale);
    ctx.stroke();

    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#FF4D6A";
    ctx.font = `800 ${Math.round(44 * scale)}px ${FONT_STACK}`;
    ctx.fillText(formatCurrency(val), safeCenterX, cy + 40 * scale);

    ctx.fillStyle = primaryAccent;
    ctx.font = `800 ${Math.round(22 * scale)}px ${FONT_STACK}`;
    ctx.fillText(`${formatCurrency(delta)} LIVE DRAIN`, safeCenterX, cy + 79 * scale);
    ctx.restore();

    nextTopY += cardH + 18 * scale;
  }

  // Punchy HUD label stamp (e.g. "RED FLAG!", "FAKE TEXT?", "-$4,500", or auto "HOLD UP!" on freeze)
  const labelText =
    shot.hud_label || (shot.camera_move === "freeze_frame" ? "HOLD UP!" : null);
  if (labelText && !hasDrain) {
    const pop = easeOutBack(clamp(localT / 0.22, 0, 1));
    const upper = String(labelText).toUpperCase();
    const isDanger =
      upper.includes("RED FLAG") ||
      upper.includes("FAKE") ||
      upper.includes("SCAM") ||
      upper.includes("HOLD UP") ||
      upper.includes("-$") ||
      upper.includes("ALERT");

    ctx.save();
    ctx.font = `800 ${Math.round(42 * scale)}px ${FONT_STACK}`;
    const textW = ctx.measureText(upper).width;
    const boxW = Math.min(safeW - 8 * scale, textW + 58 * scale);
    const boxH = 74 * scale;
    const centerY = nextTopY + boxH / 2 + 8 * scale;

    ctx.translate(safeCenterX, centerY);
    ctx.rotate(isDanger ? -0.045 : 0.02);
    ctx.scale(0.82 + 0.18 * pop + pulse * 0.025, 0.82 + 0.18 * pop + pulse * 0.025);

    ctx.fillStyle = isDanger ? "rgba(255, 36, 70, 0.94)" : "rgba(17, 24, 39, 0.92)";
    drawRoundedRect(ctx, -boxW / 2, -boxH / 2, boxW, boxH, 16 * scale);
    ctx.fill();
    ctx.strokeStyle = isDanger ? primaryAccent : secondaryAccent;
    ctx.lineWidth = Math.max(2, 4.5 * scale);
    ctx.stroke();

    ctx.fillStyle = "#FFFFFF";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const fittedFont = textW > boxW - 28 * scale ? Math.round(30 * scale) : Math.round(40 * scale);
    ctx.font = `800 ${fittedFont}px ${FONT_STACK}`;
    ctx.fillText(upper, 0, 2 * scale, boxW - 24 * scale);
    ctx.restore();
  }

  // Optional 16:9 side telemetry rail (for long-form previews)
  if (!isPortrait && storyboard?.threat_level) {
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
    const tagH = 56 * scale;
    const tagW = Math.min(safeW, 680 * scale);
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
    ctx.font = `800 ${Math.round(28 * scale)}px ${FONT_STACK}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(shot.set_id, safeCenterX, ty + tagH / 2 + 1 * scale, tagW - 20 * scale);
    ctx.restore();
  }
}
