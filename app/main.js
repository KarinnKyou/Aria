'use strict';

const electron = require('electron');
if (!electron || typeof electron !== 'object' || !electron.app) {
  process.stderr.write(
    'Aria desktop shell must run under Electron. Unset ELECTRON_RUN_AS_NODE and run "pnpm start".\n',
  );
  process.exit(1);
}


const {
  app,
  BrowserWindow,
  Tray,
  Menu,
  globalShortcut,
  session,
  screen,
  shell,
  dialog,
  nativeImage,
  nativeTheme,
} = electron;
const fs = require('node:fs');
const path = require('node:path');

const {
  paths,
  pathError,
  repoRootSource,
  ensureRuntimeDirs,
} = require('./lib/paths');
const { Supervisor } = require('./lib/supervisor');
const { startShellServer } = require('./lib/shellserver');

if (pathError) {
  app.whenReady().then(() => {
    process.stderr.write(`Aria 路径错误：${pathError.message}\n`);
    dialog.showErrorBox('Aria 无法启动', pathError.message);
    app.exit(1);
  });
  return;
}

// Load the console over http; a file:// or bundled copy breaks the derived WS URL.
const CONSOLE_URL = 'http://127.0.0.1:8420/console/';
const TRACE_URL = 'http://127.0.0.1:8420/scope/panel/flow/';
const TRACE_SIZE = { width: 1280, height: 800 };
const WINDOW_WIDTH = 1280;
const WINDOW_HEIGHT = 860;
const HEALTH_POLL_MS = 2000;

const CONSOLE_DISPLAY_ENV = process.env.ARIA_CONSOLE_DISPLAY;
const consoleDisplay = parseConsoleDisplay(
  CONSOLE_DISPLAY_ENV === undefined || CONSOLE_DISPLAY_ENV.trim() === ''
    ? 'auto'
    : CONSOLE_DISPLAY_ENV,
);

// Must be set before app ready, or Chromium blocks reminder audio (autoplay policy).
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');
app.commandLine.appendSwitch('allow-file-access-from-files');

app.setName('Aria');
if (process.platform === 'win32') app.setAppUserModelId('com.aria.desktop');

let mainWindow = null;
let tray = null;
let supervisor = null;
let shellServer = null;
let shellBaseUrl = '';
let shellLoaded = false;
let shellLoadPromise = null;
let consoleFrameLoaded = false;
let focusFrameBusy = false;
let isQuitting = false;
let quitting = false;
let consoleLoaded = false;
let awakeningDelivered = false;
let stackUp = false;
let booting = true;
let healthTimer = null;
let healthBusy = false;
let retryTimer = null;
let restarting = false;
let stopBusy = false;
let activePlan = null;

function log(message) {
  const line = `[${new Date().toISOString()}] ${message}`;
  try {
    fs.appendFileSync(paths.shellLog, `${line}\n`);
  } catch {
  }
  try {
    process.stdout.write(`${line}\n`);
  } catch {
  }
}

process.on('uncaughtException', (error) => {
  log(`uncaught exception: ${error.stack || error.message || error}`);
});
process.on('unhandledRejection', (reason) => {
  log(`unhandled rejection: ${reason?.stack || reason}`);
});


function readAutostartCommand(argv) {
  const arg = argv.find((value) => value.startsWith('--autostart='));
  if (!arg) return '';
  const value = arg.slice('--autostart='.length).trim().toLowerCase();
  return ['on', 'off', 'status'].includes(value) ? value : '';
}

function loginItemSpec() {
  const spec = {};
  if (process.platform === 'win32') {
    spec.path = process.execPath;
    spec.args = app.isPackaged ? [] : [app.getAppPath()];
  }
  return spec;
}

function setLoginItem(enabled) {
  app.setLoginItemSettings({ openAtLogin: enabled, ...loginItemSpec() });
}

function getLoginItemState() {
  return app.getLoginItemSettings(loginItemSpec());
}

function runAutostartCommand(command) {
  try {
    if (command === 'on') setLoginItem(true);
    if (command === 'off') setLoginItem(false);
    const settings = getLoginItemState();
    log(`autostart command=${command} openAtLogin=${settings.openAtLogin}`);
    process.stdout.write(`${JSON.stringify({
      command,
      openAtLogin: settings.openAtLogin,
      executableWillLaunchAtLogin: settings.executableWillLaunchAtLogin,
    })}\n`);
  } catch (error) {
    process.stderr.write(`autostart failed: ${error.message}\n`);
    app.exit(1);
    return;
  }
  app.exit(0);
}

function readThemeCommand(argv) {
  for (let i = 0; i < argv.length; i += 1) {
    const arg = String(argv[i] || "");
    const value = arg.startsWith("--theme=")
      ? arg.slice("--theme=".length)
      : arg === "--theme" ? String(argv[i + 1] || "") : "";
    if (!value) continue;
    const mode = value.trim().toLowerCase();
    return ["light", "dark", "system"].includes(mode) ? mode : "system";
  }
  return "system";
}

const launchTheme = readThemeCommand(process.argv);
const launchDark = launchTheme === "dark"
  || (launchTheme === "system" && nativeTheme.shouldUseDarkColors);
const windowBackground = launchDark ? "#0b0b0c" : "#e5e3df";
const autostartCommand = readAutostartCommand(process.argv);

const cliArgs = process.argv.slice(1);
const fakeMode = cliArgs.includes('--fake');
const backendOnly = cliArgs.includes('--backend-only');
if (fakeMode) {
  process.env.ARIA_LLM = 'fake';
  process.env.ARIA_TTS = 'fake';
  process.env.ARIA_STT = 'fake';
}


