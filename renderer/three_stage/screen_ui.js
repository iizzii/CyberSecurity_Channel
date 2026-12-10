/**
 * Dynamic 2D Canvas screen textures rendered onto in-world 3D smartphones,
 * hacker monitors, office monitors, and ATM kiosks.
 *
 * Supports all 11 semantic ScreenUIType presets from src/director/schema.py:
 *   sms | whatsapp | bank_balance | phishing_url | caller_id | otp_alert |
 *   crypto_drain | safe_verified_site | app_store_listing | cookie_hijack | alert_report
 *
 * Never hardcodes unrelated alarm stamps across mismatched stories:
 *  - Official/verified domains use `safe_verified_site` (green padlock + OFFICIAL SITE).
 *  - `otp_alert` automatically delegates non-numeric text to `alert_report` (never truncates "APPSTO").
 *  - `crypto_drain` without real amounts (>= $10) delegates to `cookie_hijack` / `alert_report`.
 *  - URLs wrap strictly at `/`, `?`, `&`, `-`, and `.` boundaries — never mid-word.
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

const DIGITS_ONLY_RE = /^\d{4,8}$/;
const SAFE_SITE_HINT_RE = /\b(official website|official site|verified link|verified site|legitimate site)\b/i;

/**
 * Split a long URL/domain cleanly at separator boundaries (/, ., -, ?, &) instead of mid-word.
 */
function splitTokenAtSeparators(ctx, token, maxWidth) {
  if (ctx.measureText(token).width <= maxWidth) return [token];
  const segments = token.split(/(?=[/?.&-])|(?<=[/])/).filter(Boolean);
  if (segments.length <= 1) return [token];

  const out = [];
  let cur = "";
  for (const seg of segments) {
    if (!cur) {
      cur = seg;
    } else if (ctx.measureText(cur + seg).width <= maxWidth) {
      cur += seg;
    } else {
      out.push(cur);
      cur = seg;
    }
  }
  if (cur) out.push(cur);
  return out;
}

/**
 * Word-wrap text into lines constrained by maxWidth, preserving URL segment integrity.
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
      if (ctx.measureText(word).width > maxWidth) {
        const parts = splitTokenAtSeparators(ctx, word, maxWidth);
        for (let i = 0; i < parts.length - 1; i++) {
          lines.push(parts[i]);
        }
        current = parts[parts.length - 1] || "";
      } else {
        current = word;
      }
    }
  }
  if (current) lines.push(current);
  return lines;
}

/**
 * Fit single-line centered text smoothly by shrinking font size down to minSize.
 */
function drawFittedText(ctx, text, x, y, maxWidth, maxSize, minSize = 18, weight = 800) {
  const str = String(text || "");
  let size = maxSize;
  ctx.font = `${weight} ${size}px ${FONT_STACK}`;
  while (size > minSize && ctx.measureText(str).width > maxWidth) {
    size -= 2;
    ctx.font = `${weight} ${size}px ${FONT_STACK}`;
  }
  ctx.fillText(str, x, y, maxWidth);
}

/**
 * Draw wrapped lines highlighting any substring matching `highlightText` in a pill.
 */
