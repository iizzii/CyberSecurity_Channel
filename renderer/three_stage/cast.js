/**
 * TRAPBLOCK unified cast registry + colour grading (mirrors config/style_guide.json).
 *
 * Brand locks (see assets/style_guides/reference_a_* and reference_b_*):
 *   - HOST_WHITE_INVESTIGATOR: the ONE immutable narrator. White suit, white trousers, white shirt,
 *     crimson tie with a silver tie bar, crimson pocket square, short dark blocky hair, warm skin and
 *     thick dark CLEAR-lens glasses. Never seeded, never persona-swapped, never recoloured.
 *   - ATTACKER_POOL: exactly four matte-black + crimson-red attacker archetypes
 *     (phishing_ninja, sim_box_operator, otp_interceptor, syndicate_boss), auto-selected from the
 *     episode's threat category. Legacy scammer personas are mapped onto the pool; attackers never
 *     accept Director colour or accessory overrides (zero green accents).
 *   - Victims / authorities / bystanders stay seeded per episode (Shopper, Commuter, Student,
 *     Business Owner...) so every story still gets its own everyday cast.
 * Everything is derived from the storyboard so renders stay frame-deterministic.
 */

import * as THREE from "/vendor/three/three.module.js";
import { createRng } from "./materials.js";

/** Brand palette shared by sets, HUD and characters. */
export const STYLE_PALETTE = Object.freeze({
  studioCharcoal: "#0B0E14",
  electricCyan: "#00E5FF",
  crimsonRed: "#FF0033",
  hostWhite: "#F5F7FA",
  hostTieRed: "#D90429",
  attackerBlack: "#111318",
});

// Natural, stylized skin palette (no yellow toy-brick skin), light enough for dark face features.
const SKIN_TONES = ["#F9D7B5", "#F1C27D", "#E8B48A", "#E0AC69", "#D9A066", "#C68642", "#B07848", "#EBC29B"];
const HAIR_COLORS = ["#1F2937", "#3B2314", "#6B3E1E", "#A0522D", "#D6A75C", "#111827", "#7C2D12", "#4B5563"];
const GREY_HAIR = ["#D1D5DB", "#E5E7EB", "#9CA3AF", "#F3F4F6"];
const LEGACY_DEFAULT_ACCESSORY = {
  victim: "glasses",
  scammer: "hoodie",
  authority: "badge",
  bystander: "cap",
  host: "none",
};

/**
 * The ONE immutable channel host / narrator (style guide: HOST_WHITE_INVESTIGATOR).
 */
export const HOST_WHITE_INVESTIGATOR = Object.freeze({
  id: "HOST_WHITE_INVESTIGATOR",
  persona: "host",
  locked: true,
  skinHex: "#E3A77B",
  hair: "investigator",
  hairHex: "#2A1D17",
  torsoHex: "#F5F7FA",
  stripeHex: "#F5F7FA",
  legHex: "#F5F7FA",
  shoeHex: "#DDE2EA",
  shirtHex: "#FFFFFF",
  tieHex: "#D90429",
  tieBarHex: "#C9CED6",
  pocketSquareHex: "#D90429",
  glassesFrameHex: "#15171C",
  accessory: "none",
  noStripe: true,
  faceStyle: "host",
  extras: Object.freeze(["white_suit", "red_tie", "tie_bar", "pocket_square", "clear_glasses"]),
  build: Object.freeze([1.03, 1.05]),
});

/** Backwards-compatible alias: every host reference resolves to the locked investigator. */
export const HOST_CHARACTER = HOST_WHITE_INVESTIGATOR;

/**
 * ATTACKER_POOL: four black & red archetypes. `keywords` are the threat-category patterns
 * (identical strings live in config/style_guide.json and src/director/style.py scores them the same way).
 */