function escapeHtml(value) {
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function statusPage(title, detail) {
  const html = `<!doctype html>
<html lang="zh"><head><meta charset="utf-8"><title>Aria</title>
<style>
  html,body{height:100%;margin:0;background:#12151f;color:#e7e9f0;
    font:16px/1.6 "Segoe UI",system-ui,sans-serif;display:grid;place-items:center}
  main{max-width:640px;padding:32px;text-align:center}
  h1{font-size:20px;font-weight:600;letter-spacing:.02em;margin:0 0 12px}
  p{color:#9aa1b5;white-space:pre-wrap;margin:0;font-size:13px}
  .ring{width:56px;height:56px;border-radius:50%;border:2px solid #3a4055;
    border-top-color:#fff;margin:0 auto 24px;animation:spin 1.2s linear infinite}
  @keyframes spin{to{transform:rotate(360deg)}}
</style></head>
<body><main><div class="ring"></div><h1>${escapeHtml(title)}</h1>
<p>${escapeHtml(detail)}</p></main></body></html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

function showStatus(title, detail) {
  if (!mainWindow) return;
  consoleLoaded = false;
  shellLoaded = false;
  consoleFrameLoaded = false;
  mainWindow.loadURL(statusPage(title, detail)).catch(() => {
  });
}

function parseConsoleDisplay(raw) {
  const value = String(raw ?? '').trim() || 'primary';
  const lower = value.toLowerCase();
  if (lower === 'off') return { mode: 'off', raw: value };
  if (lower === 'primary') return { mode: 'primary', raw: value };
  if (/^\d+$/.test(value)) return { mode: 'index', index: Number(value), raw: value };

  const compact = value.replace(/\s+/g, '');
  const rect = compact.match(/^(-?\d+),(-?\d+),(\d+),(\d+)$/);
  if (rect) {
    const width = Number(rect[3]);
    const height = Number(rect[4]);
    if (width > 0 && height > 0) {
      return {
        mode: 'rect',
        rect: { x: Number(rect[1]), y: Number(rect[2]), width, height },
        raw: value,
      };
    }
  }

  if (lower === 'auto') return { mode: 'auto', raw: value };
  return { mode: 'auto', raw: value, invalid: true };
}

function normalWindowRect(primary) {
  const area = primary.workArea;
  const width = Math.min(WINDOW_WIDTH, area.width);
  const height = Math.min(WINDOW_HEIGHT, area.height);
  return {
    x: area.x + Math.round((area.width - width) / 2),
    y: area.y + Math.round((area.height - height) / 2),
    width,
    height,
  };
}

function displayForRect(displays, rect) {
  const cx = rect.x + Math.floor(rect.width / 2);
  const cy = rect.y + Math.floor(rect.height / 2);
  return displays.find((display) => {
    const area = display.bounds;
    return cx >= area.x && cx < area.x + area.width
      && cy >= area.y && cy < area.y + area.height;
  });
}

function buildWindowPlan({ forShow = false } = {}) {
  const primary = screen.getPrimaryDisplay();
  const displays = screen.getAllDisplays();
  if (process.env.ARIA_CONSOLE_WALL !== '1') {
    const hdmi = displays.find((d) => d.id !== primary.id) || primary;
    const width = Math.min(hdmi.bounds.width, primary.workArea.width);
    const height = Math.min(hdmi.bounds.height, primary.workArea.height);
    const rect = {
      x: Math.round(primary.workArea.x + (primary.workArea.width - width) / 2),
      y: Math.round(primary.workArea.y + (primary.workArea.height - height) / 2),
      width, height,
    };
    return {
      mode: 'windowed', reason: 'env-window', rect,
      frame: false, skipTaskbar: process.env.ARIA_CONSOLE_TASKBAR !== '1',
      alwaysOnTop: false,
      targetId: primary.id, targetLabel: primary.label || '',
      displayBounds: primary.bounds, displayWorkArea: primary.workArea,
    };
  }
  const setting = consoleDisplay;
  let target = primary;
  let mode = 'normal';
  let reason = 'primary';
  let rect = normalWindowRect(primary);

  if (setting.mode === 'off') {
    if (!forShow) return null;
    reason = 'off-open';
  } else if (setting.mode === 'primary') {
    reason = 'primary';
  } else if (setting.mode === 'index') {
    const index = setting.index - 1;
    if (index >= 0 && index < displays.length) {
      target = displays[index];
      mode = 'wall';
      reason = `index:${setting.index}`;
      rect = target.workArea;
    } else {
      reason = `index-out-of-range:${setting.index}`;
    }
  } else if (setting.mode === 'rect') {
    target = displayForRect(displays, setting.rect) || primary;
    mode = 'wall';
    reason = 'rect';
    rect = setting.rect;
  } else {
    target = displays.find((display) => display.id !== primary.id
      && display.bounds.y >= primary.bounds.y + primary.bounds.height)
      || displays.find((display) => display.id !== primary.id)
      || primary;
    mode = target.id === primary.id ? 'normal' : 'wall';
    reason = 'auto';
    if (mode === 'wall') rect = target.workArea;
  }

  if (mode === 'wall') {
    return {
      mode,
      reason,
      rect,
      frame: false,
      skipTaskbar: true,
      alwaysOnTop: process.env.ARIA_CONSOLE_TOPMOST === '1',
      targetId: target.id,
      targetLabel: target.label || '',
      displayBounds: target.bounds,
      displayWorkArea: target.workArea,
    };
  }

  return {
    mode: 'normal',
    reason,
    rect: normalWindowRect(primary),
    frame: true,
    skipTaskbar: false,
    alwaysOnTop: false,
    targetId: primary.id,
    targetLabel: primary.label || '',
    displayBounds: primary.bounds,
    displayWorkArea: primary.workArea,
  };
}

function displayInventory() {
  const primary = screen.getPrimaryDisplay();
  return screen.getAllDisplays().map((display, index) => ({
    index: index + 1,
    id: display.id,
    primary: display.id === primary.id,
    label: display.label || '',
    bounds: display.bounds,
    workArea: display.workArea,
    scaleFactor: display.scaleFactor,
  }));
}

function logDisplayState(context, plan) {
  const windowInfo = mainWindow ? {
    bounds: mainWindow.getBounds(),
    visible: mainWindow.isVisible(),
    alwaysOnTop: mainWindow.isAlwaysOnTop(),
  } : null;
  log(`[display] summary ${context} mode=${plan ? plan.mode : 'none'} `
    + `reason=${plan ? plan.reason : 'none'} target=${plan ? plan.targetId : 'none'} `
    + `windowBounds=${windowInfo ? JSON.stringify(windowInfo.bounds) : 'none'}`);
  log(`[display] ${context} setting=${JSON.stringify(consoleDisplay)} `
    + `plan=${plan ? JSON.stringify(plan) : 'none'} `
    + `displays=${JSON.stringify(displayInventory())} `
    + `window=${JSON.stringify(windowInfo)}`);
}

function createWindow({ forShow = false, bootTopmost = false } = {}) {
  if (mainWindow) return mainWindow;
  const plan = buildWindowPlan({ forShow });
  if (!plan) {
    activePlan = null;
    log('[display] setting=off: no window at startup; tray or Ctrl+Space opens a normal window');
    logDisplayState('startup-off', null);
    return null;
  }

  const iconPath = path.join(__dirname, 'assets', 'icons', 'aria.ico');
  const options = {
    x: plan.rect.x,
    y: plan.rect.y,
    width: plan.rect.width,
    height: plan.rect.height,
    title: 'Aria',
    icon: iconPath,
    // Show once at creation and never hide/show again: DWM would composite it late.
    show: true,
    backgroundColor: windowBackground,
    frame: plan.frame,
    skipTaskbar: plan.skipTaskbar,
    alwaysOnTop: bootTopmost ? true : plan.alwaysOnTop,
    resizable: plan.mode === 'normal' || plan.mode === 'windowed',
    movable: plan.mode === 'normal' || plan.mode === 'windowed',
    minimizable: plan.mode === 'normal' || plan.mode === 'windowed',
    maximizable: plan.mode === 'normal' || plan.mode === 'windowed',
    fullscreenable: false,
    webPreferences: {
      // Keep audio alive while hidden: throttled timers would stall the playback loop.
      backgroundThrottling: false,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, "preload.js"),
      additionalArguments: [`--aria-theme=${launchTheme}`],
    },
  };
  if (plan.mode === 'wall') {
    options.thickFrame = false;
    options.hasShadow = false;
  }
  if (plan.mode === 'normal') {
    options.minWidth = Math.min(800, plan.rect.width);
    options.minHeight = Math.min(600, plan.rect.height);
  }

  mainWindow = new BrowserWindow(options);
  activePlan = plan;
  if (plan.mode === 'windowed') {
    mainWindow.setBounds(plan.rect);
  }
  if (plan.mode === 'wall') {
    mainWindow.setBounds(plan.rect);
    mainWindow.setSkipTaskbar(true);
  }
  mainWindow.setMenuBarVisibility(false);
  log(`[display] window created mode=${plan.mode} reason=${plan.reason} `
    + `frame=${plan.frame} skipTaskbar=${plan.skipTaskbar} `
    + `alwaysOnTop=${options.alwaysOnTop} planTopmost=${plan.alwaysOnTop} `
    + `rect=${JSON.stringify(plan.rect)} target=${plan.targetId}`);

  mainWindow.once('ready-to-show', () => {
    logDisplayState('console-ready', activePlan);
  });

  mainWindow.on('close', (event) => {
    if (!isQuitting) {
      event.preventDefault();
      mainWindow.hide();
      log('window hidden to tray (close intercepted)');
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
    activePlan = null;
    updateTrayMenu();
  });

  mainWindow.on('show', updateTrayMenu);
  mainWindow.on('hide', updateTrayMenu);

  mainWindow.webContents.on('did-finish-load', () => {
    log(`renderer finished load: ${mainWindow?.webContents.getURL()}`);
  });

  mainWindow.webContents.on('did-frame-finish-load', () => {
    let urls = [];
    try {
      urls = mainWindow.webContents.mainFrame.framesInSubtree.map((frame) => frame.url);
    } catch {
    }
    log(`frame finished load: ${JSON.stringify(urls)}`);
  });

  mainWindow.webContents.on('did-fail-load', (event, code, description, url, isMainFrame) => {
    if (!isMainFrame || code === -3) return;
    log(`renderer load failed code=${code} (${description}) url=${url}`);
  });

  mainWindow.webContents.on('render-process-gone', (event, details) => {
    log(`renderer gone: reason=${details.reason} exitCode=${details.exitCode}`);
  });

  mainWindow.webContents.on('console-message', (details) => {
    if (details.level === 'warning' || details.level === 'error') {
      log(`renderer console ${details.level}: ${details.message} (${details.sourceId}:${details.lineNumber})`);
    }
  });

  mainWindow.on('focus', () => {
    if (consoleFrameLoaded) void focusConsoleFrame();
  });

  logDisplayState('create', plan);
  void loadShellPage();
  updateTrayMenu();
  return mainWindow;
}


function shellUrl() {
  return `${shellBaseUrl}/?theme=${encodeURIComponent(launchTheme)}&t=${Date.now()}`;
}

function loadShellPage({ force = false } = {}) {
  if (!mainWindow || mainWindow.isDestroyed() || !shellBaseUrl) return Promise.resolve(false);
  if (shellLoaded && !force) return Promise.resolve(true);
  if (shellLoadPromise) return shellLoadPromise;
  const url = shellUrl();
  shellLoaded = false;
  consoleFrameLoaded = false;
  consoleLoaded = false;
  shellLoadPromise = mainWindow.loadURL(url)
    .then(() => {
      shellLoaded = true;
      log(`shell page loaded: ${url}`);
      return true;
    })
    .catch((error) => {
      log(`shell page load failed: ${error.message}`);
      return false;
    })
    .finally(() => {
      shellLoadPromise = null;
    });
  return shellLoadPromise;
}

function reloadShellPage() {
  shellLoaded = false;
  return loadShellPage({ force: true });
}

// Find the console frame by URL, not DOM position: framesInSubtree is what is real.
function consoleFrame() {
  if (!mainWindow || mainWindow.isDestroyed()) return null;
  let frames = [];
  try {
    frames = mainWindow.webContents.mainFrame.framesInSubtree || [];
  } catch (error) {
    log(`framesInSubtree failed: ${error.message}`);
    return null;
  }
  for (const frame of frames) {
    try {
      if (!frame.detached && String(frame.url || '').includes('/console/')) return frame;
    } catch {
    }
  }
  return null;
}

async function waitForConsoleFrame(timeoutMs = 5000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const frame = consoleFrame();
    if (frame) return frame;
    await delay(50);
  }
  return null;
}

async function waitForFramePaint(frame, label) {
  try {
    await frame.executeJavaScript(
      'new Promise(function (resolve) { requestAnimationFrame(function () { requestAnimationFrame(function () { resolve(true); }); }); })',
      true,
    );
    return true;
  } catch (error) {
    log(`${label} paint wait failed: ${error.message}`);
    return false;
  }
}

async function focusConsoleFrame() {
  if (focusFrameBusy) return false;
  focusFrameBusy = true;
  try {
    const frame = consoleFrame();
    if (!frame) return false;
    await frame.executeJavaScript('window.focus(); true', true);
    return true;
  } catch {
    return false;
  } finally {
    focusFrameBusy = false;
  }
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForBackendHealth(seconds = 30) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    if (await supervisor.isBackendUp()) {
      log(`backend /health first 200 at ${new Date().toISOString()}`);
      return true;
    }
    await delay(250);
  }
  return false;
}

async function waitForSplashPeak(timeoutMs = 180000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (!mainWindow || mainWindow.isDestroyed()) return false;
    try {
      const done = await mainWindow.webContents.executeJavaScript(
        'Boolean(window.__DSH_SPLASH_PEAK__)',
        true,
      );
      if (done) {
        log('splash peak reached');
        return true;
      }
    } catch {
    }
    await delay(100);
  }
  return false;
}

async function showSplashError(message) {
  log(`startup error on shell: ${message}`);
  if (mainWindow && !mainWindow.isDestroyed()) {
    try {
      const shown = await mainWindow.webContents.executeJavaScript(
        `(function () {
          var panel = document.getElementById('dsu-splash-error');
          if (!panel) return false;
          var text = panel.querySelector('span');
          if (text) text.textContent = ${JSON.stringify(String(message))};
          panel.style.display = 'block';
          return true;
        })()`,
        true,
      );
      if (shown) return;
    } catch (error) {
      log(`shell error panel failed: ${error.message}`);
    }
  }
  dialog.showErrorBox('Aria 启动失败', String(message));
}

function consoleUrl(bustCache = false) {
  const query = [`theme=${encodeURIComponent(launchTheme)}`, 'awake=1', `t=${Date.now()}`];
  if (bustCache) query.push(`bust=${Date.now()}`);
  return `${CONSOLE_URL}?${query.join('&')}`;
}

async function handoffToConsole() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  log(`handoff peak at ${Date.now()}`);

  try {
    await mainWindow.webContents.executeJavaScript(
      '(function () { if (typeof window.__DSH_SPLASH_RELEASE_PEAK__ === "function") window.__DSH_SPLASH_RELEASE_PEAK__(); return true; })()',
      true,
    );
  } catch (error) {
    log(`handoff release peak failed: ${error.message}`);
  }

  await delay(360);

  try {
    const state = await mainWindow.webContents.executeJavaScript(
      `(function () {
        var frame = document.getElementById('console-host');
        var root = document.getElementById('dsh-startup-root') || document.getElementById('dsu-startup-root');
        var flash = document.getElementById('handoff-flash');
        if (!frame || frame.dataset.ready !== '1') return 'frame-not-ready';
        if (root) {
          root.style.setProperty('opacity', '0', 'important');
          root.style.setProperty('display', 'none', 'important');
        }
        if (flash) flash.style.setProperty('display', 'none', 'important');
        return 'layer-removed';
      })()`,
      true,
    );
    log(`handoff layer: ${state}`);
  } catch (error) {
    log(`handoff layer removal failed: ${error.message}`);
  }

  try {
    await mainWindow.webContents.executeJavaScript(
      '(function () { if (typeof window.__DSH_SPLASH_RELEASE__ === "function") window.__DSH_SPLASH_RELEASE__(); return true; })()',
      true,
    );
  } catch {
  }

  await deliverAwakening();
  if (awakeningDelivered) {
    await delay(380);
    try {
      const frame = consoleFrame();
      const frameAt = frame
        ? await frame.executeJavaScript('window.__DSH_AWAKEN_FRAME__ || 0', true)
        : 0;
      log(`halo awake frame at ${frameAt}`);
    } catch {
    }
  }

  await focusConsoleFrame();
  enableWindowDrag();
  try {
    const active = await mainWindow.webContents.executeJavaScript(
      '(function () { var el = document.activeElement; return el ? (el.id || el.tagName) : "none"; })()',
      true,
    );
    log(`handoff activeElement=${active}`);
  } catch {
  }
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.focus();
  log('handoff to console complete');
}

// Deliver to the console iframe frame, not the shell window: __ARIA_AWAKEN__ is there.
async function deliverAwakening() {
  if (awakeningDelivered) return true;
  for (let attempt = 0; attempt < 40; attempt += 1) {
    const frame = consoleFrame();
    if (frame) {
      try {
        const awakened = await frame.executeJavaScript(
          'typeof window.__ARIA_AWAKEN__ === "function" ? (window.__ARIA_AWAKEN__(), true) : false',
          true,
        );
        if (awakened) {
          awakeningDelivered = true;
          log(`halo awakening trigger at ${Date.now()} frame=${frame.url}`);
          return true;
        }
      } catch (error) {
        log(`halo awakening failed: ${error.message}`);
      }
    }
    await delay(50);
  }
  log('halo awakening not delivered: console frame never exposed __ARIA_AWAKEN__');
  return false;
}


let traceWindow = null;
function ensureTraceWindow() {
  if (traceWindow && !traceWindow.isDestroyed()) return traceWindow;
  if (process.env.ARIA_TRACE === '0') return null;
  const primary = screen.getPrimaryDisplay().workArea;
  const width = Math.min(TRACE_SIZE.width, primary.width - 80);
  const height = Math.min(TRACE_SIZE.height, primary.height - 80);
  const posX = Math.round(primary.x + (primary.width - width) / 2);
  const posY = Math.round(primary.y + (primary.height - height) / 2);
  traceWindow = new BrowserWindow({
    width: width,
    height: height,
    x: posX,
    y: posY,
    title: 'Aria · Trace',
    show: false,
    frame: false,
    backgroundColor: '#e5e3df',
    skipTaskbar: false,
    alwaysOnTop: false,
    resizable: true,
    fullscreenable: false,
    webPreferences: {
      backgroundThrottling: false,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  traceWindow.loadURL(`${TRACE_URL}?t=${Date.now()}`).catch((error) => log(`trace load failed: ${error.message}`));
  traceWindow.once('ready-to-show', () => { traceWindow.showInactive(); });
  traceWindow.webContents.on('before-input-event', (event, input) => {
    if (input.type === 'keyDown' && input.key === 'Escape') {
      event.preventDefault();
      traceWindow.close();
    }
  });
  traceWindow.on('show', updateTrayMenu);
  traceWindow.on('hide', updateTrayMenu);
  traceWindow.on('closed', () => { traceWindow = null; updateTrayMenu(); });
  log(`trace window: ${width}x${height} centered at +${posX}+${posY}`);
  return traceWindow;
}

function ensureWindow() {
  return mainWindow || createWindow({ forShow: true });
}

async function loadConsole({ bustCache = false } = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) return false;
  if (consoleFrameLoaded) return true;
  if (!shellLoaded) {
    log('console load skipped: shell page not loaded yet');
    return false;
  }
  const src = consoleUrl(bustCache);
  try {
    const outcome = await mainWindow.webContents.executeJavaScript(
      `(function () {
        var frame = document.getElementById('console-host');
        if (!frame) return Promise.resolve('no-frame');
        if (frame.dataset.ready === '1') return Promise.resolve('already');
        return new Promise(function (resolve) {
          var settled = false;
          function done(value) { if (!settled) { settled = true; resolve(value); } }
          frame.addEventListener('load', function () { done('load'); }, { once: true });
          frame.addEventListener('error', function () { done('error'); }, { once: true });
          frame.src = ${JSON.stringify(src)};
          setTimeout(function () { done('timeout'); }, 20000);
        });
      })()`,
      true,
    );
    log(`console iframe outcome=${outcome} src=${src}`);
    if (outcome === 'no-frame' || outcome === 'error' || outcome === 'timeout') {
      consoleLoaded = false;
      if (outcome === 'no-frame') {
        log('console iframe missing: shell page has no #console-host');
      } else {
        scheduleConsoleRetry();
      }
      return false;
    }
    const frame = await waitForConsoleFrame(5000);
    if (!frame) {
      log('console iframe loaded but no /console/ frame in framesInSubtree');
      consoleLoaded = false;
      return false;
    }
    await waitForFramePaint(frame, 'console iframe');
    try {
      await mainWindow.webContents.executeJavaScript(
        `(function () {
          var frame = document.getElementById('console-host');
          if (frame) frame.dataset.ready = '1';
          return true;
        })()`,
        true,
      );
    } catch (error) {
      log(`console iframe ready flag failed: ${error.message}`);
    }
    consoleFrameLoaded = true;
    consoleLoaded = true;
    log(`console loaded in iframe: ${src}`);
    return true;
  } catch (error) {
    consoleLoaded = false;
    log(`console load failed: ${error.message}`);
    scheduleConsoleRetry();
    return false;
  }
}

function scheduleConsoleRetry() {
  if (retryTimer) return;
  retryTimer = setTimeout(async () => {
    retryTimer = null;
    if (consoleLoaded || !mainWindow || !supervisor) return;
    if (!(await supervisor.isBackendUp())) {
      scheduleConsoleRetry();
      return;
    }
    if (await loadConsole()) {
      await refreshStackState();
    } else {
      scheduleConsoleRetry();
    }
  }, 2000);
}

function showConsole() {
  const win = ensureWindow();
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
  logDisplayState('show', activePlan);
  if (!consoleLoaded && stackUp) void loadConsole();
  if (consoleFrameLoaded) void focusConsoleFrame();
  updateTrayMenu();
}


function isLoopbackUrl(value) {
  try {
    const url = new URL(value);
    return url.hostname === '127.0.0.1';
  } catch {
    return false;
  }
}

function installPermissionHandler() {
  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback, details) => {
    const url = details?.requestingUrl || webContents.getURL();
    const allowed = permission === 'media' && isLoopbackUrl(url);
    log(`permission ${allowed ? 'granted' : 'denied'}: ${permission} ${url}`);
    callback(allowed);
  });
}


function trayIcon() {
  const iconPath = path.join(__dirname, 'assets', 'icons', 'aria-tray.ico');
  const image = nativeImage.createFromPath(iconPath);
  if (image.isEmpty()) log(`tray icon could not be loaded: ${iconPath}`);
  return image;
}

async function openLogs() {
  const error = await shell.openPath(paths.logsDir);
  if (error) log(`open logs failed: ${error}`);
}

function obsidianVaultName(vaultDir) {
  const configPath = path.join(process.env.APPDATA || '', 'obsidian', 'obsidian.json');
  try {
    const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
    const target = path.resolve(vaultDir).toLowerCase();
    for (const entry of Object.values(config.vaults || {})) {
      if (!entry?.path) continue;
      if (path.resolve(entry.path).toLowerCase() === target) return path.basename(entry.path);
    }
  } catch {
  }
  return '';
}

async function openVault() {
  const vaultDir = paths.vaultDir;
  if (!fs.existsSync(vaultDir)) {
    log(`vault folder missing, nothing to open: ${vaultDir}`);
    return;
  }
  const name = obsidianVaultName(vaultDir);
  if (name) {
    try {
      await shell.openExternal(`obsidian://open?vault=${encodeURIComponent(name)}`);
      return;
    } catch (error) {
      log(`obsidian:// open failed, falling back to folder: ${error.message}`);
    }
  }
  const error = await shell.openPath(vaultDir);
  if (error) log(`open vault folder failed: ${error}`);
}

