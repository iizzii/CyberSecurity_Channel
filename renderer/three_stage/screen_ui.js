/**
 * Dynamic 2D Canvas screen textures rendered onto in-world 3D smartphones,
 * hacker monitors, office monitors, and ATM kiosks.
 *
 * Supports all 7 ScreenUIType presets from src/director/schema.py:
 *   sms | whatsapp | bank_balance | phishing_url | caller_id | otp_alert | crypto_drain
 */

import * as THREE from "/vendor/three/three.module.js";
import {
  FONT_STACK,
  clamp,
  createBeveledBoxGeometry,
  drawRoundedRect,
  easeOutCubic,
  formatCurrency,
  lerp,
  makeGlowMaterial,
  makeToonMaterial,
} from "./materials.js";

/**
 * Word-wrap text into lines constrained by maxWidth.
 */
function wrapText(ctx, text, maxWidth) {
  const words = String(text || "").split(/\s+/).filter(Boolean);
  const lines = [];
  let current = "";
  for (const word of words) {
    const test = current ? `${current} ${word}` : word;
    if (ctx.measureText(test).width <= maxWidth) {
      current = test;
    } else {
      if (current) lines.push(current);
      // Break ultra-long tokens (like phishing domains) gracefully
      if (ctx.measureText(word).width > maxWidth) {
        let chunk = "";
        for (const ch of word) {
          if (ctx.measureText(chunk + ch).width <= maxWidth) {
            chunk += ch;
          } else {
            if (chunk) lines.push(chunk);
            chunk = ch;
          }
        }
        current = chunk;
      } else {
        current = word;
      }
    }
  }
  if (current) lines.push(current);
  return lines;
}

/**
 * Draw wrapped lines highlighting any substring matching `highlightRed` in a pulsing neon red pill.
 */
function drawHighlightedText(ctx, text, x, y, maxWidth, lineHeight, baseColor, highlightRed, pulse) {
  const lines = wrapText(ctx, text, maxWidth);
  const needle = highlightRed ? String(highlightRed).trim() : "";
  const needleLower = needle.toLowerCase();

  let cursorY = y;
  for (const line of lines) {
    const idx = needleLower ? line.toLowerCase().indexOf(needleLower) : -1;
    if (idx === -1) {
      ctx.fillStyle = baseColor;
      ctx.fillText(line, x, cursorY);
    } else {
      const before = line.slice(0, idx);
      const match = line.slice(idx, idx + needle.length);
      const after = line.slice(idx + needle.length);

      const beforeW = ctx.measureText(before).width;
      const matchW = ctx.measureText(match).width;

      ctx.fillStyle = baseColor;
      ctx.fillText(before, x, cursorY);

      const pillAlpha = 0.78 + 0.22 * pulse;
      ctx.save();
      ctx.fillStyle = `rgba(255, 36, 70, ${pillAlpha.toFixed(3)})`;
      drawRoundedRect(ctx, x + beforeW - 7, cursorY - lineHeight * 0.72, matchW + 14, lineHeight * 0.96, 10);
      ctx.fill();
      ctx.strokeStyle = "#FFE600";
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.restore();

      ctx.fillStyle = "#FFFFFF";
      ctx.fillText(match, x + beforeW, cursorY);

      ctx.fillStyle = baseColor;
      ctx.fillText(after, x + beforeW + matchW, cursorY);
    }
    cursorY += lineHeight;
  }
  return cursorY;
}

function drawStatusBar(ctx, w, dark = true) {
  ctx.fillStyle = dark ? "#E2E8F0" : "#0F172A";
  ctx.font = `700 22px ${FONT_STACK}`;
  ctx.textAlign = "left";
  ctx.fillText("9:41", 32, 38);
  // Signal bars & battery block
  const bx = w - 82;
  ctx.fillRect(bx - 48, 28, 6, 10);
  ctx.fillRect(bx - 38, 24, 6, 14);
  ctx.fillRect(bx - 28, 19, 6, 19);
  ctx.strokeStyle = ctx.fillStyle;
  ctx.lineWidth = 2.5;
  drawRoundedRect(ctx, bx, 18, 46, 20, 4);
  ctx.stroke();
  ctx.fillStyle = "#FF2E4C";
  ctx.fillRect(bx + 4, 22, 16, 12);
}