export const ATTACKER_POOL = Object.freeze({
  phishing_ninja: Object.freeze({
    id: "PHISHING_NINJA",
    statusPill: "PHISHING ATTACK",
    skinHex: "#D9A066",
    hair: "buzz",
    hairHex: "#111318",
    torsoHex: "#111318",
    legHex: "#0C0D11",
    shoeHex: "#111318",
    accentHex: "#FF0033",
    extras: Object.freeze(["black_hood", "balaclava_red_band"]),
    signature: "skull_laptop",
    build: Object.freeze([1.0, 1.0]),
    keywords: "\\b(phish\\w*|fake (link|site|page|login|app|ad)s?|credential\\w*|login page\\w*|password\\w*|spoof\\w*|lookalike\\w*|clone\\w*|malware|infostealer\\w*|qr codes?|emails?)\\b",
  }),
  sim_box_operator: Object.freeze({
    id: "SIM_BOX_OPERATOR",
    statusPill: "SIM BROADCAST",
    skinHex: "#E3B07E",
    hair: "short",
    hairHex: "#15161B",
    torsoHex: "#111318",
    legHex: "#0C0D11",
    shoeHex: "#111318",
    accentHex: "#FF0033",
    extras: Object.freeze(["tactical_vest", "red_brim_cap", "red_visor", "red_headset"]),
    signature: "comms",
    build: Object.freeze([1.04, 1.02]),
    keywords: "\\b(smish\\w*|sim[- ]?box\\w*|sim farms?|bulk (text|sms)\\w*|text blasts?|robotexts?|toll\\w*|e-?zpass|usps|postal|parcels?|packages?|redelivery|delivery (text|scam|notice)s?)\\b",
  }),
  otp_interceptor: Object.freeze({
    id: "OTP_INTERCEPTOR",
    statusPill: "AUTH BYPASSED",
    skinHex: "#D2996A",
    hair: "buzz",
    hairHex: "#111318",
    torsoHex: "#111318",
    legHex: "#0C0D11",
    shoeHex: "#111318",
    accentHex: "#FF0033",
    extras: Object.freeze(["red_stripe_beanie", "respirator", "red_piping"]),
    signature: "interceptor_device",
    build: Object.freeze([1.02, 1.02]),
    keywords: "\\b(otp|one[- ]time (code|passcode|password)s?|mfa|2fa|two[- ]factor|verification codes?|passcodes?|session (cookie|token|hijack)\\w*|cookies?|proxy|adversary[- ]in[- ]the[- ]middle|aitm|zero[- ]days?|exploit\\w*|bypass\\w*|sim[- ]swap\\w*)\\b",
  }),
  syndicate_boss: Object.freeze({
    id: "SYNDICATE_BOSS",
    statusPill: "DATA DRAIN",
    skinHex: "#E0AC7A",
    hair: "spiky",
    hairHex: "#15161B",
    torsoHex: "#111318",
    legHex: "#0C0D11",
    shoeHex: "#111318",
    accentHex: "#FF0033",
    extras: Object.freeze(["glow_visor", "neon_seams"]),
    signature: "arms_crossed",
    build: Object.freeze([1.06, 1.04]),
    keywords: "\\b(rings?|syndicate\\w*|gangs?|cartels?|organi[sz]ed|crime groups?|mobile wallets?|digital wallets?|apple pay|google (pay|wallet)|ransomware|breach\\w*|enterprise\\w*|corporate|launder\\w*|mules?|deepfake\\w*|pig[- ]butchering)\\b",
  }),
});

export const ATTACKER_POOL_IDS = Object.freeze(Object.keys(ATTACKER_POOL));
const ATTACKER_HEADLINE_WEIGHT = 3;
const ATTACKER_TIEBREAK_ORDER = Object.freeze(["otp_interceptor", "sim_box_operator", "syndicate_boss", "phishing_ninja"]);
const ATTACKER_DEFAULT = "phishing_ninja";

/** Legacy scammer personas -> ATTACKER_POOL archetype (old drafts keep rendering on-brand). */
export const LEGACY_SCAMMER_MAP = Object.freeze({
  hoodie_hacker: "phishing_ninja",
  fake_recruiter: "phishing_ninja",
  catfish: "phishing_ninja",
  fake_courier: "sim_box_operator",
  call_center: "sim_box_operator",
  fake_agent: "otp_interceptor",
  cyber_gang: "syndicate_boss",
  syndicate_operator: "syndicate_boss",
});

function countMatches(pattern, text) {
  if (!text) return 0;
  const found = text.match(new RegExp(pattern, "gi"));
  return found ? found.length : 0;
}

function textOf(value) {
  return typeof value === "string" ? value.trim() : "";
}

/**
 * Pick the attacker archetype for a storyboard from its threat category.
 * Priority: explicit pool persona > keyword score (headline weighted x3) > legacy persona map > default.
 */