function notify(content) {
  try {
    tray?.displayBalloon({ title: 'Aria', content });
  } catch {
  }
}

function updateTrayMenu() {
  if (!tray) return;
  // Every visibility change must call updateTrayMenu; two show/hide listeners cover it.
  const consoleOpen = Boolean(mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible());
  const traceOpen = Boolean(traceWindow && !traceWindow.isDestroyed() && traceWindow.isVisible());
  const template = [
    {
      label: consoleOpen ? '关闭控制台' : '打开控制台',
      click: () => (consoleOpen ? hideConsole() : showConsole()),
    },
    {
      label: traceOpen ? '关闭观测窗' : '打开观测窗',
      click: () => (traceOpen ? closeTrace() : showTrace()),
    },
    { label: '查看记忆库', click: () => void openVault() },
    { label: '查看日志', click: () => void openLogs() },
    { type: 'separator' },
    {
      label: stackUp ? '停止 Aria' : '启动 Aria',
      enabled: stackUp ? !stopBusy && !restarting : !booting && !stopBusy && !restarting,
      click: () => void (stackUp ? stopAria() : startAria()),
    },
    { label: '重启 Aria', enabled: stackUp && !booting, click: () => void restartAria() },
    { type: 'separator' },
    { label: '退出 Aria', click: () => void quitApp() },
  ];
  tray.setContextMenu(Menu.buildFromTemplate(template));
  tray.setToolTip(booting ? 'Aria · 正在启动' : stackUp ? 'Aria · 运行中' : 'Aria · 已停止');
}