function drawHighlightedText(
  ctx,
  text,
  x,
  y,
  maxWidth,
  lineHeight,
  baseColor,
  highlightText,
  pulse,
  pillColor = "rgba(255, 36, 70, ",
  strokeColor = "#FFE600"
) {
  const lines = wrapText(ctx, text, maxWidth);
  const needle = highlightText ? String(highlightText).trim() : "";
  const needleLower = needle.toLowerCase();

  let cursorY = y;
  for (const line of lines) {
    const idx = needleLower ? line.toLowerCase().indexOf(needleLower) : -1;
    if (idx === -1) {
      ctx.fillStyle = baseColor;
      ctx.fillText(line, x, cursorY, maxWidth);
    } else {
      const before = line.slice(0, idx);
      const match = line.slice(idx, idx + needle.length);
      const after = line.slice(idx + needle.length);

      const beforeW = ctx.measureText(before).width;
      const matchW = ctx.measureText(match).width;

      ctx.fillStyle = baseColor;
      ctx.fillText(before, x, cursorY);

      const pillAlpha = 0.8 + 0.2 * pulse;
      ctx.save();
      ctx.fillStyle = `${pillColor}${pillAlpha.toFixed(3)})`;
      drawRoundedRect(ctx, x + beforeW - 6, cursorY - lineHeight * 0.72, matchW + 12, lineHeight * 0.94, 10);
      ctx.fill();
      ctx.strokeStyle = strokeColor;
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

function drawStatusBar(ctx, w, dark = true, safe = false) {
  ctx.fillStyle = dark ? "#E2E8F0" : "#0F172A";
  ctx.font = `700 22px ${FONT_STACK}`;
  ctx.textAlign = "left";
  ctx.fillText("9:41", 30, 38);
  const bx = w - 80;
  ctx.fillRect(bx - 48, 28, 6, 10);
  ctx.fillRect(bx - 38, 24, 6, 14);
  ctx.fillRect(bx - 28, 19, 6, 19);
  ctx.strokeStyle = ctx.fillStyle;
  ctx.lineWidth = 2.5;
  drawRoundedRect(ctx, bx, 18, 46, 20, 4);
  ctx.stroke();
  ctx.fillStyle = safe ? "#00E676" : "#FF2E4C";
  ctx.fillRect(bx + 4, 22, safe ? 36 : 16, 12);
}

function drawFooterPill(ctx, w, h, label, bgColor, textColor = "#FFFFFF", borderColor = null) {
  ctx.fillStyle = bgColor;
  drawRoundedRect(ctx, 28, h - 116, w - 56, 76, 18);
  ctx.fill();
  if (borderColor) {
    ctx.strokeStyle = borderColor;
    ctx.lineWidth = 4;
    ctx.stroke();
  }
  ctx.fillStyle = textColor;
  ctx.textAlign = "center";
  drawFittedText(ctx, String(label).toUpperCase(), w / 2, h - 68, w - 92, 27, 17);
}

function renderSms(ctx, w, h, ui, localT, pulse) {
  ctx.fillStyle = "#0F172A";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  ctx.fillStyle = "#1E293B";
  ctx.fillRect(0, 56, w, 110);
  ctx.fillStyle = "#FF2E4C";
  ctx.beginPath();
  ctx.arc(w / 2, 92, 22, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 24px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("!", w / 2, 100);
  drawFittedText(ctx, ui.header || "UNKNOWN SENDER", w / 2, 148, w - 48, 26, 18);

  const pop = clamp(localT / 0.22, 0.25, 1);
  ctx.save();
  ctx.translate(28, 212 + (1 - pop) * 24);
  ctx.fillStyle = "#263449";
  drawRoundedRect(ctx, 0, 0, w - 72, 370, 26);
  ctx.fill();
  ctx.strokeStyle = "#FF2E4C";
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.textAlign = "left";
  ctx.font = `700 30px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 26, 58, w - 124, 44, "#F8FAFC", ui.highlight_red_text, pulse);
  ctx.restore();

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "SUSPICIOUS SMS ALERT",
    `rgba(255, 46, 76, ${(0.86 + 0.14 * pulse).toFixed(2)})`,
    "#FFE600"
  );
}

function renderWhatsapp(ctx, w, h, ui, localT, pulse) {
  ctx.fillStyle = "#0B141A";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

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
  drawFittedText(ctx, ui.header || "Unknown Chat", 108, 100, w - 130, 26, 17);
  ctx.fillStyle = "#A7F3D0";
  ctx.font = `700 19px ${FONT_STACK}`;
  ctx.fillText("online  •  not in contacts", 108, 130);

  const slide = (1 - easeOutCubic(localT / 0.25)) * 22;
  ctx.fillStyle = "#1F2C34";
  drawRoundedRect(ctx, 26, 196 + slide, w - 64, 390, 22);
  ctx.fill();
  ctx.fillStyle = "#F59E0B";
  ctx.font = `700 20px ${FONT_STACK}`;
  ctx.fillText("Forwarded many times", 50, 234 + slide);

  ctx.font = `700 29px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 50, 286 + slide, w - 112, 42, "#F8FAFC", ui.highlight_red_text, pulse);

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "UNVERIFIED SENDER",
    `rgba(255, 46, 76, ${(0.86 + 0.14 * pulse).toFixed(2)})`
  );
}

function renderBankBalance(ctx, w, h, ui, progress, pulse) {
  ctx.fillStyle = "#091322";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  const startVal = typeof ui.amount_start === "number" ? ui.amount_start : 4500;
  const endVal = typeof ui.amount_end === "number" ? ui.amount_end : 0;
  const currentVal = lerp(startVal, endVal, easeOutCubic(clamp(progress * 1.15, 0, 1)));
  const deltaVal = currentVal - startVal;
  const ratio = startVal > 0 ? clamp(currentVal / startVal, 0, 1) : 0;

  ctx.fillStyle = "#112240";
  ctx.fillRect(0, 56, w, 90);
  ctx.fillStyle = "#00E5FF";
  ctx.textAlign = "center";
  drawFittedText(ctx, (ui.header || "ACCOUNT BALANCE").toUpperCase(), w / 2, 112, w - 48, 28, 18);

  ctx.fillStyle = "#162A4A";
  drawRoundedRect(ctx, 24, 174, w - 48, 288, 26);
  ctx.fill();
  ctx.strokeStyle = ratio < 0.35 ? "#FF2E4C" : "#00E5FF";
  ctx.lineWidth = 5;
  ctx.stroke();

  ctx.fillStyle = "#94A3B8";
  ctx.font = `700 21px ${FONT_STACK}`;
  ctx.fillText("AVAILABLE BALANCE", w / 2, 222);

  ctx.fillStyle = ratio < 0.35 ? "#FF4D6A" : "#00E676";
  drawFittedText(ctx, formatCurrency(currentVal), w / 2, 314, w - 90, 72, 42);

  ctx.fillStyle = `rgba(255, 46, 76, ${(0.84 + 0.16 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, w / 2 - 150, 344, 300, 50, 25);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  drawFittedText(ctx, `${formatCurrency(deltaVal)} DRAINED`, w / 2, 378, 276, 26, 17);

  ctx.fillStyle = "#0B1528";
  drawRoundedRect(ctx, 48, 416, w - 96, 22, 11);
  ctx.fill();
  ctx.fillStyle = ratio < 0.35 ? "#FF2E4C" : "#00E676";
  drawRoundedRect(ctx, 48, 416, Math.max((w - 96) * ratio, 14), 22, 11);
  ctx.fill();

  ctx.textAlign = "left";
  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 24, 492, w - 48, 170, 20);
  ctx.fill();
  ctx.fillStyle = "#FF4D6A";
  ctx.font = `800 22px ${FONT_STACK}`;
  ctx.fillText((ui.badge_text || "UNAUTHORIZED CHARGE").toUpperCase(), 46, 534);
  ctx.font = `700 25px ${FONT_STACK}`;
  drawHighlightedText(
    ctx,
    ui.body || "Instant external transfer detected",
    46,
    578,
    w - 92,
    34,
    "#E2E8F0",
    ui.highlight_red_text,
    pulse
  );
}

function renderPhishingUrl(ctx, w, h, ui, pulse) {
  ctx.fillStyle = "#0D1321";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  ctx.fillStyle = "#1E293B";
  ctx.fillRect(0, 56, w, 160);

  ctx.fillStyle = "#DC2626";
  drawRoundedRect(ctx, 22, 76, w - 44, 116, 18);
  ctx.fill();
  ctx.strokeStyle = "#FFE600";
  ctx.lineWidth = 4 + 2 * pulse;
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.fillStyle = "#FFE600";
  ctx.font = `800 20px ${FONT_STACK}`;
  ctx.fillText("SUSPICIOUS SITE  •  VERIFY URL", w / 2, 110);

  const domainText = ui.highlight_red_text || ui.header || "pay-verify-now.xyz";
  ctx.fillStyle = "#FFFFFF";
  drawFittedText(ctx, domainText, w / 2, 158, w - 76, 32, 18);

  // Page card
  ctx.fillStyle = "#F8FAFC";
  drawRoundedRect(ctx, 26, 244, w - 52, 396, 24);
  ctx.fill();

  ctx.fillStyle = "#1D4ED8";
  drawRoundedRect(ctx, 26, 244, w - 52, 82, 24);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  drawFittedText(ctx, (ui.header || "ALERT NOTICE").toUpperCase(), w / 2, 296, w - 84, 28, 17);

  ctx.textAlign = "left";
  ctx.font = `700 28px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 48, 378, w - 96, 40, "#0F172A", ui.highlight_red_text, pulse);

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "FAKE LINK WARNING",
    `rgba(220, 38, 38, ${(0.9 + 0.1 * pulse).toFixed(2)})`,
    "#FFFFFF",
    "#FFE600"
  );
}

