/**
 * TrapBlock v2 LONG-FORM (16:9, 1920x1080) documentary motion-graphics layer.
 *
 * Renders full-frame, opaque 2D "evidence" graphics (recreated headlines, animated stats, quote
 * cards, case files, attack-flow diagrams, timelines, checklists) plus the pipeline-generated
 * chapter title cards and the end screen onto the HUD canvas, intercut between the 3D scenes.
 *
 * Guarantees:
 *   - Canvas 2D only, static ES module imports, no network access, no dynamic code, no DOM markup.
 *   - Deterministic: every pixel depends only on (localT, globalT, storyboard) plus PRNGs seeded
 *     from episode_id / shot_id. No unseeded randomness and no wall-clock time.
 *   - Text is NEVER truncated, ellipsized or squashed: fitText() wraps on words and shrinks the
 *     font until every word fits its box. Text that still cannot fit at the minimum readable size
 *     is drawn anyway and registered in a de-duplicated overflow report (getOverflowReport) so
 *     render_video.mjs fails the job before frames are encoded or published.
 *   - Everything is laid out in a virtual 1920x1080 design space that is uniformly scaled to the
 *     canvas, so minimum font sizes (titles >= 40, body >= 26, labels >= 20 design px) scale with
 *     height / 1080.
 *   - Continuous visible motion for the QA frozen-frame gate (orbiting glows, scrolling grids,
 *     drifting particles, light sweeps, slow push-in on every panel) and never a flat or black
 *     frame (textured gradient backdrop; intro animations start from >= 60% opacity).
 */

import {
  FONT_STACK,
  clamp,
  createRng,
  drawRoundedRect,
  easeInOutQuad,
  easeOutBack,
  easeOutCubic,
  lerp,
} from "./materials.js";

export const DESIGN_WIDTH = 1920;
export const DESIGN_HEIGHT = 1080;

/** Minimum readable font sizes in 1080p design pixels (scaled by height / 1080 when drawn). */
export const MIN_FONT_PX = Object.freeze({ title: 40, body: 26, label: 20 });

const DEFAULT_COLORS = Object.freeze({
  background_dark: "#0B0F1A",
  surface_panel: "#141B2D",
  primary_accent: "#FFE600",
  secondary_accent: "#00E5FF",
  danger_red: "#FF0033",
  warning_amber: "#FF9F1C",
  safe_green: "#00E5FF",
  text_primary: "#FFFFFF",
  text_muted: "#A9B4CC",
});

/** Graphics stay clear of the top HUD band (y < ~120px) and leave the bottom ~70px quiet. */
const CONTENT_TOP = 150;
const CONTENT_BOTTOM = 990;
const CONTENT_MID = 565;
const INK = "#0D1220";

// ---------------------------------------------------------------------------
// Small math / string helpers
// ---------------------------------------------------------------------------

function posMod(value, mod) {
  const r = value % mod;
  return r < 0 ? r + mod : r;
}

function ramp(t, start, dur) {
  if (!(dur > 0)) return t >= start ? 1 : 0;
  return clamp((t - start) / dur, 0, 1);
}

function bump(u) {
  return Math.sin(Math.PI * clamp(u, 0, 1));
}

