/**
 * Deterministic Three.js + Playwright (headless Chromium SwiftShader) + FFmpeg renderer.
 *
 * Advances frame-by-frame via window.renderFrame(frame / fps) and pipes raw JPEG/PNG
 * frames straight into FFmpeg stdin (image2pipe) — 100% decoupled from real-time clock.
 *
 * Security: Local asset server binds strictly to 127.0.0.1 with path confinement and
 * strict CSP headers. FFmpeg is invoked via spawn(..., { shell: false }).
 */

import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
export const RENDERER_DIR = path.resolve(__dirname, "..");
export const REPO_ROOT = path.resolve(RENDERER_DIR, "..");

export const SWIFTSHADER_ARGS = [
  "--use-gl=angle",
  "--use-angle=swiftshader",
  "--enable-unsafe-swiftshader",
  "--ignore-gpu-blocklist",
  "--no-sandbox",
  "--disable-dev-shm-usage",
];

const MODE_PRESETS = {
  smoke: { width: 360, height: 640, fps: 15 },
  preview: { width: 360, height: 640, fps: 15 },
  hd_preview: { width: 540, height: 960, fps: 24 },
  shorts: { width: 1080, height: 1920, fps: 30 },
  longform: { width: 1920, height: 1080, fps: 30 },
};

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".ttf": "font/ttf",
  ".otf": "font/otf",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
};

const SAFE_TOKEN_RE = /^[a-z0-9_]+$/;

function safeResolveUnder(rootDir, relPath) {
  const rootResolved = path.resolve(rootDir);
  const cleaned = relPath.replace(/^\/+/, "");
  if (cleaned.includes("\0") || cleaned.includes("\\")) {
    return null;
  }
  const candidate = path.resolve(rootResolved, cleaned);
  if (!candidate.startsWith(rootResolved + path.sep)) {
    return null;
  }
  return candidate;
}

/**
 * Start a strictly sandboxed local HTTP server on 127.0.0.1 (ephemeral port).
 */
export async function createStageServer() {
  const threeBuildDir = path.resolve(RENDERER_DIR, "node_modules/three/build");
  const fontsDir = path.resolve(REPO_ROOT, "assets/fonts");
  const stageDir = path.resolve(__dirname);

  const server = http.createServer((req, res) => {
    const method = req.method || "GET";
    if (method !== "GET" && method !== "HEAD") {
      res.writeHead(405, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Method Not Allowed");
      return;
    }

    let pathname = "/";
    try {
      const parsed = new URL(req.url || "/", "http://127.0.0.1");
      pathname = decodeURIComponent(parsed.pathname);
    } catch {
      res.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Bad Request");
      return;
    }

    let filePath = null;
    if (pathname.startsWith("/vendor/three/")) {
      filePath = safeResolveUnder(threeBuildDir, pathname.slice("/vendor/three/".length));
    } else if (pathname.startsWith("/fonts/")) {
      filePath = safeResolveUnder(fontsDir, pathname.slice("/fonts/".length));
    } else {
      const target = pathname === "/" ? "index.html" : pathname;
      filePath = safeResolveUnder(stageDir, target);
    }

    if (!filePath || !fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
      res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Not Found");
      return;
    }

    const ext = path.extname(filePath).toLowerCase();
    const contentType = MIME_TYPES[ext] || "application/octet-stream";
    res.writeHead(200, {
      "Content-Type": contentType,
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "X-Frame-Options": "DENY",
      "Content-Security-Policy":
        "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'",
    });
    if (method === "HEAD") {
      res.end();
      return;
    }
    fs.createReadStream(filePath).pipe(res);
  });

  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => resolve());
  });
  const addr = server.address();
  const baseUrl = `http://127.0.0.1:${addr.port}`;
  return { server, baseUrl };
}