function hideConsole() {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.hide();
  log('console hidden from tray');
  updateTrayMenu();
}

function closeTrace() {
  if (traceWindow && !traceWindow.isDestroyed()) traceWindow.close();
  traceWindow = null;
  log('trace window closed from tray');
  updateTrayMenu();
}

function enableWindowDrag() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (!activePlan || (activePlan.mode !== 'windowed' && activePlan.mode !== 'normal')) return;
  mainWindow.webContents.executeJavaScript(
    `(function () {
      var strip = document.getElementById('shell-drag');
      if (!strip) return false;
      strip.hidden = false;
      return true;
    })()`,
    true,
  ).then((ok) => {
    log(ok ? 'shell drag strip enabled (26px top strip)' : 'shell drag strip missing');
  }).catch((error) => log(`shell drag strip failed: ${error.message}`));
}

function showTrace() {
  const reopen = Boolean(traceWindow && !traceWindow.isDestroyed());
  const win = ensureTraceWindow();
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.showInactive();
  if (reopen) {
    win.webContents.loadURL(`${TRACE_URL}?t=${Date.now()}`)
      .catch((error) => log(`trace reload failed: ${error.message}`));
  }
  updateTrayMenu();
}

function createTray() {
  const image = trayIcon();
  tray = new Tray(image);
  log(`tray created (icon empty=${image.isEmpty()})`);
  tray.setToolTip('Aria · 已停止');
  tray.on('double-click', () => showConsole());
  tray.on('click', () => {
    showConsole();
  });
  updateTrayMenu();
}