function renderSms(ctx, w, h, ui, localT, pulse) {
  // Bright dark-slate SMS UI
  ctx.fillStyle = "#0F172A";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  // Header
  ctx.fillStyle = "#1E293B";
  ctx.fillRect(0, 56, w, 112);
  ctx.fillStyle = "#FF2E4C";
  ctx.beginPath();
  ctx.arc(w / 2, 92, 24, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 26px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("!", w / 2, 101);
  ctx.font = `800 26px ${FONT_STACK}`;
  ctx.fillText(ui.header || "UNKNOWN SENDER", w / 2, 150);

  // Incoming bubble pop-in
  const pop = clamp(localT / 0.22, 0.25, 1);
  ctx.save();
  ctx.translate(28, 220 + (1 - pop) * 28);
  ctx.fillStyle = "#263449";
  drawRoundedRect(ctx, 0, 0, w - 76, 360, 28);
  ctx.fill();
  ctx.strokeStyle = "#FF2E4C";
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.textAlign = "left";
  ctx.font = `700 31px ${FONT_STACK}`;
  drawHighlightedText(
    ctx,
    ui.body,
    26,
    58,
    w - 128,
    46,
    "#F8FAFC",
    ui.highlight_red_text,
    pulse
  );
  ctx.restore();

  // Pulsing warning strip
  ctx.fillStyle = `rgba(255, 46, 76, ${(0.82 + 0.18 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, 32, h - 180, w - 64, 78, 18);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  ctx.font = `800 28px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("SUSPICIOUS SMS LINK", w / 2, h - 131);
}

function renderWhatsapp(ctx, w, h, ui, localT, pulse) {
  ctx.fillStyle = "#0B141A";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  // WhatsApp-style green top bar
  ctx.fillStyle = "#075E54";
  ctx.fillRect(0, 56, w, 98);
  ctx.fillStyle = "#25D366";
  ctx.beginPath();
  ctx.arc(64, 105, 28, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#062E22";
  ctx.font = `800 26px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("?", 64, 114);

  ctx.textAlign = "left";
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 27px ${FONT_STACK}`;
  ctx.fillText((ui.header || "Unknown Chat").slice(0, 22), 108, 100);
  ctx.fillStyle = "#A7F3D0";
  ctx.font = `700 20px ${FONT_STACK}`;
  ctx.fillText("online  •  not in contacts", 108, 130);

  // Subtle chat pattern dots
  ctx.fillStyle = "rgba(255,255,255,0.04)";
  for (let y = 180; y < h - 80; y += 52) {
    for (let x = 26; x < w - 20; x += 52) {
      ctx.fillRect(x, y, 8, 8);
    }
  }

  // Incoming bubble
  const slide = (1 - easeOutCubic(localT / 0.25)) * 24;
  ctx.fillStyle = "#1F2C34";
  drawRoundedRect(ctx, 26, 200 + slide, w - 68, 390, 22);
  ctx.fill();
  ctx.fillStyle = "#F59E0B";
  ctx.font = `700 20px ${FONT_STACK}`;
  ctx.fillText("↪ Forwarded many times", 50, 238 + slide);

  ctx.font = `700 30px ${FONT_STACK}`;
  drawHighlightedText(
    ctx,
    ui.body,
    50,
    292 + slide,
    w - 116,
    44,
    "#F8FAFC",
    ui.highlight_red_text,
    pulse
  );

  // Danger footer bar
  ctx.fillStyle = `rgba(255, 46, 76, ${(0.85 + 0.15 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, 28, h - 160, w - 56, 72, 16);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 26px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("UNVERIFIED SENDER", w / 2, h - 115);
}

function renderBankBalance(ctx, w, h, ui, progress, pulse) {
  ctx.fillStyle = "#091322";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  const startVal = typeof ui.amount_start === "number" ? ui.amount_start : 4500;
  const endVal = typeof ui.amount_end === "number" ? ui.amount_end : 0;
  const eased = easeOutCubic(clamp(progress * 1.15, 0, 1));
  const currentVal = lerp(startVal, endVal, eased);
  const deltaVal = currentVal - startVal;
  const ratio = startVal > 0 ? clamp(currentVal / startVal, 0, 1) : 0;

  // Bank header
  ctx.fillStyle = "#112240";
  ctx.fillRect(0, 56, w, 92);
  ctx.fillStyle = "#00E5FF";
  ctx.font = `800 28px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText((ui.header || "CHECKING ACCOUNT").toUpperCase(), w / 2, 112);

  // Main balance card
  ctx.fillStyle = "#162A4A";
  drawRoundedRect(ctx, 24, 180, w - 48, 300, 26);
  ctx.fill();
  ctx.strokeStyle = ratio < 0.35 ? "#FF2E4C" : "#00E5FF";
  ctx.lineWidth = 5;
  ctx.stroke();

  ctx.fillStyle = "#94A3B8";
  ctx.font = `700 22px ${FONT_STACK}`;
  ctx.fillText("AVAILABLE BALANCE", w / 2, 232);

  ctx.fillStyle = ratio < 0.35 ? "#FF4D6A" : "#00E676";
  ctx.font = `800 72px ${FONT_STACK}`;
  ctx.fillText(formatCurrency(currentVal), w / 2, 326);

  // Delta pill
  ctx.fillStyle = `rgba(255, 46, 76, ${(0.8 + 0.2 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, w / 2 - 140, 355, 280, 52, 26);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  ctx.font = `800 28px ${FONT_STACK}`;
  ctx.fillText(`${formatCurrency(deltaVal)} DRAINED`, w / 2, 391);

  // Progress bar
  ctx.fillStyle = "#0B1528";
  drawRoundedRect(ctx, 50, 430, w - 100, 24, 12);
  ctx.fill();
  ctx.fillStyle = ratio < 0.35 ? "#FF2E4C" : "#00E676";
  drawRoundedRect(ctx, 50, 430, Math.max((w - 100) * ratio, 14), 24, 12);
  ctx.fill();

  // Recent transfer alert rows
  ctx.textAlign = "left";
  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 24, 514, w - 48, 220, 20);
  ctx.fill();
  ctx.fillStyle = "#FF4D6A";
  ctx.font = `800 24px ${FONT_STACK}`;
  ctx.fillText("WIRE TRANSFER PENDING", 46, 558);
  ctx.font = `700 25px ${FONT_STACK}`;
  drawHighlightedText(
    ctx,
    ui.body || "Instant external transfer detected",
    46,
    604,
    w - 92,
    36,
    "#E2E8F0",
    ui.highlight_red_text,
    pulse
  );
}

function renderPhishingUrl(ctx, w, h, ui, pulse) {
  ctx.fillStyle = "#0D1321";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  // Browser bar with enlarged pulsing red domain box
  ctx.fillStyle = "#1E293B";
  ctx.fillRect(0, 56, w, 176);

  ctx.fillStyle = "#FF2E4C";
  drawRoundedRect(ctx, 22, 82, w - 44, 118, 20);
  ctx.fill();
  ctx.strokeStyle = "#FFE600";
  ctx.lineWidth = 4 + 3 * pulse;
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.fillStyle = "#FFE600";
  ctx.font = `800 22px ${FONT_STACK}`;
  ctx.fillText("NOT SECURE  •  FAKE DOMAIN", w / 2, 118);

  const domainText = ui.highlight_red_text || ui.header || "pay-verify-now.xyz";
  ctx.fillStyle = "#FFFFFF";
  const fontSize = domainText.length > 22 ? 26 : 34;
  ctx.font = `800 ${fontSize}px ${FONT_STACK}`;
  ctx.fillText(domainText, w / 2, 168);

  // Fake checkout / page body card
  ctx.fillStyle = "#F8FAFC";
  drawRoundedRect(ctx, 26, 266, w - 52, 410, 24);
  ctx.fill();

  ctx.fillStyle = "#1D4ED8";
  drawRoundedRect(ctx, 26, 266, w - 52, 86, 24);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 30px ${FONT_STACK}`;
  ctx.fillText((ui.header || "ALERT NOTICE").toUpperCase(), w / 2, 320);

  ctx.textAlign = "left";
  ctx.font = `700 29px ${FONT_STACK}`;
  drawHighlightedText(
    ctx,
    ui.body,
    50,
    404,
    w - 100,
    42,
    "#0F172A",
    ui.highlight_red_text,
    pulse
  );

  // Giant diagonal red FAKE stamp
  ctx.save();
  ctx.translate(w / 2, h - 180);
  ctx.rotate(-0.14);
  ctx.fillStyle = `rgba(255, 30, 66, ${(0.88 + 0.12 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, -185, -48, 370, 96, 16);
  ctx.fill();
  ctx.strokeStyle = "#FFE600";
  ctx.lineWidth = 6;
  ctx.stroke();
  ctx.textAlign = "center";
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 42px ${FONT_STACK}`;
  ctx.fillText("RED FLAG!", 0, 15);
  ctx.restore();
}

function renderCallerId(ctx, w, h, ui, localT, pulse) {
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, "#1E0B1A");
  grad.addColorStop(0.55, "#111827");
  grad.addColorStop(1, "#090D16");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  // Pulsing caller avatar rings
  const cx = w / 2;
  const cy = 285;
  for (let i = 3; i >= 1; i--) {
    const rad = 76 + i * 32 + pulse * 14;
    ctx.strokeStyle = `rgba(255, 46, 76, ${(0.48 / i).toFixed(3)})`;
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.arc(cx, cy, rad, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.fillStyle = "#FF2E4C";
  ctx.beginPath();
  ctx.arc(cx, cy, 74, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 54px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("ID", cx, cy + 19);

  ctx.fillStyle = "#FFE600";
  ctx.font = `800 24px ${FONT_STACK}`;
  ctx.fillText("INCOMING SPOOFED CALL", cx, 128);

  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 38px ${FONT_STACK}`;
  ctx.fillText((ui.header || "BANK SECURITY").slice(0, 20), cx, 468);

  // Animated AI voice waveform bars
  const barCount = 15;
  const barW = 16;
  const gap = 10;
  const totalW = barCount * (barW + gap) - gap;
  const startX = cx - totalW / 2;
  for (let i = 0; i < barCount; i++) {
    const amp = Math.abs(Math.sin(localT * 11.0 + i * 0.65)) * 68 + 14;
    ctx.fillStyle = i % 2 === 0 ? "#00E5FF" : "#FF2E4C";
    drawRoundedRect(ctx, startX + i * (barW + gap), 550 - amp / 2, barW, amp, 6);
    ctx.fill();
  }

  ctx.textAlign = "left";
  ctx.font = `700 26px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 40, 650, w - 80, 36, "#CBD5E1", ui.highlight_red_text, pulse);

  // Decline & Accept circles
  ctx.fillStyle = "#FF2E4C";
  ctx.beginPath();
  ctx.arc(130, h - 108, 48, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#00E676";
  ctx.beginPath();
  ctx.arc(w - 130, h - 108, 48, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 24px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("END", 130, h - 100);
  ctx.fillText("ANS", w - 130, h - 100);
}

function renderOtpAlert(ctx, w, h, ui, pulse) {
  ctx.fillStyle = "#0F172A";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 26, 130, w - 52, 580, 28);
  ctx.fill();
  ctx.strokeStyle = "#FFE600";
  ctx.lineWidth = 5;
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.fillStyle = "#FFE600";
  ctx.font = `800 28px ${FONT_STACK}`;
  ctx.fillText((ui.header || "ONE-TIME CODE").toUpperCase(), w / 2, 198);

  // 6-digit OTP tiles
  const digits = (ui.highlight_red_text || "849201").replace(/\s+/g, "").slice(0, 6).padEnd(6, "0");
  const tileW = 62;
  const gap = 10;
  const startX = w / 2 - (6 * tileW + 5 * gap) / 2;
  for (let i = 0; i < 6; i++) {
    ctx.fillStyle = "#0B1120";
    drawRoundedRect(ctx, startX + i * (tileW + gap), 246, tileW, 88, 12);
    ctx.fill();
    ctx.strokeStyle = "#00E5FF";
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.fillStyle = "#FFFFFF";
    ctx.font = `800 44px ${FONT_STACK}`;
    ctx.fillText(digits[i], startX + i * (tileW + gap) + tileW / 2, 306);
  }

  ctx.textAlign = "left";
  ctx.font = `700 27px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 52, 410, w - 104, 38, "#E2E8F0", ui.highlight_red_text, pulse);

  ctx.fillStyle = `rgba(255, 46, 76, ${(0.85 + 0.15 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, 48, 594, w - 96, 82, 16);
  ctx.fill();
  ctx.textAlign = "center";
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 28px ${FONT_STACK}`;
  ctx.fillText("NEVER SHARE CODES", w / 2, 645);
}

function renderCryptoDrain(ctx, w, h, ui, progress, pulse) {
  const grad = ctx.createLinearGradient(0, 0, w, h);
  grad.addColorStop(0, "#190B2E");
  grad.addColorStop(1, "#071426");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  const startVal = typeof ui.amount_start === "number" ? ui.amount_start : 12400;
  const endVal = typeof ui.amount_end === "number" ? ui.amount_end : 0;
  const currentVal = lerp(startVal, endVal, easeOutCubic(clamp(progress * 1.15, 0, 1)));

  ctx.textAlign = "center";
  ctx.fillStyle = "#C084FC";
  ctx.font = `800 26px ${FONT_STACK}`;
  ctx.fillText((ui.header || "WALLET DRAINER").toUpperCase(), w / 2, 130);

  ctx.fillStyle = "#241142";
  drawRoundedRect(ctx, 26, 174, w - 52, 260, 26);
  ctx.fill();
  ctx.strokeStyle = "#00E5FF";
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.fillStyle = "#FF4D6A";
  ctx.font = `800 68px ${FONT_STACK}`;
  ctx.fillText(formatCurrency(currentVal), w / 2, 290);

  ctx.fillStyle = `rgba(255, 46, 76, ${(0.82 + 0.18 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, 76, 336, w - 152, 58, 29);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  ctx.font = `800 26px ${FONT_STACK}`;
  ctx.fillText("SMART CONTRACT DRAIN", w / 2, 374);

  ctx.textAlign = "left";
  ctx.font = `700 28px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 40, 505, w - 80, 40, "#E0F2FE", ui.highlight_red_text, pulse);
}

/**
 * Create a reusable dynamic screen canvas + Three.js CanvasTexture bundle.
 */
export function createScreenSurface(width = 512, height = 896) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.minFilter = THREE.LinearFilter;
  texture.magFilter = THREE.LinearFilter;
  texture.generateMipmaps = false;
  return { canvas, ctx, texture };
}

/**
 * Redraw the screen canvas deterministically for a given shot `screen_ui` object.
 */
export function updateScreenSurface(surface, screenUI, localT, duration) {
  const { canvas, ctx, texture } = surface;
  const w = canvas.width;
  const h = canvas.height;
  const progress = clamp(localT / Math.max(duration, 0.01), 0, 1);
  const pulse = 0.5 + 0.5 * Math.sin(localT * Math.PI * 4.5);

  ctx.clearRect(0, 0, w, h);
  if (!screenUI) {
    // Crisp default idle cyber terminal screen
    ctx.fillStyle = "#0F172A";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "#00E5FF";
    ctx.lineWidth = 4;
    for (let y = 80; y < h - 80; y += 68) {
      const len = 140 + ((y * 37) % Math.max(w - 220, 60));
      ctx.fillStyle = y % 136 === 0 ? "rgba(0,229,255,0.45)" : "rgba(255,46,76,0.35)";
      drawRoundedRect(ctx, 40, y, len, 24, 8);
      ctx.fill();
    }
    texture.needsUpdate = true;
    return;
  }

  switch (screenUI.type) {
    case "sms":
      renderSms(ctx, w, h, screenUI, localT, pulse);
      break;
    case "whatsapp":
      renderWhatsapp(ctx, w, h, screenUI, localT, pulse);
      break;
    case "bank_balance":
      renderBankBalance(ctx, w, h, screenUI, progress, pulse);
      break;
    case "phishing_url":
      renderPhishingUrl(ctx, w, h, screenUI, pulse);
      break;
    case "caller_id":
      renderCallerId(ctx, w, h, screenUI, localT, pulse);
      break;
    case "otp_alert":
      renderOtpAlert(ctx, w, h, screenUI, pulse);
      break;
    case "crypto_drain":
      renderCryptoDrain(ctx, w, h, screenUI, progress, pulse);
      break;
    default:
      renderSms(ctx, w, h, screenUI, localT, pulse);
      break;
  }
  texture.needsUpdate = true;
}

/**
 * Build a chunky hero 3D smartphone group whose screen mesh receives the dynamic CanvasTexture.
 */
export function createHeroPhoneMesh(screenTexture, scale = 1.0) {
  const group = new THREE.Group();
  const bodyGeom = createBeveledBoxGeometry(2.35, 4.2, 0.24, 0.24, 0.05);
  const bodyMat = makeToonMaterial(0x161f33, { emissive: 0x0a1328, emissiveIntensity: 0.25 });
  const body = new THREE.Mesh(bodyGeom, bodyMat);
  body.castShadow = true;
  body.receiveShadow = true;
  group.add(body);

  // Rim accent bevel frame
  const rimGeom = createBeveledBoxGeometry(2.44, 4.28, 0.14, 0.25, 0.03);
  const rim = new THREE.Mesh(rimGeom, makeGlowMaterial(0x00e5ff, 0.9));
  rim.position.z = -0.02;
  group.add(rim);

  // Screen quad
  const screenMat = new THREE.MeshBasicMaterial({
    map: screenTexture,
    toneMapped: false,
  });
  const screenMesh = new THREE.Mesh(new THREE.PlaneGeometry(2.08, 3.68), screenMat);
  screenMesh.position.z = 0.128;
  group.add(screenMesh);

  // Speaker notch pill
  const notch = new THREE.Mesh(
    new THREE.BoxGeometry(0.56, 0.1, 0.04),
    makeToonMaterial(0x090d16)
  );
  notch.position.set(0, 1.94, 0.125);
  group.add(notch);

  group.scale.setScalar(scale);
  return group;
}