function renderSafeVerifiedSite(ctx, w, h, ui, pulse) {
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, "#052E2B");
  grad.addColorStop(1, "#0B1324");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true, true);

  // Clean emerald HTTPS verified browser bar
  ctx.fillStyle = "#064E3B";
  ctx.fillRect(0, 56, w, 156);

  ctx.fillStyle = "#047857";
  drawRoundedRect(ctx, 22, 76, w - 44, 114, 18);
  ctx.fill();
  ctx.strokeStyle = "#34D399";
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.fillStyle = "#A7F3D0";
  ctx.font = `800 20px ${FONT_STACK}`;
  ctx.fillText("HTTPS VERIFIED  •  OFFICIAL SITE", w / 2, 110);

  // Single-line auto-fitted clean URL (never splits mid-word!)
  const urlCandidate = (ui.body || "").includes(".") ? ui.body : ui.header || "official-site.com";
  ctx.fillStyle = "#FFFFFF";
  drawFittedText(ctx, urlCandidate.trim(), w / 2, 158, w - 72, 28, 16);

  // Crisp bright official page card with green check badge
  ctx.fillStyle = "#F8FAFC";
  drawRoundedRect(ctx, 26, 242, w - 52, 400, 24);
  ctx.fill();

  // Giant green shield check circle
  const cx = w / 2;
  const cy = 354;
  ctx.fillStyle = "#10B981";
  ctx.beginPath();
  ctx.arc(cx, cy, 62 + pulse * 4, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = "#FFFFFF";
  ctx.lineWidth = 12;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(cx - 26, cy + 2);
  ctx.lineTo(cx - 6, cy + 24);
  ctx.lineTo(cx + 30, cy - 20);
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.fillStyle = "#065F46";
  drawFittedText(ctx, (ui.header || "OFFICIAL WEBSITE").toUpperCase(), cx, 466, w - 92, 30, 18);

  ctx.fillStyle = "#1E293B";
  ctx.font = `700 24px ${FONT_STACK}`;
  const lines = wrapText(ctx, ui.body || "Go directly to the vendor homepage.", w - 96);
  let ly = 516;
  for (const line of lines.slice(0, 3)) {
    ctx.fillText(line, cx, ly, w - 96);
    ly += 34;
  }

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "OFFICIAL & VERIFIED",
    "#059669",
    "#FFFFFF",
    "#6EE7B7"
  );
}