async function refreshStackState() {
  if (!supervisor) return;
  const up = await supervisor.isBackendUp();
  if (up !== stackUp) {
    stackUp = up;
    log(`stack ${up ? 'up' : 'down'}`);
    updateTrayMenu();
  }
}

async function stopAria({ quiet = false, internal = false } = {}) {
  if (stopBusy || (!internal && restarting)) return false;
  stopBusy = true;
  try {
    const owned = supervisor.hasOwnedChildren();
    const up = (await supervisor.isBackendUp()) || (await supervisor.isModelUp());
    if (!owned && !up) {
      if (!quiet) notify('Aria 未运行');
      return true;
    }

    if (owned) {
      await supervisor.stopOwned();
      if (await supervisor.waitUntilDown(10)) {
        stackUp = false;
        updateTrayMenu();
        if (!quiet) {
          notify('已停止。');
        }
        return true;
      }
    }

    if ((await supervisor.isBackendUp()) || (await supervisor.isModelUp())) {
      supervisor.requestExternalStop();
      const down = await supervisor.waitUntilDown(45);
      if (!down) {
        const message = '停止超时。多半是旧版本启动的实例，请关闭它的窗口。';
        log(message);
        if (!quiet) dialog.showErrorBox('Aria', message);
        return false;
      }
    }

    stackUp = false;
    updateTrayMenu();
    if (!quiet) {
      notify('已停止。');
    }
    return true;
  } finally {
    // Order matters: enabled reads stopBusy, so clear it before rebuilding the menu.
    stopBusy = false;
    updateTrayMenu();
  }
}

