/**
 * Renders 1 crisp frame for EVERY one of the 12 mini-sets (exercising all 4 roles,
 * 6 accessories, 6 facial expressions, 10 animations, 7 screen UIs, 8 props, and
 * 7 camera moves) plus an optional 16:9 landscape verification frame, and stitches
 * a 4x3 showcase gallery PNG using FFmpeg.
 */

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import { REPO_ROOT, SWIFTSHADER_ARGS, createStageServer } from "./render_video.mjs";

const SHOWCASE_SHOTS = [
  {
    shot_id: 1,
    set_id: "living_room_night",
    camera_move: "static",
    actors: [
      { role: "victim", slot: "center", face: "calm", anim: "staring_at_phone", accessory: "glasses" },
    ],
    props: ["wifi_waves"],
    hud_label: "01 LIVING ROOM",
  },
  {
    shot_id: 2,
    set_id: "hacker_den",
    camera_move: "dramatic_zoom",
    actors: [
      { role: "scammer", slot: "right", face: "evil_grin", anim: "typing", accessory: "hoodie" },
    ],
    screen_ui: {
      type: "sms",
      header: "DELIVERY BOT",
      body: "Sending 10,000 fake texts to tap-pay.xyz",
      highlight_red_text: "tap-pay.xyz",
    },
    props: ["data_packets"],
    hud_label: "02 HACKER DEN",
  },
  {
    shot_id: 3,
    set_id: "giant_phone_ui",
    camera_move: "phone_close_up",
    actors: [],
    screen_ui: {
      type: "phishing_url",
      header: "PACKAGE HOLD",
      body: "Pay $1.99 at usps-track-fee.xyz now.",
      highlight_red_text: "usps-track-fee.xyz",
    },
    props: ["warning_stamp"],
    hud_label: "03 GIANT PHONE",
  },
  {
    shot_id: 4,
    set_id: "bank_vault",
    camera_move: "shake_impact",
    actors: [
      { role: "victim", slot: "left", face: "panicked", anim: "panic_wave", accessory: "none" },
      { role: "scammer", slot: "right", face: "evil_grin", anim: "cash_flying", accessory: "hoodie" },
    ],
    screen_ui: {
      type: "bank_balance",
      header: "CHECKING",
      body: "Wire drain active",
      amount_start: 4500,
      amount_end: 0,
    },
    props: ["cash_stacks"],
    hud_label: "04 BANK VAULT",
  },
  {
    shot_id: 5,
    set_id: "server_rack_room",
    camera_move: "orbit_reveal",
    actors: [
      { role: "authority", slot: "center", face: "suspicious", anim: "pointing", accessory: "badge" },
    ],
    props: ["glowing_cable", "lock_icon"],
    hud_label: "05 SERVER ROOM",
  },
  {
    shot_id: 6,
    set_id: "cafe_wifi",
    camera_move: "whip_pan",
    actors: [
      { role: "bystander", slot: "left", face: "calm", anim: "idle", accessory: "cap" },
      { role: "scammer", slot: "right", face: "smug", anim: "smug_nod", accessory: "headset" },
    ],
    props: ["wifi_waves"],
    hud_label: "06 CAFE WIFI",
  },
  {
    shot_id: 7,
    set_id: "atm_street",
    camera_move: "dramatic_zoom",
    actors: [
      { role: "victim", slot: "left", face: "shocked", anim: "pointing", accessory: "glasses" },
    ],
    screen_ui: {
      type: "otp_alert",
      header: "PIN SKIMMER",
      body: "Check card slot before inserting your card.",
      highlight_red_text: "849201",
    },
    props: ["red_arrow"],
    hud_label: "07 ATM STREET",
  },
  {
    shot_id: 8,
    set_id: "crypto_tunnel",
    camera_move: "orbit_reveal",
    actors: [
      { role: "victim", slot: "center", face: "panicked", anim: "running", accessory: "none" },
    ],
    screen_ui: {
      type: "crypto_drain",
      header: "WALLET DRAIN",
      body: "Unlimited approval signed.",
      amount_start: 12400,
      amount_end: 120,
    },
    props: ["data_packets"],
    hud_label: "08 CRYPTO TUNNEL",
  },
  {
    shot_id: 9,
    set_id: "courtroom_jail",
    camera_move: "freeze_frame",
    actors: [
      { role: "authority", slot: "left", face: "smug", anim: "door_kick", accessory: "badge" },
      { role: "scammer", slot: "right", face: "shocked", anim: "panic_wave", accessory: "hoodie" },
    ],
    props: ["lock_icon"],
    hud_label: "09 COURT / JAIL",
  },
  {
    shot_id: 10,
    set_id: "office_hr_desk",
    camera_move: "static",
    actors: [
      { role: "bystander", slot: "right", face: "suspicious", anim: "typing", accessory: "glasses" },
    ],
    screen_ui: {
      type: "whatsapp",
      header: "Fake HR Recruiter",
      body: "Earn $900/day liking videos! Send $200 deposit first.",
      highlight_red_text: "$200 deposit",
    },
    props: ["warning_stamp"],
    hud_label: "10 OFFICE HR",
  },
  {
    shot_id: 11,
    set_id: "front_door_delivery",
    camera_move: "whip_pan",
    actors: [
      { role: "victim", slot: "left", face: "shocked", anim: "staring_at_phone", accessory: "cap" },
    ],
    props: ["red_arrow"],
    hud_label: "11 FRONT PORCH",
  },
  {
    shot_id: 12,
    set_id: "split_screen_call",
    camera_move: "static",
    actors: [
      { role: "victim", slot: "left", face: "shocked", anim: "answering_call", accessory: "glasses" },
      { role: "scammer", slot: "right", face: "evil_grin", anim: "answering_call", accessory: "headset" },
    ],
    screen_ui: {
      type: "caller_id",
      header: "BANK FRAUD",
      body: "Cloned voice asking for code.",
      highlight_red_text: "Cloned voice",
    },
    props: ["ai_voice_box"],
    hud_label: "12 SPLIT CALL",
  },
];

