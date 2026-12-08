// Quick look at the interface in a plain browser, with the Tauri side mocked.
// Start 'npx vite' in app/, then: node e2e/smoke.cjs <file.pdf> [search words] [menus]
// Screenshots go to /tmp/e2e/. Needs Playwright with Chromium.
const { chromium } = require('playwright');
const fs = require('fs');
fs.mkdirSync('/tmp/e2e', { recursive: true });
const pdfPath = process.argv[2];
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
  page.on('console', m => console.log('console:', m.type(), m.text()));
  page.on('pageerror', e => console.log('pageerror:', e.message));
  const b64 = fs.readFileSync(pdfPath).toString('base64');
  await page.addInitScript(([b64, path]) => {
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    window.__TAURI_INTERNALS__ = {
      metadata: { currentWindow: { label: 'main' }, currentWebview: { windowLabel: 'main', label: 'main' } },
      transformCallback: (cb) => { const id = Math.random(); window['_' + id] = cb; return id; },
      invoke: async (cmd, args) => {
        if (cmd === 'engine_request') {
          if (args.method === 'version') return { engine: '0.1.0', pymupdf: 'x', python: 'y', mupdf: 'z', platform: 'mock' };
          if (args.method === 'recent.list') return { files: [{path:'/x/Report.pdf',name:'Report.pdf',page_count:3,opened_at:1,exists:true}] };
          if (args.method === 'settings.get') return { theme: 'system' };
          if (args.method === 'document.open') return { path, name: path.split('/').pop(), size_bytes: bytes.length, encrypted: false, needs_password: false, page_count: 2, doc_id: 'doc1', can_modify: true };
          return {};
        }
        if (cmd === 'startup_files') return [path];
        if (cmd === 'document_bytes') return bytes.buffer.slice(0);
        if (cmd === 'plugin:event|listen') return 1;
        return null;
      },
    };
  }, [b64, pdfPath]);
  await page.goto('http://localhost:1420/');
  await page.waitForTimeout(4000);
  await page.screenshot({ path: '/tmp/e2e/shot.png' });
  const info = await page.evaluate(() => {
    const tl = document.querySelector('.textLayer');
    const span = tl && tl.querySelector('span');
    return { tl: tl && getComputedStyle(tl).color + ' op=' + getComputedStyle(tl).opacity, span: span && getComputedStyle(span).color + ' ' + span.textContent, n: document.querySelectorAll('.page').length };
  });
  console.log(JSON.stringify(info));
  if (process.argv[4] === 'menus') {
    await page.click('.menu > button:has-text("View")');
    await page.waitForTimeout(300);
    await page.screenshot({ path: '/tmp/e2e/menu.png' });
    await page.keyboard.press('Escape');
    await page.click('.menu > button:has-text("Settings")');
    await page.click('.menu-item:has-text("Theme: dark")');
    await page.waitForTimeout(300);
    await page.click('.menu > button:has-text("Document")');
    await page.click('.menu-item:has-text("Properties")');
    await page.waitForTimeout(500);
    await page.screenshot({ path: '/tmp/e2e/dark.png' });
    await page.keyboard.press('Escape');
    await page.click('.menu > button:has-text("View")');
    await page.click('.menu-item:has-text("Two pages")');
    await page.waitForTimeout(800);
    await page.screenshot({ path: '/tmp/e2e/two.png' });
    console.log('theme', await page.evaluate(() => document.documentElement.dataset.theme));
  }
  if (process.argv[3]) { await page.fill('input[type=search]', process.argv[3]); await page.waitForTimeout(1500); await page.screenshot({ path: '/tmp/e2e/search.png' }); console.log(await page.textContent('.match-count')); }
  await browser.close();
})();
