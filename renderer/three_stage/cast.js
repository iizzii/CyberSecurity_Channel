/**
 * Deterministic episode casting + colour grading for TrapBlock.
 *
 * Problem this solves: every Short used to show the exact same victim (yellow head, blue shirt,
 * glasses), the same hooded scammer and the same officer. Now each episode (Shorts) / chapter
 * (long-form) gets its OWN cast and look:
 *   - per-role skin tone, hair style + colour, outfit colours, body build, accessory and outfit
 *     extras (tie, jacket, apron, hi-vis vest, backpack, mask, sunglasses, lanyard, robe...)
 *   - steered by optional story personas from the Director JSON (victim_persona, scammer_persona,
 *     authority_persona), e.g. a grey-haired senior for grandparent scams, a teen gamer with a
 *     headset for Roblox scams, a hi-vis "courier" for parcel smishing, a suited fake bank agent.
 *   - a per-episode lighting grade (golden hour, neon noir, cold steel, ...) applied to every set.
 * Everything is seeded from the storyboard (episode_id + title) so renders stay frame-deterministic.
 */

import * as THREE from "/vendor/three/three.module.js";
import { createRng } from "./materials.js";

// Stylized (non-uncanny) skin palette, all light enough for the dark face features to read.
const SKIN_TONES = [
  "#FFD166", // classic blocky yellow
  "#F9D7B5",
  "#F1C27D",
  "#E8B48A",
  "#E0AC69",
  "#C68642",
  "#B07848",
  "#FCD34D",
];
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
 * The ONE immutable channel host / narrator anchor. Never seeded, never persona-swapped:
 * tailored charcoal suit, crisp white shirt, red tie, neat dark hair, no sunglasses.
 */
export const HOST_CHARACTER = Object.freeze({
  persona: "host",
  skinHex: "#E8B48A",
  hair: "short",
  hairHex: "#1F2937",
  torsoHex: "#1F2937",
  stripeHex: "#E11D48",
  legHex: "#111827",
  shoeHex: "#020617",
  accessory: "none",
  extras: Object.freeze(["jacket", "tie"]),
  build: Object.freeze([1.03, 1.05]),
});