export function selectAttackerArchetype(storyboard) {
  const sb = storyboard || {};
  const explicit = textOf(sb.scammer_persona);
  if (Object.prototype.hasOwnProperty.call(ATTACKER_POOL, explicit)) return explicit;
  const headParts = [textOf(sb.title), textOf(sb.chapter_label)];
  for (const key of ["tags", "entity_tags"]) {
    for (const t of Array.isArray(sb[key]) ? sb[key] : []) headParts.push(textOf(t));
  }
  const bodyParts = [textOf(sb.description)];
  for (const f of Array.isArray(sb.verified_facts) ? sb.verified_facts : []) bodyParts.push(textOf(f));
  for (const shot of Array.isArray(sb.shots) ? sb.shots : []) {
    if (!shot || typeof shot !== "object") continue;
    bodyParts.push(textOf(shot.narration_text), textOf(shot.hud_label), textOf(shot.beat_label));
  }
  const head = headParts.filter(Boolean).join(" ");
  const body = bodyParts.filter(Boolean).join(" ");
  const scores = {};
  let best = 0;
  for (const key of ATTACKER_POOL_IDS) {
    const pattern = ATTACKER_POOL[key].keywords;
    scores[key] = ATTACKER_HEADLINE_WEIGHT * countMatches(pattern, head) + countMatches(pattern, body);
    best = Math.max(best, scores[key]);
  }
  if (best > 0) {
    for (const key of ATTACKER_TIEBREAK_ORDER) {
      if (scores[key] === best) return key;
    }
  }
  return LEGACY_SCAMMER_MAP[explicit] || ATTACKER_DEFAULT;
}

function attackerLook(key) {
  const a = ATTACKER_POOL[key] || ATTACKER_POOL[ATTACKER_DEFAULT];
  return {
    persona: Object.prototype.hasOwnProperty.call(ATTACKER_POOL, key) ? key : ATTACKER_DEFAULT,
    archetypeId: a.id,
    statusPill: a.statusPill,
    locked: true,
    skinHex: a.skinHex,
    hair: a.hair,
    hairHex: a.hairHex,
    torsoHex: a.torsoHex,
    stripeHex: a.accentHex,
    accentHex: a.accentHex,
    legHex: a.legHex,
    shoeHex: a.shoeHex,
    accessory: "none",
    noStripe: true,
    signature: a.signature,
    extras: [...a.extras],
    build: [...a.build],
  };
}