async function startAria() {
  if (booting || restarting || stopBusy) return false;
  if (stackUp) return true;
  booting = true;
  updateTrayMenu();
  try {
    log('start requested (service only, page untouched)');
    const state = await supervisor.start();
    log(`stack ready reused=${JSON.stringify(state.reused)} owned=${JSON.stringify(state.owned)}`);
    stackUp = true;
    updateTrayMenu();
    const healthy = await waitForBackendHealth(30);
    if (!healthy) {
      stackUp = false;
      log('start aborted: backend /health not ready');
      dialog.showErrorBox('Aria', '后端 /health 未就绪（30s）。请查看日志。');
      return false;
    }
    notify('已启动。');
    return true;
  } catch (error) {
    stackUp = false;
    log(`start failed: ${error.message}`);
    dialog.showErrorBox('Aria', `启动失败：${error.message}`);
    return false;
  } finally {
    booting = false;
    updateTrayMenu();
  }
}

async function restartAria() {
  if (restarting) return;
  restarting = true;
  booting = true;
  updateTrayMenu();
  try {
    log('restart requested');
    if (!(await stopAria({ quiet: true, internal: true }))) {
      dialog.showErrorBox('Aria', '重启失败：上一次停止没有完成。');
      return;
    }
    log('restart: previous stack stopped');

    if (!mainWindow || mainWindow.isDestroyed()) {
      createWindow({ forShow: true, bootTopmost: true });
      if (!mainWindow) throw new Error('无法创建启动窗口');
      if (!(await loadShellPage())) throw new Error('外壳页加载失败');
    } else {
      if (!mainWindow.isVisible()) {
        mainWindow.show();
        mainWindow.focus();
      }
      mainWindow.setAlwaysOnTop(true);
      if (!(await reloadShellPage())) throw new Error('外壳页重新加载失败');
    }

    const ok = await runBootSequence();
    if (ok) notify('已启动。');
  } catch (error) {
    log(`restart failed: ${error.message}`);
    await showSplashError(`Aria 启动失败\n${error.message}`);
  } finally {
    booting = false;
    restarting = false;
    updateTrayMenu();
  }
}