function renderAppStoreListing(ctx, w, h, ui, pulse) {
  ctx.fillStyle = "#0F172A";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  // Store search bar
  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 24, 70, w - 48, 62, 16);
  ctx.fill();
  ctx.textAlign = "left";
  ctx.fillStyle = "#94A3B8";
  ctx.font = `700 22px ${FONT_STACK}`;
  drawFittedText(ctx, `Search: ${ui.header || "Ad Manager"}`, 44, 108, w - 88, 22, 15, 700);

  // TOP RESULT: Fake Sponsored Ad Card (pulsing crimson border)
  ctx.fillStyle = "#2A121C";
  drawRoundedRect(ctx, 24, 162, w - 48, 250, 22);
  ctx.fill();
  ctx.strokeStyle = `rgba(255, 46, 76, ${(0.82 + 0.18 * pulse).toFixed(2)})`;
  ctx.lineWidth = 5;
  ctx.stroke();

  // Sponsored AD pill
  ctx.fillStyle = "#FF2E4C";
  drawRoundedRect(ctx, 44, 182, 190, 34, 8);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  ctx.font = `800 18px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("AD  •  SPONSORED", 139, 205);

  // Fake app icon
  ctx.fillStyle = "#3B82F6";
  drawRoundedRect(ctx, 44, 232, 92, 92, 20);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 44px ${FONT_STACK}`;
  ctx.fillText("?", 90, 294);

  ctx.textAlign = "left";
  ctx.fillStyle = "#FFFFFF";
  const rawTitle = String(ui.body || "Lookalike Clone App").trim();
  ctx.font = `800 22px ${FONT_STACK}`;
  const titleLines = wrapText(ctx, rawTitle, w - 196);
  const pubY = titleLines.length > 1 ? 314 : 298;
  const ratingY = titleLines.length > 1 ? 340 : 330;
  if (titleLines.length > 1) {
    drawFittedText(ctx, titleLines[0], 152, 258, w - 196, 22, 15, 800);
    drawFittedText(ctx, titleLines.slice(1).join(" "), 152, 285, w - 196, 21, 14, 800);
  } else {
    drawFittedText(ctx, rawTitle, 152, 266, w - 196, 24, 15, 800);
  }
  ctx.fillStyle = "#FCA5A5";
  drawFittedText(
    ctx,
    `Publisher: ${ui.highlight_red_text || "Unknown Dev LLC"}`,
    152,
    pubY,
    w - 196,
    19,
    13,
    700
  );
  const bodyHasRating = /(\d\.\d\s*star|★)/i.test(rawTitle);
  ctx.fillStyle = "#F59E0B";
  drawFittedText(
    ctx,
    bodyHasRating ? "Unverified  •  Sponsored Ad" : "★ 1.8  •  12 reviews",
    152,
    ratingY,
    w - 196,
    18,
    13,
    700
  );

  // Fake red callout bar inside sponsored card
  ctx.fillStyle = "rgba(255, 230, 0, 0.16)";
  drawRoundedRect(ctx, 44, 356, w - 88, 38, 10);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  ctx.textAlign = "center";
  drawFittedText(ctx, "CHECK DEVELOPER NAME BEFORE INSTALL", w / 2, 381, w - 108, 18, 13, 800);

  // SECOND RESULT: Genuine Official App Card (emerald accent)
  ctx.fillStyle = "#102330";
  drawRoundedRect(ctx, 24, 440, w - 48, 194, 22);
  ctx.fill();
  ctx.strokeStyle = "#10B981";
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.fillStyle = "#059669";
  drawRoundedRect(ctx, 44, 460, 178, 32, 8);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 17px ${FONT_STACK}`;
  ctx.fillText("VERIFIED APP", 133, 482);

  ctx.fillStyle = "#1D4ED8";
  drawRoundedRect(ctx, 44, 506, 92, 92, 20);
  ctx.fill();
  ctx.fillStyle = "#34D399";
  ctx.font = `800 44px ${FONT_STACK}`;
  ctx.fillText("✓", 90, 568);

  ctx.textAlign = "left";
  ctx.fillStyle = "#FFFFFF";
  drawFittedText(ctx, "Official Verified App", 152, 540, w - 196, 25, 16, 800);
  ctx.fillStyle = "#6EE7B7";
  drawFittedText(ctx, "Verified Developer ✓", 152, 572, w - 196, 20, 14, 700);
  ctx.fillStyle = "#CBD5E1";
  drawFittedText(ctx, "★ 4.7  •  420K reviews", 152, 602, w - 196, 19, 14, 700);

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "FAKE AD ABOVE REAL APP",
    "#DC2626",
    "#FFFFFF",
    "#FFE600"
  );
}

function renderCookieHijack(ctx, w, h, ui, progress, pulse) {
  ctx.fillStyle = "#0A0F1E";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  ctx.fillStyle = "#1F1024";
  ctx.fillRect(0, 56, w, 92);
  ctx.fillStyle = "#FF2E4C";
  ctx.textAlign = "center";
  drawFittedText(ctx, (ui.header || "SESSION HIJACKED").toUpperCase(), w / 2, 114, w - 48, 30, 18);

  // Session cookie token terminal block
  ctx.fillStyle = "#111827";
  drawRoundedRect(ctx, 24, 180, w - 48, 252, 22);
  ctx.fill();
  ctx.strokeStyle = "#FF2E4C";
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.textAlign = "left";
  ctx.fillStyle = "#00E5FF";
  ctx.font = `800 20px ${FONT_STACK}`;
  ctx.fillText("INTERCEPTED SESSION TOKEN", 48, 222);

  const combined = `${ui.header || ""} ${ui.body || ""} ${ui.highlight_red_text || ""}`.toLowerCase();
  const isMetaCookie = /\b(c_user|xs|datr|facebook|meta)\b/.test(combined);
  const line1 = isMetaCookie ? "c_user=10008492014..." : "session_id=9f8e7d6c5b...";
  const line2 = isMetaCookie ? "xs=42%3A9f8e7d6c5b..." : "auth_token=eyJhbGciOi...";

  ctx.fillStyle = "#020617";
  drawRoundedRect(ctx, 44, 244, w - 88, 100, 12);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  ctx.font = `700 22px ${FONT_STACK}`;
  ctx.fillText(line1, 62, 286, w - 124);
  ctx.fillStyle = "#FF4D6A";
  ctx.fillText(line2, 62, 322, w - 124);

  // Animated extraction progress bar
  const pct = Math.round(lerp(18, 100, easeOutCubic(clamp(progress * 1.15, 0, 1))));
  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 44, 366, w - 88, 36, 18);
  ctx.fill();
  ctx.fillStyle = "#FF2E4C";
  drawRoundedRect(ctx, 44, 366, Math.max(40, ((w - 88) * pct) / 100), 36, 18);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.textAlign = "center";
  ctx.font = `800 20px ${FONT_STACK}`;
  ctx.fillText(`COPYING LOGIN  ${pct}%`, w / 2, 391);

  // Body description box
  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 24, 462, w - 48, 178, 20);
  ctx.fill();
  ctx.textAlign = "left";
  ctx.font = `700 27px ${FONT_STACK}`;
  drawHighlightedText(
    ctx,
    ui.body || "Active login session stolen — bypassing 2FA.",
    48,
    514,
    w - 96,
    38,
    "#F1F5F9",
    ui.highlight_red_text,
    pulse
  );

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "2FA BYPASSED VIA COOKIE",
    `rgba(220, 38, 38, ${(0.88 + 0.12 * pulse).toFixed(2)})`,
    "#FFE600"
  );
}

function renderAlertReport(ctx, w, h, ui, pulse) {
  ctx.fillStyle = "#0B1120";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  ctx.fillStyle = "#172554";
  ctx.fillRect(0, 56, w, 92);
  ctx.fillStyle = "#38BDF8";
  ctx.textAlign = "center";
  drawFittedText(ctx, (ui.header || "SECURITY BRIEFING").toUpperCase(), w / 2, 114, w - 48, 28, 18);

  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 26, 184, w - 52, 444, 24);
  ctx.fill();
  ctx.strokeStyle = "#FFE600";
  ctx.lineWidth = 4;
  ctx.stroke();

  // Optional big highlight headline pill inside card
  const banner = ui.highlight_red_text || ui.badge_text || "CONFIRMED ALERT";
  ctx.fillStyle = `rgba(220, 38, 38, ${(0.88 + 0.12 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, 48, 224, w - 96, 86, 16);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  drawFittedText(ctx, String(banner).toUpperCase(), w / 2, 278, w - 124, 30, 17);

  ctx.textAlign = "left";
  ctx.font = `700 31px ${FONT_STACK}`;
  const lines = wrapText(ctx, ui.body || "Verified security advisory.", w - 104);
  let ly = 378;
  ctx.fillStyle = "#F8FAFC";
  for (const line of lines.slice(0, 5)) {
    ctx.fillText(line, 52, ly, w - 104);
    ly += 46;
  }

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "VERIFIED ADVISORY",
    "#1D4ED8",
    "#FFFFFF",
    "#38BDF8"
  );
}

