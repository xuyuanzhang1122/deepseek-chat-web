import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import http from 'node:http';

const outDir = resolve('../frontend-redesign-shots');
mkdirSync(outDir, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const getJson = (url) => new Promise((res, rej) => {
  http.get(url, (r) => { let d = ''; r.on('data', (c) => (d += c)); r.on('end', () => res(JSON.parse(d))); }).on('error', rej);
});
class Cdp {
  constructor(u) { this.u = u; this.id = 0; this.pending = new Map(); }
  async connect() {
    this.ws = new WebSocket(this.u);
    await new Promise((res, rej) => { this.ws.addEventListener('open', res); this.ws.addEventListener('error', rej); });
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id && this.pending.has(msg.id)) { const p = this.pending.get(msg.id); this.pending.delete(msg.id); msg.error ? p.rej(new Error(JSON.stringify(msg.error))) : p.res(msg.result); }
    });
  }
  send(method, params = {}) { const id = ++this.id; return new Promise((res, rej) => { this.pending.set(id, { res, rej }); this.ws.send(JSON.stringify({ id, method, params })); }); }
}
async function run(width, height, port, file) {
  const child = spawn('/usr/bin/google-chrome', ['--headless=new', '--no-sandbox', '--disable-gpu', '--remote-debugging-port=' + port, '--user-data-dir=/tmp/cdp-p2-' + port + '-' + Date.now(), 'about:blank'], { stdio: 'ignore' });
  for (let i = 0; i < 50; i++) { try { await getJson('http://127.0.0.1:' + port + '/json/version'); break; } catch { await sleep(200); } }
  try {
    const targets = await getJson('http://127.0.0.1:' + port + '/json/list');
    const page = targets.find((t) => t.type === 'page') || targets[0];
    const cdp = new Cdp(page.webSocketDebuggerUrl);
    await cdp.connect();
    await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 800 });
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Page.navigate', { url: 'http://localhost:5199/?ui_mock=1' });
    await sleep(3000);
    const info = await cdp.send('Runtime.evaluate', { returnByValue: true, expression: `(() => {
      const btns = Array.from(document.querySelectorAll('button[aria-expanded]')).filter((b) => /运行 Python|写入文件|列出文件|运行 Shell/.test(b.textContent || ''));
      btns.forEach((b) => b.click());
      return { steps: btns.length, panel: document.body.innerText.includes('工具执行'), objectObject: document.body.innerText.includes('[object Object]') };
    })()` });
    console.log(file, JSON.stringify(info.result.value));
    await sleep(600);
    await cdp.send('Runtime.evaluate', { expression: `(() => { const el = Array.from(document.querySelectorAll('*')).find((n) => n.childElementCount === 0 && n.textContent === '工具执行'); el && el.scrollIntoView({ block: 'start' }); window.scrollBy(0, -80); })()` });
    await sleep(500);
    const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(resolve(outDir, file), Buffer.from(data, 'base64'));
    console.log('wrote', resolve(outDir, file));
  } finally {
    child.kill('SIGKILL');
  }
}
await run(1280, 1100, 9261, 'phase2-tool-panel-desktop.png');
await run(390, 1200, 9262, 'phase2-tool-panel-mobile.png');