function parseArgs(argv) {
  const opts = {
    outDir: path.resolve(REPO_ROOT, "out/sets"),
    gridOut: path.resolve(REPO_ROOT, "out/trapblock_12sets_gallery.png"),
    landscapeOut: path.resolve(REPO_ROOT, "out/landscape_16x9_check.png"),
    width: 360,
    height: 640,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--out-dir") opts.outDir = path.resolve(argv[++i]);
    else if (a === "--grid-out") opts.gridOut = path.resolve(argv[++i]);
    else if (a === "--landscape-out") opts.landscapeOut = path.resolve(argv[++i]);
    else if (a === "--width") opts.width = Number.parseInt(argv[++i], 10);
    else if (a === "--height") opts.height = Number.parseInt(argv[++i], 10);
    else throw new Error(`Unknown CLI arg: ${a}`);
  }
  return opts;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  fs.mkdirSync(opts.outDir, { recursive: true });
  fs.mkdirSync(path.dirname(opts.gridOut), { recursive: true });

  const brand = JSON.parse(
    fs.readFileSync(path.resolve(REPO_ROOT, "config/brand.json"), "utf-8")
  );
  const storyboard = {
    episode_id: "gallery_12sets_check",
    threat_level: 9,
    shots: SHOWCASE_SHOTS.map((s) => ({
      ...s,
      duration_sec: 1.5,
      narration_text: `Showcase frame for ${s.set_id}.`,
    })),
  };

  const { server, baseUrl } = await createStageServer();
  const browser = await chromium.launch({ headless: true, args: SWIFTSHADER_ARGS });
  const errors = [];

  try {
    const ctx = await browser.newContext({
      viewport: { width: opts.width, height: opts.height },
      deviceScaleFactor: 1,
    });
    const page = await ctx.newPage();
    page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(`console.error: ${msg.text()}`);
    });
    page.on("response", (res) => {
      if (res.status() >= 400) errors.push(`HTTP ${res.status()}: ${res.url()}`);
    });

    await page.goto(`${baseUrl}/index.html`, { waitUntil: "networkidle", timeout: 30_000 });
    await page.evaluate(
      ({ sb, cfg }) => window.initScene(sb, cfg),
      {
        sb: storyboard,
        cfg: {
          width: opts.width,
          height: opts.height,
          brand,
          showWatermark: true,
          showDebugSetTag: true,
        },
      }
    );

    const framePaths = [];
    for (let i = 0; i < SHOWCASE_SHOTS.length; i++) {
      const sampleTime = i * 1.5 + 0.72;
      await page.evaluate((ts) => window.renderFrame(ts), sampleTime);
      const outPath = path.join(
        opts.outDir,
        `set_${String(i + 1).padStart(2, "0")}_${SHOWCASE_SHOTS[i].set_id}.png`
      );
      await page.screenshot({ path: outPath, type: "png" });
      framePaths.push(outPath);
    }

    // Also render 1 landscape 1920x1080 (16:9) check frame to verify long-form mode
    if (opts.landscapeOut) {
      await page.setViewportSize({ width: 1280, height: 720 });
      await page.evaluate(
        ({ sb, cfg }) => window.initScene(sb, cfg),
        {
          sb: storyboard,
          cfg: {
            width: 1280,
            height: 720,
            brand,
            showWatermark: true,
            showDebugSetTag: true,
          },
        }
      );
      await page.evaluate(() => window.renderFrame(3 * 1.5 + 0.72));
      fs.mkdirSync(path.dirname(opts.landscapeOut), { recursive: true });
      await page.screenshot({ path: opts.landscapeOut, type: "png" });
    }

    if (errors.length > 0) {
      throw new Error(`Errors during 12-set gallery render:\n${errors.join("\n")}`);
    }

    // Stitch 12 frames into a crisp 4x3 showcase PNG using FFmpeg
    const ffArgs = ["-y", "-hide_banner", "-loglevel", "error"];
    for (const fp of framePaths) {
      ffArgs.push("-i", fp);
    }
    const inputs = framePaths.map((_, idx) => `[${idx}:v]`).join("");
    ffArgs.push(
      "-filter_complex",
      `${inputs}concat=n=${framePaths.length}:v=1:a=0,tile=4x3:padding=8:margin=8:color=0x0B0F1A`,
      "-frames:v",
      "1",
      opts.gridOut
    );
    const res = spawnSync("ffmpeg", ffArgs, { encoding: "utf-8", shell: false });
    if (res.status !== 0) {
      throw new Error(`FFmpeg tile failed (${res.status}): ${res.stderr}`);
    }
    console.log(
      `OK: Rendered all ${framePaths.length} mini-sets -> ${opts.gridOut} (${fs.statSync(opts.gridOut).size} bytes)`
    );
  } finally {
    await browser.close();
    await new Promise((resolve) => server.close(() => resolve()));
  }
}

main().catch((err) => {
  console.error(`ERROR: ${err.stack || err.message}`);
  process.exit(1);
});