/** Persona wardrobe definitions. Arrays are picked from with the seeded RNG. */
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
  scammer: {
    hoodie_hacker: {
      build: [1.0, 1.0],
      hair: ["short", "buzz"],
      torso: ["#18181B", "#1E1B4B", "#3F3F46", "#14532D", "#450A0A"],
      stripe: ["#FF2E4C", "#F59E0B", "#FF2E4C"],
      legs: ["#0F172A", "#18181B"],
      shoes: ["#991B1B", "#0F172A", "#4C1D95"],
      accessory: ["hoodie"],
      extras: [["mask"]],
    },
    syndicate_operator: {
      build: [1.04, 1.03],
      hair: ["short", "buzz", "bald", "fringe"],
      torso: ["#111827", "#1C1917", "#1E1B4B"],
      stripe: ["#F59E0B", "#FF2E4C"],
      legs: ["#0F172A", "#111827"],
      shoes: ["#020617"],
      accessory: ["headset"],
      extras: [["jacket"], ["jacket", "lanyard"]],
    },
    fake_agent: {
      build: [1.04, 1.04],
      hair: ["short", "buzz", "fringe", "bald"],
      torso: ["#111827", "#1F2937", "#312E81", "#3F3F46"],
      stripe: ["#E5E7EB", "#FACC15"],
      legs: ["#111827", "#0F172A"],
      shoes: ["#020617"],
      accessory: ["none"],
      extras: [["jacket", "tie", "sunglasses"], ["jacket", "tie", "lanyard"], ["jacket", "tie"]],
    },
    call_center: {
      build: [1.0, 0.98],
      hair: ["short", "bun", "fringe", "buzz", "long"],
      torso: ["#1D4ED8", "#0F766E", "#B91C1C", "#374151"],
      stripe: ["#FDE047", "#FFFFFF"],
      legs: ["#1E293B", "#111827"],
      shoes: ["#0F172A"],
      accessory: ["headset"],
      extras: [["lanyard"], []],
    },
    fake_courier: {
      build: [1.02, 1.0],
      hair: ["short", "buzz"],
      torso: ["#F59E0B", "#FACC15", "#EA580C"],
      stripe: ["#E5E7EB", "#FFFFFF"],
      legs: ["#1E293B", "#334155"],
      shoes: ["#0F172A"],
      accessory: ["cap"],
      extras: [["hivis"]],
    },
    catfish: {
      build: [0.98, 1.02],
      hair: ["long", "fringe", "bun", "short"],
      torso: ["#DB2777", "#F472B6", "#7C3AED", "#F8FAFC", "#0EA5E9"],
      stripe: ["#FDE68A", "#FFFFFF"],
      legs: ["#111827", "#F8FAFC", "#1E3A8A"],
      shoes: ["#F8FAFC", "#B91C1C"],
      accessory: ["none"],
      extras: [["sunglasses"], ["jacket", "sunglasses"], []],
    },
    fake_recruiter: {
      build: [1.0, 1.02],
      hair: ["short", "bun", "fringe"],
      torso: ["#F1F5F9", "#E0F2FE", "#FDE68A"],
      stripe: ["#1E3A8A", "#0F172A"],
      legs: ["#1E293B", "#111827"],
      shoes: ["#0F172A"],
      accessory: ["glasses", "none"],
      extras: [["jacket", "lanyard"], ["tie", "lanyard"]],
    },
    cyber_gang: {
      build: [1.06, 1.04],
      hair: ["buzz", "mohawk", "bald", "spiky"],
      torso: ["#09090B", "#18181B", "#1C1917"],
      stripe: ["#FF2E4C", "#84CC16", "#F97316"],
      legs: ["#09090B", "#18181B"],
      shoes: ["#7F1D1D", "#09090B"],
      accessory: ["none", "hoodie"],
      extras: [["mask"], ["mask", "jacket"]],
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
      torso: ["#0F172A", "#134E4A", "#1E1B4B", "#14532D"],
      stripe: ["#22D3EE", "#34D399", "#A78BFA"],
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
const DEFAULT_POOLS = {
  victim: ["homeowner", "commuter", "student", "shop_owner", "senior", "parent", "office_worker", "young_adult"],
  scammer: ["hoodie_hacker", "hoodie_hacker", "syndicate_operator", "fake_agent", "call_center", "cyber_gang"],
  authority: ["police", "federal_agent", "it_security", "bank_fraud_team"],
  bystander: ["neighbor", "worker", "kid"],
};

/** Per-episode lighting grades (amount = how far light colours are pulled toward the tint). */
export const EPISODE_GRADES = [
  { name: "signature", tint: null, amount: 0 },
  { name: "golden_hour", tint: 0xffa65c, amount: 0.3 },
  { name: "neon_noir", tint: 0xff3dbb, amount: 0.3 },
  { name: "cold_steel", tint: 0x7dd3fc, amount: 0.28 },
  { name: "emerald_hack", tint: 0x34d399, amount: 0.24 },
  { name: "crimson_alert", tint: 0xff5a5a, amount: 0.22 },
  { name: "violet_dusk", tint: 0xa78bfa, amount: 0.28 },
  { name: "teal_orange", tint: 0x2dd4bf, amount: 0.22 },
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
  for (let tries = 0; tries < 4 && usedSkins.has(skin); tries++) skin = pick(rng, SKIN_TONES);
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
 * Build {victim, scammer, authority, bystander} looks for one episode / chapter.
 */
export function buildEpisodeCast(storyboard) {
  const sb = storyboard || {};
  const rng = createRng(hashString(`cast|${storyboardSeed(sb)}`));
  const usedSkins = new Set();
  return {
    victim: buildLook("victim", sb.victim_persona, rng, usedSkins),
    scammer: buildLook("scammer", sb.scammer_persona, rng, usedSkins),
    authority: buildLook("authority", sb.authority_persona, rng, usedSkins),
    bystander: buildLook("bystander", null, rng, usedSkins),
    // Locked brand anchor: identical in every episode, chapter and studio shot.
    host: { ...HOST_CHARACTER, extras: [...HOST_CHARACTER.extras], build: [...HOST_CHARACTER.build] },
  };
}

/**
 * Resolve the accessory to render: an explicit, non-legacy Director choice wins (e.g. 'headset'
 * on a call-centre scammer); legacy auto-defaults (victim=glasses, scammer=hoodie...) or empty
 * values defer to the episode cast so episodes stop looking identical.
 */
export function resolveAccessory(role, requested, look) {
  if (role === "host") return "none";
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
