#!/usr/bin/env node
/* Dependency-free Chrome DevTools Protocol check for the Scenario Intelligence Lab. */
import { writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';

const args = new Map();
for (let i = 2; i < process.argv.length; i += 2) args.set(process.argv[i], process.argv[i + 1]);
const url = args.get('--url') || 'http://127.0.0.1:8787/lab';
const outDir = args.get('--out') || '/tmp/focusmate-shots';
const width = Number(args.get('--width') || 1440);
const height = Number(args.get('--height') || 1000);
const cdpBase = args.get('--cdp') || 'http://127.0.0.1:9222';
mkdirSync(outDir, { recursive: true });

function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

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
    this.events = [];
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
    this.events.push(message);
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
await sleep(2600);

async function shot(name) {
  const result = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
  writeFileSync(join(outDir, name), Buffer.from(result.data, 'base64'));
}

const initial = await cdp.evaluate(`(() => ({
  title: document.title,
  scenarioTabs: document.querySelectorAll('.scenario-tab').length,
  scenarioCards: document.querySelectorAll('.scenario-card').length,
  metricTiles: document.querySelectorAll('.metric-tile').length,
  signalRows: document.querySelectorAll('.signal-row').length,
  events: document.querySelectorAll('#event-list li').length,
  activeTitle: document.querySelector('#active-title')?.textContent || '',
  stateLabel: document.querySelector('#state-label')?.textContent || '',
  bodyHasUndefined: document.body.innerText.includes('undefined'),
  bodyHasNaN: document.body.innerText.includes('NaN'),
  scrollHeight: document.documentElement.scrollHeight,
  viewportWidth: window.innerWidth,
}))()`);

await shot(width < 600 ? 'lab-mobile-top.png' : 'lab-desktop-top.png');
await cdp.evaluate(`document.querySelector('#scenarios')?.scrollIntoView({block:'start'})`);
await sleep(350);
await shot(width < 600 ? 'lab-mobile-candidates.png' : 'lab-desktop-candidates.png');
await cdp.evaluate(`document.querySelector('#stage')?.scrollIntoView({block:'start'})`);
await sleep(500);
await shot(width < 600 ? 'lab-mobile-stage.png' : 'lab-desktop-stage.png');

const variantChecks = [];
await cdp.evaluate(`document.querySelectorAll('.scenario-tab')[0]?.click()`);
await sleep(450);
await cdp.evaluate(`document.querySelectorAll('.variant-tab')[1]?.click()`);
await sleep(520);
variantChecks.push(await cdp.evaluate(`(() => ({
  scenario: 'desk',
  variantTabs: document.querySelectorAll('.variant-tab').length,
  activeTitle: document.querySelector('#active-title')?.textContent || '',
  badge: document.querySelector('#scene-badge')?.textContent || '',
  selectedVariant: document.querySelector('.variant-tab[aria-selected="true"]')?.textContent || '',
  metricTiles: document.querySelectorAll('.metric-tile').length,
  hasUndefined: document.body.innerText.includes('undefined'),
  hasNaN: document.body.innerText.includes('NaN'),
}))()`));
await shot(width < 600 ? 'lab-mobile-variant.png' : 'lab-desktop-variant.png');
await cdp.evaluate(`document.querySelectorAll('.scenario-tab')[2]?.click()`);
await sleep(520);
await cdp.evaluate(`document.querySelectorAll('.variant-tab')[2]?.click()`);
await sleep(560);
variantChecks.push(await cdp.evaluate(`(() => ({
  scenario: 'roompulse',
  variantTabs: document.querySelectorAll('.variant-tab').length,
  activeTitle: document.querySelector('#active-title')?.textContent || '',
  badge: document.querySelector('#scene-badge')?.textContent || '',
  selectedVariant: document.querySelector('.variant-tab[aria-selected="true"]')?.textContent || '',
  overlapCopyVisible: document.body.innerText.includes('重叠峰'),
  metricTiles: document.querySelectorAll('.metric-tile').length,
  hasUndefined: document.body.innerText.includes('undefined'),
  hasNaN: document.body.innerText.includes('NaN'),
}))()`));
await shot(width < 600 ? 'lab-mobile-overlap.png' : 'lab-desktop-overlap.png');

const scenarioStates = [];
for (const index of [1, 2, 0]) {
  await cdp.evaluate(`document.querySelectorAll('.scenario-tab')[${index}]?.click()`);
  await sleep(550);
  scenarioStates.push(await cdp.evaluate(`(() => ({
    index: ${index},
    activeTitle: document.querySelector('#active-title')?.textContent || '',
    stateLabel: document.querySelector('#state-label')?.textContent || '',
    signalRows: document.querySelectorAll('.signal-row').length,
    metricTiles: document.querySelectorAll('.metric-tile').length,
    hasUndefined: document.body.innerText.includes('undefined'),
    hasNaN: document.body.innerText.includes('NaN'),
  }))()`));
}
await shot(width < 600 ? 'lab-mobile-scenarios.png' : 'lab-desktop-scenarios.png');

await cdp.evaluate(`document.querySelector('#chain')?.scrollIntoView({block:'start'})`);
await sleep(400);
await shot(width < 600 ? 'lab-mobile-chain.png' : 'lab-desktop-chain.png');
await cdp.evaluate(`document.querySelector('#monitoring')?.scrollIntoView({block:'start'})`);
await sleep(500);
await shot(width < 600 ? 'lab-mobile-monitoring.png' : 'lab-desktop-monitoring.png');
await cdp.evaluate(`document.querySelector('.stress-panel')?.scrollIntoView({block:'center'})`);
await sleep(350);
await shot(width < 600 ? 'lab-mobile-stress.png' : 'lab-desktop-stress.png');

const interaction = await cdp.evaluate(`(() => {
  const range = document.querySelector('#scrub-range');
  const before = range?.value;
  if (range) {
    range.value = '500';
    range.dispatchEvent(new Event('input', { bubbles: true }));
  }
  document.querySelector('#motion-toggle')?.click();
  return {
    scrubBefore: before,
    scrubAfter: range?.value,
    timeReadout: document.querySelector('#time-readout')?.textContent || '',
    motionPressed: document.querySelector('#motion-toggle')?.getAttribute('aria-pressed'),
  };
})()`);
await sleep(350);



const fps = await cdp.evaluate(`new Promise((resolve) => {
  let frames = 0;
  const start = performance.now();
  function count() {
    frames += 1;
    if (performance.now() - start < 700) requestAnimationFrame(count);
    else resolve(Math.round(frames * 1000 / (performance.now() - start)));
  }
  requestAnimationFrame(count);
})`);

const keyboard = await cdp.evaluate(`(() => {
  const tabs = Array.from(document.querySelectorAll('.scenario-tab'));
  if (!tabs.length) return { pass: false, reason: 'missing tabs' };
  tabs[0].focus();
  tabs[0].dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
  const active = document.activeElement;
  return {
    pass: active === tabs[1] && tabs[1].getAttribute('aria-selected') === 'true',
    activeText: active?.textContent || '',
    selected: tabs.map((tab) => tab.getAttribute('aria-selected')),
  };
})()`);

const accessibilityMedia = {};
for (const [name, value, query] of [
  ['prefers-reduced-motion', 'reduce', '(prefers-reduced-motion: reduce)'],
  ['prefers-reduced-transparency', 'reduce', '(prefers-reduced-transparency: reduce)'],
  ['prefers-contrast', 'more', '(prefers-contrast: more)'],
]) {
  await cdp.send('Emulation.setEmulatedMedia', { features: [{ name, value }] });
  accessibilityMedia[name] = await cdp.evaluate(`matchMedia(${JSON.stringify(query)}).matches`);
}
await cdp.send('Emulation.setEmulatedMedia', { features: [] });

const errors = cdp.consoleMessages.filter((m) => m.type === 'error');
const warnings = cdp.consoleMessages.filter((m) => m.type === 'warning');
const report = {
  url,
  viewport: { width, height },
  initial,
  variantChecks,
  scenarioStates,
  interaction,
  fps,
  keyboard,
  accessibilityMedia,
  consoleErrors: errors,
  consoleWarnings: warnings,
  exceptions: cdp.exceptions,
  pass: Boolean(
    initial.title.includes('FocusMate Scenario Intelligence Lab') &&
    initial.scenarioTabs === 3 && initial.scenarioCards === 3 &&
    initial.metricTiles >= 5 && initial.signalRows >= 5 &&
    !initial.bodyHasUndefined && !initial.bodyHasNaN &&
    scenarioStates.every((s) => s.signalRows >= 5 && !s.hasUndefined && !s.hasNaN) &&
    variantChecks.length === 2 && variantChecks.every((s) => s.metricTiles >= 5 && !s.hasUndefined && !s.hasNaN) &&
    variantChecks[0]?.variantTabs === 2 && variantChecks[0]?.activeTitle.includes('路人') &&
    variantChecks[1]?.variantTabs === 4 && variantChecks[1]?.activeTitle.includes('尾随') && variantChecks[1]?.overlapCopyVisible &&
    fps >= 45 && keyboard.pass && accessibilityMedia['prefers-reduced-motion'] && accessibilityMedia['prefers-reduced-transparency'] && accessibilityMedia['prefers-contrast'] &&
    errors.length === 0 && cdp.exceptions.length === 0
  ),
};
writeFileSync(join(outDir, width < 600 ? 'lab-mobile-report.json' : 'lab-desktop-report.json'), JSON.stringify(report, null, 2));
console.log(JSON.stringify(report, null, 2));
cdp.close();
try { await fetch(`${cdpBase}/json/close/${target.id}`); } catch (_) {}
process.exit(report.pass ? 0 : 2);