function renderCallerId(ctx, w, h, ui, localT, pulse) {
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, "#1E0B1A");
  grad.addColorStop(0.55, "#111827");
  grad.addColorStop(1, "#090D16");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  const cx = w / 2;
  const cy = 250;
  for (let i = 3; i >= 1; i--) {
    const rad = 64 + i * 28 + pulse * 12;
    ctx.strokeStyle = `rgba(255, 46, 76, ${(0.48 / i).toFixed(3)})`;
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.arc(cx, cy, rad, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.fillStyle = "#FF2E4C";
  ctx.beginPath();
  ctx.arc(cx, cy, 64, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 48px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("ID", cx, cy + 16);

  ctx.fillStyle = "#FFE600";
  ctx.font = `800 22px ${FONT_STACK}`;
  ctx.fillText("INCOMING SPOOFED CALL", cx, 114);

  ctx.fillStyle = "#FFFFFF";
  drawFittedText(ctx, ui.header || "BANK SECURITY", cx, 412, w - 48, 36, 20);

  const barCount = 15;
  const barW = 16;
  const gap = 10;
  const totalW = barCount * (barW + gap) - gap;
  const startX = cx - totalW / 2;
  for (let i = 0; i < barCount; i++) {
    const amp = Math.abs(Math.sin(localT * 11.0 + i * 0.65)) * 58 + 12;
    ctx.fillStyle = i % 2 === 0 ? "#00E5FF" : "#FF2E4C";
    drawRoundedRect(ctx, startX + i * (barW + gap), 488 - amp / 2, barW, amp, 6);
    ctx.fill();
  }

  ctx.textAlign = "left";
  ctx.font = `700 25px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 40, 578, w - 80, 34, "#CBD5E1", ui.highlight_red_text, pulse);

  ctx.fillStyle = "#FF2E4C";
  ctx.beginPath();
  ctx.arc(132, h - 84, 42, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#00E676";
  ctx.beginPath();
  ctx.arc(w - 132, h - 84, 42, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.font = `800 21px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.fillText("END", 132, h - 77);
  ctx.fillText("ANS", w - 132, h - 77);
}

function renderOtpAlert(ctx, w, h, ui, pulse) {
  const rawCode = String(ui.highlight_red_text || "").replace(/[\s-]+/g, "");
  // Never stuff non-numeric words like "APPSTORE" into 6-digit OTP tiles!
  if (!DIGITS_ONLY_RE.test(rawCode)) {
    renderAlertReport(ctx, w, h, ui, pulse);
    return;
  }

  ctx.fillStyle = "#0F172A";
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  ctx.fillStyle = "#1E293B";
  drawRoundedRect(ctx, 26, 118, w - 52, 530, 26);
  ctx.fill();
  ctx.strokeStyle = "#FFE600";
  ctx.lineWidth = 5;
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.fillStyle = "#FFE600";
  drawFittedText(ctx, (ui.header || "ONE-TIME CODE").toUpperCase(), w / 2, 184, w - 84, 28, 18);

  const count = rawCode.length;
  const gap = 10;
  const tileW = Math.min(64, Math.floor((w - 110 - (count - 1) * gap) / count));
  const startX = w / 2 - (count * tileW + (count - 1) * gap) / 2;
  for (let i = 0; i < count; i++) {
    ctx.fillStyle = "#0B1120";
    drawRoundedRect(ctx, startX + i * (tileW + gap), 232, tileW, 84, 12);
    ctx.fill();
    ctx.strokeStyle = "#00E5FF";
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.fillStyle = "#FFFFFF";
    ctx.font = `800 42px ${FONT_STACK}`;
    ctx.fillText(rawCode[i], startX + i * (tileW + gap) + tileW / 2, 289);
  }

  ctx.textAlign = "left";
  ctx.font = `700 26px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 50, 390, w - 100, 38, "#E2E8F0", ui.highlight_red_text, pulse);

  drawFooterPill(
    ctx,
    w,
    h,
    ui.badge_text || "NEVER SHARE OTP CODES",
    `rgba(255, 46, 76, ${(0.86 + 0.14 * pulse).toFixed(2)})`
  );
}

function renderCryptoDrain(ctx, w, h, ui, progress, pulse) {
  // Never force SMART CONTRACT DRAIN on non-financial $1 -> $0 session-hijack stories
  if (typeof ui.amount_start !== "number" || ui.amount_start < 10) {
    renderCookieHijack(ctx, w, h, ui, progress, pulse);
    return;
  }

  const grad = ctx.createLinearGradient(0, 0, w, h);
  grad.addColorStop(0, "#190B2E");
  grad.addColorStop(1, "#071426");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);
  drawStatusBar(ctx, w, true);

  const startVal = ui.amount_start;
  const endVal = typeof ui.amount_end === "number" ? ui.amount_end : 0;
  const currentVal = lerp(startVal, endVal, easeOutCubic(clamp(progress * 1.15, 0, 1)));

  ctx.textAlign = "center";
  ctx.fillStyle = "#C084FC";
  drawFittedText(ctx, (ui.header || "CRYPTO WALLET DRAIN").toUpperCase(), w / 2, 122, w - 48, 28, 18);

  ctx.fillStyle = "#241142";
  drawRoundedRect(ctx, 26, 166, w - 52, 250, 26);
  ctx.fill();
  ctx.strokeStyle = "#00E5FF";
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.fillStyle = "#FF4D6A";
  drawFittedText(ctx, formatCurrency(currentVal), w / 2, 280, w - 88, 68, 40);

  ctx.fillStyle = `rgba(255, 46, 76, ${(0.84 + 0.16 * pulse).toFixed(2)})`;
  drawRoundedRect(ctx, 64, 324, w - 128, 54, 27);
  ctx.fill();
  ctx.fillStyle = "#FFE600";
  drawFittedText(ctx, (ui.badge_text || "WALLET APPROVAL DRAIN").toUpperCase(), w / 2, 359, w - 156, 24, 15);

  ctx.textAlign = "left";
  ctx.font = `700 27px ${FONT_STACK}`;
  drawHighlightedText(ctx, ui.body, 40, 486, w - 80, 38, "#E0F2FE", ui.highlight_red_text, pulse);
}

/**
 * Create a reusable dynamic screen canvas + Three.js CanvasTexture bundle (540x800 aspect 1:1.48).
 */
export function createScreenSurface(width = 540, height = 800) {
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
    // Realistic idle lock screen (never meaningless placeholder bars on a phone the viewer can see).
    const wall = ctx.createLinearGradient(0, 0, w, h);
    wall.addColorStop(0, "#1E1B4B");
    wall.addColorStop(0.55, "#0F172A");
    wall.addColorStop(1, "#134E4A");
    ctx.fillStyle = wall;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "rgba(255,255,255,0.9)";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `700 ${Math.round(w * 0.05)}px Montserrat, sans-serif`;
    ctx.fillText("Wednesday, December 10", w / 2, h * 0.17);
    ctx.font = `800 ${Math.round(w * 0.24)}px Montserrat, sans-serif`;
    ctx.fillText("9:41", w / 2, h * 0.29);
    ctx.fillStyle = "rgba(255,255,255,0.18)";
    drawRoundedRect(ctx, w * 0.36, h - 34, w * 0.28, 8, 4);
    ctx.fill();
    texture.needsUpdate = true;
    return;
  }

  // Last-mile safety guard: never slap red phishing warning onto an explicitly official website
  const combinedHint = `${screenUI.header || ""} ${screenUI.highlight_red_text || ""}`;
  const effectiveType =
    screenUI.type === "phishing_url" && SAFE_SITE_HINT_RE.test(combinedHint)
      ? "safe_verified_site"
      : screenUI.type;

  switch (effectiveType) {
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
    case "safe_verified_site":
      renderSafeVerifiedSite(ctx, w, h, screenUI, pulse);
      break;
    case "app_store_listing":
      renderAppStoreListing(ctx, w, h, screenUI, pulse);
      break;
    case "cookie_hijack":
      renderCookieHijack(ctx, w, h, screenUI, progress, pulse);
      break;
    case "alert_report":
      renderAlertReport(ctx, w, h, screenUI, pulse);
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
      renderAlertReport(ctx, w, h, screenUI, pulse);
      break;
  }
  texture.needsUpdate = true;
}

/**
 * Build a crisp card-proportioned hero 3D smartphone group (2.42 x 3.58)
 * sized to stay strictly inside y = 385..1245px on 1080x1920 — never touching
 * the top HUD pill (y <= 328px) or bottom captions (y >= 1320px).
 */
export function createHeroPhoneMesh(screenTexture, scale = 0.8) {
  const group = new THREE.Group();
  const bodyGeom = createBeveledBoxGeometry(2.42, 3.58, 0.22, 0.22, 0.04);
  const bodyMat = makeToonMaterial(0x161f33, { emissive: 0x0a1328, emissiveIntensity: 0.25 });
  const body = new THREE.Mesh(bodyGeom, bodyMat);
  body.castShadow = true;
  body.receiveShadow = true;
  group.add(body);

  const rimGeom = createBeveledBoxGeometry(2.5, 3.66, 0.12, 0.23, 0.03);
  const rim = new THREE.Mesh(rimGeom, makeGlowMaterial(0x00e5ff, 0.85));
  rim.position.z = -0.02;
  group.add(rim);

  const screenMat = new THREE.MeshBasicMaterial({
    map: screenTexture,
    toneMapped: false,
  });
  const screenMesh = new THREE.Mesh(new THREE.PlaneGeometry(2.16, 3.2), screenMat);
  screenMesh.position.z = 0.118;
  group.add(screenMesh);

  const notch = new THREE.Mesh(
    new THREE.BoxGeometry(0.46, 0.075, 0.035),
    makeToonMaterial(0x090d16)
  );
  notch.position.set(0, 1.66, 0.116);
  group.add(notch);

  group.scale.setScalar(scale);
  return group;
}