function buildSfxAudioArgs(storyboard, sfxDir, totalDurationSec) {
  const resolvedSfxDir = path.resolve(sfxDir);
  if (!fs.existsSync(resolvedSfxDir)) {
    return null;
  }
  const bgmPath = safeResolveUnder(resolvedSfxDir, "bgm_tense_pulse.wav");
  const inputArgs = [];
  const filterParts = [];
  const mixLabels = [];
  let inputIdx = 1; // 0 is video pipe:0

  if (bgmPath && fs.existsSync(bgmPath)) {
    inputArgs.push("-stream_loop", "-1", "-i", bgmPath);
    filterParts.push(
      `[${inputIdx}:a]atrim=0:${totalDurationSec.toFixed(3)},volume=-18dB,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[bgm]`
    );
    mixLabels.push("[bgm]");
    inputIdx += 1;
  }

  let cursor = 0;
  for (const shot of storyboard.shots || []) {
    const dur = Number(
      shot.actual_duration_sec !== undefined && shot.actual_duration_sec !== null
        ? shot.actual_duration_sec
        : shot.duration_sec || 2.0
    );
    const sfx = String(shot.sfx || "none");
    if (sfx !== "none" && SAFE_TOKEN_RE.test(sfx)) {
      const sfxPath = safeResolveUnder(resolvedSfxDir, `${sfx}.wav`);
      if (sfxPath && fs.existsSync(sfxPath)) {
        const delayMs = Math.max(0, Math.round(cursor * 1000));
        inputArgs.push("-i", sfxPath);
        const label = `[s${inputIdx}]`;
        filterParts.push(
          `[${inputIdx}:a]volume=-4dB,adelay=${delayMs}|${delayMs},aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo${label}`
        );
        mixLabels.push(label);
        inputIdx += 1;
      }
    }
    cursor += dur;
  }

  if (mixLabels.length === 0) {
    return null;
  }

  filterParts.push(
    `${mixLabels.join("")}amix=inputs=${mixLabels.length}:duration=longest:dropout_transition=0:normalize=0,` +
      `alimiter=limit=0.89,atrim=0:${totalDurationSec.toFixed(3)}[aout]`
  );
  return { inputArgs, filterComplex: filterParts.join(";") };
}

function parseArgs(argv) {
  const opts = {
    input: null,
    output: null,
    brand: path.resolve(REPO_ROOT, "config/brand.json"),
    mode: "preview",
    width: null,
    height: null,
    fps: null,
    format: "jpeg",
    quality: 92,
    audio: null,
    sfxDir: null,
    snapshotDir: null,
    statsOut: null,
    showDebugSetTag: false,
    noWatermark: false,
    chapterLabel: null,
    noAudio: false,
    allowOverflow: false,
  };

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new Error(`Missing value for ${arg}`);
      i += 1;
      return argv[i];
    };
    switch (arg) {
      case "--input":
        opts.input = path.resolve(next());
        break;
      case "--output":
        opts.output = path.resolve(next());
        break;
      case "--brand":
        opts.brand = path.resolve(next());
        break;
      case "--mode":
        opts.mode = next();
        break;
      case "--width":
        opts.width = Number.parseInt(next(), 10);
        break;
      case "--height":
        opts.height = Number.parseInt(next(), 10);
        break;
      case "--fps":
        opts.fps = Number.parseInt(next(), 10);
        break;
      case "--format":
        opts.format = next().toLowerCase();
        break;
      case "--quality":
        opts.quality = Number.parseInt(next(), 10);
        break;
      case "--audio":
        opts.audio = path.resolve(next());
        break;
      case "--sfx-dir":
        opts.sfxDir = path.resolve(next());
        break;
      case "--snapshot-dir":
        opts.snapshotDir = path.resolve(next());
        break;
      case "--stats-out":
        opts.statsOut = path.resolve(next());
        break;
      case "--debug-set-tag":
        opts.showDebugSetTag = true;
        break;
      case "--no-watermark":
        opts.noWatermark = true;
        break;
      case "--chapter-label":
        opts.chapterLabel = next();
        break;
      case "--no-audio":
        opts.noAudio = true;
        break;
      case "--allow-overflow":
        opts.allowOverflow = true;
        break;
      default:
        throw new Error(`Unknown CLI argument: ${arg}`);
    }
  }

  if (!opts.input || !opts.output) {
    throw new Error("Usage: node render_video.mjs --input <storyboard.json> --output <out.mp4>");
  }
  const preset = MODE_PRESETS[opts.mode];
  if (!preset) {
    throw new Error(`Unsupported --mode '${opts.mode}'. Expected one of: ${Object.keys(MODE_PRESETS).join(", ")}`);
  }
  opts.width = opts.width || preset.width;
  opts.height = opts.height || preset.height;
  opts.fps = opts.fps || preset.fps;

  if (!Number.isInteger(opts.width) || opts.width < 120 || opts.width > 3840 || opts.width % 2 !== 0) {
    throw new Error(`Invalid even width: ${opts.width}`);
  }
  if (!Number.isInteger(opts.height) || opts.height < 120 || opts.height > 3840 || opts.height % 2 !== 0) {
    throw new Error(`Invalid even height: ${opts.height}`);
  }
  if (!Number.isInteger(opts.fps) || opts.fps < 1 || opts.fps > 60) {
    throw new Error(`Invalid fps: ${opts.fps}`);
  }
  if (opts.format !== "jpeg" && opts.format !== "png") {
    throw new Error(`Invalid --format '${opts.format}'. Must be 'jpeg' or 'png'.`);
  }
  if (opts.noAudio && (opts.audio || opts.sfxDir)) {
    console.warn("WARN: --no-audio overrides --audio/--sfx-dir; encoding video only.");
  }
  return opts;
}

