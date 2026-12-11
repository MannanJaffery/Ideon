// Render every docs/diagrams/*.svg to a 2x PNG next to it, using the Playwright already installed for the UI tests.
//   cd services/ui && node ../../docs/diagrams/render_png.mjs [outDir]
import { createRequire } from 'node:module';
import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const { chromium } = createRequire(join(process.cwd(), 'package.json'))('@playwright/test');
const here = dirname(fileURLToPath(import.meta.url));
const outDir = resolve(process.argv[2] ?? here);
const browser = await chromium.launch();
for (const f of readdirSync(here).filter((n) => n.endsWith('.svg'))) {
  const svg = readFileSync(join(here, f), 'utf8');
  const m = svg.match(/viewBox="0 0 (\d+) (\d+)"/);
  const page = await browser.newPage({ viewport: { width: +m[1], height: +m[2] }, deviceScaleFactor: 2 });
  await page.setContent(`<body style="margin:0">${svg}</body>`);
  await page.screenshot({ path: join(outDir, f.replace('.svg', '.png')), omitBackground: false });
  await page.close();
  console.log('rendered', f);
}
await browser.close();