/** Persona wardrobe definitions (victims / authorities). Arrays are picked from with the seeded RNG. */
const PERSONAS = {
  victim: {
    teen: {
      build: [0.93, 0.88],
      hair: ["spiky", "short", "bun", "long", "mohawk", "fringe"],
      torso: ["#22C55E", "#F97316", "#A855F7", "#EF4444", "#06B6D4", "#EC4899"],
      stripe: ["#FDE047", "#FFFFFF", "#22D3EE"],
      legs: ["#1E293B", "#1D4ED8", "#334155"],
      shoes: ["#F8FAFC", "#EF4444", "#22C55E"],
      accessory: ["cap", "headset", "none", "none"],
      extras: [["backpack"], [], ["backpack"]],
    },
    gamer: {
      build: [0.96, 0.92],
      hair: ["spiky", "fringe", "afro", "long", "short"],
      torso: ["#111827", "#1E1B4B", "#0F172A", "#3F3F46"],
      stripe: ["#22D3EE", "#A855F7", "#84CC16", "#F472B6"],
      legs: ["#1E293B", "#27272A"],
      shoes: ["#F8FAFC", "#A855F7"],
      accessory: ["headset", "headset", "cap"],
      extras: [[], ["backpack"]],
    },
    student: {
      build: [0.98, 0.95],
      hair: ["short", "long", "bun", "afro", "fringe"],
      torso: ["#0EA5E9", "#F59E0B", "#10B981", "#8B5CF6", "#F43F5E", "#64748B"],
      stripe: ["#FFFFFF", "#FDE047"],
      legs: ["#1D4ED8", "#334155", "#3F3F46"],
      shoes: ["#F8FAFC", "#F59E0B"],
      accessory: ["hoodie", "hoodie", "glasses"],
      extras: [["backpack"], ["backpack"], []],
    },
    homeowner: {
      build: [1.03, 1.0],
      hair: ["short", "long", "bun", "fringe", "buzz"],
      torso: ["#9A3412", "#166534", "#1E40AF", "#6B21A8", "#B45309", "#BE185D"],
      stripe: ["#FDE68A", "#F5F5F4"],
      legs: ["#1E3A8A", "#1D4ED8", "#334155"],
      shoes: ["#E2E8F0", "#78350F"],
      accessory: ["none", "glasses", "none"],
      extras: [[]],
    },
    commuter: {
      build: [1.0, 1.02],
      hair: ["short", "bun", "fringe", "buzz", "long"],
      torso: ["#E0F2FE", "#F1F5F9", "#DBEAFE", "#FEF9C3", "#E2E8F0"],
      stripe: ["#1E3A8A", "#0F766E"],
      legs: ["#A16207", "#78716C", "#1E293B"],
      shoes: ["#3F1D0B", "#0F172A"],
      accessory: ["none", "glasses", "headset"],
      extras: [["lanyard"], ["jacket"], ["backpack"]],
    },
    young_adult: {
      build: [1.0, 1.0],
      hair: ["short", "long", "bun", "afro", "fringe", "buzz"],
      torso: ["#2563EB", "#DC2626", "#059669", "#7C3AED", "#EA580C", "#0891B2", "#DB2777"],
      stripe: ["#38BDF8", "#FDE047", "#FFFFFF", "#F472B6"],
      legs: ["#1E293B", "#334155", "#78350F", "#1D4ED8"],
      shoes: ["#E2E8F0", "#0F172A", "#B91C1C"],
      accessory: ["none", "glasses", "cap", "none"],
      extras: [[], ["jacket"], []],
    },
    parent: {
      build: [1.04, 1.02],
      hair: ["short", "long", "bun", "buzz", "fringe"],
      torso: ["#0F766E", "#9F1239", "#1E40AF", "#A16207", "#4D7C0F"],
      stripe: ["#FDE68A", "#FFFFFF"],
      legs: ["#1E293B", "#44403C", "#1E3A8A"],
      shoes: ["#0F172A", "#E2E8F0"],
      accessory: ["none", "glasses", "none"],
      extras: [["jacket"], [], ["jacket"]],
    },
    office_worker: {
      build: [1.0, 1.02],
      hair: ["short", "bun", "long", "buzz", "fringe"],
      torso: ["#E2E8F0", "#BFDBFE", "#FEF3C7", "#FBCFE8", "#DCFCE7"],
      stripe: ["#1E3A8A", "#334155"],
      legs: ["#1E293B", "#111827", "#374151"],
      shoes: ["#0F172A", "#3F1D0B"],
      accessory: ["none", "glasses", "none"],
      extras: [["tie", "lanyard"], ["jacket", "lanyard"], ["tie"]],
    },
    shop_owner: {
      build: [1.06, 1.0],
      hair: ["short", "bun", "buzz", "bald", "long"],
      torso: ["#F8FAFC", "#FDE68A", "#BBF7D0", "#FECACA"],
      stripe: ["#B45309", "#15803D"],
      legs: ["#1E293B", "#44403C"],
      shoes: ["#0F172A"],
      accessory: ["none", "cap", "glasses"],
      extras: [["apron"]],
    },
    senior: {
      build: [1.03, 0.95],
      hair: ["grey_short", "bald", "grey_bun", "grey_short"],
      torso: ["#A16207", "#7C2D12", "#4D7C0F", "#9F1239", "#6B21A8", "#0E7490"],
      stripe: ["#FEF3C7", "#E7E5E4"],
      legs: ["#57534E", "#44403C", "#1E293B"],
      shoes: ["#3F1D0B", "#0F172A"],
      accessory: ["glasses", "glasses", "none"],
      extras: [["jacket"], []],
    },
  },
  authority: {
    police: {
      build: [1.04, 1.04],
      hair: ["short", "buzz", "bun"],
      torso: ["#1E3A8A", "#172554", "#1E293B"],
      stripe: ["#FACC15", "#E5E7EB"],
      legs: ["#172554", "#0F172A"],
      shoes: ["#020617"],
      accessory: ["badge"],
      extras: [[]],
    },
    federal_agent: {
      build: [1.04, 1.04],
      hair: ["short", "buzz", "bun", "fringe"],
      torso: ["#F8FAFC", "#E2E8F0"],
      stripe: ["#1E293B"],
      legs: ["#111827"],
      shoes: ["#020617"],
      accessory: ["none"],
      extras: [["jacket", "tie", "lanyard"], ["jacket", "tie", "sunglasses"]],
    },
    bank_fraud_team: {
      build: [1.0, 1.0],
      hair: ["short", "bun", "long", "fringe"],
      torso: ["#DBEAFE", "#F1F5F9", "#DCFCE7"],
      stripe: ["#1D4ED8", "#15803D"],
      legs: ["#1E293B", "#111827"],
      shoes: ["#0F172A"],
      accessory: ["headset", "none", "glasses"],
      extras: [["tie", "lanyard"], ["lanyard"], ["jacket", "lanyard"]],
    },
    it_security: {
      build: [1.0, 1.0],
      hair: ["short", "fringe", "afro", "bun", "spiky"],
      torso: ["#0F172A", "#1E293B", "#1E1B4B", "#0B2A3A"],
      stripe: ["#22D3EE", "#00E5FF", "#7DD3FC"],
      legs: ["#1E293B", "#18181B"],
      shoes: ["#F8FAFC", "#0F172A"],
      accessory: ["glasses", "headset", "none"],
      extras: [["lanyard"], ["lanyard", "jacket"]],
    },
    judge: {
      build: [1.04, 1.0],
      hair: ["grey_short", "grey_bun", "bald"],
      torso: ["#09090B"],
      stripe: ["#F8FAFC"],
      legs: ["#09090B"],
      shoes: ["#020617"],
      accessory: ["glasses", "none"],
      extras: [["robe"]],
    },
    consumer_advocate: {
      build: [1.0, 1.0],
      hair: ["short", "long", "bun", "fringe"],
      torso: ["#0E7490", "#7C3AED", "#BE123C", "#15803D"],
      stripe: ["#FDE68A", "#FFFFFF"],
      legs: ["#1E293B", "#111827"],
      shoes: ["#0F172A"],
      accessory: ["glasses", "none"],
      extras: [["jacket"], ["jacket", "lanyard"]],
    },
  },
};
PERSONAS.bystander = {
  neighbor: PERSONAS.victim.young_adult,
  worker: PERSONAS.victim.parent,
  kid: PERSONAS.victim.teen,
};

