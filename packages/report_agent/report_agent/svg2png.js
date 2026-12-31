// SVG -> PNG with headless Chrome (the puppeteer that mermaid-cli already installs).
// Used for graphviz diagrams so CSS drop shadows give the boxes depth (graphviz has no shadows).
//   node svg2png.js in.svg out.png <scale> [chrome executable]
const fs = require("fs");
const puppeteer = require("puppeteer");

(async () => {
  const [svgPath, outPath, scale, exe] = process.argv.slice(2);
  const svg = fs.readFileSync(svgPath, "utf8");
  const opts = { args: ["--no-sandbox", "--disable-setuid-sandbox"] };
  if (exe) opts.executablePath = exe;
  let browser;
  try { browser = await puppeteer.launch({ ...opts, headless: "shell" }); }
  catch (e) { browser = await puppeteer.launch({ ...opts, headless: true }); }
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 800, height: 600, deviceScaleFactor: Number(scale) || 2 });
    await page.setContent(
      `<html><body style="margin:0;background:#fff"><div id="d" style="display:inline-block;padding:14px">${svg}</div></body></html>`);
    const el = await page.$("#d");
    await el.screenshot({ path: outPath });
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error("error: " + e.message); process.exit(1); });
