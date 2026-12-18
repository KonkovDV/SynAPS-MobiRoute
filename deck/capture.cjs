// Regenerates the pictures the deck uses, from the repository's own figures and site.
// Needs Playwright with Chromium. Usage, from the repository root:
//   python3 -m http.server 8765 --directory site &   # the site, for the screenshots
//   node deck/capture.cjs http://127.0.0.1:8765/
// Writes deck/assets/*.png. The deck itself builds from these files; this script
// only has to run again when a figure or the site changes.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(__dirname, "assets");
const SITE = process.argv[2];

async function svgPng(page, file, out, scheme, crop, clear = false) {
  let svg = fs.readFileSync(path.join(ROOT, file), "utf8");
  // A clear figure drops its card, so it sits on the slide's own background.
  if (clear) svg = svg.replace("</style>", ".surface { fill: none !important; }</style>");
  const [, w, h] = svg.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/).map(Number);
  await page.emulateMedia({ colorScheme: scheme });
  await page.setViewportSize({ width: Math.ceil(w), height: Math.ceil(h) });
  await page.setContent(`<html><body style="margin:0">${svg.replace("<svg ", '<svg style="display:block" ')}</body></html>`);
  await page.screenshot({ path: path.join(OUT, out), clip: crop || { x: 0, y: 0, width: Math.ceil(w), height: Math.ceil(h) }, omitBackground: true });
  console.log(out);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({ deviceScaleFactor: 2 });
  // The a2-16 map without its English title and legend: the slides set their own text.
  const map = { x: 44, y: 66, width: 464, height: 460 };
  await svgPng(page, "docs/img/a2-16-routes.svg", "routes-light.png", "light", map, true);
  await svgPng(page, "docs/img/a2-16-routes.svg", "routes-dark.png", "dark", map, true);
  for (const [lang, suffix] of [["ru", ""], ["en", ".en"]]) {
    await svgPng(page, `docs/img/chelny-sheets${suffix}.svg`, `sheets.${lang}.png`, "light");
  }
  if (SITE) {
    for (const lang of ["ru", "en"]) {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1.5, colorScheme: "dark", reducedMotion: "reduce" });
      const p = await ctx.newPage();
      await p.goto(SITE + (lang === "en" ? "?lang=en" : ""), { waitUntil: "load" });
      await p.waitForTimeout(1500);
      // The first screen down to the hero buttons; the row of figures below it would be cut.
      await p.screenshot({ path: path.join(OUT, `site.${lang}.jpg`), type: "jpeg", quality: 84, clip: { x: 0, y: 0, width: 1440, height: 840 } });
      console.log(`site.${lang}.jpg`);
      await ctx.close();
    }
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