// Weighted fallback pools when the Director JSON doesn't name a persona.
// VICTIM_POOL (style guide): Shopper = homeowner, Commuter, Student, Business Owner = shop_owner.
const DEFAULT_POOLS = {
  victim: ["homeowner", "commuter", "student", "shop_owner", "senior", "parent", "office_worker", "young_adult"],
  authority: ["police", "federal_agent", "it_security", "bank_fraud_team"],
  bystander: ["neighbor", "worker", "kid"],
};

/**
 * Per-episode lighting grades (amount = how far light colours are pulled toward the tint).
 * Brand colour discipline: only charcoal / cyan / crimson families (no green or magenta grades).
 */
export const EPISODE_GRADES = [
  { name: "signature", tint: null, amount: 0 },
  { name: "cold_steel", tint: 0x7dd3fc, amount: 0.26 },
  { name: "crimson_alert", tint: 0xff3355, amount: 0.2 },
  { name: "slate_night", tint: 0x8aa0c8, amount: 0.22 },
  { name: "cyan_grid", tint: 0x00e5ff, amount: 0.16 },
];

export function hashString(text) {
  // FNV-1a 32-bit (stable across Node/Chromium; no Math.random anywhere).
  let h = 0x811c9dc5;
  const s = String(text || "");
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

function pick(rng, arr) {
  return arr[Math.floor(rng() * arr.length) % arr.length];
}

function storyboardSeed(storyboard) {
  const sb = storyboard || {};
  return `${sb.episode_id || "episode"}|${sb.title || ""}`;
}

function buildLook(role, personaName, rng, usedSkins) {
  const table = PERSONAS[role] || PERSONAS.victim;
  const persona = table[personaName] || table[pick(rng, DEFAULT_POOLS[role] || DEFAULT_POOLS.victim)];
  // Distinct skin tones inside one cast so two characters never read as the same person.
  let skin = pick(rng, SKIN_TONES);
  for (let tries = 0; tries < 6 && usedSkins.has(skin); tries++) skin = pick(rng, SKIN_TONES);
  usedSkins.add(skin);
  const hair = pick(rng, persona.hair);
  const isGrey = hair.startsWith("grey_");
  const [bw, bh] = persona.build;
  const jitter = 0.03;
  return {
    persona: personaName && table[personaName] ? personaName : null,
    skinHex: skin,
    hair: isGrey ? hair.replace("grey_", "") : hair,
    hairHex: isGrey ? pick(rng, GREY_HAIR) : pick(rng, HAIR_COLORS),
    torsoHex: pick(rng, persona.torso),
    stripeHex: pick(rng, persona.stripe),
    legHex: pick(rng, persona.legs),
    shoeHex: pick(rng, persona.shoes),
    accessory: pick(rng, persona.accessory),
    extras: [...pick(rng, persona.extras)],
    build: [bw + (rng() - 0.5) * jitter, bh + (rng() - 0.5) * jitter],
  };
}

/**
 * Build {victim, scammer, authority, bystander, host} looks for one episode / chapter.
 * The host and the attacker come from the locked brand registries; the rest is seeded.
 */
export function buildEpisodeCast(storyboard) {
  const sb = storyboard || {};
  const rng = createRng(hashString(`cast|${storyboardSeed(sb)}`));
  const scammer = attackerLook(selectAttackerArchetype(sb));
  const usedSkins = new Set([HOST_WHITE_INVESTIGATOR.skinHex, scammer.skinHex]);
  return {
    victim: buildLook("victim", sb.victim_persona, rng, usedSkins),
    scammer,
    authority: buildLook("authority", sb.authority_persona, rng, usedSkins),
    bystander: buildLook("bystander", null, rng, usedSkins),
    // Locked brand anchor: identical in every episode, chapter and studio shot.
    host: {
      ...HOST_WHITE_INVESTIGATOR,
      extras: [...HOST_WHITE_INVESTIGATOR.extras],
      build: [...HOST_WHITE_INVESTIGATOR.build],
    },
  };
}

/**
 * Resolve the accessory to render. The host and every attacker are brand-locked (their full outfit
 * lives in the registry extras), so Director accessories are ignored for them. For the seeded roles an
 * explicit, non-legacy Director choice wins; legacy auto-defaults defer to the episode cast.
 */
export function resolveAccessory(role, requested, look) {
  if (role === "host") return "none";
  if (role === "scammer") return "none";
  const req = requested && requested !== "none" ? requested : null;
  if (req && req !== LEGACY_DEFAULT_ACCESSORY[role]) return req;
  if (look && look.accessory) return look.accessory;
  return req || LEGACY_DEFAULT_ACCESSORY[role] || "none";
}

/**
 * Split-screen safety net: a `split_screen_call` must show BOTH halves (victim left, attacker right).
 * Missing sides get a stand-in so no render ever shows an empty half-screen.
 */
export function ensureSplitScreenCast(actors) {
  const list = Array.isArray(actors) ? actors.map((a) => ({ ...a })) : [];
  const bySlot = new Map(list.map((a) => [a.slot, a]));
  const center = bySlot.get("center");
  bySlot.delete("center");
  if (center) {
    let want = center.role === "scammer" ? "right" : "left";
    if (bySlot.has(want)) want = want === "left" ? "right" : "left";
    if (!bySlot.has(want)) bySlot.set(want, { ...center, slot: want });
  }
  if (!bySlot.has("left")) {
    bySlot.set("left", { role: "victim", slot: "left", face: "suspicious", anim: "answering_call", accessory: null });
  }
  if (!bySlot.has("right")) {
    bySlot.set("right", { role: "scammer", slot: "right", face: "evil_grin", anim: "answering_call", accessory: null });
  }
  return [bySlot.get("left"), bySlot.get("right")];
}

export function pickEpisodeGrade(storyboard) {
  const sb = storyboard || {};
  const idx = hashString(`grade|${storyboardSeed(sb)}`) % EPISODE_GRADES.length;
  return EPISODE_GRADES[idx];
}

/**
 * Pull a freshly built mini-set's lights, background and fog toward the episode grade tint.
 * Lights/fog are created per mount, so mutating them never leaks into cached materials.
 */
export function applyGradeToSet(miniSet, grade, setId = "") {
  // The host studio keeps one fixed, consistent broadcast look in every episode.
  if (setId === "host_studio") return miniSet;
  if (!miniSet || !grade || !grade.tint || !(grade.amount > 0)) return miniSet;
  const tint = new THREE.Color(grade.tint);
  // Keep the phone-hero set subtle so UI screens stay crisp and on-brand.
  const amt = setId === "giant_phone_ui" ? grade.amount * 0.45 : grade.amount;
  for (const light of miniSet.lights || []) {
    if (light.color) light.color.lerp(tint, amt);
    if (light.groundColor) light.groundColor.lerp(tint, amt * 0.6);
  }
  const bg = new THREE.Color(miniSet.background).lerp(tint, amt * 0.55);
  miniSet.background = bg.getHex();
  if (miniSet.fog && miniSet.fog.color) miniSet.fog.color.lerp(tint, amt * 0.55);
  return miniSet;
}
