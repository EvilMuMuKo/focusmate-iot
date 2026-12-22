#!/usr/bin/env node
/* Dependency-free Chrome DevTools Protocol smoke check for the live hardware dashboard. */
import { writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';

const args = new Map();
for (let i = 2; i < process.argv.length; i += 2) args.set(process.argv[i], process.argv[i + 1]);
const url = args.get('--url') || 'http://127.0.0.1:8787/';
const outDir = args.get('--out') || '/tmp/focusmate-shots';
const width = Number(args.get('--width') || 1440);
const height = Number(args.get('--height') || 1000);
const cdpBase = args.get('--cdp') || 'http://127.0.0.1:9222';
mkdirSync(outDir, { recursive: true });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function createTarget() {
  const endpoint = `${cdpBase}/json/new?${encodeURIComponent('about:blank')}`;
  let response = await fetch(endpoint, { method: 'PUT' });
  if (!response.ok) response = await fetch(endpoint);
  if (!response.ok) throw new Error(`CDP target creation failed: HTTP ${response.status}`);
  return response.json();
}

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.consoleMessages = [];
    this.exceptions = [];
  }
  async open() {
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });
    this.ws.addEventListener('message', (event) => this.handleMessage(event));
  }
  handleMessage(event) {
    const message = JSON.parse(event.data);
    if (message.id && this.pending.has(message.id)) {
      const { resolve, reject } = this.pending.get(message.id);
      this.pending.delete(message.id);
      if (message.error) reject(new Error(message.error.message));
      else resolve(message.result || {});
      return;
    }
    if (message.method === 'Runtime.consoleAPICalled') {
      this.consoleMessages.push({
        type: message.params.type,
        text: (message.params.args || []).map((arg) => arg.value ?? arg.description ?? '').join(' '),
      });
    }
    if (message.method === 'Runtime.exceptionThrown') {
      this.exceptions.push(message.params.exceptionDetails?.text || 'exceptionThrown');
    }
  }
  send(method, params = {}) {
    const id = this.nextId++;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`CDP timeout: ${method}`));
        }
      }, 10000);
    });
  }
  async evaluate(expression) {
    const result = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text || 'evaluation failed');
    return result.result?.value;
  }
  close() { try { this.ws.close(); } catch (_) {} }
}

const target = await createTarget();
const cdp = new CDP(target.webSocketDebuggerUrl);
await cdp.open();
await cdp.send('Page.enable');
await cdp.send('Runtime.enable');
await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 600 });
await cdp.send('Page.bringToFront');
await cdp.send('Page.navigate', { url });
await sleep(3400);

const dom = await cdp.evaluate(`(() => ({
  title: document.title,
  stateLabel: document.querySelector('#state-label')?.textContent?.trim() || '',
  distance: document.querySelector('#distance-value')?.textContent?.trim() || '',
  score: document.querySelector('#score-value')?.textContent?.trim() || '',
  sensorPill: document.querySelector('#pill-sensor')?.textContent?.trim() || '',
  cloudPill: document.querySelector('#pill-cloud')?.textContent?.trim() || '',
  uid: document.querySelector('#uid-value')?.textContent?.trim() || '',
  port: document.querySelector('#port-value')?.textContent?.trim() || '',
  calibration: document.querySelector('#calibration-value')?.textContent?.trim() || '',
  temperature: document.querySelector('#temp-value')?.textContent?.trim() || '',
  events: document.querySelectorAll('#event-list li').length,
  buttons: document.querySelectorAll('button').length,
  bodyHasUndefined: document.body.innerText.includes('undefined'),
  bodyHasNaN: document.body.innerText.includes('NaN'),
  canvasPixels: (() => {
    const canvas = document.querySelector('#trend-canvas');
    if (!canvas) return 0;
    const ctx = canvas.getContext('2d');
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    let nonZero = 0;
    for (let i = 3; i < data.length; i += 64) if (data[i] !== 0) nonZero += 1;
    return nonZero;
  })(),
}))()`);

const shotResult = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
writeFileSync(join(outDir, width < 600 ? 'dashboard-mobile.png' : 'dashboard-desktop.png'), Buffer.from(shotResult.data, 'base64'));

const errors = cdp.consoleMessages.filter((m) => m.type === 'error');
const warnings = cdp.consoleMessages.filter((m) => m.type === 'warning');
const populated = dom.distance !== '--' && dom.uid && dom.port.includes('/dev/') && dom.temperature !== '--';
const pass = populated && dom.buttons >= 4 && !dom.bodyHasUndefined && !dom.bodyHasNaN && dom.canvasPixels > 20 && errors.length === 0 && cdp.exceptions.length === 0;
const report = { pass, url, dom, populated, consoleErrors: errors, consoleWarnings: warnings, exceptions: cdp.exceptions };
console.log(JSON.stringify(report, null, 2));
cdp.close();
try { await fetch(`${cdpBase}/json/close/${target.id}`); } catch (_) {}
process.exit(pass ? 0 : 2);