function hashString(str) {
  let h = 0x811c9dc5;
  const s = String(str);
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

function toInt(value, fallback, min, max) {
  if (value === null || value === undefined) return fallback;
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return clamp(Math.round(n), min, max);
}

function asList(value) {
  return Array.isArray(value) ? value : [];
}

/** Collapse whitespace runs and trim (the exact string that is measured, drawn and reported). */
export function normalizeText(value) {
  if (value === null || value === undefined) return "";
  return String(value).replace(/\s+/g, " ").trim();
}

function upper(value) {
  return normalizeText(value).toUpperCase();
}

function hasText(value) {
  return normalizeText(value).length > 0;
}

// ---------------------------------------------------------------------------
// Colour helpers
// ---------------------------------------------------------------------------

const HEX_RE = /^#?(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;
const rgbCache = new Map();

function hexToRgb(hex) {
  const key = String(hex || "").trim();
  const hit = rgbCache.get(key);
  if (hit) return hit;
  let out = { r: 255, g: 255, b: 255 };
  if (HEX_RE.test(key)) {
    let digits = key.replace("#", "");
    if (digits.length === 3) {
      digits = digits[0] + digits[0] + digits[1] + digits[1] + digits[2] + digits[2];
    }
    const n = Number.parseInt(digits, 16);
    out = { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
  }
  if (rgbCache.size > 256) rgbCache.clear();
  rgbCache.set(key, out);
  return out;
}

function toRgb(color) {
  if (color && typeof color === "object" && Number.isFinite(color.r)) return color;
  return hexToRgb(color);
}

/** CSS rgba() string from a hex colour or an {r, g, b} object. */
export function rgba(color, alpha = 1) {
  const c = toRgb(color);
  const a = clamp(Number.isFinite(alpha) ? alpha : 1, 0, 1);
  return `rgba(${Math.round(c.r)}, ${Math.round(c.g)}, ${Math.round(c.b)}, ${a.toFixed(3)})`;
}

function mixRgb(colorA, colorB, t) {
  const a = toRgb(colorA);
  const b = toRgb(colorB);
  const u = clamp(Number.isFinite(t) ? t : 0, 0, 1);
  return { r: lerp(a.r, b.r, u), g: lerp(a.g, b.g, u), b: lerp(a.b, b.b, u) };
}

const paletteCache = new WeakMap();
const NO_BRAND = Object.freeze({});

/** Brand palette (brand.colors when valid hex, otherwise the TrapBlock defaults). */
export function resolvePalette(brand) {
  const key = brand && typeof brand === "object" ? brand : NO_BRAND;
  const hit = paletteCache.get(key);
  if (hit) return hit;
  const colors = key.colors && typeof key.colors === "object" ? key.colors : {};
  const pick = (name) => {
    const raw = colors[name];
    if (typeof raw === "string" && HEX_RE.test(raw.trim())) {
      const v = raw.trim();
      return v.startsWith("#") ? v : `#${v}`;
    }
    return DEFAULT_COLORS[name];
  };
  const pal = Object.freeze({
    bg: pick("background_dark"),
    panel: pick("surface_panel"),
    primary: pick("primary_accent"),
    secondary: pick("secondary_accent"),
    danger: pick("danger_red"),
    warning: pick("warning_amber"),
    safe: pick("safe_green"),
    text: pick("text_primary"),
    muted: pick("text_muted"),
  });
  paletteCache.set(key, pal);
  return pal;
}

function accentColor(pal, accent, fallback) {
  if (accent === "danger") return pal.danger;
  if (accent === "safe") return pal.safe;
  if (accent === "info") return pal.secondary;
  return fallback;
}

/**
 * Threat segment colour graded cyan -> amber -> crimson by index (returns an {r, g, b} object).
 * Brand colour discipline: HUD threat elements never use green.
 */
export function threatSegmentColor(palette, index, count = 10) {
  const pal = palette || resolvePalette(null);
  const n = Math.max(2, Number(count) || 10);
  const u = clamp((Number(index) || 0) / (n - 1), 0, 1);
  return u <= 0.5
    ? mixRgb(pal.secondary, pal.warning, u / 0.5)
    : mixRgb(pal.warning, pal.danger, (u - 0.5) / 0.5);
}

// ---------------------------------------------------------------------------
// Overflow registry (de-duplicated by shot_id + field)
// ---------------------------------------------------------------------------

const overflowRegistry = new Map();

export function resetOverflowReport() {
  overflowRegistry.clear();
}

/** JSON-serializable list of {shot_id, field, text, detail} records. */
export function getOverflowReport() {
  return Array.from(overflowRegistry.values(), (rec) => ({ ...rec }));
}

export function registerOverflow(shotId, field, text, detail) {
  const sid = shotId === undefined ? null : shotId;
  const key = `${String(sid)}|${String(field)}`;
  if (overflowRegistry.has(key)) return false;
  overflowRegistry.set(key, {
    shot_id: sid,
    field: String(field),
    text: String(text ?? ""),
    detail: String(detail ?? ""),
  });
  return true;
}

// ---------------------------------------------------------------------------
// Measured text fitting (wrap on words, shrink font, never drop or squash words)
// ---------------------------------------------------------------------------

const fitCache = new Map();
const FIT_CACHE_LIMIT = 4000;
const BREAK_AFTER = "/-_.?&@:,;|\u00B7";

function fontString(weight, size) {
  return `${weight} ${size}px ${FONT_STACK}`;
}

function roundSize(size) {
  return Math.round(size * 100) / 100;
}

function tokenize(text) {
  const tokens = [];
  const re = /\S+/g;
  let m = re.exec(text);
  while (m !== null) {
    tokens.push({ text: m[0], start: m.index, end: m.index + m[0].length });
    m = re.exec(text);
  }
  return tokens;
}

/** Last-resort split of one over-long token (prefers separator boundaries, then characters). */
function breakToken(ctx, tok, maxWidth) {
  const str = tok.text;
  const pieces = [];
  let start = 0;
  while (start < str.length) {
    let end = start + 1;
    while (end < str.length && ctx.measureText(str.slice(start, end + 1)).width <= maxWidth) {
      end += 1;
    }
    if (end < str.length) {
      const minKeep = start + Math.max(1, Math.floor((end - start) * 0.45));
      for (let k = end; k >= minKeep; k--) {
        if (BREAK_AFTER.includes(str[k - 1])) {
          end = k;
          break;
        }
      }
    }
    pieces.push({ text: str.slice(start, end), start: tok.start + start, end: tok.start + end });
    start = end;
  }
  return pieces;
}

function wrapTokens(ctx, text, tokens, maxWidth, allowBreak) {
  const spans = [];
  let broke = false;
  let tooWide = false;
  let curStart = -1;
  let curEnd = -1;
  const flush = () => {
    if (curStart >= 0) spans.push({ start: curStart, end: curEnd });
    curStart = -1;
    curEnd = -1;
  };
  for (const tok of tokens) {
    const tokW = ctx.measureText(tok.text).width;
    if (tokW > maxWidth) {
      flush();
      if (!allowBreak) {
        tooWide = true;
        spans.push({ start: tok.start, end: tok.end });
        continue;
      }
      broke = true;
      const pieces = breakToken(ctx, tok, maxWidth);
      for (let i = 0; i < pieces.length - 1; i++) {
        spans.push({ start: pieces[i].start, end: pieces[i].end });
      }
      const last = pieces[pieces.length - 1];
      curStart = last.start;
      curEnd = last.end;
      continue;
    }
    if (curStart < 0) {
      curStart = tok.start;
      curEnd = tok.end;
      continue;
    }
    if (ctx.measureText(text.slice(curStart, tok.end)).width <= maxWidth) {
      curEnd = tok.end;
    } else {
      flush();
      curStart = tok.start;
      curEnd = tok.end;
    }
  }
  flush();
  const lines = spans.map((sp) => text.slice(sp.start, sp.end));
  const widths = lines.map((ln) => ctx.measureText(ln).width);
  return { lines, starts: spans.map((sp) => sp.start), widths, broke, tooWide };
}

function makeLayout(text, wrap, size, weight, lineHeight, overflow, detail) {
  const lines = wrap ? wrap.lines : [];
  const widths = wrap ? wrap.widths : [];
  const lh = size * lineHeight;
  return Object.freeze({
    text,
    lines,
    starts: wrap ? wrap.starts : [],
    widths,
    fontSize: size,
    weight,
    font: fontString(weight, size),
    lineHeightPx: lh,
    width: widths.length ? Math.max(...widths) : 0,
    height: lines.length * lh,
    overflow: Boolean(overflow),
    detail: detail || "",
  });
}

function computeFit(ctx, text, cfg) {
  const { maxWidth, maxHeight, maxFont, minFont, weight, lineHeight, maxLines } = cfg;
  const tokens = tokenize(text);
  if (tokens.length === 0) {
    return makeLayout(text, null, roundSize(maxFont), weight, lineHeight, false, "");
  }
  const step = maxFont >= 24 ? 1 : 0.5;
  const sizes = [];
  for (let s = maxFont; s > minFont + 1e-6; s -= step) sizes.push(roundSize(s));
  sizes.push(roundSize(minFont));
  for (const size of sizes) {
    ctx.font = fontString(weight, size);
    const wrap = wrapTokens(ctx, text, tokens, maxWidth, false);
    if (wrap.tooWide) continue;
    if (wrap.lines.length > maxLines) continue;
    if (wrap.lines.length * size * lineHeight > maxHeight + 0.5) continue;
    return makeLayout(text, wrap, size, weight, lineHeight, false, "");
  }
  // Nothing fits: draw at the minimum size anyway (all words kept) and report the overflow.
  const size = roundSize(minFont);
  ctx.font = fontString(weight, size);
  const wrap = wrapTokens(ctx, text, tokens, maxWidth, true);
  const problems = [];
  if (wrap.broke) problems.push("an over-long word had to be broken");
  if (wrap.lines.length > maxLines) problems.push(`needs ${wrap.lines.length} lines (max ${maxLines})`);
  const needH = wrap.lines.length * size * lineHeight;
  if (needH > maxHeight + 0.5) {
    problems.push(`needs ${Math.ceil(needH)}px height (max ${Math.floor(maxHeight)}px)`);
  }
  const widest = wrap.widths.length ? Math.max(...wrap.widths) : 0;
  if (widest > maxWidth + 0.5) {
    problems.push(`a single glyph run is ${Math.ceil(widest)}px wide (max ${Math.floor(maxWidth)}px)`);
  }
  const box = `${Math.round(maxWidth)}x${Number.isFinite(maxHeight) ? Math.round(maxHeight) : "auto"}`;
  const linesCap = Number.isFinite(maxLines) ? maxLines : "auto";
  const detail = `${problems.join("; ") || "does not fit"} at min font ${size}px (box ${box}, max lines ${linesCap})`;
  return makeLayout(text, wrap, size, weight, lineHeight, true, detail);
}

/**
 * Fit `text` into a maxWidth x maxHeight box with at most maxLines lines by wrapping on words and
 * shrinking the font from maxFont down to minFont. Words are never dropped or ellipsized and the
 * text is never squashed horizontally. Only if nothing fits at minFont is an over-long token
 * broken (last resort) and the overflow registered as {shot_id, field, text, detail}.
 *
 * Returns a frozen layout: {text, lines, starts, widths, fontSize, font, lineHeightPx, width,
 * height, overflow, detail}. Results are cached, so calling it every frame is cheap.
 */
export function fitText(ctx, text, opts = {}) {
  const normalized = normalizeText(text);
  const maxWidth = Math.max(1, Number(opts.maxWidth) || 1);
  const maxHeightRaw = Number(opts.maxHeight);
  const maxHeight = Number.isFinite(maxHeightRaw) && maxHeightRaw > 0 ? maxHeightRaw : Infinity;
  const maxFontRaw = Number(opts.maxFont) > 0 ? Number(opts.maxFont) : 32;
  const minFontRaw =
    Number(opts.minFont) > 0 ? Number(opts.minFont) : Math.min(maxFontRaw, MIN_FONT_PX.label);
  const minFont = Math.min(minFontRaw, maxFontRaw);
  const maxFont = Math.max(maxFontRaw, minFont);
  const weight = opts.weight === 700 || opts.weight === "700" ? 700 : 800;
  const lineHeight = Number(opts.lineHeight) > 0 ? Number(opts.lineHeight) : 1.18;
  const maxLinesRaw = Number(opts.maxLines);
  const maxLines = Number.isFinite(maxLinesRaw) && maxLinesRaw >= 1 ? Math.floor(maxLinesRaw) : Infinity;
  const key = [
    weight,
    maxWidth.toFixed(2),
    Number.isFinite(maxHeight) ? maxHeight.toFixed(2) : "inf",
    maxFont.toFixed(2),
    minFont.toFixed(2),
    lineHeight.toFixed(3),
    Number.isFinite(maxLines) ? maxLines : "inf",
    normalized,
  ].join("|");
  let layout = fitCache.get(key);
  if (!layout) {
    const prevFont = ctx.font;
    layout = computeFit(ctx, normalized, { maxWidth, maxHeight, maxFont, minFont, weight, lineHeight, maxLines });
    ctx.font = prevFont;
    if (fitCache.size >= FIT_CACHE_LIMIT) fitCache.clear();
    fitCache.set(key, layout);
  }
  if (layout.overflow && opts.report !== false) {
    registerOverflow(opts.shotId === undefined ? null : opts.shotId, opts.field || "text", normalized, layout.detail);
  }
  return layout;
}

function makeFitter(ctx, shotId) {
  return (text, field, opts) => fitText(ctx, text, { ...opts, shotId, field });
}

// ---------------------------------------------------------------------------
// Text drawing helpers
// ---------------------------------------------------------------------------

function lineLeft(x, align, w) {
  if (align === "center") return x - w / 2;
  if (align === "right") return x - w;
  return x;
}

function revealLine(t, start, dur = 0.45, from = 0.62) {
  const e = easeOutCubic(ramp(t, start, dur));
  return { alpha: lerp(from, 1, e), dy: (1 - e) * 14 };
}

/** Draw a fitText layout; `top` is the top of the text block (lines are vertically centred). */
function drawTextLayout(ctx, layout, x, top, opts = {}) {
  if (!layout || layout.lines.length === 0) return;
  const align = opts.align || "left";
  const lh = layout.lineHeightPx;
  const baseAlpha = ctx.globalAlpha;
  ctx.font = layout.font;
  ctx.textAlign = align;
  ctx.textBaseline = "middle";
  ctx.fillStyle = opts.color || "#FFFFFF";
  for (let i = 0; i < layout.lines.length; i++) {
    let alpha = 1;
    let dy = 0;
    if (typeof opts.lineReveal === "function") {
      const r = opts.lineReveal(i);
      alpha = r.alpha;
      dy = r.dy || 0;
    }
    if (alpha <= 0.002) continue;
    ctx.globalAlpha = baseAlpha * alpha;
    ctx.fillText(layout.lines[i], x, top + lh * (i + 0.5) + dy);
  }
  ctx.globalAlpha = baseAlpha;
}

/** Like drawTextLayout but recolours highlight spans (from computeHighlightSpans). */
function drawRichLayout(ctx, layout, x, top, opts = {}) {
  if (!layout || layout.lines.length === 0) return;
  const align = opts.align || "left";
  const lh = layout.lineHeightPx;
  const spans = Array.isArray(opts.spans) ? opts.spans : [];
  const baseAlpha = ctx.globalAlpha;
  const baseColor = opts.color || "#FFFFFF";
  const spanColor = opts.spanColor || baseColor;
  ctx.font = layout.font;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  for (let i = 0; i < layout.lines.length; i++) {
    let alpha = 1;
    let dy = 0;
    if (typeof opts.lineReveal === "function") {
      const r = opts.lineReveal(i);
      alpha = r.alpha;
      dy = r.dy || 0;
    }
    if (alpha <= 0.002) continue;
    ctx.globalAlpha = baseAlpha * alpha;
    const line = layout.lines[i];
    const left = lineLeft(x, align, layout.widths[i] || 0);
    const y = top + lh * (i + 0.5) + dy;
    const sp = spans.find((s) => s.line === i);
    if (!sp) {
      ctx.fillStyle = baseColor;
      ctx.fillText(line, left, y);
      continue;
    }
    const before = line.slice(0, sp.from);
    const match = line.slice(sp.from, sp.to);
    const after = line.slice(sp.to);
    if (before) {
      ctx.fillStyle = baseColor;
      ctx.fillText(before, left, y);
    }
    ctx.fillStyle = spanColor;
    ctx.fillText(match, left + sp.x, y);
    if (after) {
      ctx.fillStyle = baseColor;
      ctx.fillText(after, left + sp.x + sp.w, y);
    }
  }
  ctx.globalAlpha = baseAlpha;
}

/** Locate a highlight phrase inside a wrapped layout -> per-line spans with pixel offsets. */
function computeHighlightSpans(ctx, layout, needle) {
  const n = normalizeText(needle);
  if (!layout || !n || layout.lines.length === 0) return [];
  const hay = layout.text;
  let idx = -1;
  const lowerHay = hay.toLowerCase();
  if (lowerHay.length === hay.length) idx = lowerHay.indexOf(n.toLowerCase());
  if (idx < 0) idx = hay.indexOf(n);
  if (idx < 0) return [];
  const hlEnd = idx + n.length;
  const prevFont = ctx.font;
  ctx.font = layout.font;
  const spans = [];
  for (let i = 0; i < layout.lines.length; i++) {
    const ls = layout.starts[i];
    const line = layout.lines[i];
    const a = Math.max(idx, ls);
    const b = Math.min(hlEnd, ls + line.length);
    if (b > a) {
      const from = a - ls;
      const to = b - ls;
      spans.push({
        line: i,
        from,
        to,
        x: ctx.measureText(line.slice(0, from)).width,
        w: ctx.measureText(line.slice(from, to)).width,
      });
    }
  }
  ctx.font = prevFont;
  return spans;
}

/** Animated yellow highlighter sweep behind highlight spans (progress 0..1 across all spans). */
function drawMarker(ctx, layout, spans, x, top, progress, color, align = "left") {
  if (!layout || !spans.length || progress <= 0) return;
  const total = spans.reduce((acc, s) => acc + s.w, 0);
  if (total <= 0) return;
  let remaining = clamp(progress, 0, 1) * total;
  const fs = layout.fontSize;
  const lh = layout.lineHeightPx;
  ctx.fillStyle = color;
  for (const sp of spans) {
    if (remaining <= 0) break;
    const w = Math.min(sp.w, remaining);
    remaining -= sp.w;
    const left = lineLeft(x, align, layout.widths[sp.line] || 0) + sp.x - 6;
    const cy = top + lh * (sp.line + 0.5);
    const y0 = cy - fs * 0.5;
    const h = fs * 0.98;
    ctx.beginPath();
    ctx.moveTo(left + 3, y0 + 3);
    ctx.lineTo(left + w + 12, y0);
    ctx.lineTo(left + w + 9, y0 + h);
    ctx.lineTo(left, y0 + h + 2);
    ctx.closePath();
    ctx.fill();
  }
}

function drawUnderlineSweep(ctx, layout, spans, x, top, progress, color, align = "left") {
  if (!layout || !spans.length || progress <= 0) return;
  const total = spans.reduce((acc, s) => acc + s.w, 0);
  if (total <= 0) return;
  let remaining = clamp(progress, 0, 1) * total;
  const fs = layout.fontSize;
  const lh = layout.lineHeightPx;
  ctx.fillStyle = color;
  for (const sp of spans) {
    if (remaining <= 0) break;
    const w = Math.min(sp.w, remaining);
    remaining -= sp.w;
    const left = lineLeft(x, align, layout.widths[sp.line] || 0) + sp.x;
    const y = top + lh * (sp.line + 0.5) + fs * 0.42;
    ctx.fillRect(left, y, w, Math.max(3, fs * 0.07));
  }
}

// ---------------------------------------------------------------------------
// Shared visual building blocks
// ---------------------------------------------------------------------------

function drawGlow(ctx, x, y, r, color, alpha) {
  if (!(alpha > 0) || !(r > 0)) return;
  const g = ctx.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0, rgba(color, alpha));
  g.addColorStop(0.4, rgba(color, alpha * 0.45));
  g.addColorStop(1, rgba(color, 0));
  ctx.fillStyle = g;
  ctx.fillRect(x - r, y - r, r * 2, r * 2);
}

/** Cheap layered soft shadow (no shadowBlur, which is slow in software rasterization). */
function drawSoftShadow(ctx, x, y, w, h, r, strength = 1) {
  const layers = [
    [26, 0.07],
    [16, 0.09],
    [8, 0.12],
  ];
  for (const [spread, a] of layers) {
    ctx.fillStyle = `rgba(0, 0, 0, ${clamp(a * strength, 0, 1).toFixed(3)})`;
    drawRoundedRect(ctx, x - spread, y - spread + 18, w + spread * 2, h + spread * 2, r + spread);
    ctx.fill();
  }
}

function drawGlassPanel(ctx, x, y, w, h, r, pal, edgeColor, opts = {}) {
  drawSoftShadow(ctx, x, y, w, h, r, opts.shadow ?? 1);
  const a = opts.alpha ?? 0.94;
  const g = ctx.createLinearGradient(0, y, 0, y + h);
  g.addColorStop(0, rgba(pal.panel, a));
  g.addColorStop(1, rgba(mixRgb(pal.panel, pal.bg, 0.6), a));
  ctx.fillStyle = g;
  drawRoundedRect(ctx, x, y, w, h, r);
  ctx.fill();
  ctx.strokeStyle = rgba(edgeColor || pal.secondary, opts.edgeAlpha ?? 0.32);
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.strokeStyle = "rgba(255, 255, 255, 0.06)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(x + r, y + 2.5);
  ctx.lineTo(x + w - r, y + 2.5);
  ctx.stroke();
}

/** Rounded pill with a single-line layout. `x` is the left edge (or centre if align=center). */
function drawPill(ctx, layout, x, y, o = {}) {
  if (!layout || layout.lines.length === 0) return { x, y, w: 0, h: 0 };
  const h = o.height || Math.round(layout.fontSize * 1.85);
  const padX = o.padX ?? 20;
  const dotSpace = o.dot ? h * 0.5 : 0;
  const text = layout.lines.join(" ");
  ctx.font = layout.font;
  const textW = ctx.measureText(text).width;
  const w = textW + padX * 2 + dotSpace;
  const left = o.align === "center" ? x - w / 2 : x;
  ctx.fillStyle = o.bg || "rgba(255, 255, 255, 0.1)";
  drawRoundedRect(ctx, left, y, w, h, h / 2);
  ctx.fill();
  if (o.stroke) {
    ctx.strokeStyle = o.stroke;
    ctx.lineWidth = 2;
    ctx.stroke();
  }
  let tx = left + padX;
  if (o.dot) {
    ctx.fillStyle = o.dotColor || o.fg || "#FFFFFF";
    ctx.beginPath();
    ctx.arc(tx + h * 0.14, y + h / 2, h * 0.13, 0, Math.PI * 2);
    ctx.fill();
    tx += dotSpace;
  }
  ctx.fillStyle = o.fg || "#FFFFFF";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(text, tx, y + h / 2 + 1);
  return { x: left, y, w, h };
}

/** Rubber stamp that slams in at t0 with a small scale overshoot; ink gaps in knockColor. */
function drawStamp(ctx, layout, cx, cy, color, t0, t, knockColor, seed, opts = {}) {
  if (!layout || layout.lines.length === 0) return;
  const p = ramp(t, t0, 0.3);
  if (p <= 0) return;
  const sc = lerp(1.9, 1, easeOutBack(p));
  const alpha = clamp(p * 2.2, 0, 1) * (opts.alpha ?? 0.92);
  const lh = layout.lineHeightPx;
  const textH = layout.lines.length * lh;
  const w = layout.width + 70;
  const h = textH + 34;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(opts.angle ?? -0.16);
  ctx.scale(sc, sc);
  ctx.globalAlpha *= alpha;
  const baseAlpha = ctx.globalAlpha;
  ctx.strokeStyle = color;
  ctx.lineWidth = 7;
  drawRoundedRect(ctx, -w / 2, -h / 2, w, h, 12);
  ctx.stroke();
  ctx.lineWidth = 2.5;
  drawRoundedRect(ctx, -w / 2 + 10, -h / 2 + 10, w - 20, h - 20, 7);
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.font = layout.font;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  for (let i = 0; i < layout.lines.length; i++) {
    ctx.fillText(layout.lines[i], 0, -textH / 2 + lh * (i + 0.5) + 1);
  }
  if (knockColor) {
    const rng = createRng(seed);
    ctx.fillStyle = knockColor;
    for (let i = 0; i < 36; i++) {
      const sx = (rng() - 0.5) * w;
      const sy = (rng() - 0.5) * h;
      const sr = 0.8 + rng() * 2.4;
      ctx.globalAlpha = baseAlpha * (0.45 + rng() * 0.45);
      ctx.beginPath();
      ctx.arc(sx, sy, sr, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  ctx.restore();
}

/** Decaying 0..1 impulse just after a stamp lands (used for a tiny card shake). */
function stampImpact(t, t0) {
  const dt = t - (t0 + 0.2);
  if (dt < 0 || dt > 0.3) return 0;
  return 1 - dt / 0.3;
}

/** Slow push-in + drift + intro settle (from >= 66% opacity) for the main panel. */
function panelMotion(t, dur, seed, o = {}) {
  const intro = easeOutCubic(ramp(t, 0, o.introDur ?? 0.5));
  const u = clamp(t / Math.max(dur, 0.5), 0, 1);
  const push = 1 + (o.push ?? 0.026) * u;
  const scale = push * lerp(o.introScale ?? 0.955, 1, intro);
  const ph = (seed % 628) / 100;
  const dx = Math.sin(t * 0.42 + ph) * (o.driftX ?? 6) + (u - 0.5) * (o.panX ?? 16);
  const dy = Math.cos(t * 0.35 + ph * 1.3) * (o.driftY ?? 4) + (1 - intro) * (o.introDy ?? 18);
  const rot = (o.rot0 ?? 0) + (o.rotDrift ?? 0) * u;
  const alpha = lerp(o.introAlpha ?? 0.66, 1, intro);
  return { scale, dx, dy, rot, alpha, intro };
}

function applyMotion(ctx, m, cx, cy) {
  ctx.translate(cx + m.dx, cy + m.dy);
  if (m.rot) ctx.rotate(m.rot);
  ctx.scale(m.scale, m.scale);
  ctx.translate(-cx, -cy);
  ctx.globalAlpha *= m.alpha;
}

function drawCornerBrackets(ctx, x, y, w, h, len, color, lw) {
  ctx.strokeStyle = color;
  ctx.lineWidth = lw;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(x, y + len);
  ctx.lineTo(x, y);
  ctx.lineTo(x + len, y);
  ctx.moveTo(x + w - len, y);
  ctx.lineTo(x + w, y);
  ctx.lineTo(x + w, y + len);
  ctx.moveTo(x + w, y + h - len);
  ctx.lineTo(x + w, y + h);
  ctx.lineTo(x + w - len, y + h);
  ctx.moveTo(x + len, y + h);
  ctx.lineTo(x, y + h);
  ctx.lineTo(x, y + h - len);
  ctx.stroke();
}

function drawCheckMark(ctx, cx, cy, size, progress, color) {
  if (progress <= 0) return;
  const s = size / 56;
  const p0 = { x: cx - 13 * s, y: cy + 1 * s };
  const p1 = { x: cx - 3 * s, y: cy + 11 * s };
  const p2 = { x: cx + 15 * s, y: cy - 11 * s };
  const l1 = Math.hypot(p1.x - p0.x, p1.y - p0.y);
  const l2 = Math.hypot(p2.x - p1.x, p2.y - p1.y);
  const d = clamp(progress, 0, 1) * (l1 + l2);
  ctx.strokeStyle = color;
  ctx.lineWidth = 6.5 * s;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(p0.x, p0.y);
  if (d <= l1) {
    const u = d / l1;
    ctx.lineTo(lerp(p0.x, p1.x, u), lerp(p0.y, p1.y, u));
  } else {
    ctx.lineTo(p1.x, p1.y);
    const u = (d - l1) / l2;
    ctx.lineTo(lerp(p1.x, p2.x, u), lerp(p1.y, p2.y, u));
  }
  ctx.stroke();
}

function drawFingerprint(ctx, cx, cy, color) {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 3;
  ctx.lineCap = "round";
  for (let i = 0; i < 8; i++) {
    const r = 12 + i * 9;
    ctx.beginPath();
    ctx.ellipse(cx, cy, r * 0.8, r, 0, Math.PI * (0.15 + i * 0.03), Math.PI * (1.85 - i * 0.02));
    ctx.stroke();
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Animated cinematic backdrop (opaque, textured, always moving)
// ---------------------------------------------------------------------------

const particleCache = new Map();
const DATA_GLYPHS = ["0x1F", "1011", "A9", "0110", "7E", "FF", "101", "3C", "0x0D", "11"];

function getParticles(seed) {
  const hit = particleCache.get(seed);
  if (hit) return hit;
  const rng = createRng(seed ^ 0x5bd1e995);
  const list = [];
  for (let i = 0; i < 64; i++) {
    list.push({
      x: rng() * DESIGN_WIDTH,
      y: rng() * DESIGN_HEIGHT,
      speed: 14 + rng() * 46,
      size: 1.6 + rng() * 3.4,
      alpha: 0.18 + rng() * 0.5,
      wobble: 6 + rng() * 22,
      freq: 0.2 + rng() * 0.7,
      phase: rng() * Math.PI * 2,
      tint: rng(),
      glyph: i % 5 === 0 ? DATA_GLYPHS[Math.floor(rng() * DATA_GLYPHS.length)] : null,
    });
  }
  if (particleCache.size > 64) particleCache.clear();
  particleCache.set(seed, list);
  return list;
}

function drawBackdrop(ctx, view, env, opts = {}) {
  const pal = env.pal;
  const t = env.bgT;
  const accent = opts.accent || pal.secondary;
  const accent2 = opts.accent2 || pal.secondary;
  const glow = opts.glow ?? 0.2;
  const { x0, y0, w, h } = view;
  const x1 = x0 + w;
  const y1 = y0 + h;

  // 1) Deep navy vertical gradient (never a flat fill).
  const base = ctx.createLinearGradient(0, y0, 0, y1);
  base.addColorStop(0, pal.bg);
  base.addColorStop(0.55, rgba(mixRgb(pal.bg, pal.panel, 0.55), 1));
  base.addColorStop(1, pal.panel);
  ctx.fillStyle = base;
  ctx.fillRect(x0, y0, w, h);

  // 2) Two slowly orbiting accent glows.
  const ph = env.bgPhase;
  drawGlow(ctx, 960 + 600 * Math.sin(t * 0.29 + ph), 470 + 230 * Math.cos(t * 0.23 + ph * 1.3), 860, accent, glow);
  drawGlow(
    ctx,
    960 + 640 * Math.cos(t * 0.17 + ph * 0.7 + 2.1),
    640 + 210 * Math.sin(t * 0.31 + ph),
    760,
    accent2,
    glow * 0.62
  );

  // 3) Faint flat cyan grid scrolling diagonally (~38 px/s).
  const gs = 96;
  const gox = posMod(t * 33, gs);
  const goy = posMod(t * 19, gs);
  ctx.beginPath();
  for (let gx = gox + Math.floor((x0 - gox) / gs) * gs; gx <= x1; gx += gs) {
    ctx.moveTo(gx, y0);
    ctx.lineTo(gx, y1);
  }
  for (let gy = goy + Math.floor((y0 - goy) / gs) * gs; gy <= y1; gy += gs) {
    ctx.moveTo(x0, gy);
    ctx.lineTo(x1, gy);
  }
  ctx.strokeStyle = rgba(pal.secondary, 0.065);
  ctx.lineWidth = 1.5;
  ctx.stroke();

  // 4) Perspective floor grid rushing toward the camera.
  const horizon = 700;
  if (y1 > horizon) {
    const floorBottom = Math.max(y1, DESIGN_HEIGHT);
    const floorH = floorBottom - horizon;
    const fg = ctx.createLinearGradient(0, horizon, 0, floorBottom);
    fg.addColorStop(0, rgba(pal.secondary, 0));
    fg.addColorStop(1, rgba(pal.secondary, 0.2));
    ctx.beginPath();
    for (let i = -14; i <= 14; i++) {
      ctx.moveTo(960 + i * 36, horizon);
      ctx.lineTo(960 + i * 250, floorBottom);
    }
    const phase = posMod(t * 0.55, 1);
    const focal = 1.6;
    for (let k = 0; k < 14; k++) {
      const d = k + 1 - phase;
      const yy = horizon + (floorH * focal) / (d + focal);
      ctx.moveTo(x0, yy);
      ctx.lineTo(x1, yy);
    }
    ctx.strokeStyle = fg;
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  // 5) Drifting particles + faint data glyphs.
  const parts = getParticles(env.bgSeed);
  ctx.font = `700 18px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const spanY = h + 60;
  for (const p of parts) {
    const py = y0 - 30 + posMod(p.y - t * p.speed, spanY);
    const px = x0 + (p.x / DESIGN_WIDTH) * w + Math.sin(t * p.freq + p.phase) * p.wobble;
    const col = p.tint < 0.62 ? pal.secondary : p.tint < 0.85 ? pal.text : accent;
    if (p.glyph) {
      ctx.fillStyle = rgba(col, p.alpha * 0.45);
      ctx.fillText(p.glyph, px, py);
    } else {
      ctx.fillStyle = rgba(col, p.alpha);
      ctx.fillRect(px - p.size / 2, py - p.size / 2, p.size, p.size);
    }
  }

  // 6) Slow diagonal light sweep.
  const sweepX = x0 - 700 + posMod(t * 240 + ph * 300, w + 1400);
  ctx.save();
  ctx.translate(sweepX, DESIGN_HEIGHT / 2);
  ctx.rotate(-0.38);
  const sg = ctx.createLinearGradient(-260, 0, 260, 0);
  sg.addColorStop(0, "rgba(255, 255, 255, 0)");
  sg.addColorStop(0.5, `rgba(255, 255, 255, ${clamp(opts.sweep ?? 0.045, 0, 1).toFixed(3)})`);
  sg.addColorStop(1, "rgba(255, 255, 255, 0)");
  ctx.fillStyle = sg;
  ctx.fillRect(-260, -1300, 520, 2600);
  ctx.restore();

  // 7) Cinematic vignette (rich edges, never black).
  const vg = ctx.createRadialGradient(960, 540, 360, 960, 540, 1180);
  vg.addColorStop(0, "rgba(0, 0, 0, 0)");
  vg.addColorStop(1, "rgba(2, 4, 10, 0.55)");
  ctx.fillStyle = vg;
  ctx.fillRect(x0, y0, w, h);
}

// ---------------------------------------------------------------------------
// Procedural line icons (100x100 design box centred on the origin; no emoji glyphs)
// ---------------------------------------------------------------------------

const ICON_PAINTERS = {
  user(ctx) {
    ctx.beginPath();
    ctx.arc(0, -14, 17, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 42, 32, Math.PI, Math.PI * 2);
    ctx.stroke();
  },
  phone(ctx) {
    drawRoundedRect(ctx, -22, -40, 44, 80, 9);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-7, -30);
    ctx.lineTo(7, -30);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 29, 3.5, 0, Math.PI * 2);
    ctx.fill();
  },
  laptop(ctx) {
    drawRoundedRect(ctx, -32, -32, 64, 46, 5);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-46, 24);
    ctx.lineTo(46, 24);
    ctx.lineTo(40, 32);
    ctx.lineTo(-40, 32);
    ctx.closePath();
    ctx.stroke();
  },
  hacker(ctx) {
    ctx.beginPath();
    ctx.moveTo(-34, 42);
    ctx.bezierCurveTo(-38, -8, -24, -44, 0, -44);
    ctx.bezierCurveTo(24, -44, 38, -8, 34, 42);
    ctx.stroke();
    ctx.beginPath();
    ctx.ellipse(0, -4, 17, 22, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.save();
    ctx.globalAlpha *= 0.3;
    ctx.fill();
    ctx.restore();
    ctx.beginPath();
    ctx.moveTo(-11, -9);
    ctx.lineTo(-3, -5);
    ctx.moveTo(11, -9);
    ctx.lineTo(3, -5);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-6, 8);
    ctx.quadraticCurveTo(0, 12, 7, 6);
    ctx.stroke();
  },
  server(ctx) {
    for (let i = 0; i < 3; i++) {
      const y = -38 + i * 27;
      drawRoundedRect(ctx, -36, y, 72, 22, 5);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(-22, y + 11, 3.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-8, y + 11);
      ctx.lineTo(24, y + 11);
      ctx.stroke();
    }
  },
  bank(ctx) {
    ctx.beginPath();
    ctx.moveTo(-44, -16);
    ctx.lineTo(0, -42);
    ctx.lineTo(44, -16);
    ctx.closePath();
    ctx.stroke();
    ctx.beginPath();
    for (const x of [-29, -10, 10, 29]) {
      ctx.moveTo(x, -5);
      ctx.lineTo(x, 26);
    }
    ctx.moveTo(-46, 37);
    ctx.lineTo(46, 37);
    ctx.stroke();
  },
  globe(ctx) {
    ctx.beginPath();
    ctx.arc(0, 0, 38, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.ellipse(0, 0, 16, 38, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-38, 0);
    ctx.lineTo(38, 0);
    ctx.moveTo(-33, -19);
    ctx.lineTo(33, -19);
    ctx.moveTo(-33, 19);
    ctx.lineTo(33, 19);
    ctx.stroke();
  },
  cookie(ctx) {
    const a0 = Math.PI * 0.08;
    ctx.beginPath();
    ctx.arc(0, 0, 38, a0, Math.PI * 1.75);
    ctx.quadraticCurveTo(16, -4, 38 * Math.cos(a0), 38 * Math.sin(a0));
    ctx.closePath();
    ctx.stroke();
    for (const [x, y] of [
      [-14, -12],
      [-6, 16],
      [14, 18],
      [-24, 6],
      [8, -2],
    ]) {
      ctx.beginPath();
      ctx.arc(x, y, 4.2, 0, Math.PI * 2);
      ctx.fill();
    }
  },
  key(ctx) {
    ctx.rotate(-0.55);
    ctx.beginPath();
    ctx.arc(-24, 0, 15, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-9, 0);
    ctx.lineTo(42, 0);
    ctx.moveTo(28, 0);
    ctx.lineTo(28, 13);
    ctx.moveTo(39, 0);
    ctx.lineTo(39, 10);
    ctx.stroke();
  },
  lock(ctx) {
    ctx.beginPath();
    ctx.moveTo(-18, -6);
    ctx.lineTo(-18, -20);
    ctx.arc(0, -20, 18, Math.PI, Math.PI * 2);
    ctx.lineTo(18, -6);
    ctx.stroke();
    drawRoundedRect(ctx, -30, -6, 60, 46, 8);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 12, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(0, 14);
    ctx.lineTo(0, 26);
    ctx.stroke();
  },
  shield(ctx, o) {
    ctx.beginPath();
    ctx.moveTo(0, -42);
    ctx.lineTo(34, -30);
    ctx.lineTo(34, -2);
    ctx.bezierCurveTo(34, 22, 16, 36, 0, 44);
    ctx.bezierCurveTo(-16, 36, -34, 22, -34, -2);
    ctx.lineTo(-34, -30);
    ctx.closePath();
    ctx.stroke();
    if (!o || o.check !== false) {
      ctx.beginPath();
      ctx.moveTo(-14, 0);
      ctx.lineTo(-3, 12);
      ctx.lineTo(16, -10);
      ctx.stroke();
    }
  },
  mail(ctx) {
    drawRoundedRect(ctx, -40, -28, 80, 56, 7);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-36, -22);
    ctx.lineTo(0, 6);
    ctx.lineTo(36, -22);
    ctx.stroke();
  },
  qr(ctx) {
    const lw = ctx.lineWidth;
    ctx.lineWidth = 6;
    for (const [x, y] of [
      [-40, -40],
      [16, -40],
      [-40, 16],
    ]) {
      ctx.strokeRect(x + 3, y + 3, 18, 18);
      ctx.fillRect(x + 8, y + 8, 8, 8);
    }
    ctx.lineWidth = lw;
    const mods = [
      [-8, -40],
      [2, -30],
      [-8, -20],
      [-40, -8],
      [-28, 2],
      [-16, -8],
      [-4, 2],
      [8, -8],
      [20, 2],
      [30, -8],
      [16, 16],
      [30, 30],
      [4, 30],
      [-6, 16],
      [18, 32],
      [-4, -6],
    ];
    for (const [x, y] of mods) {
      ctx.fillRect(x, y, 8, 8);
    }
  },
  sim(ctx) {
    ctx.beginPath();
    ctx.moveTo(-28, -40);
    ctx.lineTo(14, -40);
    ctx.lineTo(30, -24);
    ctx.lineTo(30, 40);
    ctx.lineTo(-28, 40);
    ctx.closePath();
    ctx.stroke();
    const lw = ctx.lineWidth;
    ctx.lineWidth = lw * 0.7;
    drawRoundedRect(ctx, -16, -8, 32, 34, 4);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-16, 9);
    ctx.lineTo(16, 9);
    ctx.moveTo(0, -8);
    ctx.lineTo(0, 26);
    ctx.stroke();
    ctx.lineWidth = lw;
  },
  tower(ctx) {
    ctx.beginPath();
    ctx.moveTo(-20, 44);
    ctx.lineTo(0, -14);
    ctx.lineTo(20, 44);
    ctx.moveTo(-8.3, 10);
    ctx.lineTo(8.3, 10);
    ctx.moveTo(-14.5, 28);
    ctx.lineTo(14.5, 28);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, -20, 5, 0, Math.PI * 2);
    ctx.fill();
    for (const r of [15, 27]) {
      ctx.beginPath();
      ctx.arc(0, -20, r, Math.PI * 0.78, Math.PI * 1.22);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(0, -20, r, -Math.PI * 0.22, Math.PI * 0.22);
      ctx.stroke();
    }
  },
  bot(ctx) {
    drawRoundedRect(ctx, -34, -22, 68, 52, 12);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, -22);
    ctx.lineTo(0, -34);
    ctx.moveTo(-34, 2);
    ctx.lineTo(-42, 2);
    ctx.moveTo(34, 2);
    ctx.lineTo(42, 2);
    ctx.moveTo(-12, 16);
    ctx.lineTo(12, 16);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, -39, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(-13, 0, 6, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(13, 0, 6, 0, Math.PI * 2);
    ctx.fill();
  },
  chat(ctx) {
    ctx.beginPath();
    ctx.moveTo(-28, -32);
    ctx.lineTo(28, -32);
    ctx.quadraticCurveTo(42, -32, 42, -18);
    ctx.lineTo(42, 10);
    ctx.quadraticCurveTo(42, 24, 28, 24);
    ctx.lineTo(-4, 24);
    ctx.lineTo(-22, 40);
    ctx.lineTo(-20, 24);
    ctx.lineTo(-28, 24);
    ctx.quadraticCurveTo(-42, 24, -42, 10);
    ctx.lineTo(-42, -18);
    ctx.quadraticCurveTo(-42, -32, -28, -32);
    ctx.closePath();
    ctx.stroke();
    for (const x of [-16, 0, 16]) {
      ctx.beginPath();
      ctx.arc(x, -4, 4.5, 0, Math.PI * 2);
      ctx.fill();
    }
  },
  money(ctx) {
    drawRoundedRect(ctx, -44, -27, 88, 54, 7);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 0, 15, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(-31, -14, 3.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(31, 14, 3.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = `800 22px ${FONT_STACK}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("$", 0, 1);
  },
};

const ICON_IDS = new Set(Object.keys(ICON_PAINTERS));

/** Draw one of the ALLOWED_ICONS as a clean line icon of `size` px centred at (cx, cy). */
export function drawIcon(ctx, id, cx, cy, size, color, opts = {}) {
  const key = typeof id === "string" && ICON_IDS.has(id) ? id : "globe";
  const painter = ICON_PAINTERS[key];
  const sc = Math.max(0.01, Number(size) || 0) / 100;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(sc, sc);
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = Number(opts.lineWidth) > 0 ? Number(opts.lineWidth) : 7;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.setLineDash([]);
  painter(ctx, opts);
  ctx.restore();
}

const DEFAULT_FLOW_ICONS = ["user", "phone", "server", "bank", "globe", "lock"];
const ICON_KEYWORDS = [
  [/hacker|attacker|scammer|criminal|thief|fraudster|crook|adversary|impostor/i, "hacker"],
  [/\bqr\b/i, "qr"],
  [/\bsim\b|carrier|port-?out/i, "sim"],
  [/bank|wire|account/i, "bank"],
  [/wallet|money|cash|crypto|payment|\$|fund|transfer|invoice/i, "money"],
  [/e-?mail|inbox|\bmail\b/i, "mail"],
  [/\bbot\b|\bai\b|automat/i, "bot"],
  [/cookie|session|token/i, "cookie"],
  [/chat|message|whatsapp|telegram|\bdm\b|discord|slack/i, "chat"],
  [/sms|text|phone|mobile|call|push/i, "phone"],
  [/tower|cell|network/i, "tower"],
  [/server|cloud|database|backend|\bapi\b|proxy/i, "server"],
  [/password|login|credential|passkey|\bkey\b/i, "key"],
  [/lock|mfa|2fa|otp|code|auth/i, "lock"],
  [/shield|secure|safe|protect|defen/i, "shield"],
  [/laptop|computer|\bpc\b|desktop/i, "laptop"],
  [/site|web|internet|online|browser|page|link|url|domain/i, "globe"],
  [/user|\byou\b|victim|customer|employee|target|person|staff|admin/i, "user"],
];

function guessIcon(label, index, isAttacker) {
  if (isAttacker) return "hacker";
  for (const [re, id] of ICON_KEYWORDS) {
    if (re.test(label)) return id;
  }
  return DEFAULT_FLOW_ICONS[index % DEFAULT_FLOW_ICONS.length];
}

// ---------------------------------------------------------------------------
// Template: headline (recreated news / report card on paper)
// ---------------------------------------------------------------------------

function layoutHeadline(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const cardW = 1240;
  const padX = 60;
  const innerW = cardW - padX * 2;
  const barH = 70;
  const kicker = fit(upper(g.kicker), "kicker", {
    maxWidth: innerW - 70,
    maxFont: 28,
    minFont: 20,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
  });
  const title = fit(g.title, "title", {
    maxWidth: innerW,
    maxFont: 66,
    minFont: 40,
    weight: 800,
    maxLines: 4,
    lineHeight: 1.12,
  });
  const stamp = hasText(g.stamp)
    ? fit(upper(g.stamp), "stamp", { maxWidth: 380, maxFont: 48, minFont: 26, weight: 800, maxLines: 2, lineHeight: 1.05 })
    : null;
  const stampW = stamp ? stamp.width + 70 : 0;
  const sourceW = stamp ? innerW - Math.max(stampW, 320) - 30 : innerW;
  const source = hasText(g.source)
    ? fit(`Source: ${normalizeText(g.source)}`, "source", {
        maxWidth: sourceW,
        maxFont: 24,
        minFont: 20,
        weight: 700,
        maxLines: stamp ? 3 : 2,
        lineHeight: 1.25,
      })
    : null;
  const footer = fit("RECREATED FROM PUBLIC REPORTS", "footer", {
    maxWidth: 900,
    maxFont: 20,
    minFont: 20,
    weight: 700,
    maxLines: 1,
    lineHeight: 1.1,
  });
  // The dek gets whatever height remains inside the content band (shrinks rather than spills).
  const fixedH =
    barH + 42 + title.height + 44 + (source ? 48 + source.height : stamp ? 56 : 0) + 24 + footer.height;
  const bodyBudget = Math.max(CONTENT_BOTTOM - CONTENT_TOP - fixedH - 20, 40);
  const body = hasText(g.body)
    ? fit(g.body, "body", {
        maxWidth: innerW,
        maxFont: 34,
        minFont: 26,
        weight: 700,
        maxLines: 5,
        maxHeight: bodyBudget,
        lineHeight: 1.32,
      })
    : null;

  let y = barH + 42;
  const titleTop = y;
  y += title.height;
  let bodyTop = 0;
  if (body) {
    y += 20;
    bodyTop = y;
    y += body.height;
  }
  let dividerY = 0;
  let sourceTop = 0;
  if (source) {
    y += 28;
    dividerY = y;
    y += 20;
    sourceTop = y;
    y += source.height;
  } else if (stamp) {
    y += 56;
  }
  y += 44;
  const cardH = y;
  const footerGap = 24;
  const totalH = cardH + footerGap + footer.height;
  const cardX = (DESIGN_WIDTH - cardW) / 2;
  const cardY = clamp(CONTENT_MID - totalH / 2, CONTENT_TOP, CONTENT_BOTTOM - totalH);
  let hlTarget = null;
  let hlSpans = [];
  if (hasText(g.highlight)) {
    hlSpans = computeHighlightSpans(ctx, title, g.highlight);
    if (hlSpans.length) {
      hlTarget = "title";
    } else if (body) {
      hlSpans = computeHighlightSpans(ctx, body, g.highlight);
      if (hlSpans.length) hlTarget = "body";
    }
  }
  return {
    cardW,
    padX,
    innerW,
    barH,
    kicker,
    title,
    body,
    stamp,
    stampW,
    source,
    footer,
    titleTop,
    bodyTop,
    dividerY,
    sourceTop,
    cardH,
    footerGap,
    cardX,
    cardY,
    hlTarget,
    hlSpans,
  };
}

function drawHeadline(ctx, L, g, env) {
  const { t, pal } = env;
  const m = panelMotion(t, env.dur, env.seed, { rot0: -0.016, rotDrift: 0.01, push: 0.034, panX: 22 });
  const stampT0 = 1.55;
  const impact = L.stamp ? stampImpact(t, stampT0) : 0;
  const x = L.cardX;
  const y = L.cardY;
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, y + L.cardH / 2);
  if (impact > 0) ctx.translate(Math.sin(t * 95) * 5 * impact, Math.cos(t * 81) * 4 * impact);

  // Paper card + outlet bar.
  drawSoftShadow(ctx, x, y, L.cardW, L.cardH, 16, 1.5);
  const paper = ctx.createLinearGradient(0, y, 0, y + L.cardH);
  paper.addColorStop(0, "#FBFAF6");
  paper.addColorStop(1, "#ECE9E1");
  ctx.fillStyle = paper;
  drawRoundedRect(ctx, x, y, L.cardW, L.cardH, 16);
  ctx.fill();
  ctx.save();
  drawRoundedRect(ctx, x, y, L.cardW, L.cardH, 16);
  ctx.clip();
  ctx.fillStyle = "#101726";
  ctx.fillRect(x, y, L.cardW, L.barH);
  ctx.fillStyle = pal.danger;
  ctx.fillRect(x, y, 12, L.barH);
  ctx.restore();

  drawTextLayout(ctx, L.kicker, x + L.padX, y + (L.barH - L.kicker.height) / 2, { color: "#FFFFFF" });
  ctx.strokeStyle = "rgba(255, 255, 255, 0.55)";
  ctx.lineWidth = 3.5;
  ctx.lineCap = "round";
  ctx.beginPath();
  for (let i = -1; i <= 1; i++) {
    const ly = y + L.barH / 2 + i * 9;
    ctx.moveTo(x + L.cardW - L.padX - 26, ly);
    ctx.lineTo(x + L.cardW - L.padX, ly);
  }
  ctx.stroke();

  // Highlighter sweep behind the emphasized phrase, then the text itself.
  if (L.hlSpans.length) {
    const target = L.hlTarget === "title" ? L.title : L.body;
    const top = y + (L.hlTarget === "title" ? L.titleTop : L.bodyTop);
    drawMarker(ctx, target, L.hlSpans, x + L.padX, top, easeInOutQuad(ramp(t, 0.85, 0.9)), rgba(pal.primary, 0.88));
  }
  drawTextLayout(ctx, L.title, x + L.padX, y + L.titleTop, {
    color: INK,
    lineReveal: (i) => revealLine(t, 0.08 + i * 0.07),
  });
  if (L.body) {
    drawTextLayout(ctx, L.body, x + L.padX, y + L.bodyTop, {
      color: "#394155",
      lineReveal: (i) => revealLine(t, 0.3 + i * 0.06),
    });
  }
  if (L.source) {
    ctx.fillStyle = "rgba(13, 18, 32, 0.14)";
    ctx.fillRect(x + L.padX, y + L.dividerY, L.innerW, 2);
    drawTextLayout(ctx, L.source, x + L.padX, y + L.sourceTop, {
      color: "#5A6275",
      lineReveal: () => revealLine(t, 0.5),
    });
  }

  // Honesty tag under the card.
  ctx.save();
  ctx.globalAlpha *= 0.8;
  drawTextLayout(ctx, L.footer, x + 6, y + L.cardH + L.footerGap, { color: pal.muted });
  ctx.restore();

  if (L.stamp) {
    drawStamp(ctx, L.stamp, x + L.cardW - 70 - L.stampW / 2, y + L.cardH - 26, pal.danger, stampT0, t, "#F1EEE6", env.seed, {
      angle: -0.14,
    });
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: stat (animated count-up number)
// ---------------------------------------------------------------------------

/** prefix + grouped value (fixed decimals) + suffix, e.g. (20.9, 1, "$", "B") -> "$20.9B". */
export function formatStatValue(value, decimals = 0, prefix = "", suffix = "") {
  const d = toInt(decimals, 0, 0, 2);
  const v = Number.isFinite(Number(value)) ? Number(value) : 0;
  const sign = v < 0 ? "-" : "";
  const fixed = Math.abs(v).toFixed(d);
  const dot = fixed.indexOf(".");
  const intPart = dot >= 0 ? fixed.slice(0, dot) : fixed;
  const frac = dot >= 0 ? fixed.slice(dot) : "";
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const pre = typeof prefix === "string" ? prefix : "";
  const suf = typeof suffix === "string" ? suffix : "";
  return `${sign}${pre}${grouped}${frac}${suf}`;
}

function layoutStat(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const decimals = toInt(g.decimals, 0, 0, 2);
  const rawTarget = Number(g.count_to);
  const target = g.count_to !== null && g.count_to !== undefined && Number.isFinite(rawTarget) ? rawTarget : 0;
  const prefix = typeof g.prefix === "string" ? g.prefix : "";
  const suffix = typeof g.suffix === "string" ? g.suffix : "";
  const finalText = formatStatValue(target, decimals, prefix, suffix);
  const number = fit(finalText, "count_to", {
    maxWidth: 1560,
    maxFont: 230,
    minFont: 60,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.0,
  });
  const kicker = hasText(g.kicker)
    ? fit(upper(g.kicker), "kicker", { maxWidth: 1100, maxFont: 28, minFont: 20, weight: 800, maxLines: 1, lineHeight: 1.1 })
    : null;
  const title = fit(g.title, "title", {
    maxWidth: 1400,
    maxFont: 58,
    minFont: 40,
    weight: 800,
    maxLines: 3,
    lineHeight: 1.12,
  });
  const source = hasText(g.source)
    ? fit(`Source: ${normalizeText(g.source)}`, "source", {
        maxWidth: 1400,
        maxFont: 24,
        minFont: 20,
        weight: 700,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;
  const kickerH = kicker ? Math.round(kicker.fontSize * 1.85) : 0;
  const numberH = number.fontSize * 0.96;
  let total = numberH + 26 + 6 + 30 + title.height;
  if (kicker) total += kickerH + 30;
  if (source) total += 40 + source.height;
  const bodyBudget = Math.max(CONTENT_BOTTOM - CONTENT_TOP - total - 18, 40);
  const body = hasText(g.body)
    ? fit(g.body, "body", {
        maxWidth: 1400,
        maxFont: 34,
        minFont: 26,
        weight: 700,
        maxLines: 4,
        maxHeight: bodyBudget,
        lineHeight: 1.3,
      })
    : null;
  if (body) total += 18 + body.height;
  let y = clamp(CONTENT_MID - total / 2, CONTENT_TOP, CONTENT_BOTTOM - total);
  const pos = {};
  if (kicker) {
    pos.kickerY = y;
    y += kickerH + 30;
  }
  pos.numberCY = y + numberH / 2;
  y += numberH + 26;
  pos.ruleY = y;
  y += 6 + 30;
  pos.titleY = y;
  y += title.height;
  if (body) {
    y += 18;
    pos.bodyY = y;
    y += body.height;
  }
  if (source) {
    y += 40;
    pos.sourceY = y;
  }
  return { decimals, target, prefix, suffix, number, kicker, kickerH, title, body, source, pos };
}

function drawStat(ctx, L, g, env) {
  const { t, pal } = env;
  const accent = accentColor(pal, g.accent, pal.danger);
  const m = panelMotion(t, env.dur, env.seed, { push: 0.03, panX: 10, introScale: 0.93 });
  const cx = DESIGN_WIDTH / 2;
  const cy = L.pos.numberCY;
  ctx.save();
  applyMotion(ctx, m, cx, CONTENT_MID);

  // Rotating dashed bracket arcs + soft glow behind the number.
  const rx = Math.max(L.number.width / 2 + 120, 380);
  const ry = Math.max(L.number.fontSize * 0.7, 90);
  ctx.save();
  ctx.translate(cx, cy);
  ctx.lineWidth = 3;
  ctx.setLineDash([26, 18]);
  ctx.lineDashOffset = -t * 42;
  ctx.strokeStyle = rgba(accent, 0.3);
  ctx.beginPath();
  ctx.ellipse(0, 0, rx, ry, 0, -0.75, 0.75);
  ctx.stroke();
  ctx.beginPath();
  ctx.ellipse(0, 0, rx, ry, 0, Math.PI - 0.75, Math.PI + 0.75);
  ctx.stroke();
  ctx.setLineDash([6, 14]);
  ctx.lineDashOffset = t * 30;
  ctx.strokeStyle = rgba(pal.secondary, 0.28);
  ctx.beginPath();
  ctx.ellipse(0, 0, rx + 46, ry + 26, 0, -0.62, 0.62);
  ctx.stroke();
  ctx.beginPath();
  ctx.ellipse(0, 0, rx + 46, ry + 26, 0, Math.PI - 0.62, Math.PI + 0.62);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.scale(1, 0.42);
  drawGlow(ctx, 0, 0, Math.max(L.number.width * 0.75, 420), accent, 0.3 + 0.05 * Math.sin(t * 2.4));
  ctx.restore();

  if (L.kicker) {
    drawPill(ctx, L.kicker, cx, L.pos.kickerY, {
      align: "center",
      bg: rgba(accent, 0.16),
      stroke: rgba(accent, 0.7),
      fg: "#FFFFFF",
      height: L.kickerH,
      padX: 22,
      dot: true,
      dotColor: accent,
    });
  }

  // Count-up (font size fixed from the final string so the number never jitters in size).
  const p = easeOutCubic(ramp(t, 0.15, 1.7));
  const text = p >= 1 ? L.number.text : normalizeText(formatStatValue(L.target * p, L.decimals, L.prefix, L.suffix));
  ctx.font = L.number.font;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const half = L.number.fontSize * 0.45;
  const ng = ctx.createLinearGradient(0, cy - half, 0, cy + half);
  ng.addColorStop(0, rgba(mixRgb(accent, "#FFFFFF", 0.45), 1));
  ng.addColorStop(1, rgba(accent, 1));
  ctx.lineJoin = "round";
  ctx.lineWidth = 10;
  ctx.strokeStyle = "rgba(5, 8, 16, 0.55)";
  ctx.strokeText(text, cx, cy);
  ctx.fillStyle = ng;
  ctx.fillText(text, cx, cy);
  const done = ramp(t, 1.85, 0.6);
  if (done > 0 && done < 1) {
    ctx.strokeStyle = rgba(accent, 0.5 * (1 - done));
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.ellipse(cx, cy, L.number.width / 2 + 40 + done * 140, L.number.fontSize * 0.5 + done * 60, 0, 0, Math.PI * 2);
    ctx.stroke();
  }

  const ruleW = lerp(140, 520, easeOutCubic(ramp(t, 0.25, 0.8)));
  ctx.fillStyle = accent;
  drawRoundedRect(ctx, cx - ruleW / 2, L.pos.ruleY, ruleW, 6, 3);
  ctx.fill();

  drawTextLayout(ctx, L.title, cx, L.pos.titleY, {
    align: "center",
    color: pal.text,
    lineReveal: (i) => revealLine(t, 0.35 + i * 0.08),
  });
  if (L.body) {
    drawTextLayout(ctx, L.body, cx, L.pos.bodyY, {
      align: "center",
      color: pal.muted,
      lineReveal: (i) => revealLine(t, 0.55 + i * 0.06),
    });
  }
  if (L.source) {
    drawTextLayout(ctx, L.source, cx, L.pos.sourceY, {
      align: "center",
      color: rgba(pal.muted, 0.9),
      lineReveal: () => revealLine(t, 0.75),
    });
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: quote
// ---------------------------------------------------------------------------

function layoutQuote(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const textX = 400;
  const textW = 1300;
  const kicker = hasText(g.kicker)
    ? fit(upper(g.kicker), "kicker", { maxWidth: 1100, maxFont: 28, minFont: 20, weight: 800, maxLines: 1, lineHeight: 1.1 })
    : null;
  const body = fit(g.body, "body", {
    maxWidth: textW,
    maxFont: 62,
    minFont: 32,
    weight: 700,
    maxLines: 5,
    lineHeight: 1.24,
  });
  const source = hasText(g.source)
    ? fit(`\u2014 ${upper(g.source)}`, "source", {
        maxWidth: textW,
        maxFont: 30,
        minFont: 22,
        weight: 800,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;
  const kickerH = kicker ? Math.round(kicker.fontSize * 1.85) : 0;
  let total = body.height;
  if (kicker) total += kickerH + 40;
  if (source) total += 44 + source.height;
  let y = clamp(CONTENT_MID - total / 2, CONTENT_TOP + 40, CONTENT_BOTTOM - total);
  const pos = { textX, textW };
  if (kicker) {
    pos.kickerY = y;
    y += kickerH + 40;
  }
  pos.bodyY = y;
  y += body.height;
  if (source) {
    y += 44;
    pos.sourceY = y;
    y += source.height;
  }
  pos.bottom = y;
  const spans = hasText(g.highlight) ? computeHighlightSpans(ctx, body, g.highlight) : [];
  return { kicker, kickerH, body, source, pos, spans };
}

function drawQuote(ctx, L, g, env) {
  const { t, pal } = env;
  const markColor = accentColor(pal, g.accent, pal.secondary);
  const m = panelMotion(t, env.dur, env.seed, { push: 0.03, panX: 14, introScale: 0.96 });
  const { textX, textW } = L.pos;
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, CONTENT_MID);

  // Large opening quotation mark (top-left of the text block) + faint closing mark.
  const qp = easeOutBack(ramp(t, 0, 0.5));
  const qs = lerp(0.78, 1, qp);
  ctx.save();
  ctx.translate(textX - 110, L.pos.bodyY - 30);
  ctx.scale(qs, qs);
  ctx.font = `800 300px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  ctx.fillStyle = rgba(markColor, 0.95);
  ctx.fillText("\u201C", 0, 168);
  ctx.restore();
  ctx.save();
  ctx.font = `800 300px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  ctx.fillStyle = rgba(markColor, 0.12);
  ctx.fillText("\u201D", textX + textW + 40, L.pos.bodyY + L.body.height + 150);
  ctx.restore();

  if (L.kicker) {
    drawPill(ctx, L.kicker, textX, L.pos.kickerY, {
      bg: rgba(markColor, 0.16),
      stroke: rgba(markColor, 0.7),
      fg: "#FFFFFF",
      height: L.kickerH,
      padX: 22,
    });
  }

  const barP = easeOutCubic(ramp(t, 0.1, 0.7));
  const barH = L.body.height * lerp(0.6, 1, barP);
  ctx.fillStyle = rgba(markColor, 0.85);
  drawRoundedRect(ctx, textX - 34, L.pos.bodyY + (L.body.height - barH) / 2, 6, barH, 3);
  ctx.fill();

  const hlMix = easeInOutQuad(ramp(t, 0.9, 0.5));
  drawRichLayout(ctx, L.body, textX, L.pos.bodyY, {
    color: pal.text,
    spans: L.spans,
    spanColor: rgba(mixRgb(pal.text, pal.primary, hlMix), 1),
    lineReveal: (i) => revealLine(t, 0.12 + i * 0.12, 0.5, 0.55),
  });
  if (L.spans.length) {
    drawUnderlineSweep(ctx, L.body, L.spans, textX, L.pos.bodyY, ramp(t, 1.0, 0.7), rgba(pal.primary, 0.9));
  }
  if (L.source) {
    drawTextLayout(ctx, L.source, textX, L.pos.sourceY, {
      color: pal.secondary,
      lineReveal: () => revealLine(t, 0.7),
    });
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: case_file (dossier panel with sequential rows)
// ---------------------------------------------------------------------------

function layoutCaseFile(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const items = asList(g.items).map(normalizeText);
  const labels = asList(g.item_labels).map(normalizeText);
  const n = Math.min(6, items.length);
  const panelW = 1600;
  const panelX = (DESIGN_WIDTH - panelW) / 2;
  const padX = 56;
  const innerW = panelW - padX * 2;
  const tabH = 50;
  const tabLabel = fit(upper(g.kicker) || "EVIDENCE", "kicker", {
    maxWidth: 760,
    maxFont: 24,
    minFont: 20,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
  });
  const title = fit(g.title, "title", {
    maxWidth: innerW,
    maxFont: 54,
    minFont: 40,
    weight: 800,
    maxLines: 3,
    lineHeight: 1.1,
  });
  const stamp = hasText(g.stamp)
    ? fit(upper(g.stamp), "stamp", { maxWidth: 360, maxFont: 46, minFont: 26, weight: 800, maxLines: 2, lineHeight: 1.05 })
    : null;
  const stampW = stamp ? stamp.width + 70 : 0;
  const sourceW = stamp ? innerW - Math.max(stampW, 300) - 40 : innerW;
  const source = hasText(g.source)
    ? fit(`Source: ${normalizeText(g.source)}`, "source", {
        maxWidth: sourceW,
        maxFont: 24,
        minFont: 20,
        weight: 700,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;

  // Two-column rows when labels are short, otherwise label stacked above its value.
  const prevFont = ctx.font;
  ctx.font = fontString(800, 22);
  let widestLabel = 0;
  for (let i = 0; i < n; i++) {
    widestLabel = Math.max(widestLabel, ctx.measureText((labels[i] || "").toUpperCase()).width);
  }
  ctx.font = prevFont;
  const stacked = widestLabel > 440;
  const labelColW = stacked ? innerW : clamp(widestLabel + 12, 180, 452);
  const valueX = stacked ? 0 : labelColW + 36;
  const valueW = stacked ? innerW : innerW - valueX;

  const headerH = 34 + title.height + 26 + 2 + 18;
  const footerH = source || stamp ? 18 + Math.max(source ? source.height : 0, stamp ? 70 : 0) : 0;
  const padBottom = 32;
  const rowsAvail = CONTENT_BOTTOM - CONTENT_TOP - tabH - headerH - footerH - padBottom;
  const perRow = n > 0 ? Math.min(stacked ? 120 : 112, rowsAvail / n) : 0;
  const rowPad = 18;
  const rows = [];
  for (let i = 0; i < n; i++) {
    const labelText = (labels[i] || "").toUpperCase();
    const inner = Math.max(perRow - rowPad, 24);
    let label;
    let value;
    if (stacked) {
      label = fit(labelText, `item_labels[${i}]`, {
        maxWidth: innerW,
        maxFont: 22,
        minFont: 20,
        weight: 800,
        maxLines: 2,
        maxHeight: Math.max(inner * 0.42, 24),
        lineHeight: 1.15,
      });
      value = fit(items[i], `items[${i}]`, {
        maxWidth: innerW,
        maxFont: 34,
        minFont: 26,
        weight: 700,
        maxLines: 2,
        maxHeight: Math.max(inner - label.height - 6, 32),
        lineHeight: 1.2,
      });
    } else {
      label = fit(labelText, `item_labels[${i}]`, {
        maxWidth: labelColW,
        maxFont: 22,
        minFont: 20,
        weight: 800,
        maxLines: 3,
        maxHeight: inner,
        lineHeight: 1.18,
      });
      value = fit(items[i], `items[${i}]`, {
        maxWidth: valueW,
        maxFont: 34,
        minFont: 26,
        weight: 700,
        maxLines: 3,
        maxHeight: inner,
        lineHeight: 1.22,
      });
    }
    const contentH = stacked ? label.height + 6 + value.height : Math.max(label.height, value.height);
    rows.push({ label, value, h: Math.max(contentH + rowPad, stacked ? 70 : 62) });
  }
  const rowsH = rows.reduce((acc, r) => acc + r.h, 0);
  const panelH = headerH + rowsH + footerH + padBottom;
  const totalH = tabH + panelH;
  const top = clamp(CONTENT_MID + 5 - totalH / 2, CONTENT_TOP - 10, CONTENT_BOTTOM - totalH);
  const panelY = top + tabH;
  return {
    n,
    panelX,
    panelY,
    panelW,
    panelH,
    padX,
    innerW,
    tabH,
    tabLabel,
    title,
    stamp,
    stampW,
    source,
    stacked,
    valueX,
    rows,
    headerH,
  };
}

function drawCaseFile(ctx, L, g, env) {
  const { t, pal } = env;
  const accent = accentColor(pal, g.accent, pal.secondary);
  const m = panelMotion(t, env.dur, env.seed, { push: 0.026, panX: 16, rot0: 0.004, rotDrift: -0.006 });
  const rowStart = 0.55;
  const rowStep = L.n > 0 ? Math.min(0.34, 1.6 / L.n) : 0.3;
  const stampT0 = rowStart + L.n * rowStep + 0.25;
  const impact = L.stamp ? stampImpact(t, stampT0) : 0;
  const x = L.panelX;
  const y = L.panelY;
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, y + L.panelH / 2);
  if (impact > 0) ctx.translate(Math.sin(t * 95) * 5 * impact, Math.cos(t * 81) * 4 * impact);

  // Folder tab with the kicker.
  const tabW = L.tabLabel.width + 64;
  ctx.fillStyle = rgba(mixRgb(pal.panel, accent, 0.22), 0.98);
  ctx.beginPath();
  ctx.moveTo(x + 20, y + 2);
  ctx.lineTo(x + 40, y - L.tabH);
  ctx.lineTo(x + 40 + tabW, y - L.tabH);
  ctx.lineTo(x + 60 + tabW, y + 2);
  ctx.closePath();
  ctx.fill();
  drawTextLayout(ctx, L.tabLabel, x + 40 + tabW / 2, y - L.tabH / 2 - L.tabLabel.height / 2, {
    align: "center",
    color: "#FFFFFF",
  });

  drawGlassPanel(ctx, x, y, L.panelW, L.panelH, 18, pal, accent);
  ctx.fillStyle = accent;
  drawRoundedRect(ctx, x, y + 18, 6, L.panelH - 36, 3);
  ctx.fill();
  drawFingerprint(ctx, x + L.panelW - 120, y + 110, rgba(accent, 0.08));

  drawTextLayout(ctx, L.title, x + L.padX, y + 34, {
    color: pal.text,
    lineReveal: (i) => revealLine(t, 0.05 + i * 0.08),
  });
  ctx.fillStyle = "rgba(255, 255, 255, 0.12)";
  ctx.fillRect(x + L.padX, y + 34 + L.title.height + 26, L.innerW, 2);

  let ry = y + L.headerH;
  for (let i = 0; i < L.rows.length; i++) {
    const row = L.rows[i];
    const rt = rowStart + i * rowStep;
    const e = easeOutCubic(ramp(t, rt, 0.38));
    if (i % 2 === 0) {
      ctx.fillStyle = "rgba(255, 255, 255, 0.025)";
      ctx.fillRect(x + L.padX - 14, ry, L.innerW + 28, row.h);
    }
    const scan = ramp(t, rt, 0.5);
    if (scan > 0 && scan < 1) {
      ctx.fillStyle = rgba(accent, 0.16 * (1 - scan));
      ctx.fillRect(x + L.padX - 14, ry, (L.innerW + 28) * easeOutCubic(scan), row.h);
    }
    ctx.save();
    ctx.globalAlpha *= lerp(0.3, 1, e);
    ctx.translate((1 - e) * 36, 0);
    const cy = ry + row.h / 2;
    if (L.stacked) {
      const blockH = row.label.height + 6 + row.value.height;
      const top = cy - blockH / 2;
      drawTextLayout(ctx, row.label, x + L.padX, top, { color: pal.muted });
      drawTextLayout(ctx, row.value, x + L.padX, top + row.label.height + 6, { color: pal.text });
    } else {
      drawTextLayout(ctx, row.label, x + L.padX, cy - row.label.height / 2, { color: pal.muted });
      drawTextLayout(ctx, row.value, x + L.padX + L.valueX, cy - row.value.height / 2, { color: pal.text });
    }
    ctx.restore();
    ctx.fillStyle = "rgba(255, 255, 255, 0.07)";
    ctx.fillRect(x + L.padX - 14, ry + row.h - 1, L.innerW + 28, 1);
    ry += row.h;
  }

  if (L.source) {
    drawTextLayout(ctx, L.source, x + L.padX, ry + 18, {
      color: rgba(pal.muted, 0.9),
      lineReveal: () => revealLine(t, 0.6),
    });
  }
  if (L.stamp) {
    drawStamp(
      ctx,
      L.stamp,
      x + L.panelW - L.padX - L.stampW / 2 + 10,
      ry + 18 + 36,
      pal.danger,
      stampT0,
      t,
      rgba(mixRgb(pal.panel, pal.bg, 0.6), 1),
      env.seed
    );
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: flow (attack-flow diagram with moving data packets)
// ---------------------------------------------------------------------------

function layoutFlow(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const items = asList(g.items).map(normalizeText);
  const n = Math.min(6, items.length);
  const icons = asList(g.item_icons);
  const attacker = Number.isInteger(g.attacker_index) && g.attacker_index >= 0 && g.attacker_index < n ? g.attacker_index : -1;
  const left = 170;
  const right = 1750;
  const colW = (right - left) / Math.max(n, 1);
  const nodeR = clamp(colW * 0.24, 58, 96);
  const title = hasText(g.title)
    ? fit(g.title, "title", { maxWidth: 1500, maxFont: 54, minFont: 40, weight: 800, maxLines: 3, lineHeight: 1.1 })
    : null;
  const labels = [];
  for (let i = 0; i < n; i++) {
    labels.push(
      fit(items[i], `items[${i}]`, {
        maxWidth: colW - 34,
        maxFont: 32,
        minFont: 22,
        weight: 800,
        maxLines: 2,
        lineHeight: 1.15,
      })
    );
  }
  const source = hasText(g.source)
    ? fit(`Source: ${normalizeText(g.source)}`, "source", {
        maxWidth: 1500,
        maxFont: 24,
        minFont: 20,
        weight: 700,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;
  const attackerTag = fitText(ctx, "ATTACKER", {
    maxWidth: 400,
    maxFont: 20,
    minFont: 20,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    report: false,
  });
  const titleGap = 44;
  const bodyGap = 40;
  const sourceGap = 28;
  const labelBlockH = labels.reduce((acc, l) => Math.max(acc, l.height), 0);
  const tagSpace = attacker >= 0 ? 48 : 16;
  let total = tagSpace + nodeR * 2 + 28 + labelBlockH;
  if (title) total += title.height + titleGap;
  if (source) total += sourceGap + source.height;
  const bodyBudget = Math.max(CONTENT_BOTTOM - CONTENT_TOP - total - bodyGap, 40);
  const body = hasText(g.body)
    ? fit(g.body, "body", {
        maxWidth: 1500,
        maxFont: 34,
        minFont: 26,
        weight: 700,
        maxLines: 4,
        maxHeight: bodyBudget,
        lineHeight: 1.3,
      })
    : null;
  if (body) total += bodyGap + body.height;
  let y = clamp(CONTENT_MID - total / 2, CONTENT_TOP, CONTENT_BOTTOM - total);
  const pos = {};
  if (title) {
    pos.titleY = y;
    y += title.height + titleGap;
  }
  y += tagSpace;
  pos.nodeCY = y + nodeR;
  y += nodeR * 2 + 28;
  pos.labelY = y;
  y += labelBlockH;
  if (body) {
    y += bodyGap;
    pos.bodyY = y;
    y += body.height;
  }
  if (source) {
    y += sourceGap;
    pos.sourceY = y;
  }
  const nodes = [];
  for (let i = 0; i < n; i++) {
    const iconRaw = typeof icons[i] === "string" ? icons[i] : "";
    const icon = ICON_IDS.has(iconRaw) ? iconRaw : guessIcon(items[i], i, i === attacker);
    nodes.push({ cx: left + colW * (i + 0.5), icon, label: labels[i], attacker: i === attacker });
  }
  return { n, nodes, nodeR, title, body, source, pos, attackerTag };
}

function drawFlow(ctx, L, g, env) {
  const { t, pal } = env;
  const info = accentColor(pal, g.accent, pal.secondary);
  const m = panelMotion(t, env.dur, env.seed, { push: 0.026, panX: 14, introScale: 0.96 });
  const cy = L.pos.nodeCY;
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, cy);
  if (L.title) {
    drawTextLayout(ctx, L.title, DESIGN_WIDTH / 2, L.pos.titleY, {
      align: "center",
      color: pal.text,
      lineReveal: (i) => revealLine(t, 0.05 + i * 0.08),
    });
  }

  // Connectors: draw-on arrows, then looping data packets.
  for (let i = 0; i < L.n - 1; i++) {
    const a = L.nodes[i];
    const b = L.nodes[i + 1];
    const x0 = a.cx + L.nodeR + 16;
    const x1 = b.cx - L.nodeR - 16;
    if (x1 <= x0 + 4) continue;
    const hot = a.attacker || b.attacker;
    const col = hot ? pal.danger : info;
    const p = easeOutCubic(ramp(t, 0.45 + i * 0.35, 0.45));
    const xe = lerp(x0, x1, Math.max(p, 0.04));
    ctx.lineCap = "round";
    ctx.strokeStyle = rgba(col, 0.18);
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(x0, cy);
    ctx.lineTo(x1, cy);
    ctx.stroke();
    ctx.strokeStyle = rgba(col, 0.9);
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.moveTo(x0, cy);
    ctx.lineTo(xe, cy);
    ctx.stroke();
    if (p > 0.85) {
      const ah = 18;
      ctx.fillStyle = rgba(col, 0.95);
      ctx.beginPath();
      ctx.moveTo(x1 + 4, cy);
      ctx.lineTo(x1 - ah, cy - ah * 0.65);
      ctx.lineTo(x1 - ah, cy + ah * 0.65);
      ctx.closePath();
      ctx.fill();
    }
    if (p >= 1) {
      const span = Math.max(1, x1 - x0 - 24);
      for (let k = 0; k < 3; k++) {
        const u = posMod(t * 0.75 + k / 3 + i * 0.17, 1);
        const px = x0 + span * u;
        const fade = Math.min(1, u * 6, (1 - u) * 6);
        drawGlow(ctx, px, cy, 26, col, 0.45 * fade);
        ctx.fillStyle = hot ? `rgba(255, 209, 216, ${fade.toFixed(3)})` : `rgba(230, 253, 255, ${fade.toFixed(3)})`;
        drawRoundedRect(ctx, px - 8, cy - 8, 16, 16, 4);
        ctx.fill();
      }
    }
  }

  // Nodes (attacker in danger red with a glitch pulse).
  for (let i = 0; i < L.n; i++) {
    const node = L.nodes[i];
    const pop = easeOutBack(ramp(t, 0.1 + i * 0.3, 0.45));
    const sc = lerp(0.68, 1, pop);
    const col = node.attacker ? pal.danger : info;
    ctx.save();
    ctx.translate(node.cx, cy);
    ctx.globalAlpha *= lerp(0.62, 1, clamp(pop, 0, 1));
    let gx = 0;
    let glitch = 0;
    if (node.attacker) {
      const cyc = posMod(t + i * 0.13, 1.15);
      glitch = cyc < 0.2 ? 1 - cyc / 0.2 : 0;
      gx = glitch * 7 * Math.sin(t * 120);
      drawGlow(ctx, 0, 0, L.nodeR * 2.1, pal.danger, 0.22 + 0.12 * Math.sin(t * 5.5));
    } else {
      drawGlow(ctx, 0, 0, L.nodeR * 1.7, col, 0.12);
    }
    ctx.scale(sc, sc);
    ctx.save();
    ctx.rotate(t * (node.attacker ? 1.6 : 0.5) + i);
    ctx.setLineDash([14, 12]);
    ctx.strokeStyle = rgba(col, 0.55);
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(0, 0, L.nodeR + 14, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.restore();
    ctx.fillStyle = rgba(mixRgb(pal.panel, col, 0.12), 0.98);
    ctx.beginPath();
    ctx.arc(gx * 0.4, 0, L.nodeR, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = col;
    ctx.lineWidth = 5;
    ctx.stroke();
    const iconSize = L.nodeR * 1.08;
    if (glitch > 0) {
      ctx.save();
      ctx.globalAlpha *= 0.6 * glitch;
      drawIcon(ctx, node.icon, gx - 4, 0, iconSize, pal.secondary);
      drawIcon(ctx, node.icon, -gx + 4, 0, iconSize, "#FF0040");
      ctx.restore();
    }
    drawIcon(ctx, node.icon, gx * 0.3, 0, iconSize, node.attacker ? "#FFE4E8" : "#FFFFFF");
    ctx.restore();

    if (node.attacker) {
      const tagH = 34;
      ctx.save();
      ctx.globalAlpha *= lerp(0.6, 1, clamp(pop, 0, 1));
      drawPill(ctx, L.attackerTag, node.cx, cy - L.nodeR - 22 - tagH, {
        align: "center",
        bg: pal.danger,
        fg: "#FFFFFF",
        height: tagH,
        padX: 16,
      });
      ctx.restore();
    }
    const la = lerp(0.6, 1, easeOutCubic(ramp(t, 0.25 + i * 0.3, 0.45)));
    ctx.save();
    ctx.globalAlpha *= la;
    drawTextLayout(ctx, node.label, node.cx, L.pos.labelY, {
      align: "center",
      color: node.attacker ? rgba(mixRgb(pal.danger, "#FFFFFF", 0.35), 1) : pal.text,
    });
    ctx.restore();
  }

  if (L.body) {
    drawTextLayout(ctx, L.body, DESIGN_WIDTH / 2, L.pos.bodyY, {
      align: "center",
      color: pal.muted,
      lineReveal: (i) => revealLine(t, 0.9 + i * 0.08),
    });
  }
  if (L.source) {
    drawTextLayout(ctx, L.source, DESIGN_WIDTH / 2, L.pos.sourceY, {
      align: "center",
      color: rgba(pal.muted, 0.85),
      lineReveal: () => revealLine(t, 1.0),
    });
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: timeline (horizontal, or vertical when events need more room)
// ---------------------------------------------------------------------------

function layoutTimeline(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const items = asList(g.items).map(normalizeText);
  const labels = asList(g.item_labels).map(normalizeText);
  const n = Math.min(6, items.length);
  const title = fit(g.title, "title", {
    maxWidth: 1500,
    maxFont: 54,
    minFont: 40,
    weight: 800,
    maxLines: 3,
    lineHeight: 1.1,
  });
  const source = hasText(g.source)
    ? fit(`Source: ${normalizeText(g.source)}`, "source", {
        maxWidth: 1500,
        maxFont: 24,
        minFont: 20,
        weight: 700,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;
  const titleBlock = title.height + 60;
  const sourceBlock = source ? source.height + 40 : 0;
  const left = 180;
  const right = 1740;
  const colW = (right - left) / Math.max(n, 1);
  const textW = colW - 30;
  const dateOpts = { maxWidth: textW, maxFont: 30, minFont: 20, weight: 800, maxLines: 2, lineHeight: 1.12 };
  const eventOpts = { maxWidth: textW, maxFont: 30, minFont: 26, weight: 700, maxLines: 4, lineHeight: 1.25 };

  // Dry run (no reporting): horizontal only if every date/event fits its column.
  let horizontal = n >= 1;
  for (let i = 0; i < n && horizontal; i++) {
    const d = fitText(ctx, (labels[i] || "").toUpperCase(), { ...dateOpts, report: false });
    const e = fitText(ctx, items[i], { ...eventOpts, report: false });
    if (d.overflow || e.overflow) horizontal = false;
  }

  if (horizontal) {
    const points = [];
    let dateH = 0;
    let eventH = 0;
    for (let i = 0; i < n; i++) {
      const date = fit((labels[i] || "").toUpperCase(), `item_labels[${i}]`, dateOpts);
      const event = fit(items[i], `items[${i}]`, eventOpts);
      dateH = Math.max(dateH, date.height);
      eventH = Math.max(eventH, event.height);
      points.push({ x: left + colW * (i + 0.5), date, event });
    }
    const gap = 34;
    const total = titleBlock + dateH + gap * 2 + eventH + sourceBlock;
    let y = clamp(CONTENT_MID - total / 2, CONTENT_TOP, CONTENT_BOTTOM - total);
    const pos = { titleY: y };
    y += titleBlock;
    pos.dateBottom = y + dateH;
    pos.lineY = y + dateH + gap;
    pos.eventTop = pos.lineY + gap;
    y = pos.eventTop + eventH;
    if (source) pos.sourceY = y + 40;
    return { mode: "horizontal", n, title, source, points, pos, left, right };
  }

  const lineX = 640;
  const dateRight = lineX - 44;
  const eventX = lineX + 44;
  const eventW = right - eventX;
  const avail = CONTENT_BOTTOM - CONTENT_TOP - titleBlock - sourceBlock;
  const perRow = n > 0 ? Math.min(150, avail / n) : 0;
  const inner = Math.max(perRow - 18, 30);
  const sideDateOpts = {
    maxWidth: dateRight - 190,
    maxFont: 30,
    minFont: 20,
    weight: 800,
    maxLines: 2,
    maxHeight: inner,
    lineHeight: 1.12,
  };
  // Dates sit in a left column when they fit it; otherwise each date is stacked above its event.
  let stackedDates = false;
  for (let i = 0; i < n && !stackedDates; i++) {
    if (fitText(ctx, (labels[i] || "").toUpperCase(), { ...sideDateOpts, report: false }).overflow) stackedDates = true;
  }
  const stackX = 270;
  const rows = [];
  let rowsH = 0;
  for (let i = 0; i < n; i++) {
    const dateText = (labels[i] || "").toUpperCase();
    let date;
    let event;
    if (stackedDates) {
      date = fit(dateText, `item_labels[${i}]`, {
        maxWidth: right - stackX,
        maxFont: 24,
        minFont: 20,
        weight: 800,
        maxLines: 2,
        maxHeight: Math.max(inner * 0.4, 24),
        lineHeight: 1.12,
      });
      event = fit(items[i], `items[${i}]`, {
        maxWidth: right - stackX,
        maxFont: 34,
        minFont: 26,
        weight: 700,
        maxLines: 2,
        maxHeight: Math.max(inner - date.height - 4, 32),
        lineHeight: 1.22,
      });
    } else {
      date = fit(dateText, `item_labels[${i}]`, sideDateOpts);
      event = fit(items[i], `items[${i}]`, {
        maxWidth: eventW,
        maxFont: 34,
        minFont: 26,
        weight: 700,
        maxLines: 3,
        maxHeight: inner,
        lineHeight: 1.25,
      });
    }
    const contentH = stackedDates ? date.height + 4 + event.height : Math.max(date.height, event.height);
    const h = Math.max(contentH, 40) + 18;
    rows.push({ date, event, h });
    rowsH += h;
  }
  const total = titleBlock + rowsH + sourceBlock;
  let y = clamp(CONTENT_MID - total / 2, CONTENT_TOP, CONTENT_BOTTOM - total);
  const pos = { titleY: y };
  y += titleBlock;
  pos.rowsY = y;
  y += rowsH;
  if (source) pos.sourceY = y + 40;
  return {
    mode: "vertical",
    stackedDates,
    n,
    title,
    source,
    rows,
    rowsH,
    pos,
    lineX: stackedDates ? 220 : lineX,
    dateRight,
    eventX: stackedDates ? stackX : eventX,
  };
}

function drawTimelinePoint(ctx, x, y, t, reach, pal, accent) {
  const lit = t >= reach;
  const pop = easeOutBack(ramp(t, reach, 0.4));
  const r = 15 * (lit ? lerp(0.7, 1, pop) : 0.7);
  ctx.fillStyle = lit ? pal.primary : rgba(pal.panel, 1);
  ctx.beginPath();
  ctx.arc(x, y, Math.max(1, r), 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = lit ? "#FFFFFF" : rgba(accent, 0.6);
  ctx.lineWidth = 4;
  ctx.stroke();
  const fl = ramp(t, reach, 0.55);
  if (lit && fl < 1) {
    ctx.strokeStyle = rgba(pal.primary, 0.65 * (1 - fl));
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(x, y, Math.max(1, r) + 6 + fl * 42, 0, Math.PI * 2);
    ctx.stroke();
  }
}

function drawTimelineHorizontal(ctx, L, t, pal, accent, prog, start, travel, doneT) {
  const ly = L.pos.lineY;
  const x0 = L.left;
  const x1 = L.right;
  ctx.lineCap = "round";
  ctx.strokeStyle = "rgba(255, 255, 255, 0.12)";
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(x0, ly);
  ctx.lineTo(x1, ly);
  ctx.stroke();
  const px = lerp(x0, x1, prog);
  if (px > x0 + 1) {
    ctx.strokeStyle = accent;
    ctx.beginPath();
    ctx.moveTo(x0, ly);
    ctx.lineTo(px, ly);
    ctx.stroke();
  }
  drawGlow(ctx, px, ly, 50, accent, prog < 1 ? 0.55 : 0.25);
  if (t > doneT) {
    const u = posMod((t - doneT) * 0.4, 1);
    drawGlow(ctx, lerp(x0, x1, u), ly, 64, pal.primary, 0.35);
  }
  for (let i = 0; i < L.n; i++) {
    const pt = L.points[i];
    const reach = start + travel * ((pt.x - x0) / (x1 - x0));
    drawTimelinePoint(ctx, pt.x, ly, t, reach, pal, accent);
    const a = lerp(0.35, 1, easeOutCubic(ramp(t, reach - 0.1, 0.4)));
    ctx.save();
    ctx.globalAlpha *= a;
    drawTextLayout(ctx, pt.date, pt.x, L.pos.dateBottom - pt.date.height, { align: "center", color: pal.primary });
    drawTextLayout(ctx, pt.event, pt.x, L.pos.eventTop, { align: "center", color: pal.text });
    ctx.restore();
  }
}

function drawTimelineVertical(ctx, L, t, pal, accent, prog, start, travel, doneT) {
  const lx = L.lineX;
  const y0 = L.pos.rowsY;
  const y1 = y0 + L.rowsH;
  ctx.lineCap = "round";
  ctx.strokeStyle = "rgba(255, 255, 255, 0.12)";
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(lx, y0 + 8);
  ctx.lineTo(lx, y1 - 8);
  ctx.stroke();
  const py = lerp(y0 + 8, y1 - 8, prog);
  if (py > y0 + 9) {
    ctx.strokeStyle = accent;
    ctx.beginPath();
    ctx.moveTo(lx, y0 + 8);
    ctx.lineTo(lx, py);
    ctx.stroke();
  }
  drawGlow(ctx, lx, py, 50, accent, prog < 1 ? 0.55 : 0.25);
  if (t > doneT) {
    const u = posMod((t - doneT) * 0.4, 1);
    drawGlow(ctx, lx, lerp(y0 + 8, y1 - 8, u), 64, pal.primary, 0.35);
  }
  const span = Math.max(1, y1 - y0 - 16);
  let ry = y0;
  for (let i = 0; i < L.n; i++) {
    const row = L.rows[i];
    const cy = ry + row.h / 2;
    const reach = start + travel * clamp((cy - (y0 + 8)) / span, 0, 1);
    drawTimelinePoint(ctx, lx, cy, t, reach, pal, accent);
    const e = easeOutCubic(ramp(t, reach - 0.1, 0.4));
    ctx.save();
    ctx.globalAlpha *= lerp(0.35, 1, e);
    if (L.stackedDates) {
      const blockH = row.date.height + 4 + row.event.height;
      const top = cy - blockH / 2;
      const tx = L.eventX + (1 - e) * 24;
      drawTextLayout(ctx, row.date, tx, top, { color: pal.primary });
      drawTextLayout(ctx, row.event, tx, top + row.date.height + 4, { color: pal.text });
    } else {
      drawTextLayout(ctx, row.date, L.dateRight, cy - row.date.height / 2, { align: "right", color: pal.primary });
      drawTextLayout(ctx, row.event, L.eventX + (1 - e) * 24, cy - row.event.height / 2, { color: pal.text });
    }
    ctx.restore();
    ry += row.h;
  }
}

function drawTimeline(ctx, L, g, env) {
  const { t, pal } = env;
  const accent = accentColor(pal, g.accent, pal.secondary);
  const m = panelMotion(t, env.dur, env.seed, { push: 0.026, panX: 14, introScale: 0.965 });
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, CONTENT_MID);
  drawTextLayout(ctx, L.title, DESIGN_WIDTH / 2, L.pos.titleY, {
    align: "center",
    color: pal.text,
    lineReveal: (i) => revealLine(t, 0.05 + i * 0.08),
  });
  const start = 0.3;
  const travel = clamp(0.42 * L.n + 0.4, 1.2, 2.3);
  const prog = ramp(t, start, travel);
  const doneT = start + travel;
  if (L.mode === "horizontal") {
    drawTimelineHorizontal(ctx, L, t, pal, accent, prog, start, travel, doneT);
  } else {
    drawTimelineVertical(ctx, L, t, pal, accent, prog, start, travel, doneT);
  }
  if (L.source) {
    drawTextLayout(ctx, L.source, DESIGN_WIDTH / 2, L.pos.sourceY, {
      align: "center",
      color: rgba(pal.muted, 0.9),
      lineReveal: () => revealLine(t, 0.6),
    });
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: checklist (sequential satisfying ticks)
// ---------------------------------------------------------------------------

function layoutChecklist(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const items = asList(g.items).map(normalizeText);
  const n = Math.min(6, items.length);
  const maxW = 1560;
  const box = 56;
  const textOffset = box + 30;
  const kicker = hasText(g.kicker)
    ? fit(upper(g.kicker), "kicker", { maxWidth: 1000, maxFont: 28, minFont: 20, weight: 800, maxLines: 1, lineHeight: 1.1 })
    : null;
  const title = fit(g.title, "title", {
    maxWidth: maxW,
    maxFont: 58,
    minFont: 40,
    weight: 800,
    maxLines: 3,
    lineHeight: 1.1,
  });
  const source = hasText(g.source)
    ? fit(`Source: ${normalizeText(g.source)}`, "source", {
        maxWidth: maxW,
        maxFont: 24,
        minFont: 20,
        weight: 700,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;
  const kickerH = kicker ? Math.round(kicker.fontSize * 1.85) : 0;
  const fixed = (kicker ? kickerH + 28 : 0) + title.height + 44 + (source ? 36 + source.height : 0);
  const avail = CONTENT_BOTTOM - CONTENT_TOP - fixed;
  const perRow = n > 0 ? Math.min(118, avail / n) : 0;
  const rows = [];
  for (let i = 0; i < n; i++) {
    const text = fit(items[i], `items[${i}]`, {
      maxWidth: maxW - textOffset,
      maxFont: 40,
      minFont: 26,
      weight: 700,
      maxLines: 2,
      maxHeight: Math.max(perRow - 18, 30),
      lineHeight: 1.22,
    });
    rows.push({ text, h: Math.max(text.height + 18, box + 16) });
  }
  let blockW = Math.max(title.width, kicker ? kicker.width + 60 : 0, source ? source.width : 0);
  for (const r of rows) blockW = Math.max(blockW, textOffset + r.text.width);
  blockW = Math.min(blockW, maxW);
  const blockX = Math.max(180, (DESIGN_WIDTH - blockW) / 2);
  const rowsH = rows.reduce((acc, r) => acc + r.h, 0);
  const total = fixed + rowsH;
  let y = clamp(CONTENT_MID - total / 2, CONTENT_TOP, CONTENT_BOTTOM - total);
  const pos = {};
  if (kicker) {
    pos.kickerY = y;
    y += kickerH + 28;
  }
  pos.titleY = y;
  y += title.height + 44;
  pos.rowsY = y;
  y += rowsH;
  if (source) pos.sourceY = y + 36;
  return { n, box, textOffset, kicker, kickerH, title, source, rows, blockX, blockW, pos };
}

function drawChecklist(ctx, L, g, env) {
  const { t, pal } = env;
  const accent = accentColor(pal, g.accent, pal.safe);
  const m = panelMotion(t, env.dur, env.seed, { push: 0.026, panX: 12, introScale: 0.96 });
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, CONTENT_MID);
  if (L.kicker) {
    drawPill(ctx, L.kicker, L.blockX, L.pos.kickerY, {
      bg: rgba(accent, 0.16),
      stroke: rgba(accent, 0.75),
      fg: "#FFFFFF",
      height: L.kickerH,
      padX: 22,
      dot: true,
      dotColor: accent,
    });
  }
  drawTextLayout(ctx, L.title, L.blockX, L.pos.titleY, {
    color: pal.text,
    lineReveal: (i) => revealLine(t, 0.05 + i * 0.08),
  });
  const interval = L.n > 0 ? clamp(2.0 / L.n, 0.3, 0.5) : 0.4;
  const half = L.box / 2;
  let ry = L.pos.rowsY;
  for (let i = 0; i < L.n; i++) {
    const row = L.rows[i];
    const tickT = 0.6 + i * interval;
    const cy = ry + row.h / 2;
    const bx = L.blockX + half;
    const ticked = t >= tickT;
    if (ticked) {
      ctx.fillStyle = rgba(accent, 0.07 * easeOutCubic(ramp(t, tickT, 0.4)));
      drawRoundedRect(ctx, L.blockX - 16, ry + 4, L.blockW + 32, row.h - 8, 14);
      ctx.fill();
    }
    const sc = 1 + 0.22 * bump(ramp(t, tickT, 0.32));
    ctx.save();
    ctx.translate(bx, cy);
    ctx.scale(sc, sc);
    ctx.fillStyle = ticked ? rgba(accent, easeOutCubic(ramp(t, tickT, 0.18))) : "rgba(255, 255, 255, 0.04)";
    drawRoundedRect(ctx, -half, -half, L.box, L.box, 13);
    ctx.fill();
    ctx.strokeStyle = ticked ? accent : "rgba(255, 255, 255, 0.55)";
    ctx.lineWidth = 4;
    ctx.stroke();
    if (ticked) drawCheckMark(ctx, 0, 0, L.box, easeOutCubic(ramp(t, tickT + 0.04, 0.24)), "#06210F");
    ctx.restore();
    const fr = ramp(t, tickT, 0.45);
    if (fr > 0 && fr < 1) {
      ctx.strokeStyle = rgba(accent, 0.6 * (1 - fr));
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(bx, cy, half + 6 + fr * 46, 0, Math.PI * 2);
      ctx.stroke();
    }
    const ta = ticked ? lerp(0.6, 1, easeOutCubic(ramp(t, tickT, 0.3))) : 0.55;
    ctx.save();
    ctx.globalAlpha *= ta;
    drawTextLayout(ctx, row.text, L.blockX + L.textOffset, cy - row.text.height / 2, { color: pal.text });
    ctx.restore();
    ry += row.h;
  }
  if (L.source) {
    drawTextLayout(ctx, L.source, L.blockX, L.pos.sourceY, {
      color: rgba(pal.muted, 0.9),
      lineReveal: () => revealLine(t, 0.6),
    });
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: title_card (chapter card with escalating THREAT LEVEL meter)
// ---------------------------------------------------------------------------

function normalizeKind(kind, threatTo) {
  if (kind === "intro" || kind === "trap" || kind === "defense") return kind;
  return threatTo !== null && threatTo !== undefined && Number.isFinite(Number(threatTo)) ? "trap" : "intro";
}

function layoutTitleCard(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const sb = env.storyboard || {};
  const kind = normalizeKind(g.chapter_kind || sb.chapter_kind, g.threat_to);
  const leftX = 150;
  const leftW = 1050;
  const kicker = hasText(g.kicker)
    ? fit(upper(g.kicker), "kicker", { maxWidth: 560, maxFont: 30, minFont: 20, weight: 800, maxLines: 1, lineHeight: 1.1 })
    : null;
  const title = fit(g.title, "title", {
    maxWidth: leftW,
    maxFont: 116,
    minFont: 56,
    weight: 800,
    maxLines: 3,
    lineHeight: 1.04,
  });
  const subtitle = hasText(g.subtitle)
    ? fit(g.subtitle, "subtitle", {
        maxWidth: leftW - 40,
        maxFont: 40,
        minFont: 28,
        weight: 700,
        maxLines: 3,
        lineHeight: 1.28,
      })
    : null;
  const source = hasText(g.source)
    ? fit(`CASE SOURCE: ${upper(g.source)}`, "source", {
        maxWidth: leftW - 40,
        maxFont: 24,
        minFont: 20,
        weight: 800,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;
  const kickerH = kicker ? Math.round(kicker.fontSize * 1.9) : 0;
  let total = title.height + 28 + 6 + 28;
  if (kicker) total += kickerH + 34;
  if (subtitle) total += subtitle.height;
  if (source) total += 34 + source.height;
  let y = clamp(CONTENT_MID - total / 2, CONTENT_TOP, CONTENT_BOTTOM - total);
  const pos = { leftX };
  if (kicker) {
    pos.kickerY = y;
    y += kickerH + 34;
  }
  pos.titleY = y;
  y += title.height + 28;
  pos.ruleY = y;
  y += 6 + 28;
  if (subtitle) {
    pos.subtitleY = y;
    y += subtitle.height;
  }
  if (source) {
    y += 34;
    pos.sourceY = y;
  }

  const hasMeter = g.threat_to !== null && g.threat_to !== undefined && Number.isFinite(Number(g.threat_to));
  const to = hasMeter ? toInt(g.threat_to, 0, 0, 10) : 0;
  const from = Math.min(toInt(g.threat_from, 0, 0, 10), to);
  const label =
    hasMeter && hasText(g.threat_label)
      ? fit(upper(g.threat_label), "threat_label", {
          maxWidth: 420,
          maxFont: 34,
          minFont: 22,
          weight: 800,
          maxLines: 1,
          lineHeight: 1.1,
        })
      : null;
  const meterTitle = fitText(ctx, "THREAT LEVEL", {
    maxWidth: 440,
    maxFont: 26,
    minFont: 20,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    report: false,
  });
  const defenseText = fitText(ctx, "DEFENSE MODE", {
    maxWidth: 460,
    maxFont: 46,
    minFont: 30,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    report: false,
  });
  const briefText = fitText(ctx, kind === "intro" ? "CASE BRIEFING" : "INVESTIGATING", {
    maxWidth: 460,
    maxFont: 34,
    minFont: 24,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    report: false,
  });
  return {
    kind,
    kicker,
    kickerH,
    title,
    subtitle,
    source,
    pos,
    hasMeter,
    to,
    from,
    label,
    meterTitle,
    defenseText,
    briefText,
    rightCX: 1490,
    rightCY: 560,
  };
}

function drawThreatMeterBig(ctx, L, t, pal) {
  const cx = L.rightCX;
  const panelW = 520;
  const panelH = 470;
  const px = cx - panelW / 2;
  const py = L.rightCY - panelH / 2;
  drawGlassPanel(ctx, px, py, panelW, panelH, 24, pal, pal.danger, { edgeAlpha: 0.45 });
  ctx.fillStyle = pal.danger;
  drawRoundedRect(ctx, px + 24, py, panelW - 48, 5, 2.5);
  ctx.fill();

  const from = L.from;
  const to = L.to;
  const newCount = to - from;
  const lightTimes = [];
  for (let k = 0; k < newCount; k++) lightTimes.push(0.9 + ((k + 1) * 1.5) / (newCount + 1));
  let litCount = from;
  let recent = -1;
  for (const lt of lightTimes) {
    if (t >= lt) {
      litCount += 1;
      recent = lt;
    }
  }
  const lastLight = lightTimes.length ? lightTimes[lightTimes.length - 1] : 0.9;

  drawTextLayout(ctx, L.meterTitle, cx, py + 40, { align: "center", color: pal.muted });

  // Big "N/10" readout that kicks on every newly lit segment.
  const valColor = litCount > 0 ? threatSegmentColor(pal, litCount - 1) : toRgb(pal.muted);
  const pop = recent >= 0 ? 1 - ramp(t, recent, 0.25) : 0;
  ctx.save();
  ctx.translate(cx, py + 140);
  ctx.scale(1 + 0.12 * pop, 1 + 0.12 * pop);
  ctx.font = `800 120px ${FONT_STACK}`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = rgba(valColor, 1);
  ctx.fillText(`${litCount}/10`, 0, 0);
  ctx.restore();

  // 10 segments graded green -> amber -> red; new ones light one by one with a flash.
  const segW = 36;
  const gap = 10;
  const totalW = 10 * segW + 9 * gap;
  const sx0 = cx - totalW / 2;
  const baseY = py + 345;
  for (let i = 0; i < 10; i++) {
    const segH = 46 + i * 9;
    const sx = sx0 + i * (segW + gap);
    const col = threatSegmentColor(pal, i);
    const isNew = i >= from && i < to;
    const lt = isNew ? lightTimes[i - from] : 0;
    const lit = i < from || (isNew && t >= lt);
    let flash = 0;
    if (isNew && t >= lt) flash = 1 - ramp(t, lt, 0.3);
    if (newCount === 0 && lit) flash = 0.55 * bump(ramp(t, 1.1, 0.5));
    const h = segH * (1 + 0.22 * flash);
    const top = baseY - h;
    if (lit) {
      let a = 0.95;
      if (i === litCount - 1 && t > lastLight + 0.3) a = 0.78 + 0.22 * (0.5 + 0.5 * Math.sin(t * 6));
      drawGlow(ctx, sx + segW / 2, baseY - h / 2, 54, col, 0.22 + 0.35 * flash);
      ctx.fillStyle = rgba(col, a);
      drawRoundedRect(ctx, sx, top, segW, h, 6);
      ctx.fill();
      if (flash > 0) {
        ctx.fillStyle = `rgba(255, 255, 255, ${(0.85 * flash).toFixed(3)})`;
        ctx.fill();
      }
    } else {
      ctx.fillStyle = "rgba(255, 255, 255, 0.06)";
      drawRoundedRect(ctx, sx, top, segW, h, 6);
      ctx.fill();
      ctx.strokeStyle = rgba(col, 0.32);
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  }

  if (L.label) {
    const done = t >= lastLight + 0.05;
    const bp = ramp(t, lastLight + 0.05, 0.3);
    const sc = done ? lerp(1.35, 1, easeOutBack(bp)) : 1;
    const badgeColor = litCount > 0 ? threatSegmentColor(pal, litCount - 1) : toRgb(pal.danger);
    const bh = Math.round(L.label.fontSize * 1.75);
    const bw = L.label.width + 48;
    ctx.save();
    ctx.translate(cx, py + 412);
    ctx.scale(sc, sc);
    ctx.globalAlpha *= done ? 1 : 0.5;
    ctx.fillStyle = rgba(badgeColor, 1);
    drawRoundedRect(ctx, -bw / 2, -bh / 2, bw, bh, bh / 2);
    ctx.fill();
    ctx.font = L.label.font;
    ctx.fillStyle = "#0B0F1A";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(L.label.lines.join(" "), 0, 1);
    ctx.restore();
  }
}

function drawDefenseBadge(ctx, L, t, pal) {
  const cx = L.rightCX;
  const cy = L.rightCY - 40;
  drawGlow(ctx, cx, cy, 300, pal.safe, 0.22 + 0.06 * Math.sin(t * 2.2));
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(t * 0.6);
  ctx.setLineDash([20, 16]);
  ctx.strokeStyle = rgba(pal.safe, 0.55);
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.arc(0, 0, 190, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.restore();
  const pr = posMod(t, 1.6) / 1.6;
  ctx.strokeStyle = rgba(pal.safe, 0.5 * (1 - pr));
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(cx, cy, 150 + pr * 90, 0, Math.PI * 2);
  ctx.stroke();
  ctx.fillStyle = rgba(mixRgb(pal.panel, pal.safe, 0.14), 0.96);
  ctx.beginPath();
  ctx.arc(cx, cy, 150, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = pal.safe;
  ctx.lineWidth = 6;
  ctx.stroke();
  const sp = easeOutBack(ramp(t, 0.2, 0.5));
  drawIcon(ctx, "shield", cx, cy, 190 * lerp(0.8, 1, sp), pal.safe, { lineWidth: 6.5 });
  drawTextLayout(ctx, L.defenseText, cx, cy + 205, { align: "center", color: pal.safe });
}

function drawRadarBadge(ctx, L, t, pal, color) {
  const cx = L.rightCX;
  const cy = L.rightCY - 40;
  const R = 190;
  drawGlow(ctx, cx, cy, 300, color, 0.18);
  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = rgba(color, 0.35);
  ctx.lineWidth = 2;
  for (const r of [R, R * 0.68, R * 0.36]) {
    ctx.beginPath();
    ctx.arc(0, 0, r, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.beginPath();
  ctx.moveTo(-R, 0);
  ctx.lineTo(R, 0);
  ctx.moveTo(0, -R);
  ctx.lineTo(0, R);
  ctx.stroke();
  const ang = t * 1.4;
  ctx.rotate(ang);
  ctx.fillStyle = rgba(color, 0.22);
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.arc(0, 0, R, -0.7, 0);
  ctx.closePath();
  ctx.fill();
  ctx.strokeStyle = rgba(color, 0.9);
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(R, 0);
  ctx.stroke();
  ctx.restore();
  for (let i = 0; i < 5; i++) {
    const a = i * 2.39 + 0.5;
    const r = R * (0.3 + 0.13 * i);
    const diff = posMod(ang - a, Math.PI * 2);
    const glowAmt = Math.max(0, 1 - diff / 2.2);
    ctx.fillStyle = rgba(color, 0.25 + 0.75 * glowAmt);
    ctx.beginPath();
    ctx.arc(cx + Math.cos(a) * r, cy + Math.sin(a) * r, 6 + 3 * glowAmt, 0, Math.PI * 2);
    ctx.fill();
  }
  drawIcon(ctx, "globe", cx, cy, 120, rgba(pal.text, 0.92));
  drawTextLayout(ctx, L.briefText, cx, cy + 215, { align: "center", color });
}

function drawTitleCard(ctx, L, g, env) {
  const { t, pal } = env;
  const kindColor = L.kind === "trap" ? pal.danger : L.kind === "defense" ? pal.safe : pal.secondary;
  const m = panelMotion(t, env.dur, env.seed, { push: 0.03, panX: 18, introScale: 0.97, introDy: 0 });
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, CONTENT_MID);

  // Left column slides in from the left, starting at >= 65% opacity.
  const le = easeOutCubic(ramp(t, 0, 0.55));
  const lx = L.pos.leftX - (1 - le) * 50;
  ctx.save();
  ctx.globalAlpha *= lerp(0.65, 1, le);
  if (L.kicker) {
    const kp = easeOutBack(ramp(t, 0.05, 0.45));
    const ks = lerp(0.8, 1, kp);
    ctx.save();
    ctx.translate(lx, L.pos.kickerY + L.kickerH / 2);
    ctx.scale(ks, ks);
    drawPill(ctx, L.kicker, 0, -L.kickerH / 2, {
      bg: kindColor,
      fg: L.kind === "trap" ? "#FFFFFF" : "#06101C",
      height: L.kickerH,
      padX: 24,
    });
    ctx.restore();
  }
  drawTextLayout(ctx, L.title, lx, L.pos.titleY, {
    color: pal.text,
    lineReveal: (i) => revealLine(t, 0.08 + i * 0.09, 0.5, 0.66),
  });
  const rw = lerp(90, 240, easeOutCubic(ramp(t, 0.3, 0.6)));
  ctx.fillStyle = kindColor;
  drawRoundedRect(ctx, lx, L.pos.ruleY, rw, 6, 3);
  ctx.fill();
  if (L.subtitle) {
    drawTextLayout(ctx, L.subtitle, lx, L.pos.subtitleY, {
      color: "#C9D2E3",
      lineReveal: (i) => revealLine(t, 0.3 + i * 0.08),
    });
  }
  if (L.source) {
    drawTextLayout(ctx, L.source, lx, L.pos.sourceY, {
      color: pal.secondary,
      lineReveal: () => revealLine(t, 0.55),
    });
  }
  ctx.restore();

  // Right column: threat meter (trap) / DEFENSE MODE shield (defense) / radar (intro).
  const re = easeOutCubic(ramp(t, 0.15, 0.6));
  ctx.save();
  ctx.translate((1 - re) * 60, 0);
  ctx.globalAlpha *= lerp(0.62, 1, re);
  if (L.kind === "defense") {
    drawDefenseBadge(ctx, L, t, pal);
  } else if (L.hasMeter) {
    drawThreatMeterBig(ctx, L, t, pal);
  } else {
    drawRadarBadge(ctx, L, t, pal, kindColor);
  }
  ctx.restore();
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: end_screen (reserved zones for YouTube end-screen elements)
// ---------------------------------------------------------------------------

function layoutEndScreen(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const channelObj = env.brand && typeof env.brand.channel === "object" && env.brand.channel ? env.brand.channel : {};
  const brandName = typeof channelObj.name === "string" ? channelObj.name : "";
  const channelText = upper(g.kicker) || upper(brandName) || "TRAPBLOCK";
  const channel = fit(channelText, "kicker", {
    maxWidth: 1400,
    maxFont: 108,
    minFont: 56,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.0,
  });
  const sharp = fitText(ctx, "Stay sharp.", {
    maxWidth: 900,
    maxFont: 46,
    minFont: 32,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    report: false,
  });
  const subtitle = hasText(g.subtitle)
    ? fit(g.subtitle, "subtitle", { maxWidth: 1300, maxFont: 32, minFont: 26, weight: 700, maxLines: 2, lineHeight: 1.25 })
    : null;
  const docTitle = hasText(g.title)
    ? fit(g.title, "title", { maxWidth: 1300, maxFont: 26, minFont: 20, weight: 700, maxLines: 2, lineHeight: 1.25 })
    : null;
  const watchNext = fitText(ctx, "WATCH NEXT", {
    maxWidth: 520,
    maxFont: 24,
    minFont: 20,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    report: false,
  });
  const subscribe = fitText(ctx, "SUBSCRIBE", {
    maxWidth: 420,
    maxFont: 28,
    minFont: 20,
    weight: 800,
    maxLines: 1,
    lineHeight: 1.1,
    report: false,
  });
  let y = 150;
  const pos = {};
  pos.channelCY = y + channel.fontSize * 0.5;
  y += channel.fontSize + 12;
  pos.sharpY = y;
  y += sharp.height + 14;
  if (subtitle) {
    pos.subtitleY = y;
    y += subtitle.height + 12;
  }
  if (docTitle) {
    pos.docTitleY = y;
  }
  const frames = [
    { x: 180, y: 600, w: 560, h: 315 },
    { x: 1180, y: 600, w: 560, h: 315 },
  ];
  const target = { cx: 960, cy: 757, r: 118 };
  return { channel, sharp, subtitle, docTitle, watchNext, subscribe, pos, frames, target };
}

function drawEndScreen(ctx, L, g, env) {
  const { t, pal } = env;
  const cx = DESIGN_WIDTH / 2;

  // Top: channel name with a moving sheen, "Stay sharp.", subtitle, muted documentary title.
  const te = easeOutCubic(ramp(t, 0, 0.6));
  const breathe = 1 + 0.008 * Math.sin(t * 1.3);
  ctx.save();
  ctx.globalAlpha *= lerp(0.65, 1, te);
  ctx.translate(cx, L.pos.channelCY);
  ctx.scale(breathe, breathe);
  ctx.translate(-cx, -L.pos.channelCY);
  drawGlow(ctx, cx, L.pos.channelCY, 520, pal.secondary, 0.12);
  const sweepX = -400 + posMod(t * 360, 2800);
  const sg = ctx.createLinearGradient(sweepX - 300, 0, sweepX + 300, 0);
  sg.addColorStop(0, "#FFFFFF");
  sg.addColorStop(0.5, rgba(mixRgb(pal.secondary, "#FFFFFF", 0.35), 1));
  sg.addColorStop(1, "#FFFFFF");
  ctx.font = L.channel.font;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = sg;
  ctx.fillText(L.channel.lines.join(" "), cx, L.pos.channelCY);
  drawTextLayout(ctx, L.sharp, cx, L.pos.sharpY, { align: "center", color: pal.primary });
  if (L.subtitle) {
    drawTextLayout(ctx, L.subtitle, cx, L.pos.subtitleY, { align: "center", color: "#D5DCEA" });
  }
  if (L.docTitle) {
    drawTextLayout(ctx, L.docTitle, cx, L.pos.docTitleY, { align: "center", color: rgba(pal.muted, 0.75) });
  }
  ctx.restore();

  // Two 16:9 WATCH NEXT frames with marching borders + pulsing corner brackets.
  for (let i = 0; i < L.frames.length; i++) {
    const f = L.frames[i];
    const fe = easeOutCubic(ramp(t, 0.15 + i * 0.12, 0.6));
    ctx.save();
    ctx.globalAlpha *= lerp(0.6, 1, fe);
    drawTextLayout(ctx, L.watchNext, f.x + 4, f.y - 16 - L.watchNext.height, { color: pal.secondary });
    ctx.fillStyle = "rgba(8, 12, 22, 0.82)";
    drawRoundedRect(ctx, f.x, f.y, f.w, f.h, 16);
    ctx.fill();
    ctx.save();
    drawRoundedRect(ctx, f.x, f.y, f.w, f.h, 16);
    ctx.clip();
    const shx = f.x - 300 + posMod(t * 170 + i * 260, f.w + 600);
    const shg = ctx.createLinearGradient(shx - 140, 0, shx + 140, 0);
    shg.addColorStop(0, "rgba(255, 255, 255, 0)");
    shg.addColorStop(0.5, "rgba(255, 255, 255, 0.07)");
    shg.addColorStop(1, "rgba(255, 255, 255, 0)");
    ctx.fillStyle = shg;
    ctx.fillRect(f.x, f.y, f.w, f.h);
    const pcx = f.x + f.w / 2;
    const pcy = f.y + f.h / 2;
    ctx.fillStyle = "rgba(255, 255, 255, 0.18)";
    ctx.beginPath();
    ctx.moveTo(pcx - 24, pcy - 30);
    ctx.lineTo(pcx + 32, pcy);
    ctx.lineTo(pcx - 24, pcy + 30);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
    ctx.setLineDash([18, 12]);
    ctx.lineDashOffset = -t * 46 * (i === 0 ? 1 : -1);
    ctx.strokeStyle = rgba(pal.secondary, 0.85);
    ctx.lineWidth = 3;
    drawRoundedRect(ctx, f.x, f.y, f.w, f.h, 16);
    ctx.stroke();
    ctx.setLineDash([]);
    const o = 10 + 5 * Math.sin(t * 2.4 + i);
    drawCornerBrackets(ctx, f.x - o, f.y - o, f.w + 2 * o, f.h + 2 * o, 34, rgba(pal.primary, 0.9), 4);
    ctx.restore();
  }

  // Central round SUBSCRIBE target with pulse rings.
  const T = L.target;
  const se = easeOutBack(ramp(t, 0.3, 0.6));
  for (let k = 0; k < 2; k++) {
    const pr = posMod(t * 0.55 + k * 0.5, 1);
    ctx.strokeStyle = rgba(pal.danger, 0.55 * (1 - pr));
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(T.cx, T.cy, T.r + 8 + pr * 70, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.save();
  ctx.translate(T.cx, T.cy);
  const ts = lerp(0.75, 1, se) * (1 + 0.025 * Math.sin(t * 3));
  ctx.scale(ts, ts);
  ctx.save();
  ctx.rotate(t * 0.8);
  ctx.setLineDash([16, 12]);
  ctx.strokeStyle = rgba(pal.text, 0.6);
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(0, 0, T.r + 2, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.restore();
  ctx.fillStyle = rgba(mixRgb(pal.panel, pal.danger, 0.2), 0.96);
  ctx.beginPath();
  ctx.arc(0, 0, T.r - 10, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = pal.danger;
  ctx.lineWidth = 6;
  ctx.stroke();
  drawIcon(ctx, "shield", 0, -4, 120, pal.primary, { lineWidth: 7 });
  ctx.restore();
  drawTextLayout(ctx, L.subscribe, T.cx, T.cy + T.r + 30, { align: "center", color: pal.text });
}

// ---------------------------------------------------------------------------
// Template: phone (readable smartphone screens + interactive "spot the red flag" reveal)
//   phone_template: sms | imessage | phishing_web | bank_alert | report_spam
//   (brand phone_ui aliases: sms_thread | imessage_thread | phishing_webpage | bank_otp_alert | defense_action)
//   fields: sender, body, url, amount, stamp, items, highlight, kicker (callout), title (side caption),
//           flag: sender | url | amount | body  -> clean 1.5-2.0s view, then zoom + glowing red brackets.
//   The SAME component is reused on the HUD layer (drawPhoneOverlay) for 9:16 / 16:9 PIP and takeover.
//   Look: realistic light-mode Messages / browser UI on a black handset (style guide reference A).
// ---------------------------------------------------------------------------

const PHONE = Object.freeze({ w: 440, h: 840, bezel: 14, r: 66 });
const PHONE_TOP = 158;
const IOS = Object.freeze({
  bg: "#FFFFFF",
  header: "#F6F6F8",
  divider: "rgba(0, 0, 0, 0.12)",
  incoming: "#E9E9EB",
  green: "#34C759",
  blue: "#0A84FF",
  link: "#0A6CFF",
  text: "#111111",
  muted: "#8E8E93",
  red: "#FF0033",
  webBg: "#FFFFFF",
  webText: "#111827",
  webMuted: "#6B7280",
  field: "#C7C7CC",
});
const PHONE_TEMPLATE_ALIASES = Object.freeze({
  sms_thread: "sms",
  imessage_thread: "imessage",
  phishing_webpage: "phishing_web",
  bank_otp_alert: "bank_alert",
  defense_action: "report_spam",
});
const PHONE_LABELS = Object.freeze({
  sms: "TEXT MESSAGE",
  imessage: "IMESSAGE",
  phishing_web: "PHISHING PAGE",
  bank_alert: "BANK ALERT",
  report_spam: "DO THIS NOW",
});
const FLAG_LABELS = Object.freeze({
  sender: "RED FLAG: CHECK THE SENDER",
  url: "RED FLAG: FAKE WEB ADDRESS",
  amount: "RED FLAG: UNEXPECTED CHARGE",
  body: "RED FLAG",
});

/** fitText without hard-failing on long URLs (they wrap at separators); overflow only if the box is exceeded. */
function phoneFit(ctx, text, opts, shotId, field) {
  const layout = fitText(ctx, text, { ...opts, report: false });
  const maxH = Number(opts.maxHeight);
  if (Number.isFinite(maxH) && layout.height > maxH + 1) {
    registerOverflow(shotId, field, normalizeText(text), layout.detail || `phone ${field} needs ${Math.ceil(layout.height)}px`);
  }
  return layout;
}

function rectOfSpans(layout, spans, textX, textTop, align = "left") {
  if (!layout || !spans.length) return null;
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const sp of spans) {
    const left = lineLeft(textX, align, layout.widths[sp.line] || 0) + sp.x;
    const top = textTop + layout.lineHeightPx * sp.line;
    x0 = Math.min(x0, left);
    y0 = Math.min(y0, top);
    x1 = Math.max(x1, left + sp.w);
    y1 = Math.max(y1, top + layout.lineHeightPx);
  }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

function phoneRevealStart(dur) {
  return dur >= 3.4 ? clamp(dur * 0.42, 1.5, 2.0) : Math.max(0.6, dur * 0.4);
}

function layoutPhone(ctx, g, env) {
  const shotId = env.shotId;
  const rawTpl = PHONE_TEMPLATE_ALIASES[g.phone_template] || g.phone_template;
  const tpl = Object.prototype.hasOwnProperty.call(PHONE_LABELS, rawTpl) ? rawTpl : "sms";
  const flag = tpl !== "report_spam" && hasText(g.flag) ? String(g.flag) : null;
  // HUD-layer overlays (PIP / takeover) never draw the 16:9 side panel.
  const hasSide = !g.__overlay && Boolean(flag || hasText(g.title) || hasText(g.kicker) || tpl === "report_spam");
  const cx = hasSide ? 600 : DESIGN_WIDTH / 2;
  const px = cx - PHONE.w / 2;
  const py = PHONE_TOP;
  const sx = px + PHONE.bezel;
  const sy = py + PHONE.bezel;
  const sw = PHONE.w - PHONE.bezel * 2;
  const sh = PHONE.h - PHONE.bezel * 2;
  const L = { tpl, flag, hasSide, cx, px, py, sx, sy, sw, sh, targets: {}, bubbles: [] };
  const statusFont = { maxWidth: 120, maxFont: 21, minFont: 18, weight: 800, maxLines: 1, lineHeight: 1.0, report: false };
  L.clock = fitText(ctx, "9:41", statusFont);

  if (tpl === "phishing_web") {
    const url = normalizeText(g.url);
    L.url = phoneFit(ctx, url, { maxWidth: sw - 96, maxFont: 22, minFont: 15, weight: 700, maxLines: 2, lineHeight: 1.15, maxHeight: 60 }, shotId, "url");
    const barH = Math.max(52, L.url.height + 22);
    L.bar = { x: sx + 18, y: sy + 54, w: sw - 36, h: barH };
    L.urlY = L.bar.y + (barH - L.url.height) / 2;
    L.targets.url = { x: sx + sw / 2 - L.url.width / 2 - 26, y: L.urlY - 4, w: L.url.width + 34, h: L.url.height + 8 };
    const brand = normalizeText(g.sender) || normalizeText(g.title) || "Payment Center";
    L.brand = phoneFit(ctx, brand, { maxWidth: sw - 130, maxFont: 26, minFont: 18, weight: 800, maxLines: 2, lineHeight: 1.12, maxHeight: 64 }, shotId, "sender");
    L.band = { x: sx, y: L.bar.y + barH + 14, w: sw, h: Math.max(92, L.brand.height + 36) };
    L.targets.sender = { x: sx + 92, y: L.band.y + (L.band.h - L.brand.height) / 2 - 4, w: L.brand.width + 16, h: L.brand.height + 8 };
    let y = L.band.y + L.band.h + 18;
    if (hasText(g.body)) {
      L.body = phoneFit(ctx, g.body, { maxWidth: sw - 48, maxFont: 22, minFont: 17, weight: 700, maxLines: 6, lineHeight: 1.22, maxHeight: 6 * 17 * 1.22 + 2 }, shotId, "body");
      L.bodyY = y;
      if (hasText(g.highlight)) {
        L.targets.body = rectOfSpans(L.body, computeHighlightSpans(ctx, L.body, g.highlight), sx + 24, y);
        L.bodySpans = computeHighlightSpans(ctx, L.body, g.highlight);
      }
      y += L.body.height + 14;
    }
    if (hasText(g.amount)) {
      L.amountLabel = fitText(ctx, "AMOUNT DUE", { maxWidth: 300, maxFont: 17, minFont: 15, weight: 800, maxLines: 1, lineHeight: 1.0, report: false });
      L.amount = phoneFit(ctx, normalizeText(g.amount), { maxWidth: sw - 60, maxFont: 54, minFont: 30, weight: 800, maxLines: 1, lineHeight: 1.0, maxHeight: 60 }, shotId, "amount");
      L.amountBox = { x: sx + 18, y, w: sw - 36, h: 30 + L.amount.height + 22 };
      L.targets.amount = { x: sx + 30, y: y + 28, w: L.amount.width + 16, h: L.amount.height + 10 };
      y += L.amountBox.h + 14;
    }
    const fields = asList(g.items).map(normalizeText).filter(Boolean).slice(0, 4);
    L.fields = (fields.length ? fields : ["Card number", "MM / YY", "CVV"]).map((label, i) => ({
      label: fitText(ctx, label, { maxWidth: sw - 80, maxFont: 19, minFont: 15, weight: 700, maxLines: 1, lineHeight: 1.0, report: false }),
      y: y + i * 56,
    }));
    y += L.fields.length * 56 + 6;
    L.button = { x: sx + 18, y, w: sw - 36, h: 56 };
    L.buttonText = fitText(ctx, hasText(g.amount) ? `Pay ${normalizeText(g.amount)} now` : "Verify & continue", {
      maxWidth: sw - 80, maxFont: 22, minFont: 16, weight: 800, maxLines: 1, lineHeight: 1.0, report: false,
    });
  } else {
    // Messaging thread (sms / imessage / bank_alert / report_spam)
    const sender = normalizeText(g.sender) || (tpl === "report_spam" ? "7726" : "Unknown");
    // Defense screen: forwarding to 7726 (SPAM) gets the carrier reply; any other defense action
    // (e.g. turning on app-based 2FA) is shown as a plain outgoing confirmation thread.
    const spamReport = tpl === "report_spam" && /7726|spam/i.test(sender);
    L.spamReport = spamReport;
    const headerTop = sy + 50;
    L.avatar = { cx: sx + sw / 2, cy: headerTop + 42, r: 34 };
    L.sender = phoneFit(ctx, sender, { maxWidth: sw - 70, maxFont: 26, minFont: 17, weight: 800, maxLines: 2, lineHeight: 1.12, maxHeight: 64 }, shotId, "sender");
    L.senderY = headerTop + 86;
    L.targets.sender = { x: L.avatar.cx - L.sender.width / 2 - 10, y: L.senderY - 5, w: L.sender.width + 20, h: L.sender.height + 10 };
    const sub =
      tpl === "imessage"
        ? "iMessage"
        : tpl === "report_spam"
          ? spamReport
            ? "SPAM reporting (7726)"
            : "Security"
          : "Text Message \u00B7 SMS";
    L.sub = fitText(ctx, sub, { maxWidth: sw - 60, maxFont: 17, minFont: 15, weight: 700, maxLines: 1, lineHeight: 1.0, report: false });
    L.subY = L.senderY + L.sender.height + 6;
    L.headerBottom = L.subY + L.sub.height + 16;
    L.stamp = fitText(ctx, normalizeText(g.stamp) || "Today 9:41 AM", { maxWidth: sw - 60, maxFont: 17, minFont: 15, weight: 700, maxLines: 1, lineHeight: 1.0, report: false });
    L.stampY = L.headerBottom + 16;
    let y = L.stampY + L.stamp.height + 16;
    const textW = Math.round(sw * 0.74) - 36;
    const outgoing = tpl === "report_spam";
    const mainColor = tpl === "imessage" ? IOS.blue : outgoing ? IOS.green : IOS.incoming;
    const bodyText = spamReport ? `Fwd: ${normalizeText(g.body)}` : normalizeText(g.body);
    const body = phoneFit(ctx, bodyText, { maxWidth: textW, maxFont: 27, minFont: 19, weight: 700, maxLines: 10, lineHeight: 1.24, maxHeight: 10 * 19 * 1.24 + 2 }, shotId, "body");
    const url = hasText(g.url)
      ? phoneFit(ctx, normalizeText(g.url), { maxWidth: textW, maxFont: 24, minFont: 16, weight: 700, maxLines: 3, lineHeight: 1.18, maxHeight: 3 * 16 * 1.18 + 2 }, shotId, "url")
      : null;
    const padX = 18;
    const padY = 14;
    const innerW = Math.max(body.width, url ? url.width : 0);
    const bw = innerW + padX * 2;
    const bh = body.height + (url ? 8 + url.height : 0) + padY * 2;
    const bx = outgoing ? sx + sw - 18 - bw : sx + 18;
    const main = { x: bx, y, w: bw, h: bh, color: mainColor, body, bodyX: bx + padX, bodyY: y + padY, url, urlX: bx + padX, urlY: y + padY + body.height + 8, outgoing };
    L.bubbles.push(main);
    if (url) L.targets.url = { x: main.urlX - 6, y: main.urlY - 4, w: url.width + 12, h: url.height + 8 };
    const needle = hasText(g.highlight) ? g.highlight : null;
    if (needle) {
      main.spans = computeHighlightSpans(ctx, body, needle);
      L.targets.body = rectOfSpans(body, main.spans, main.bodyX, main.bodyY);
    }
    if (hasText(g.amount)) {
      const amtSpans = computeHighlightSpans(ctx, body, g.amount);
      L.targets.amount = rectOfSpans(body, amtSpans, main.bodyX, main.bodyY) || { x: bx, y, w: bw, h: bh };
      if (!main.spans || !main.spans.length) main.spans = amtSpans;
    }
    y += bh + 12;
    const extras = outgoing
      ? spamReport
        ? [asList(g.items)[0] || "Thanks! Reply with the phone number the spam came from to finish your report."]
        : asList(g.items).slice(0, 1)
      : asList(g.items).slice(0, 2);
    for (let i = 0; i < extras.length; i++) {
      const lay = phoneFit(ctx, normalizeText(extras[i]), { maxWidth: textW, maxFont: 24, minFont: 18, weight: 700, maxLines: 4, lineHeight: 1.22, maxHeight: 4 * 18 * 1.22 + 2 }, shotId, `item_${i}`);
      const w = lay.width + padX * 2;
      const h = lay.height + padY * 2;
      const isOut = false;
      const x = sx + 18;
      if (y + h > sy + sh - 86) break;
      L.bubbles.push({ x, y, w, h, color: outgoing ? IOS.incoming : mainColor, body: lay, bodyX: x + padX, bodyY: y + padY, outgoing: isOut });
      y += h + 12;
    }
    L.inputY = sy + sh - 66;
    L.inputText = fitText(ctx, tpl === "imessage" ? "iMessage" : "Text Message", { maxWidth: 220, maxFont: 19, minFont: 16, weight: 700, maxLines: 1, lineHeight: 1.0, report: false });
  }

  // Side panel copy
  const sideX = 1060;
  const sideW = 720;
  L.side = { x: sideX, w: sideW };
  if (hasSide) {
    const label = flag ? "PAUSE \u00B7 SPOT THE RED FLAG" : PHONE_LABELS[tpl];
    L.sideLabel = fitText(ctx, label, { maxWidth: sideW, maxFont: 26, minFont: 20, weight: 800, maxLines: 1, lineHeight: 1.1, report: false });
    L.callout = flag
      ? fitText(ctx, upper(hasText(g.kicker) ? g.kicker : FLAG_LABELS[flag] || "RED FLAG"), { maxWidth: sideW - 80, maxFont: 54, minFont: 30, weight: 800, maxLines: 3, lineHeight: 1.1, shotId, field: "kicker" })
      : null;
    L.question = flag
      ? fitText(ctx, "Can you spot the red flag?", { maxWidth: sideW, maxFont: 60, minFont: 40, weight: 800, maxLines: 2, lineHeight: 1.1, report: false })
      : null;
    const caption = flag ? g.title : hasText(g.title) ? g.title : hasText(g.kicker) ? g.kicker : null;
    L.caption = hasText(caption)
      ? fitText(ctx, caption, { maxWidth: sideW - (flag ? 80 : 0), maxFont: flag ? 30 : 54, minFont: flag ? 22 : 34, weight: 700, maxLines: 3, lineHeight: 1.16, shotId, field: "title" })
      : null;
  }
  L.target = flag ? L.targets[flag] || L.targets.body || null : null;
  // Left edge of the text container holding the red flag: the callout arrow stays OUTSIDE it, so a
  // flag in the middle of a line ("Pay $1.99 fee now") never has the arrow covering the words before it.
  L.arrowAnchorX = null;
  if (L.target && flag !== "sender") {
    if (tpl !== "phishing_web" && L.bubbles.length) L.arrowAnchorX = L.bubbles[0].x;
    else if (tpl === "phishing_web" && flag === "body") L.arrowAnchorX = sx + 24;
    else if (tpl === "phishing_web" && flag === "amount" && L.amountBox) L.arrowAnchorX = L.amountBox.x;
  }
  return L;
}

function drawStatusBar(ctx, L, dark) {
  const ink = dark ? "#FFFFFF" : "#111111";
  drawTextLayout(ctx, L.clock, L.sx + 46, L.sy + 18, { color: ink });
  const rx = L.sx + L.sw - 40;
  ctx.fillStyle = ink;
  for (let i = 0; i < 4; i++) {
    const h = 6 + i * 3.5;
    ctx.fillRect(rx - 78 + i * 7, L.sy + 34 - h, 5, h);
  }
  ctx.strokeStyle = ink;
  ctx.lineWidth = 2;
  drawRoundedRect(ctx, rx - 36, L.sy + 20, 34, 16, 4);
  ctx.stroke();
  ctx.fillRect(rx - 33, L.sy + 23, 24, 10);
  ctx.fillRect(rx - 1, L.sy + 25, 3, 6);
}

function drawLinkLines(ctx, layout, x, top, color) {
  drawTextLayout(ctx, layout, x, top, { color });
  ctx.fillStyle = color;
  for (let i = 0; i < layout.lines.length; i++) {
    const y = top + layout.lineHeightPx * (i + 0.5) + layout.fontSize * 0.5;
    ctx.fillRect(x, y, layout.widths[i] || 0, Math.max(2, layout.fontSize * 0.07));
  }
}

function drawPhoneScreen(ctx, L, g, env, z) {
  const { sx, sy, sw, sh } = L;
  const isWeb = L.tpl === "phishing_web";
  ctx.save();
  drawRoundedRect(ctx, sx, sy, sw, sh, PHONE.r - 14);
  ctx.clip();
  ctx.fillStyle = isWeb ? IOS.webBg : IOS.bg;
  ctx.fillRect(sx, sy, sw, sh);
  const flagMix = z;
  const hlColor = rgba(mixRgb(isWeb ? IOS.webText : IOS.text, IOS.red, flagMix), 1);

  if (isWeb) {
    drawStatusBar(ctx, L, false);
    ctx.fillStyle = "#E5E5EA";
    drawRoundedRect(ctx, L.bar.x, L.bar.y, L.bar.w, L.bar.h, 14);
    ctx.fill();
    drawIcon(ctx, "lock", L.bar.x + 26, L.bar.y + L.bar.h / 2, 22, "#3C3C43", { lineWidth: 7 });
    drawTextLayout(ctx, L.url, sx + sw / 2 + 8, L.urlY, { align: "center", color: L.flag === "url" ? hlColor : "#1C1C1E" });
    ctx.fillStyle = "#1F3A93";
    ctx.fillRect(L.band.x, L.band.y, L.band.w, L.band.h);
    ctx.fillStyle = "#FFFFFF";
    drawRoundedRect(ctx, sx + 22, L.band.y + L.band.h / 2 - 28, 56, 56, 12);
    ctx.fill();
    drawIcon(ctx, "bank", sx + 50, L.band.y + L.band.h / 2, 40, "#1F3A93", { lineWidth: 8 });
    drawTextLayout(ctx, L.brand, sx + 100, L.band.y + (L.band.h - L.brand.height) / 2, {
      color: L.flag === "sender" ? rgba(mixRgb("#FFFFFF", "#FFB4AE", flagMix), 1) : "#FFFFFF",
    });
    if (L.body) {
      drawRichLayout(ctx, L.body, sx + 24, L.bodyY, { color: IOS.webText, spans: L.bodySpans || [], spanColor: hlColor });
    }
    if (L.amount) {
      const b = L.amountBox;
      ctx.fillStyle = "#FEF2F2";
      drawRoundedRect(ctx, b.x, b.y, b.w, b.h, 14);
      ctx.fill();
      drawTextLayout(ctx, L.amountLabel, b.x + 14, b.y + 10, { color: IOS.webMuted });
      drawTextLayout(ctx, L.amount, b.x + 14, b.y + 30, { color: "#D70015" });
    }
    for (const f of L.fields) {
      ctx.strokeStyle = IOS.field;
      ctx.lineWidth = 2;
      ctx.fillStyle = "#FAFAFA";
      drawRoundedRect(ctx, sx + 18, f.y, sw - 36, 46, 10);
      ctx.fill();
      ctx.stroke();
      drawTextLayout(ctx, f.label, sx + 34, f.y + 23 - f.label.height / 2, { color: "#9CA3AF" });
    }
    ctx.fillStyle = "#34C759";
    drawRoundedRect(ctx, L.button.x, L.button.y, L.button.w, L.button.h, 14);
    ctx.fill();
    drawTextLayout(ctx, L.buttonText, sx + sw / 2, L.button.y + (L.button.h - L.buttonText.height) / 2, { align: "center", color: "#FFFFFF" });
  } else {
    drawStatusBar(ctx, L, false);
    ctx.fillStyle = IOS.header;
    ctx.fillRect(sx, sy, sw, L.headerBottom - sy);
    ctx.fillStyle = IOS.divider;
    ctx.fillRect(sx, L.headerBottom, sw, 1.5);
    // back chevron
    ctx.strokeStyle = IOS.blue;
    ctx.lineWidth = 4;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(sx + 34, L.avatar.cy - 14);
    ctx.lineTo(sx + 22, L.avatar.cy);
    ctx.lineTo(sx + 34, L.avatar.cy + 14);
    ctx.stroke();
    ctx.fillStyle = L.tpl === "report_spam" ? "#0E7490" : "#9A9AA2";
    ctx.beginPath();
    ctx.arc(L.avatar.cx, L.avatar.cy, L.avatar.r, 0, Math.PI * 2);
    ctx.fill();
    drawIcon(ctx, L.tpl === "bank_alert" ? "bank" : L.tpl === "report_spam" ? "shield" : "user", L.avatar.cx, L.avatar.cy + 2, 42, "#FFFFFF", { lineWidth: 7 });
    drawTextLayout(ctx, L.sender, L.avatar.cx, L.senderY, {
      align: "center",
      color: L.flag === "sender" ? hlColor : IOS.text,
    });
    drawTextLayout(ctx, L.sub, L.avatar.cx, L.subY, { align: "center", color: IOS.muted });
    drawTextLayout(ctx, L.stamp, sx + sw / 2, L.stampY, { align: "center", color: IOS.muted });
    for (const b of L.bubbles) {
      ctx.fillStyle = b.color;
      drawRoundedRect(ctx, b.x, b.y, b.w, b.h, 22);
      ctx.fill();
      const textColor = b.color === IOS.incoming ? IOS.text : "#FFFFFF";
      if (b.spans && b.spans.length) {
        drawRichLayout(ctx, b.body, b.bodyX, b.bodyY, {
          color: textColor,
          spans: b.spans,
          spanColor: rgba(mixRgb(textColor, b.color === IOS.incoming ? IOS.red : "#FFE600", flagMix), 1),
        });
      } else {
        drawTextLayout(ctx, b.body, b.bodyX, b.bodyY, { color: textColor });
      }
      if (b.url) {
        const linkColor = b.color === IOS.incoming ? IOS.link : "#FFFFFF";
        drawLinkLines(ctx, b.url, b.urlX, b.urlY, L.flag === "url" ? rgba(mixRgb(linkColor, b.color === IOS.incoming ? IOS.red : "#FFE600", flagMix), 1) : linkColor);
      }
    }
    // input bar (light-mode Messages: camera/apps button, text field, green send arrow)
    ctx.strokeStyle = "rgba(0, 0, 0, 0.2)";
    ctx.lineWidth = 2;
    drawRoundedRect(ctx, sx + 64, L.inputY, sw - 90, 44, 22);
    ctx.stroke();
    drawTextLayout(ctx, L.inputText, sx + 84, L.inputY + 22 - L.inputText.height / 2, { color: IOS.muted });
    ctx.fillStyle = "#E5E5EA";
    ctx.beginPath();
    ctx.arc(sx + 38, L.inputY + 22, 18, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#8E8E93";
    ctx.fillRect(sx + 30, L.inputY + 20.5, 16, 3);
    ctx.fillRect(sx + 36.5, L.inputY + 14, 3, 16);
    const sendX = sx + sw - 48;
    const sendY = L.inputY + 22;
    ctx.fillStyle = L.tpl === "imessage" ? IOS.blue : IOS.green;
    ctx.beginPath();
    ctx.arc(sendX, sendY, 16, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#FFFFFF";
    ctx.lineWidth = 3.2;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.beginPath();
    ctx.moveTo(sendX, sendY + 8);
    ctx.lineTo(sendX, sendY - 8);
    ctx.moveTo(sendX - 6.5, sendY - 1.5);
    ctx.lineTo(sendX, sendY - 8);
    ctx.lineTo(sendX + 6.5, sendY - 1.5);
    ctx.stroke();
  }

  // Dynamic island
  ctx.fillStyle = "#000000";
  drawRoundedRect(ctx, sx + sw / 2 - 62, sy + 12, 124, 34, 17);
  ctx.fill();
  ctx.restore();
}

function drawPhoneDevice(ctx, L, g, env, z) {
  const { px, py } = L;
  drawSoftShadow(ctx, px, py, PHONE.w, PHONE.h, PHONE.r, 1.4);
  ctx.fillStyle = "#3A3A3C";
  drawRoundedRect(ctx, px - 4, py + 150, 8, 70, 3);
  ctx.fill();
  drawRoundedRect(ctx, px - 4, py + 240, 8, 70, 3);
  ctx.fill();
  drawRoundedRect(ctx, px + PHONE.w - 4, py + 200, 8, 110, 3);
  ctx.fill();
  const frame = ctx.createLinearGradient(px, py, px + PHONE.w, py + PHONE.h);
  frame.addColorStop(0, "#2C2C2E");
  frame.addColorStop(0.5, "#1C1C1E");
  frame.addColorStop(1, "#2C2C2E");
  ctx.fillStyle = frame;
  drawRoundedRect(ctx, px, py, PHONE.w, PHONE.h, PHONE.r);
  ctx.fill();
  ctx.strokeStyle = "rgba(255, 255, 255, 0.18)";
  ctx.lineWidth = 3;
  ctx.stroke();
  drawPhoneScreen(ctx, L, g, env, z);
}

function drawPhone(ctx, L, g, env) {
  const { t, pal } = env;
  const a = L.flag ? phoneRevealStart(env.dur) : Infinity;
  const z = L.flag && L.target ? easeInOutQuad(ramp(t, a, 0.6)) : 0;
  const intro = easeOutCubic(ramp(t, 0, 0.5));
  const floatY = Math.sin(t * 1.15 + (env.seed % 17)) * 4 * (1 - z) + (1 - intro) * 26;
  const scale = 1 + 0.55 * z;
  const T = L.target;
  const tcx = T ? T.x + T.w / 2 : L.cx;
  const tcy = T ? T.y + T.h / 2 : L.py + PHONE.h / 2;

  ctx.save();
  ctx.globalAlpha *= lerp(0.7, 1, intro);
  if (T && z > 0) {
    ctx.translate(tcx, tcy);
    ctx.scale(scale, scale);
    ctx.translate(-tcx, -tcy);
  }
  ctx.translate(0, floatY);
  drawPhoneDevice(ctx, L, g, env, z);

  const { sx, sy, sw, sh } = L;
  if (L.flag && t < a + 0.2) {
    // "Pause" scan: a soft line sweeps the screen while the viewer hunts for the red flag.
    const fade = 1 - ramp(t, a - 0.1, 0.3);
    ctx.save();
    drawRoundedRect(ctx, sx, sy, sw, sh, PHONE.r - 14);
    ctx.clip();
    const yy = sy + posMod(t * 380, sh + 120) - 60;
    const sg = ctx.createLinearGradient(0, yy - 60, 0, yy + 8);
    sg.addColorStop(0, rgba(pal.secondary, 0));
    sg.addColorStop(1, rgba(pal.secondary, 0.22 * fade));
    ctx.fillStyle = sg;
    ctx.fillRect(sx, yy - 60, sw, 68);
    ctx.fillStyle = rgba(pal.secondary, 0.55 * fade);
    ctx.fillRect(sx, yy + 6, sw, 2.5);
    ctx.restore();
  }
  if (T && z > 0) {
    // Dim everything except the red flag, then draw a glowing red box around it.
    ctx.save();
    drawRoundedRect(ctx, sx, sy, sw, sh, PHONE.r - 14);
    ctx.clip();
    const pad = 9;
    ctx.fillStyle = `rgba(0, 0, 0, ${(0.5 * z).toFixed(3)})`;
    ctx.beginPath();
    ctx.rect(sx, sy, sw, sh);
    drawRoundedRect(ctx, T.x - pad, T.y - pad, T.w + pad * 2, T.h + pad * 2, 10);
    ctx.fill("evenodd");
    ctx.restore();
    const pulse = 0.5 + 0.5 * Math.sin((t - a) * 6);
    drawGlow(ctx, tcx, tcy, Math.max(T.w, T.h) * 0.9 + 40, pal.danger, (0.18 + 0.12 * pulse) * z);
    const draw = easeOutCubic(ramp(t, a + 0.15, 0.5));
    // Red-flag callout (reference A): glowing red brackets drawn directly onto the flagged element.
    drawRedFlagCallout(ctx, T, draw, a, t, pal.danger, {
      pad,
      lineWidth: 5 / scale,
      arrow: !L.hasSide,
      anchorLeft: L.arrowAnchorX,
    });
  }
  ctx.restore();

  if (!L.hasSide) return;
  drawPhoneSide(ctx, L, g, env, { a, z, tcx, tcy, scale });
}

/**
 * Red-flag callout: glowing red [ ] brackets around the exact flagged element (URL, sender ID,
 * amount or OTP warning) plus a bobbing red arrow pointing at it from the left.
 * `T` = target rect in the current coordinate space, `k` = reveal progress 0..1.
 */
function drawRedFlagCallout(ctx, T, k, t0, t, color, opts = {}) {
  if (!T || !(k > 0)) return;
  const pad = Number.isFinite(opts.pad) ? opts.pad : 8;
  const lw = Number.isFinite(opts.lineWidth) ? opts.lineWidth : 5;
  const x = T.x - pad;
  const y = T.y - pad;
  const w = T.w + pad * 2;
  const h = T.h + pad * 2;
  const arm = Math.min(16, w * 0.22);
  const pulse = 0.5 + 0.5 * Math.sin((t - t0) * 6);
  ctx.save();
  ctx.globalAlpha *= clamp(k, 0, 1);
  ctx.setLineDash([]);
  ctx.strokeStyle = rgba(color, 1);
  ctx.fillStyle = rgba(color, 1);
  ctx.lineWidth = lw;
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.shadowColor = rgba(color, 0.85);
  ctx.shadowBlur = 8 + 8 * pulse;
  const grow = 0.55 + 0.45 * clamp(k, 0, 1);
  const hh = h * grow;
  const y0 = y + (h - hh) / 2;
  ctx.beginPath();
  ctx.moveTo(x + arm, y0);
  ctx.lineTo(x, y0);
  ctx.lineTo(x, y0 + hh);
  ctx.lineTo(x + arm, y0 + hh);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(x + w - arm, y0);
  ctx.lineTo(x + w, y0);
  ctx.lineTo(x + w, y0 + hh);
  ctx.lineTo(x + w - arm, y0 + hh);
  ctx.stroke();
  if (opts.arrow !== false) {
    // The bob only ever pulls the arrow AWAY from the flagged text (never over it).
    const bob = (Math.sin((t - t0) * 5.5) - 1) * 4;
    const len = Number.isFinite(opts.arrowLen) ? opts.arrowLen : 58;
    const head = Number.isFinite(opts.arrowHead) ? opts.arrowHead : 22;
    const shaft = Number.isFinite(opts.arrowShaft) ? opts.arrowShaft : 6.5;
    const anchored = Number.isFinite(opts.anchorLeft) ? Math.min(x - 9, opts.anchorLeft - 4) : x - 9;
    const tipX = anchored + bob - (1 - clamp(k, 0, 1)) * 26;
    const cy = y + h / 2;
    ctx.beginPath();
    ctx.moveTo(tipX, cy);
    ctx.lineTo(tipX - head, cy - head * 0.64);
    ctx.lineTo(tipX - head, cy - shaft);
    ctx.lineTo(tipX - len, cy - shaft);
    ctx.lineTo(tipX - len, cy + shaft);
    ctx.lineTo(tipX - head, cy + shaft);
    ctx.lineTo(tipX - head, cy + head * 0.64);
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Reusable HUD-layer phone component (brand `phone_ui`): the SAME readable phone as the 16:9
// `phone` graphic, drawn OVER the 3D scene in two presentation modes for 9:16 and 16:9:
//   Mode 1 "pip":      host + floating phone, locked to the upper-right safe zone (never clipped by
//                      the right edge, never behind the character).
//   Mode 2 "takeover": full-focus phone (~72% width on 9:16, ~40% on 16:9) over a dimmed scene.
// ---------------------------------------------------------------------------

export const PHONE_OVERLAY_LAYOUT = Object.freeze({
  portrait: Object.freeze({
    safeBox: Object.freeze({ x: Object.freeze([0.06, 0.94]), y: Object.freeze([0.12, 0.82]) }),
    pip: Object.freeze({ width: 0.32, centerX: 0.725, centerY: 0.335 }),
    takeover: Object.freeze({ width: 0.72, top: 0.165, visibleBottom: 0.72 }),
    actorAnchorX: 0.31,
  }),
  landscape: Object.freeze({
    safeBox: Object.freeze({ x: Object.freeze([0.04, 0.96]), y: Object.freeze([0.08, 0.92]) }),
    pip: Object.freeze({ height: 0.72, centerX: 0.76, centerY: 0.53 }),
    takeover: Object.freeze({ width: 0.4, top: 0.11, visibleBottom: 0.9 }),
    actorAnchorX: 0.36,
  }),
});
// Red-flag arrow tail overhang left of the bezel, as a fraction of the phone width (per mode)
const PHONE_ARROW_OVERHANG = Object.freeze({ pip: 0.15, takeover: 0.07 });

function phoneUiToGraphic(spec) {
  const s = spec && typeof spec === "object" ? spec : {};
  return {
    type: "phone",
    phone_template: PHONE_TEMPLATE_ALIASES[s.template] || s.template || s.phone_template || "sms",
    sender: s.sender,
    body: s.body,
    url: s.url,
    amount: s.amount,
    stamp: s.stamp,
    items: s.items,
    highlight: s.highlight,
    flag: s.flag,
    __overlay: true,
  };
}

/** Pixel box of the phone for a mode: {x, y, w, h, clipBottom|null, mode}. */
export function phoneOverlayBox(width, height, mode) {
  const W = Math.max(1, Number(width) || DESIGN_WIDTH);
  const H = Math.max(1, Number(height) || DESIGN_HEIGHT);
  const cfg = PHONE_OVERLAY_LAYOUT[H >= W ? "portrait" : "landscape"];
  const aspect = PHONE.h / PHONE.w;
  if (mode === "takeover") {
    const w = cfg.takeover.width * W;
    return { x: (W - w) / 2, y: cfg.takeover.top * H, w, h: w * aspect, clipBottom: cfg.takeover.visibleBottom * H, mode: "takeover" };
  }
  const w = cfg.pip.width ? cfg.pip.width * W : (cfg.pip.height * H) / aspect;
  const h = w * aspect;
  return { x: cfg.pip.centerX * W - w / 2, y: cfg.pip.centerY * H - h / 2, w, h, clipBottom: null, mode: "pip" };
}

/** Visible bounding box (frame fractions, incl. the red-flag arrow) + safe-zone verdict. */
export function phoneOverlayBounds(width, height, mode) {
  const W = Math.max(1, Number(width) || DESIGN_WIDTH);
  const H = Math.max(1, Number(height) || DESIGN_HEIGHT);
  const box = phoneOverlayBox(W, H, mode);
  const safe = PHONE_OVERLAY_LAYOUT[H >= W ? "portrait" : "landscape"].safeBox;
  const bottom = box.clipBottom === null ? box.y + box.h : Math.min(box.clipBottom, box.y + box.h);
  const b = {
    mode: box.mode,
    x0: (box.x - PHONE_ARROW_OVERHANG[box.mode] * box.w) / W,
    y0: box.y / H,
    x1: (box.x + box.w) / W,
    y1: bottom / H,
  };
  b.insideSafeZone = b.x0 >= safe.x[0] - 1e-6 && b.x1 <= safe.x[1] + 1e-6 && b.y0 >= safe.y[0] - 1e-6 && b.y1 <= safe.y[1] + 1e-6;
  return b;
}

let overlayLayoutCache = new WeakMap();

function getOverlayLayout(ctx, spec, env) {
  const hit = overlayLayoutCache.get(spec);
  if (hit) return hit;
  const g = phoneUiToGraphic(spec);
  const prevFont = ctx.font;
  const L = layoutPhone(ctx, g, env);
  ctx.font = prevFont;
  const entry = { g, L };
  overlayLayoutCache.set(spec, entry);
  return entry;
}

/**
 * Layout pre-pass + build-time assertions for every `phone_ui` shot (run during initScene):
 * text must fit and be non-empty, and the phone box must stay inside the safe zone.
 * Returns [{shot_id, mode, template, flag, x0, y0, x1, y1, insideSafeZone}].
 */
export function prepassPhoneOverlays(ctx, width, height, storyboard, brand = null) {
  overlayLayoutCache = new WeakMap();
  const shots = storyboard && Array.isArray(storyboard.shots) ? storyboard.shots : [];
  const report = [];
  ctx.save();
  for (const shot of shots) {
    if (!shot || typeof shot !== "object" || !shot.phone_ui || typeof shot.phone_ui !== "object") continue;
    const dur = Number(shot.actual_duration_sec ?? shot.duration_sec) || 3;
    const env = buildEnv(shot, storyboard, brand, 0, dur, 0);
    const { L } = getOverlayLayout(ctx, shot.phone_ui, env);
    const mode = shot.phone_ui.mode === "takeover" ? "takeover" : "pip";
    const bounds = phoneOverlayBounds(width, height, mode);
    const text = [shot.phone_ui.sender, shot.phone_ui.body, shot.phone_ui.url].map(normalizeText).join("");
    if (text.length < 6) {
      registerOverflow(env.shotId, "phone_ui", "", "phone_ui has no readable message text (blank phone screens are not allowed)");
    }
    if (!bounds.insideSafeZone) {
      registerOverflow(
        env.shotId,
        "phone_ui",
        mode,
        `phone box x=${bounds.x0.toFixed(3)}..${bounds.x1.toFixed(3)} y=${bounds.y0.toFixed(3)}..${bounds.y1.toFixed(3)} leaves the safe zone`
      );
    }
    if (L.flag && !L.target) {
      registerOverflow(env.shotId, "phone_ui", String(L.flag), `red flag '${L.flag}' has no visible target on the phone screen`);
    }
    report.push({ shot_id: env.shotId, template: L.tpl, flag: L.flag, ...bounds });
  }
  ctx.restore();
  return report;
}

/**
 * Paint one frame of the HUD-layer phone. ctxState = {localT, duration, globalT, brand, storyboard, shot}.
 * Returns the visible bounds (frame fractions) so the stage can assert the safe zone at render time.
 */
export function drawPhoneOverlay(ctx, width, height, spec, ctxState = {}) {
  const W = Math.max(1, Number(width) || DESIGN_WIDTH);
  const H = Math.max(1, Number(height) || DESIGN_HEIGHT);
  const st = ctxState && typeof ctxState === "object" ? ctxState : {};
  const env = buildEnv(st.shot, st.storyboard, st.brand, st.localT, st.duration, st.globalT);
  const { g, L } = getOverlayLayout(ctx, spec, env);
  const mode = spec && spec.mode === "takeover" ? "takeover" : "pip";
  const box = phoneOverlayBox(W, H, mode);
  const k = box.w / PHONE.w;
  const t = env.t;
  // A phone that carries over from the previous shot (same message) stays put: no second slide-in.
  const intro = st.continued ? 1 : easeOutCubic(ramp(t, 0, 0.35));
  // The flagged shot IS the narration call-out, so the red flag lands early in the shot.
  const a = L.flag && L.target ? clamp(env.dur * 0.3, 0.45, 1.2) : Infinity;
  const z = L.flag && L.target ? easeInOutQuad(ramp(t, a, 0.45)) : 0;
  const dim = mode === "takeover" ? 0.82 * intro : 0;

  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = "source-over";
  ctx.setLineDash([]);
  if (dim > 0) {
    ctx.fillStyle = `rgba(6, 8, 13, ${dim.toFixed(3)})`;
    ctx.fillRect(0, 0, W, H);
  }

  ctx.save();
  if (box.clipBottom !== null) {
    ctx.beginPath();
    ctx.rect(0, 0, W, box.clipBottom);
    ctx.clip();
  }
  const floatY = mode === "pip" ? Math.sin(env.bgT * 1.6) * 3 * k : 0;
  const slide = (1 - intro) * 46 * k;
  ctx.globalAlpha = lerp(0.2, 1, intro);
  ctx.translate(box.x - L.px * k + (mode === "pip" ? slide : 0), box.y - L.py * k + floatY + (mode === "pip" ? 0 : slide));
  ctx.scale(k, k);
  drawPhoneDevice(ctx, L, g, env, z);
  if (L.target && z > 0) {
    const T = L.target;
    const pad = 8;
    ctx.save();
    drawRoundedRect(ctx, L.sx, L.sy, L.sw, L.sh, PHONE.r - 14);
    ctx.clip();
    ctx.fillStyle = `rgba(0, 0, 0, ${(0.26 * z).toFixed(3)})`;
    ctx.beginPath();
    ctx.rect(L.sx, L.sy, L.sw, L.sh);
    drawRoundedRect(ctx, T.x - pad, T.y - pad, T.w + pad * 2, T.h + pad * 2, 8);
    ctx.fill("evenodd");
    ctx.restore();
    drawRedFlagCallout(
      ctx,
      T,
      z,
      a,
      t,
      env.pal.danger,
      mode === "pip"
        ? { pad, lineWidth: 6.5, arrowLen: 84, arrowHead: 30, arrowShaft: 10, anchorLeft: L.arrowAnchorX }
        : { pad, lineWidth: 5, arrowLen: 46, arrowHead: 22, arrowShaft: 6.5, anchorLeft: L.arrowAnchorX }
    );
  }
  ctx.restore();

  if (box.clipBottom !== null && dim > 0) {
    // The zoomed phone melts into the dimmed scene above the caption band (never a hard cut).
    const fadeH = 0.055 * H;
    const fx = box.x - 2;
    const fw = box.w + 4;
    const fy = box.clipBottom - fadeH;
    const grad = ctx.createLinearGradient(0, fy, 0, box.clipBottom);
    grad.addColorStop(0, "rgba(0, 0, 0, 0)");
    grad.addColorStop(1, "rgba(0, 0, 0, 1)");
    ctx.globalCompositeOperation = "destination-out";
    ctx.fillStyle = grad;
    ctx.fillRect(fx, fy, fw, fadeH);
    ctx.globalCompositeOperation = "destination-over";
    ctx.fillStyle = `rgba(6, 8, 13, ${dim.toFixed(3)})`;
    ctx.fillRect(fx, fy, fw, fadeH);
    ctx.globalCompositeOperation = "source-over";
  }
  ctx.restore();
  return { ...phoneOverlayBounds(W, H, mode), template: L.tpl, flag: L.flag };
}

function drawPhoneSide(ctx, L, g, env, rv) {
  const { t, pal } = env;
  const x = L.side.x;
  const w = L.side.w;
  const se = easeOutCubic(ramp(t, 0.1, 0.5));
  ctx.save();
  ctx.globalAlpha *= lerp(0.6, 1, se);
  const safe = L.tpl === "report_spam";
  const accent = L.flag ? pal.danger : safe ? pal.safe : pal.secondary;
  if (!L.flag) {
    let y = 330;
    drawPill(ctx, L.sideLabel, x, y, { bg: rgba(accent, 0.16), stroke: rgba(accent, 0.75), fg: "#FFFFFF", padX: 22 });
    y += Math.round(L.sideLabel.fontSize * 1.85) + 30;
    if (L.caption) {
      drawTextLayout(ctx, L.caption, x, y, { color: pal.text, lineReveal: (i) => revealLine(t, 0.2 + i * 0.1) });
    }
    ctx.restore();
    return;
  }
  const revealed = t >= rv.a;
  if (!revealed || rv.z < 0.35) {
    // Pre-reveal: PAUSE pill, the question and a countdown bar.
    const y0 = 360;
    const ph = Math.round(L.sideLabel.fontSize * 1.9);
    const pulse = 0.6 + 0.4 * Math.sin(t * 7);
    ctx.fillStyle = rgba(pal.primary, 0.16);
    const pillW = L.sideLabel.width + 92;
    drawRoundedRect(ctx, x, y0, pillW, ph, ph / 2);
    ctx.fill();
    ctx.strokeStyle = rgba(pal.primary, 0.85);
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.fillStyle = rgba(pal.primary, pulse);
    ctx.fillRect(x + 24, y0 + ph * 0.28, 7, ph * 0.44);
    ctx.fillRect(x + 37, y0 + ph * 0.28, 7, ph * 0.44);
    drawTextLayout(ctx, L.sideLabel, x + 62, y0 + (ph - L.sideLabel.height) / 2, { color: "#FFFFFF" });
    const qy = y0 + ph + 34;
    drawTextLayout(ctx, L.question, x, qy, { color: pal.text });
    const by = qy + L.question.height + 36;
    const prog = clamp(t / Math.max(rv.a, 0.1), 0, 1);
    ctx.fillStyle = "rgba(255, 255, 255, 0.10)";
    drawRoundedRect(ctx, x, by, w - 60, 10, 5);
    ctx.fill();
    ctx.fillStyle = rgba(pal.primary, 0.95);
    drawRoundedRect(ctx, x, by, (w - 60) * prog, 10, 5);
    ctx.fill();
  }
  if (revealed && rv.z > 0) {
    // Post-reveal: red callout card + arrow pointing at the boxed red flag on the phone.
    const k = clamp((rv.z - 0.2) / 0.8, 0, 1);
    ctx.save();
    ctx.globalAlpha *= k;
    const pillL = fitText(ctx, "RED FLAG", { maxWidth: 300, maxFont: 24, minFont: 20, weight: 800, maxLines: 1, lineHeight: 1.0, report: false });
    const padIn = 40;
    let h = padIn + Math.round(pillL.fontSize * 1.85) + 22 + L.callout.height + padIn;
    if (L.caption) h += 22 + L.caption.height;
    const cy = clamp(rv.tcy - h / 2, 170, 980 - h);
    drawGlassPanel(ctx, x, cy, w - 40, h, 22, pal, pal.danger, { edgeAlpha: 0.85 });
    ctx.fillStyle = pal.danger;
    drawRoundedRect(ctx, x + 24, cy, w - 88, 5, 2.5);
    ctx.fill();
    let yy = cy + padIn;
    drawPill(ctx, pillL, x + padIn, yy, { bg: rgba(pal.danger, 0.95), fg: "#FFFFFF", padX: 20, dot: true, dotColor: "#FFFFFF" });
    yy += Math.round(pillL.fontSize * 1.85) + 22;
    drawTextLayout(ctx, L.callout, x + padIn, yy, { color: "#FFFFFF" });
    yy += L.callout.height;
    if (L.caption) {
      yy += 22;
      drawTextLayout(ctx, L.caption, x + padIn, yy, { color: pal.muted });
    }
    // Arrow from the card to the highlighted element.
    const T = L.target;
    const tipX = rv.tcx + (T.w * rv.scale) / 2 + 22;
    const tipY = rv.tcy;
    const fromX = x - 8;
    const fromY = clamp(tipY, cy + 30, cy + h - 30);
    if (fromX - tipX > 30) {
      const ap = easeOutCubic(ramp(t, rv.a + 0.35, 0.4));
      const ex = lerp(fromX, tipX, ap);
      const ey = lerp(fromY, tipY, ap);
      ctx.strokeStyle = rgba(pal.danger, 1);
      ctx.lineWidth = 6;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(fromX, fromY);
      ctx.lineTo(ex, ey);
      ctx.stroke();
      const ang = Math.atan2(ey - fromY, ex - fromX);
      ctx.fillStyle = rgba(pal.danger, 1);
      ctx.beginPath();
      ctx.moveTo(ex + Math.cos(ang) * 6, ey + Math.sin(ang) * 6);
      ctx.lineTo(ex - Math.cos(ang - 0.5) * 26, ey - Math.sin(ang - 0.5) * 26);
      ctx.lineTo(ex - Math.cos(ang + 0.5) * 26, ey - Math.sin(ang + 0.5) * 26);
      ctx.closePath();
      ctx.fill();
    }
    ctx.restore();
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template: generic (fallback for unknown types or empty item lists)
// ---------------------------------------------------------------------------

function layoutGeneric(ctx, g, env) {
  const fit = makeFitter(ctx, env.shotId);
  const w = 1400;
  const kicker = hasText(g.kicker)
    ? fit(upper(g.kicker), "kicker", { maxWidth: 1000, maxFont: 28, minFont: 20, weight: 800, maxLines: 1, lineHeight: 1.1 })
    : null;
  const title = hasText(g.title)
    ? fit(g.title, "title", { maxWidth: w, maxFont: 60, minFont: 40, weight: 800, maxLines: 3, lineHeight: 1.12 })
    : null;
  const body = hasText(g.body)
    ? fit(g.body, "body", { maxWidth: w, maxFont: 36, minFont: 26, weight: 700, maxLines: 5, lineHeight: 1.3 })
    : null;
  const source = hasText(g.source)
    ? fit(`Source: ${normalizeText(g.source)}`, "source", {
        maxWidth: w,
        maxFont: 24,
        minFont: 20,
        weight: 700,
        maxLines: 2,
        lineHeight: 1.25,
      })
    : null;
  const kickerH = kicker ? Math.round(kicker.fontSize * 1.85) : 0;
  const padY = 56;
  let inner = 0;
  if (kicker) inner += kickerH + 28;
  if (title) inner += title.height + 24;
  if (body) inner += body.height + 24;
  if (source) inner += source.height + 24;
  inner = Math.max(inner - 24, 120);
  const panelW = w + 120;
  const panelH = inner + padY * 2;
  const panelX = (DESIGN_WIDTH - panelW) / 2;
  const panelY = clamp(CONTENT_MID - panelH / 2, CONTENT_TOP, CONTENT_BOTTOM - panelH);
  return { kicker, kickerH, title, body, source, panelX, panelY, panelW, panelH, padY };
}

function drawGeneric(ctx, L, g, env) {
  const { t, pal } = env;
  const accent = accentColor(pal, g.accent, pal.secondary);
  const m = panelMotion(t, env.dur, env.seed, {});
  ctx.save();
  applyMotion(ctx, m, DESIGN_WIDTH / 2, L.panelY + L.panelH / 2);
  drawGlassPanel(ctx, L.panelX, L.panelY, L.panelW, L.panelH, 22, pal, accent);
  ctx.fillStyle = accent;
  drawRoundedRect(ctx, L.panelX + 28, L.panelY, L.panelW - 56, 5, 2.5);
  ctx.fill();
  const x = L.panelX + 60;
  let y = L.panelY + L.padY;
  if (L.kicker) {
    drawPill(ctx, L.kicker, x, y, {
      bg: rgba(accent, 0.16),
      stroke: rgba(accent, 0.7),
      fg: "#FFFFFF",
      height: L.kickerH,
      padX: 22,
    });
    y += L.kickerH + 28;
  }
  if (L.title) {
    drawTextLayout(ctx, L.title, x, y, { color: pal.text, lineReveal: (i) => revealLine(t, 0.05 + i * 0.08) });
    y += L.title.height + 24;
  }
  if (L.body) {
    drawTextLayout(ctx, L.body, x, y, { color: pal.muted, lineReveal: (i) => revealLine(t, 0.25 + i * 0.06) });
    y += L.body.height + 24;
  }
  if (L.source) {
    drawTextLayout(ctx, L.source, x, y, { color: rgba(pal.muted, 0.85) });
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Template registry, layout cache and public entry points
// ---------------------------------------------------------------------------

const TEMPLATES = {
  headline: { layout: layoutHeadline, draw: drawHeadline },
  stat: { layout: layoutStat, draw: drawStat },
  quote: { layout: layoutQuote, draw: drawQuote },
  case_file: { layout: layoutCaseFile, draw: drawCaseFile },
  flow: { layout: layoutFlow, draw: drawFlow },
  timeline: { layout: layoutTimeline, draw: drawTimeline },
  checklist: { layout: layoutChecklist, draw: drawChecklist },
  title_card: { layout: layoutTitleCard, draw: drawTitleCard },
  end_screen: { layout: layoutEndScreen, draw: drawEndScreen },
  phone: { layout: layoutPhone, draw: drawPhone },
  generic: { layout: layoutGeneric, draw: drawGeneric },
};

const ITEM_TEMPLATES = new Set(["flow", "timeline", "checklist", "case_file"]);
const FALLBACK_GRAPHIC = Object.freeze({ type: "generic" });

function resolveTemplateKey(g) {
  const type = String(g.type || "").toLowerCase();
  if (ITEM_TEMPLATES.has(type)) return asList(g.items).length > 0 ? type : "generic";
  return Object.prototype.hasOwnProperty.call(TEMPLATES, type) ? type : "generic";
}

let layoutCache = new WeakMap();

function getGraphicLayout(ctx, g, env) {
  const hit = layoutCache.get(g);
  if (hit) return hit;
  const key = resolveTemplateKey(g);
  const prevFont = ctx.font;
  const layout = TEMPLATES[key].layout(ctx, g, env);
  ctx.font = prevFont;
  const entry = { key, layout };
  layoutCache.set(g, entry);
  return entry;
}

function buildEnv(shot, storyboard, brand, localT, duration, globalT) {
  const sb = storyboard && typeof storyboard === "object" ? storyboard : {};
  const sh = shot && typeof shot === "object" ? shot : {};
  const shotId = sh.shot_id === undefined ? null : sh.shot_id;
  const episode = String(sb.episode_id || "trapblock");
  const seed = hashString(`${episode}|${String(shotId)}`);
  const bgSeed = hashString(`${episode}|backdrop`);
  const offset = Number(sb.global_offset_sec);
  const gt = Math.max(0, Number(globalT) || 0);
  return {
    t: Math.max(0, Number(localT) || 0),
    dur: Math.max(0.1, Number(duration) || 4),
    bgT: (Number.isFinite(offset) ? Math.max(0, offset) : 0) + gt,
    bgSeed,
    bgPhase: (bgSeed % 1000) / 159.15,
    seed,
    shotId,
    pal: resolvePalette(brand),
    brand: brand && typeof brand === "object" ? brand : null,
    storyboard: sb,
    shot: sh,
  };
}

function backdropFor(key, g, env) {
  const pal = env.pal;
  switch (key) {
    case "title_card": {
      const kind = normalizeKind(g.chapter_kind || env.storyboard.chapter_kind, g.threat_to);
      const c = kind === "trap" ? pal.danger : kind === "defense" ? pal.safe : pal.secondary;
      return { accent: c, accent2: pal.secondary, glow: 0.24 };
    }
    case "end_screen":
      return { accent: pal.danger, accent2: pal.secondary, glow: 0.2 };
    case "stat":
      return { accent: accentColor(pal, g.accent, pal.danger), accent2: pal.secondary, glow: 0.2 };
    case "checklist":
      return { accent: accentColor(pal, g.accent, pal.safe), accent2: pal.secondary, glow: 0.18 };
    case "flow":
      return {
        accent: Number.isInteger(g.attacker_index) ? pal.danger : accentColor(pal, g.accent, pal.secondary),
        accent2: pal.secondary,
        glow: 0.18,
      };
    case "headline":
      return { accent: pal.secondary, accent2: pal.danger, glow: 0.18 };
    case "phone":
      return {
        accent: g.phone_template === "report_spam" ? pal.safe : hasText(g.flag) ? pal.danger : pal.secondary,
        accent2: pal.secondary,
        glow: 0.16,
      };
    default:
      return { accent: accentColor(pal, g.accent, pal.secondary), accent2: pal.secondary, glow: 0.18 };
  }
}

/**
 * Layout pre-pass over every graphic shot (at its final animation state) so text overflow is
 * detected during initScene, BEFORE any frame is rendered. Layout is resolution independent
 * (1920x1080 design space); width/height are accepted for API symmetry.
 * Returns {graphicShots, overflow}.
 */
export function layoutStoryboardGraphics(ctx, width, height, storyboard, brand = null) {
  layoutCache = new WeakMap();
  fitCache.clear();
  particleCache.clear();
  const shots = storyboard && Array.isArray(storyboard.shots) ? storyboard.shots : [];
  let graphicShots = 0;
  ctx.save();
  for (const shot of shots) {
    if (!shot || typeof shot !== "object" || !shot.graphic || typeof shot.graphic !== "object") continue;
    const dur = Number(shot.actual_duration_sec ?? shot.duration_sec) || 4;
    getGraphicLayout(ctx, shot.graphic, buildEnv(shot, storyboard, brand, 0, dur, 0));
    graphicShots += 1;
  }
  ctx.restore();
  return { graphicShots, overflow: getOverflowReport(), width, height };
}

/**
 * Paint one frame of a 2D documentary graphic: FULL-FRAME OPAQUE animated backdrop first, then
 * the template. ctxState = {localT, duration, globalT, brand, storyboard, shot}.
 */
export function renderGraphic(ctx, width, height, graphic, ctxState = {}) {
  const W = Math.max(1, Number(width) || DESIGN_WIDTH);
  const H = Math.max(1, Number(height) || DESIGN_HEIGHT);
  const g = graphic && typeof graphic === "object" ? graphic : FALLBACK_GRAPHIC;
  const st = ctxState && typeof ctxState === "object" ? ctxState : {};
  const env = buildEnv(st.shot, st.storyboard, st.brand, st.localT, st.duration, st.globalT);
  const s = Math.min(W / DESIGN_WIDTH, H / DESIGN_HEIGHT);
  const ox = (W - DESIGN_WIDTH * s) / 2;
  const oy = (H - DESIGN_HEIGHT * s) / 2;
  const view = { x0: -ox / s, y0: -oy / s, w: W / s, h: H / s };

  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = "source-over";
  ctx.setLineDash([]);
  ctx.fillStyle = env.pal.bg;
  ctx.fillRect(0, 0, W, H);
  ctx.translate(ox, oy);
  ctx.scale(s, s);
  const { key, layout } = getGraphicLayout(ctx, g, env);
  drawBackdrop(ctx, view, env, backdropFor(key, g, env));
  TEMPLATES[key].draw(ctx, layout, g, env);
  ctx.restore();
  return { template: key };
}
