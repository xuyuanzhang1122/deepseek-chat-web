import { spawn } from 'node:child_process';
import { mkdirSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';

const outDir = resolve('../frontend-redesign-shots');
mkdirSync(outDir, { recursive: true });

const chrome = '/usr/bin/google-chrome';
const base = 'http://127.0.0.1:4173';

async function sleep(ms) {
  await new Promise((r) => setTimeout(r, ms));
}

function runChrome(args) {
  return new Promise((resolvePromise, reject) => {
    const child = spawn(chrome, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    let err = '';
    child.stderr.on('data', (d) => {
      err += d.toString();
    });
    child.on('exit', (code) => {
      if (code === 0) resolvePromise(null);
      else reject(new Error(`chrome exit ${code}: ${err.slice(-500)}`));
    });
  });
}

async function shot({ url, file, width, height, actions }) {
  const out = resolve(outDir, file);
  // Use remote debugging for click actions via a small CDP script would be heavy.
  // For interactive states we use a data URL bootstrap page that opens mock and clicks via puppeteer-less CDP.
  const args = [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--hide-scrollbars',
    `--window-size=${width},${height}`,
    `--screenshot=${out}`,
    `--virtual-time-budget=8000`,
    url,
  ];
  await runChrome(args);
  console.log('wrote', out, existsSync(out));
}

// Simple shots first
await shot({
  url: `${base}/?ui_mock=login`,
  file: 'local-login-desktop.png',
  width: 1440,
  height: 900,
});
await shot({
  url: `${base}/?ui_mock=login`,
  file: 'local-login-mobile.png',
  width: 390,
  height: 844,
});
await shot({
  url: `${base}/?ui_mock=1`,
  file: 'local-chat-desktop.png',
  width: 1440,
  height: 900,
});
await shot({
  url: `${base}/?ui_mock=1`,
  file: 'local-chat-mobile.png',
  width: 390,
  height: 844,
});

console.log('basic shots done');