async function handleStopRequest() {
  log('stop request consumed by desktop shell');
  await supervisor.stopOwned();
  stackUp = false;
  updateTrayMenu();
  if (backendOnly) {
    log('--backend-only: stop request ends the headless supervisor');
    await quitApp();
    return;
  }
  notify('已停止。');
}


function sendKey({ keyCode, modifiers = [] }) {
  const contents = mainWindow?.webContents;
  if (!contents) return;
  contents.sendInputEvent({ type: 'keyDown', keyCode, modifiers });
  contents.sendInputEvent({ type: 'keyUp', keyCode, modifiers });
}

function registerGlobalShortcuts() {
  const spaceOk = globalShortcut.register('Control+Space', () => {
    const focused = Boolean(mainWindow?.isVisible() && mainWindow.isFocused());
    showConsole();
    if (focused && consoleLoaded) sendKey({ keyCode: 'Space', modifiers: ['control'] });
  });
  if (!spaceOk) log('global shortcut Ctrl+Space registration failed');

  const mOk = globalShortcut.register('Control+M', () => {
    showConsole();
    if (consoleLoaded) {
      sendKey({ keyCode: 'M', modifiers: ['control'] });
      log('global Ctrl+M forwarded to renderer');
    }
  });
  if (!mOk) log('global shortcut Ctrl+M registration failed');
}


async function quitApp() {
  if (quitting) return;
  quitting = true;
  isQuitting = true;
  log('quit requested');
  globalShortcut.unregisterAll();
  if (healthTimer) {
    clearInterval(healthTimer);
    healthTimer = null;
  }
  supervisor?.dispose();
  if (mainWindow) mainWindow.hide();
  try {
    await supervisor?.stopOwned();
  } catch (error) {
    log(`stop owned during quit failed: ${error.message}`);
  }
  tray?.destroy();
  tray = null;
  if (shellServer) {
    try {
      shellServer.close();
    } catch {
    }
    shellServer = null;
  }
  mainWindow?.destroy();
  mainWindow = null;
  app.quit();
  setTimeout(() => app.exit(0), 2000).unref?.();
}