function formatOverflowList(overflow) {
  return overflow
    .map((rec, idx) => {
      const sid = rec && rec.shot_id !== undefined && rec.shot_id !== null ? String(rec.shot_id) : "?";
      const field = rec && rec.field ? String(rec.field) : "?";
      const text = rec && typeof rec.text === "string" ? rec.text : "";
      const detail = rec && rec.detail ? ` | ${rec.detail}` : "";
      return `  ${idx + 1}. shot_id=${sid} field=${field} text=${JSON.stringify(text)}${detail}`;
    })
    .join("\n");
}

export async function renderStoryboardVideo(opts) {
  const storyboard = JSON.parse(fs.readFileSync(opts.input, "utf-8"));
  const brand = fs.existsSync(opts.brand)
    ? JSON.parse(fs.readFileSync(opts.brand, "utf-8"))
    : null;

  fs.mkdirSync(path.dirname(opts.output), { recursive: true });
  if (opts.snapshotDir) {
    fs.mkdirSync(opts.snapshotDir, { recursive: true });
  }

  const { server, baseUrl } = await createStageServer();
  const browser = await chromium.launch({
    headless: true,
    args: SWIFTSHADER_ARGS,
  });

  const errors = [];
  const tStart = performance.now();
  let ffmpeg = null;

  try {
    const context = await browser.newContext({
      viewport: { width: opts.width, height: opts.height },
      deviceScaleFactor: 1,
    });
    const page = await context.newPage();

    page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        errors.push(`console.error: ${msg.text()}`);
      }
    });
    page.on("requestfailed", (req) =>
      errors.push(`requestfailed: ${req.url()} (${req.failure()?.errorText || "unknown"})`)
    );
    page.on("response", (res) => {
      if (res.status() >= 400) {
        errors.push(`HTTP ${res.status()}: ${res.url()}`);
      }
    });

    await page.goto(`${baseUrl}/index.html`, { waitUntil: "networkidle", timeout: 30_000 });
    const initSummary = await page.evaluate(
      ({ sb, cfg }) => window.initScene(sb, cfg),
      {
        sb: storyboard,
        cfg: {
          width: opts.width,
          height: opts.height,
          brand,
          showWatermark: !opts.noWatermark,
          showDebugSetTag: opts.showDebugSetTag,
          chapterLabel: opts.chapterLabel,
        },
      }
    );

    const initOverflow = Array.isArray(initSummary.overflow) ? initSummary.overflow : [];
    if (initOverflow.length > 0) {
      if (!opts.allowOverflow) {
        throw new Error(
          `Text overflow detected by the layout pre-pass (${initOverflow.length}); refusing to render. ` +
            `Shorten the text or pass --allow-overflow:\n${formatOverflowList(initOverflow)}`
        );
      }
      console.warn(
        `WARN: ${initOverflow.length} text overflow(s) allowed by --allow-overflow:\n${formatOverflowList(initOverflow)}`
      );
    }

    const totalDurationSec = initSummary.totalDurationSec;
    const sbFps = Number(storyboard.fps);
    const explicitFrames =
      Number.isInteger(storyboard.total_frames) && storyboard.total_frames > 0 ? storyboard.total_frames : null;
    const useExplicitFrames =
      explicitFrames !== null && (!Number.isFinite(sbFps) || sbFps <= 0 || sbFps === opts.fps);
    if (explicitFrames !== null && !useExplicitFrames) {
      console.warn(
        `WARN: storyboard fps ${sbFps} != --fps ${opts.fps}; deriving the frame count from the duration instead of total_frames.`
      );
    }
    const totalFrames = useExplicitFrames
      ? explicitFrames
      : Math.max(1, Math.ceil(totalDurationSec * opts.fps - 1e-3));
    // Audio (when present) is trimmed to exactly the encoded video length.
    const encodeDurationSec = useExplicitFrames ? totalFrames / opts.fps : totalDurationSec;

    // Compute midpoint frame index per shot for optional snapshot capture
    const snapshotFrames = new Map();
    if (opts.snapshotDir) {
      let cursor = 0;
      for (const shot of storyboard.shots || []) {
        const dur = Number(
          shot.actual_duration_sec !== undefined && shot.actual_duration_sec !== null
            ? shot.actual_duration_sec
            : shot.duration_sec || 2.0
        );
        const midFrame = Math.min(totalFrames - 1, Math.floor((cursor + dur * 0.5) * opts.fps));
        const tag = String(shot.set_id || (shot.graphic && shot.graphic.type) || "shot");
        const snapName = `shot_${String(shot.shot_id).padStart(2, "0")}_${tag}`.replace(/[^A-Za-z0-9_-]/g, "_");
        snapshotFrames.set(midFrame, snapName);
        cursor += dur;
      }
    }

    // Build FFmpeg command (strictly shell: false)
    const pipeCodec = opts.format === "png" ? "png" : "mjpeg";
    const ffmpegArgs = [
      "-y",
      "-hide_banner",
      "-loglevel",
      "error",
      "-f",
      "image2pipe",
      "-vcodec",
      pipeCodec,
      "-framerate",
      String(opts.fps),
      "-i",
      "pipe:0",
    ];

    let audioMode = "silent";
    if (opts.noAudio) {
      ffmpegArgs.push("-map", "0:v:0", "-an");
      audioMode = "none";
    } else if (opts.audio) {
      if (!fs.existsSync(opts.audio)) {
        throw new Error(`Audio file not found: ${opts.audio}`);
      }
      ffmpegArgs.push(
        "-i",
        opts.audio,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2"
      );
      audioMode = "external_mix";
    } else if (opts.sfxDir) {
      const sfxMix = buildSfxAudioArgs(storyboard, opts.sfxDir, encodeDurationSec);
      if (sfxMix) {
        ffmpegArgs.push(
          ...sfxMix.inputArgs,
          "-filter_complex",
          sfxMix.filterComplex,
          "-map",
          "0:v:0",
          "-map",
          "[aout]",
          "-c:a",
          "aac",
          "-b:a",
          "160k",
          "-ar",
          "48000",
          "-ac",
          "2"
        );
        audioMode = "procedural_sfx_preview";
      }
    }

    if (audioMode === "silent") {
      ffmpegArgs.push(
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:a",
        "aac",
        "-b:a",
        "128k"
      );
    }

    ffmpegArgs.push(
      "-vf",
      "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
      "-c:v",
      "libx264",
      "-preset",
      "veryfast",
      "-crf",
      "20",
      "-pix_fmt",
      "yuv420p",
      "-color_range",
      "tv",
      "-colorspace",
      "bt709",
      "-color_primaries",
      "bt709",
      "-color_trc",
      "bt709",
      "-r",
      String(opts.fps),
      "-frames:v",
      String(totalFrames)
    );
    if (audioMode !== "none") {
      // Bounds the (possibly infinite) audio inputs; the video length is fixed by -frames:v.
      ffmpegArgs.push("-t", encodeDurationSec.toFixed(4));
    }
    if (storyboard.longform === true) {
      // Identical MP4 timescale for every chapter so the files stream-copy concatenate cleanly.
      ffmpegArgs.push("-video_track_timescale", "90000");
    }
    ffmpegArgs.push("-movflags", "+faststart", opts.output);

    ffmpeg = spawn("ffmpeg", ffmpegArgs, {
      stdio: ["pipe", "ignore", "pipe"],
      shell: false,
    });

    const stderrChunks = [];
    ffmpeg.stderr.on("data", (chunk) => stderrChunks.push(chunk));
    const ffmpegExitPromise = new Promise((resolve, reject) => {
      ffmpeg.once("error", reject);
      ffmpeg.once("close", (code) => resolve(code));
    });

    const screenshotOpts =
      opts.format === "png"
        ? { type: "png", animations: "allow" }
        : { type: "jpeg", quality: opts.quality, animations: "allow" };

    const savedSnapshots = [];
    for (let f = 0; f < totalFrames; f++) {
      const timeSec = f / opts.fps;
      await page.evaluate((ts) => window.renderFrame(ts), timeSec);
      const buf = await page.screenshot(screenshotOpts);

      if (!ffmpeg.stdin.write(buf)) {
        await once(ffmpeg.stdin, "drain");
      }

      if (snapshotFrames.has(f)) {
        const ext = opts.format === "png" ? "png" : "jpg";
        const snapPath = path.join(opts.snapshotDir, `${snapshotFrames.get(f)}.${ext}`);
        fs.writeFileSync(snapPath, buf);
        savedSnapshots.push(path.basename(snapPath));
      }

      if ((f + 1) % 150 === 0 && f + 1 < totalFrames) {
        const elapsed = (performance.now() - tStart) / 1000;
        const rate = (f + 1) / Math.max(elapsed, 0.001);
        console.log(`  progress: ${f + 1}/${totalFrames} frames (${rate.toFixed(2)} fps, ${elapsed.toFixed(1)}s)`);
      }
    }

    ffmpeg.stdin.end();
    const exitCode = await ffmpegExitPromise;
    if (exitCode !== 0) {
      const stderrText = Buffer.concat(stderrChunks).toString("utf-8").slice(-2000);
      throw new Error(`FFmpeg exited with code ${exitCode}:\n${stderrText}`);
    }

    const sceneStats = await page.evaluate(() => window.getSceneStats());
    if (errors.length > 0) {
      throw new Error(`Browser runtime errors detected (${errors.length}):\n${errors.join("\n")}`);
    }
    const finalOverflowRaw = await page.evaluate(() =>
      typeof window.getOverflowReport === "function" ? window.getOverflowReport() : []
    );
    const overflow = Array.isArray(finalOverflowRaw) ? finalOverflowRaw : [];

    const elapsedSec = (performance.now() - tStart) / 1000;
    const outputBytes = fs.statSync(opts.output).size;
    const stats = {
      episode_id: storyboard.episode_id || "unknown",
      output: opts.output,
      output_bytes: outputBytes,
      width: opts.width,
      height: opts.height,
      fps: opts.fps,
      format: opts.format,
      audio_mode: audioMode,
      duration_sec: totalDurationSec,
      total_frames: totalFrames,
      elapsed_sec: Number(elapsedSec.toFixed(3)),
      effective_fps: Number((totalFrames / Math.max(elapsedSec, 0.001)).toFixed(2)),
      shot_count: initSummary.shotCount,
      distinct_sets: initSummary.distinctSets,
      available_sets_count: initSummary.availableSetsCount,
      loaded_fonts: initSummary.loadedFonts,
      style_guide: initSummary.styleGuide || null,
      snapshots: savedSnapshots,
      errors,
      overflow,
      webgl: sceneStats,
    };

    if (opts.statsOut) {
      fs.mkdirSync(path.dirname(opts.statsOut), { recursive: true });
      fs.writeFileSync(opts.statsOut, JSON.stringify(stats, null, 2) + "\n", "utf-8");
    }

    if (overflow.length > 0) {
      if (!opts.allowOverflow) {
        throw new Error(
          `Text overflow detected while rendering (${overflow.length}); failing the render. ` +
            `Shorten the text or pass --allow-overflow:\n${formatOverflowList(overflow)}`
        );
      }
      console.warn(`WARN: ${overflow.length} text overflow(s) allowed by --allow-overflow.`);
    }

    console.log(
      `OK: Rendered ${totalFrames} frames (${opts.width}x${opts.height}@${opts.fps}fps, ` +
        `${totalDurationSec.toFixed(2)}s, ${audioMode}) in ${elapsedSec.toFixed(2)}s ` +
        `(${stats.effective_fps} fps) -> ${opts.output} (${outputBytes} bytes)`
    );
    return stats;
  } finally {
    if (ffmpeg && ffmpeg.exitCode === null && !ffmpeg.killed) {
      ffmpeg.kill("SIGTERM");
    }
    await browser.close();
    await new Promise((resolve) => server.close(() => resolve()));
  }
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  await renderStoryboardVideo(opts);
}

const isDirectRun =
  process.argv[1] && path.resolve(process.argv[1]) === path.resolve(__filename);
if (isDirectRun) {
  main().catch((err) => {
    console.error(`ERROR: ${err.stack || err.message}`);
    process.exit(1);
  });
}
