/**
 * Shared low-poly / Roblox-inspired toon shading helpers, beveled block geometry,
 * deterministic PRNG, and safe easing curves.
 */

import * as THREE from "/vendor/three/three.module.js";

export const FONT_STACK =
  '"TrapBlockDisplay", "TrapBlockSymbols", "TrapBlockEmoji", sans-serif';

let cachedGradientMap = null;
const toonMaterialCache = new Map();

/**
 * Crisp 4-band toon gradient map (NearestFilter) for vibrant low-poly shading.
 */
export function getToonGradientMap() {
  if (cachedGradientMap) return cachedGradientMap;
  const bands = new Uint8Array([
    92, 92, 92, 255,
    158, 158, 158, 255,
    218, 218, 218, 255,
    255, 255, 255, 255,
  ]);
  const tex = new THREE.DataTexture(bands, 4, 1, THREE.RGBAFormat);
  tex.minFilter = THREE.NearestFilter;
  tex.magFilter = THREE.NearestFilter;
  tex.generateMipmaps = false;
  tex.needsUpdate = true;
  cachedGradientMap = tex;
  return tex;
}

/**
 * Return a vibrant MeshToonMaterial with optional emissive glow & opacity.
 */
export function makeToonMaterial(color, opts = {}) {
  const {
    emissive = 0x000000,
    emissiveIntensity = 0.0,
    transparent = false,
    opacity = 1.0,
    side = THREE.FrontSide,
    cacheable = true,
  } = opts;

  const hex = new THREE.Color(color).getHexString();
  const emHex = new THREE.Color(emissive).getHexString();
  const key = `${hex}|${emHex}|${emissiveIntensity}|${transparent}|${opacity}|${side}`;
  if (cacheable && toonMaterialCache.has(key)) {
    return toonMaterialCache.get(key);
  }

  const mat = new THREE.MeshToonMaterial({
    color,
    gradientMap: getToonGradientMap(),
    emissive,
    emissiveIntensity,
    transparent,
    opacity,
    side,
  });
  if (cacheable) {
    toonMaterialCache.set(key, mat);
  }
  return mat;
}

/**
 * Flat bright unlit emissive material for neon strips, lasers, and LED dots.
 */
export function makeGlowMaterial(color, opacity = 1.0) {
  return new THREE.MeshBasicMaterial({
    color,
    transparent: opacity < 1.0,
    opacity,
    toneMapped: false,
  });
}

/**
 * Create a low-poly beveled block centered at (0, 0, 0) using ExtrudeGeometry.
 * Gives Roblox-like chunky tactile bevels without heavy triangle counts.
 */
export function createBeveledBoxGeometry(width, height, depth, radius = 0.06, bevel = 0.03) {
  const r = Math.min(radius, width * 0.3, height * 0.3);
  const b = Math.min(bevel, depth * 0.25, r);
  const innerW = Math.max(width - b * 2, 0.01);
  const innerH = Math.max(height - b * 2, 0.01);
  const innerD = Math.max(depth - b * 2, 0.01);
  const hw = innerW / 2;
  const hh = innerH / 2;
  const cr = Math.min(r, hw * 0.85, hh * 0.85);

  const shape = new THREE.Shape();
  shape.moveTo(-hw + cr, -hh);
  shape.lineTo(hw - cr, -hh);
  shape.quadraticCurveTo(hw, -hh, hw, -hh + cr);
  shape.lineTo(hw, hh - cr);
  shape.quadraticCurveTo(hw, hh, hw - cr, hh);
  shape.lineTo(-hw + cr, hh);
  shape.quadraticCurveTo(-hw, hh, -hw, hh - cr);
  shape.lineTo(-hw, -hh + cr);
  shape.quadraticCurveTo(-hw, -hh, -hw + cr, -hh);

  const geom = new THREE.ExtrudeGeometry(shape, {
    depth: innerD,
    bevelEnabled: true,
    bevelSegments: 2,
    steps: 1,
    bevelSize: b,
    bevelThickness: b,
    curveSegments: 4,
  });
  geom.center();
  geom.computeVertexNormals();
  return geom;
}

/**
 * Helper to create a crisp outlined blocky mesh (toon body + subtle dark edge line).
 */
export function makeOutlinedBox(width, height, depth, color, opts = {}) {
  const {
    beveled = false,
    radius = 0.06,
    bevel = 0.025,
    outline = true,
    outlineColor = 0x0a0d16,
    outlineOpacity = 0.35,
    castShadow = true,
    receiveShadow = true,
    emissive = 0x000000,
    emissiveIntensity = 0.0,
  } = opts;

  const geom = beveled
    ? createBeveledBoxGeometry(width, height, depth, radius, bevel)
    : new THREE.BoxGeometry(width, height, depth);

  const mesh = new THREE.Mesh(
    geom,
    makeToonMaterial(color, { emissive, emissiveIntensity })
  );
  mesh.castShadow = castShadow;
  mesh.receiveShadow = receiveShadow;

  if (outline && !beveled) {
    const edges = new THREE.EdgesGeometry(geom, 35);
    const line = new THREE.LineSegments(
      edges,
      new THREE.LineBasicMaterial({
        color: outlineColor,
        transparent: true,
        opacity: outlineOpacity,
      })
    );
    mesh.add(line);
  }
  return mesh;
}

/**
 * Draw a rounded rectangle path on a 2D canvas context.
 */
export function drawRoundedRect(ctx, x, y, w, h, r) {
  const radius = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  ctx.lineTo(x + radius, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

/**
 * Deterministic Mulberry32 PRNG for reproducible layouts across frames & runs.
 */
export function createRng(seed) {
  let a = seed >>> 0;
  return function next() {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function clamp(val, min, max) {
  return Math.max(min, Math.min(max, val));
}

export function lerp(a, b, t) {
  return a + (b - a) * t;
}

export function easeOutCubic(t) {
  const u = clamp(t, 0, 1);
  return 1 - Math.pow(1 - u, 3);
}

export function easeOutBack(t) {
  const u = clamp(t, 0, 1);
  const c1 = 1.70158;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(u - 1, 3) + c1 * Math.pow(u - 1, 2);
}

export function easeInOutQuad(t) {
  const u = clamp(t, 0, 1);
  return u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;
}

/**
 * Create a checker/grid canvas texture for crisp low-poly floors or studio surfaces.
 */
export function makeGridFloorTexture(colorA, colorB, lineColor, cells = 8) {
  const size = 512;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  const step = size / cells;

  for (let gy = 0; gy < cells; gy++) {
    for (let gx = 0; gx < cells; gx++) {
      ctx.fillStyle = (gx + gy) % 2 === 0 ? colorA : colorB;
      ctx.fillRect(gx * step, gy * step, step, step);
    }
  }
  ctx.strokeStyle = lineColor;
  ctx.lineWidth = 3;
  for (let i = 0; i <= cells; i++) {
    const pos = i * step;
    ctx.beginPath();
    ctx.moveTo(pos, 0);
    ctx.lineTo(pos, size);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, pos);
    ctx.lineTo(size, pos);
    ctx.stroke();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(3, 3);
  return tex;
}

/**
 * Format dollar amount cleanly (e.g. 4500 -> "$4,500").
 */
export function formatCurrency(amount) {
  const rounded = Math.round(amount);
  const sign = rounded < 0 ? "-" : "";
  return `${sign}$${Math.abs(rounded).toLocaleString("en-US")}`;
}
