#!/usr/bin/env node
/**
 * 从 Archify 生成的 HTML 裁剪导出超高清 PNG（隐藏查看器 UI）。
 * Usage: node archify-export-hd-png.mjs <diagram.html> <out.png> [--scale 3] [--chrome path]
 */
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);

function loadPuppeteer() {
  const home = process.env.APPDATA || process.env.HOME || "";
  const candidates = [
    path.join(home, "npm/node_modules/@mermaid-js/mermaid-cli/node_modules/puppeteer"),
    path.join(home, "npm/node_modules/puppeteer"),
    "puppeteer",
  ];
  for (const c of candidates) {
    try {
      return require(c);
    } catch {
      /* try next */
    }
  }
  throw new Error("puppeteer not found; npm i puppeteer or set CHROME_PATH");
}

function parseArgs(argv) {
  const args = { chrome: process.env.CHROME_PATH || "", html: "", out: "", scale: 3 };
  const rest = [];
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === "--chrome") args.chrome = argv[++i] || "";
    else if (a === "--scale") args.scale = Math.max(2, Number(argv[++i]) || 3);
    else rest.push(a);
  }
  args.html = rest[0] || "";
  args.out = rest[1] || "";
  return args;
}

const args = parseArgs(process.argv.slice(2));
if (!args.html || !args.out) {
  console.error("Usage: node archify-export-hd-png.mjs <diagram.html> <out.png> [--scale 3|4] [--chrome path]");
  process.exit(2);
}

const htmlPath = path.resolve(args.html);
const outPath = path.resolve(args.out);
fs.mkdirSync(path.dirname(outPath), { recursive: true });

const puppeteer = loadPuppeteer();
const browser = await puppeteer.launch({
  headless: "new",
  executablePath: args.chrome || undefined,
  args: ["--no-sandbox", "--disable-gpu", "--allow-file-access-from-files"],
});
try {
  const page = await browser.newPage();
  await page.setViewport({
    width: 1600,
    height: 1200,
    deviceScaleFactor: args.scale,
  });
  await page.goto(pathToFileURL(htmlPath).href, {
    waitUntil: "networkidle0",
    timeout: 120000,
  });
  await page.waitForSelector("svg[data-quality-profile]", { timeout: 60000 });
  await page.addStyleTag({
    content:
      ".toolbar, .diagram-nav, .focus-chip, .archify-toast, .no-print { display: none !important; }",
  });
  const clip = await page.evaluate(() => {
    const svg = document.querySelector("svg[data-quality-profile]");
    const r = svg.getBoundingClientRect();
    return {
      x: Math.max(0, Math.floor(r.x - 24)),
      y: Math.max(0, Math.floor(r.y - 24)),
      width: Math.ceil(r.width + 48),
      height: Math.ceil(r.height + 48),
    };
  });
  await page.screenshot({ path: outPath, clip, type: "png" });
  console.log(JSON.stringify({ ok: true, path: outPath, bytes: fs.statSync(outPath).size, scale: args.scale }));
} finally {
  await browser.close();
}