async function runBootSequence() {
  awakeningDelivered = false;
  consoleFrameLoaded = false;
  consoleLoaded = false;
  booting = true;
  updateTrayMenu();

  try {
    if (!mainWindow || mainWindow.isDestroyed()) throw new Error('启动窗口未就绪');

    if (!(await loadShellPage())) throw new Error('外壳页加载失败');

    const state = await supervisor.start();
    log(`stack ready reused=${JSON.stringify(state.reused)} owned=${JSON.stringify(state.owned)}`);
    stackUp = true;
    updateTrayMenu();

    // Never load the console until /health is actually 200.
    const healthy = await waitForBackendHealth(30);
    if (!healthy) {
      await showSplashError('后端 /health 未就绪（30s）。');
      return false;
    }

    const consoleOk = await loadConsole();
    if (!consoleOk) {
      await showSplashError('控制台加载失败，请查看日志。');
      return false;
    }
    const peakOk = await waitForSplashPeak();
    if (!peakOk) {
      await showSplashError('开机动画未能到达终幕。');
      return false;
    }
    await handoffToConsole();
    return true;
  } catch (error) {
    stackUp = false;
    updateTrayMenu();
    log(`boot sequence failed: ${error.message}`);
    await showSplashError(`Aria 启动失败\n${error.message}`);
    return false;
  } finally {
    try {
      if (mainWindow && !mainWindow.isDestroyed()) {
        const topmost = Boolean(activePlan && activePlan.alwaysOnTop);
        mainWindow.setAlwaysOnTop(topmost);
        log(`boot topmost restored to ${topmost}`);
      }
    } catch {
    }
    booting = false;
    updateTrayMenu();
  }
}

async function fatal(error) {
  log(`fatal: ${error?.stack || error}`);
  dialog.showErrorBox('Aria 启动失败', String(error?.stack || error));
  try {
    await supervisor?.stopOwned();
  } catch {
  }
  app.exit(1);
}

async function bootstrap() {
  ensureRuntimeDirs();
  log('desktop shell starting');
  log(`paths repoRoot=${paths.repoRoot} source=${repoRootSource} packaged=${app.isPackaged} `
    + `python=${paths.pythonExe} model=${paths.modelFile} logs=${paths.logsDir} vault=${paths.vaultDir}`);
  log(`[display] configured=${JSON.stringify(consoleDisplay)} raw=${JSON.stringify(CONSOLE_DISPLAY_ENV ?? null)}`);
  if (consoleDisplay.invalid) {
    log(`[display] unknown ARIA_CONSOLE_DISPLAY=${JSON.stringify(consoleDisplay.raw)}; falling back to auto`);
  }
  if (fakeMode) log('--fake: ARIA_LLM/TTS/STT=fake');
  if (backendOnly) log('--backend-only: no tray, no window, no global hotkeys');
  try {
    const settings = getLoginItemState();
    log(`autostart current openAtLogin=${settings.openAtLogin} willLaunchAtLogin=${settings.executableWillLaunchAtLogin}`);
  } catch (error) {
    log(`autostart state unavailable: ${error.message}`);
  }
  if (!backendOnly) {
    installPermissionHandler();
    createTray();
    registerGlobalShortcuts();
    logDisplayState('startup', null);
  }

  supervisor = new Supervisor({ paths, log });
  supervisor.startStopWatcher(handleStopRequest);
  if (!backendOnly) {
    let started = null;
    try {
      started = await startShellServer({ rootDir: path.join(__dirname, 'splash'), log });
    } catch (error) {
      log(`shell server failed: ${error.message}`);
    }
    if (!started) {
      await fatal(new Error('外壳页服务启动失败，无法显示开机动画。'));
      return;
    }
    shellServer = started.server;
    shellBaseUrl = started.url;
    log(`shell server listening on ${shellBaseUrl}`);
    createWindow({ bootTopmost: true });
  }

  try {
    if (mainWindow) {
      await runBootSequence();
    } else {
      const state = await supervisor.start({ skipModel: backendOnly });
      log(`stack ready reused=${JSON.stringify(state.reused)} owned=${JSON.stringify(state.owned)}`);
      stackUp = true;
      updateTrayMenu();
    }
  } catch (error) {
    stackUp = false;
    updateTrayMenu();
    log(`startup failed: ${error.message}`);
    await showSplashError(`Aria 启动失败\n${error.message}`);
  } finally {
    booting = false;
    updateTrayMenu();
  }

  healthTimer = setInterval(async () => {
    if (healthBusy) return;
    healthBusy = true;
    try {
      await refreshStackState();
    } finally {
      healthBusy = false;
    }
  }, HEALTH_POLL_MS);
}

if (autostartCommand) {
  app.whenReady().then(() => runAutostartCommand(autostartCommand)).catch(fatal);
} else {
  const gotLock = app.requestSingleInstanceLock();
  if (!gotLock) {
    // A second launch must not spawn a second stack; the first instance handles it.
    app.quit();
  } else {
    app.on('second-instance', () => {
      log('second instance launched; focusing existing window');
      if (backendOnly) {
        log('--backend-only: ignoring second-instance focus request');
        return;
      }
      showConsole();
    });

    app.on('window-all-closed', () => {
    });

    app.on('before-quit', (event) => {
      if (quitting) return;
      event.preventDefault();
      void quitApp();
    });

    app.on('will-quit', () => {
      globalShortcut.unregisterAll();
    });

    app.whenReady().then(bootstrap).catch(fatal);
  }
}
