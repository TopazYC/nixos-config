// Launch once with a private Chromium debugging pipe. No TCP listener or trace files.
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve as absolute } from 'node:path';
import { setTimeout as wait } from 'node:timers/promises';
import { createInterface } from 'node:readline/promises';

const [binary = 'codex-desktop', mode] = process.argv.slice(2);
if (mode && mode !== '--demo') throw Error('Usage: node chatgpt-perf.mjs [codex-desktop [--demo]]');
const temp = mode ? mkdtempSync(join(tmpdir(), 'chatgpt-perf-')) : null;
const env = { ...process.env };
const args = ['--remote-debugging-pipe'];
if (temp) {
  Object.assign(env, {
    HOME: temp, CODEX_HOME: temp + '/codex', XDG_CONFIG_HOME: temp + '/config',
    XDG_STATE_HOME: temp + '/state', XDG_CACHE_HOME: temp + '/cache',
    XDG_DATA_HOME: temp + '/data', CODEX_LINUX_DISABLE_USAGE_REPORTING: '1',
  });
  delete env.OPENAI_API_KEY;
  args.push('--user-data-dir=' + temp + '/profile');
}

const app = spawn(binary.includes('/') ? absolute(binary) : binary, args, {
  cwd: temp ?? env.HOME, env, stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'],
});
const [, , , input, output] = app.stdio;
let serial = 0;
const pending = new Map();
function call(method, params = {}, sessionId) {
  return new Promise((resolve, reject) => {
    if (!input.writable) return reject(Error('ChatGPT debugging pipe closed'));
    const id = ++serial;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(Error(method + ' timed out'));
    }, 45000);
    pending.set(id, ({ result, error }) => {
      clearTimeout(timer);
      if (error) reject(Error(method + ' failed'));
      else resolve(result);
    });
    input.write(JSON.stringify({ id, method, params, sessionId }) + '\0');
  });
}

let tail = '';
output.setEncoding('utf8').on('data', chunk => {
  const messages = (tail + chunk).split('\0');
  tail = messages.pop();
  for (const msg of messages) {
    const reply = JSON.parse(msg);
    pending.get(reply.id)?.(reply);
    pending.delete(reply.id);
  }
});
function disconnected() {
  for (const done of pending.values()) done({ error: true });
  pending.clear();
}
input.on('error', disconnected);
output.on('error', disconnected);
app.on('error', disconnected);
app.on('close', () => {
  disconnected();
  // Chromium helpers can finish flushing caches after the main process exits.
  if (temp) setTimeout(() => rmSync(temp, { recursive: true, force: true, maxRetries: 3 }), 2500);
  terminal?.close();
});

// Executed in the app renderer. Only timings and counts cross the pipe.
async function sample(demo) {
  let box;
  if (demo) {
    box = document.createElement('div');
    box.style.cssText = 'position:fixed;inset:0;z-index:2147483647;overflow:auto;background:#202124;color:white';
    for (let i = 0; i < 500; i++) {
      const row = document.createElement('article');
      row.style.cssText = 'max-width:720px;margin:32px auto;padding:16px;border-radius:16px;background:#333';
      row.innerHTML = '<strong>Scroll test ' + i + '</strong><p>' +
        'Sample message with <em>formatted</em> text and <code>inline code</code>. '.repeat(16) + '</p>';
      box.append(row);
    }
    document.body.append(box);
    await new Promise(resolve => setTimeout(resolve, 500));
  }

  const turn = '[data-chatgpt-conversation-turn-id]';
  const frames = [], switches = [];
  let pendingSwitch, last, longTasks = 0, hidden = document.hidden, clicks = 0;
  const tasks = new PerformanceObserver(list => { longTasks += list.getEntries().length; });
  tasks.observe({ type: 'longtask' });
  function clicked(event) {
    if (!event.target.closest('[data-app-action-sidebar-thread-id]')) return;
    clicks++;
    pendingSwitch = { at: event.timeStamp, previous: document.querySelector(turn)?.getAttribute('data-chatgpt-conversation-turn-id') };
  }
  document.addEventListener('click', clicked, true);
  const start = performance.now();
  let animation;
  function frame(now) {
    if (last !== undefined) frames.push(now - last);
    last = now;
    hidden ||= document.hidden;
    if (box) box.scrollTop = (now - start) * 4;
    if (pendingSwitch) {
      const row = document.querySelector(turn);
      if (row && row.getAttribute('data-chatgpt-conversation-turn-id') !== pendingSwitch.previous &&
          row.getClientRects().length) {
        switches.push(performance.now() - pendingSwitch.at);
        pendingSwitch = null;
      }
    }
    animation = requestAnimationFrame(frame);
  }
  animation = requestAnimationFrame(frame);
  await new Promise(resolve => setTimeout(resolve, 30000));
  cancelAnimationFrame(animation);
  document.removeEventListener('click', clicked, true);
  longTasks += tasks.takeRecords().length;
  tasks.disconnect();
  function stats(data) {
    data.sort((a, b) => a - b);
    const p = n => data.length ? +data[Math.ceil(n * data.length) - 1].toFixed(1) : null;
    return { count: data.length, p50: p(.50), p95: p(.95), p99: p(.99), max: p(1) };
  }
  const result = {
    viewport: [innerWidth, innerHeight, devicePixelRatio], hidden,
    frameMs: stats(frames), slowFramePercent: frames.length ?
      +(100 * frames.filter(ms => ms > 33.33).length / frames.length).toFixed(2) : null,
    longTasks, clicks, switchToNewRowMs: stats(switches),
    mountedTurns: document.querySelectorAll(turn).length,
  };
  box?.remove();
  return result;
}

