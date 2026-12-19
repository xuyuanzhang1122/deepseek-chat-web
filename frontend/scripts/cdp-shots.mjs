import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import http from 'node:http';

const outDir = resolve('../frontend-redesign-shots');
mkdirSync(outDir, { recursive: true });

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}
function getJson(url) {
  return new Promise((resolveP, reject) => {
    http
      .get(url, (res) => {
        let d = '';
        res.on('data', (c) => (d += c));
        res.on('end', () => resolveP(JSON.parse(d)));
      })
      .on('error', reject);
  });
}
class Cdp {
  constructor(u) {
    this.u = u;
    this.id = 0;
    this.pending = new Map();
  }
  async connect() {
    this.ws = new WebSocket(this.u);
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res);
      this.ws.addEventListener('error', rej);
    });
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id && this.pending.has(msg.id)) {
        const { resolveP, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolveP(msg.result);
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolveP, reject) => {
      this.pending.set(id, { resolveP, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  close() {
    this.ws.close();
  }
}

async function withSession(width, height, port, fn) {
  const child = spawn(
    '/usr/bin/google-chrome',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--remote-debugging-port=' + port,
      '--user-data-dir=/tmp/cdp-' + port + '-' + Date.now(),
      '--window-size=' + width + ',' + height,
      'about:blank',
    ],
    { stdio: ['ignore', 'pipe', 'pipe'] },
  );
  for (let i = 0; i < 50; i++) {
    try {
      await getJson('http://127.0.0.1:' + port + '/json/version');
      break;
    } catch {
      await sleep(200);
    }
  }
  try {
    const targets = await getJson('http://127.0.0.1:' + port + '/json/list');
    const page = targets.find((t) => t.type === 'page') || targets[0];
    const cdp = new Cdp(page.webSocketDebuggerUrl);
    await cdp.connect();
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: width < 800,
    });
    await fn(cdp);
    cdp.close();
  } finally {
    child.kill('SIGKILL');
    await sleep(400);
  }
}

async function navigate(cdp, url) {
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');
  await cdp.send('Page.navigate', { url });
  await sleep(2500);
}
async function shot(cdp, file) {
  const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' });
  const out = resolve(outDir, file);
  writeFileSync(out, Buffer.from(data, 'base64'));
  console.log('wrote', out);
}
async function ev(cdp, expression) {
  const res = await cdp.send('Runtime.evaluate', {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (res.exceptionDetails) throw new Error(JSON.stringify(res.exceptionDetails));
  return res.result?.value;
}

function clickByLabel(label) {
  return (
    '(() => { const want = ' +
    JSON.stringify(label) +
    '; const nodes = Array.from(document.querySelectorAll("button")); const b = nodes.find((el) => (el.getAttribute("aria-label") || el.getAttribute("title") || "") === want); if (!b) { throw new Error("missing " + want + " titles=" + nodes.map(n=>n.getAttribute("aria-label")||n.getAttribute("title")||"").filter(Boolean).slice(0,20).join("|")); } b.click(); return true; })()'
  );
}

await withSession(1440, 900, 9240, async (cdp) => {
  await navigate(cdp, 'http://127.0.0.1:4173/?ui_mock=login');
  await shot(cdp, 'local-login-desktop.png');
  await navigate(cdp, 'http://127.0.0.1:4173/?ui_mock=1');
  await shot(cdp, 'verify-chat-desktop.png');
  await ev(cdp, "(() => { const bars = document.querySelectorAll('.ds-action-bar'); const el = bars[bars.length - 1]; el?.scrollIntoView({ block: 'center' }); })()");
  await sleep(400);
  await shot(cdp, 'verify-chat-actions-desktop.png');
  await ev(cdp, clickByLabel('账号与偏好设置'));
  await sleep(900);
  await shot(cdp, 'verify-settings-desktop.png');
});

await withSession(390, 844, 9241, async (cdp) => {
  await navigate(cdp, 'http://127.0.0.1:4173/?ui_mock=login');
  await shot(cdp, 'local-login-mobile.png');
  await navigate(cdp, 'http://127.0.0.1:4173/?ui_mock=1');
  await shot(cdp, 'verify-chat-mobile.png');
  await ev(cdp, "(() => { const bars = document.querySelectorAll('.ds-action-bar'); const el = bars[bars.length - 1]; el?.scrollIntoView({ block: 'center' }); })()");
  await sleep(400);
  await shot(cdp, 'verify-chat-actions-mobile.png');
  await ev(cdp, clickByLabel('打开会话列表'));
  await sleep(900);
  await shot(cdp, 'verify-drawer-mobile.png');
  await ev(cdp, clickByLabel('账号与偏好设置'));
  await sleep(900);
  await shot(cdp, 'verify-settings-mobile.png');
});

console.log('all shots ok');
