/**
 * Crisp 2D HUD overlay renderer strictly honoring 9:16 platform safe zones AND
 * guaranteeing zero overlap with the hero 3D phone (y = 385..1245px on 1080x1920):
 *   - Top brand pill:       y = 222..256px
 *   - Top context badge:    y = 266..320px (strictly <= 324px -> >= 60px gap above phone bezel!)
 *   - 3D hero phone band:   y = 385..1245px (NEVER drawn over by HUD pills!)
 *   - Kinetic captions:     y = 1320..1440px (centered at 1380px, >= 75px below phone bezel!)
 *   - Bottom safe edge:     1500px (bottom margin = 420px)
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
    chapterLabel = null,
    globalTimeSec = 0,
    totalDurationSec = 0,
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
  const safeGreen = brand?.colors?.safe_green || "#00E676";
  const pulse = 0.5 + 0.5 * Math.sin(localT * Math.PI * 5.0);

  // Subtle dark cinematic edge vignette
  const vig = ctx.createRadialGradient(
    width / 2,
    height / 2,
    Math.min(width, height) * 0.36,
    width / 2,
    height / 2,
    Math.max(width, height) * 0.74
  );
  vig.addColorStop(0, "rgba(0,0,0,0)");
  vig.addColorStop(1, isFrozen ? "rgba(180,10,38,0.32)" : "rgba(5,9,20,0.24)");
  ctx.fillStyle = vig;
  ctx.fillRect(0, 0, width, height);

  // Brief impact flash on freeze_frame or shake_impact entry
  if ((shot.camera_move === "freeze_frame" || shot.camera_move === "shake_impact") && localT < 0.12) {
    const alpha = (1 - localT / 0.12) * 0.28;
    ctx.fillStyle = `rgba(255, 255, 255, ${alpha.toFixed(3)})`;
    ctx.fillRect(0, 0, width, height);
  }

  // Sleek 16:9 documentary top progress hairline
  if (!isPortrait && totalDurationSec > 0) {
    const frac = clamp(globalTimeSec / totalDurationSec, 0, 1);
    const barH = Math.max(3, Math.round(4 * scale));
    ctx.fillStyle = "rgba(148, 163, 184, 0.22)";
    ctx.fillRect(0, 0, width, barH);
    ctx.fillStyle = secondaryAccent;
    ctx.fillRect(0, 0, Math.round(width * frac), barH);
  }

  // Compact top brand pill strictly inside y = 222..256px (portrait) or top-left (landscape)
  if (showWatermark) {
    const pillH = 34 * scale;
    const pillW = 186 * scale;
    const px = safeLeft;
    const py = safeTop + 2 * scale;
    ctx.save();
    ctx.fillStyle = "rgba(11, 15, 26, 0.76)";
    drawRoundedRect(ctx, px, py, pillW, pillH, 10 * scale);
    ctx.fill();
    ctx.strokeStyle = secondaryAccent;
    ctx.lineWidth = Math.max(1.2, 2.0 * scale);
    ctx.stroke();

    ctx.fillStyle = dangerRed;
    ctx.beginPath();
    ctx.arc(px + 18 * scale, py + pillH / 2, 5.5 * scale, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = "#FFFFFF";
    ctx.font = `800 ${Math.round(17 * scale)}px ${FONT_STACK}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(channelName, px + 32 * scale, py + pillH / 2 + 0.5 * scale);
    ctx.restore();

    // Optional 16:9 chapter badge right beside the brand pill
    if (!isPortrait && chapterLabel) {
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

  const badgeTopY = isPortrait ? safeTop + 46 * scale : safeTop + 52 * scale; // y = 266px (9:16) or 88px (16:9)

  if (hasRealDrain) {
    const progress = clamp(localT / Math.max(duration, 0.01), 0, 1);
    const val = lerp(ui.amount_start, ui.amount_end, easeOutCubic(clamp(progress * 1.15, 0, 1)));
    const delta = val - ui.amount_start;
    const cardW = Math.min(safeW, 390 * scale);
    const cardH = 74 * scale; // ends at y = 340px (cleanly above phone/heads!)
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

  // Compact single-row context pill strictly at y = 266..320px (ZERO bezel collision!)
  const labelText =
    shot.hud_label || (shot.camera_move === "freeze_frame" ? "HOLD UP!" : null);
  if (labelText && !hasRealDrain) {
    const pop = easeOutBack(clamp(localT / 0.2, 0, 1));
    const upper = String(labelText).toUpperCase().slice(0, 32);
    const isSafe =
      ui?.type === "safe_verified_site" ||
      upper.includes("OFFICIAL") ||
      upper.includes("VERIFIED") ||
      upper.includes("SAFE") ||
      upper.includes("DEFENSE");
    const isDanger =
      !isSafe &&
      (upper.includes("RED FLAG") ||
        upper.includes("FAKE") ||
        upper.includes("SCAM") ||
        upper.includes("HOLD UP") ||
        upper.includes("BYPASS") ||
        upper.includes("STOLEN") ||
        upper.includes("HIJACK") ||
        upper.includes("ALERT") ||
        upper.includes("-$"));

    ctx.save();
    ctx.font = `800 ${Math.round(29 * scale)}px ${FONT_STACK}`;
    const textW = ctx.measureText(upper).width;
    const boxW = Math.min(safeW - 16 * scale, textW + 46 * scale);
    const boxH = 54 * scale; // y = 266..320px -> >= 65px clear gap above giant phone bezel!
    const centerY = badgeTopY + boxH / 2;

    ctx.translate(safeCenterX, centerY);
    const sc = 0.9 + 0.1 * pop + pulse * 0.015;
    ctx.scale(sc, sc);

    ctx.fillStyle = isSafe
      ? "rgba(5, 150, 105, 0.94)"
      : isDanger
        ? "rgba(220, 38, 38, 0.94)"
        : "rgba(17, 24, 39, 0.92)";
    drawRoundedRect(ctx, -boxW / 2, -boxH / 2, boxW, boxH, 13 * scale);
    ctx.fill();
    ctx.strokeStyle = isSafe ? safeGreen : isDanger ? primaryAccent : secondaryAccent;
    ctx.lineWidth = Math.max(1.5, 3.2 * scale);
    ctx.stroke();

    ctx.fillStyle = "#FFFFFF";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const fittedFont = textW > boxW - 24 * scale ? Math.round(22 * scale) : Math.round(28 * scale);
    ctx.font = `800 ${fittedFont}px ${FONT_STACK}`;
    ctx.fillText(upper, 0, 1 * scale, boxW - 22 * scale);
    ctx.restore();
  }

  // Optional 16:9 side telemetry rail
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
    ctx.fillText(shot.set_id, safeCenterX, ty + tagH / 2 + 1 * scale, tagW - 20 * scale);
    ctx.restore();
  }
}