let terminal;
async function measure() {
  const { targetInfos } = await call('Target.getTargets');
  const pages = targetInfos.filter(t => t.type === 'page' && t.url.startsWith('app://-/'));
  if (pages.length !== 1) throw Error('Expected one ChatGPT app window');
  const { sessionId } = await call('Target.attachToTarget', { targetId: pages[0].targetId, flatten: true });
  const send = (name, params) => call(name, params, sessionId);
  // Niri may tile each new test window differently.
  if (temp) await send('Emulation.setDeviceMetricsOverride', {
    width: 720, height: 720, deviceScaleFactor: 1.5, mobile: false,
  });
  await send('Performance.enable');
  async function metrics() {
    const { metrics } = await send('Performance.getMetrics');
    return Object.fromEntries(metrics.map(m => [m.name, m.value]));
  }
  const before = await metrics();
  const { result, exceptionDetails } = await send('Runtime.evaluate', {
    expression: '(' + sample.toString() + ')(' + Boolean(temp) + ')', awaitPromise: true, returnByValue: true,
  });
  if (exceptionDetails) throw Error('Renderer measurement failed');
  const after = await metrics();
  await call('Target.detachFromTarget', { sessionId });
  const report = result.value;
  report.domNodes = [before.Nodes, after.Nodes];
  report.heapMiB = [before, after].map(m => Math.round(m.JSHeapUsedSize / 1048576));
  for (const key of ['LayoutDuration', 'RecalcStyleDuration', 'ScriptDuration', 'TaskDuration']) {
    report[key + 'Ms'] = Math.round((after[key] - before[key]) * 1000);
  }
  console.log(JSON.stringify(report, null, 2));
}

try {
  await wait(6000);
  if (app.exitCode !== null) throw Error('Quit existing ChatGPT instances first');
  const { gpu, commandLine } = await call('SystemInfo.getInfo');
  const { gpu_compositing, rasterization, opengl } = gpu.featureStatus;
  console.log({ ozone: commandLine.match(/--ozone-platform=(\w+)/)?.[1],
    renderer: gpu.auxAttributes.glRenderer, gpu_compositing, rasterization, opengl });
  if (temp) {
    await measure();
  } else {
    terminal = createInterface({ input: process.stdin, output: process.stdout });
    terminal.setPrompt('Open one Chat, press Enter, then return to ChatGPT within 4s for a 30s sample. Quit the app to finish. ');
    terminal.prompt();
    for await (const line of terminal) {
      if (line.trim()) {
        terminal.prompt();
        continue;
      }
      await wait(4000);
      if (app.exitCode !== null) break;
      await measure();
      terminal.prompt();
    }
  }
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
} finally {
  terminal?.close();
  if (temp && app.exitCode === null) app.kill('SIGTERM');
}
