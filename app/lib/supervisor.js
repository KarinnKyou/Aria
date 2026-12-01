'use strict';


// Never kill a process this module did not start: the user may own the stack.
const { spawn, execFile, execFileSync } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');

const MODEL_PORT = 8080;
const BACKEND_PORT = 8420;
const MODEL_HEALTH_URL = `http://127.0.0.1:${MODEL_PORT}/health`;
const BACKEND_HEALTH_URL = `http://127.0.0.1:${BACKEND_PORT}/health`;
const MODEL_READY_SECONDS = 90;
const BACKEND_READY_SECONDS = 60;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function isPortOpen(port, timeoutMs = 400) {
  return new Promise((resolve) => {
    const socket = net.connect({ host: '127.0.0.1', port });
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      socket.destroy();
      resolve(value);
    };
    socket.setTimeout(timeoutMs);
    socket.once('connect', () => finish(true));
    socket.once('timeout', () => finish(false));
    socket.once('error', () => finish(false));
  });
}

function httpJson(url, timeoutMs = 1500) {
  return new Promise((resolve) => {
    const request = http.get(url, { timeout: timeoutMs }, (response) => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', (chunk) => { body += chunk; });
      response.on('end', () => {
        resolve({
          status: response.statusCode || 0,
          contentType: response.headers['content-type'] || '',
          body,
        });
      });
    });
    request.on('timeout', () => {
      request.destroy();
      resolve({ status: 0, contentType: '', body: '' });
    });
    request.on('error', () => resolve({ status: 0, contentType: '', body: '' }));
  });
}

function backendIdentity(probe) {
  if (probe.status !== 200) return null;
  try {
    const parsed = JSON.parse(probe.body);
    if (parsed && parsed.service === 'aria-backend' && parsed.status === 'ok') return parsed;
  } catch {
  }
  return null;
}

function httpOk(url, timeoutMs = 1000) {
  return new Promise((resolve) => {
    const request = http.get(url, { timeout: timeoutMs }, (response) => {
      response.resume();
      resolve(response.statusCode === 200);
    });
    request.on('timeout', () => {
      request.destroy();
      resolve(false);
    });
    request.on('error', () => resolve(false));
  });
}

function readTail(file, lineCount = 12) {
  try {
    const text = fs.readFileSync(file, 'utf8').trimEnd();
    if (!text) return '';
    return text.split(/\r?\n/).slice(-lineCount).join('\n');
  } catch {
    return '';
  }
}

function buildChildEnv(paths) {
  const env = { ...process.env };
  if (!env.ARIA_LLM) env.ARIA_LLM = 'llama';
  if (!env.ARIA_TTS) env.ARIA_TTS = 'kokoro';
  if (!env.ARIA_STT) env.ARIA_STT = 'parakeet';
  if (!env.ARIA_VAULT_BOOT) env.ARIA_VAULT_BOOT = '1';

  env.TEMP = paths.tmpDir;
  env.TMP = paths.tmpDir;

  return env;
}

function quoteForLog(value) {
  return /\s/.test(value) ? `"${value}"` : value;
}

class Supervisor {
  constructor({ paths, log = () => {} }) {
    this.paths = paths;
    this.log = log;
    this.children = new Map();
    this.reused = { model: false, backend: false };
    this.watcher = null;
    this.watcherBusy = false;
  }

  hasOwnedChildren() {
    return this.children.size > 0;
  }

  ownedNames() {
    return [...this.children.keys()];
  }

  async isBackendUp() {
    return backendIdentity(await httpJson(BACKEND_HEALTH_URL)) !== null;
  }

  async isModelUp() {
    return httpOk(MODEL_HEALTH_URL);
  }

  spawnChild({ name, file, args, outLog, errLog, env }) {
    fs.mkdirSync(path.dirname(outLog), { recursive: true });
    const out = fs.createWriteStream(outLog, { flags: 'a' });
    const err = fs.createWriteStream(errLog, { flags: 'a' });
    out.on('error', (error) => this.log(`[supervisor] ${name} stdout log error: ${error.message}`));
    err.on('error', (error) => this.log(`[supervisor] ${name} stderr log error: ${error.message}`));
    const header = `\r\n[aria-desktop ${new Date().toISOString()}] start ${name}: `
      + [file, ...args].map(quoteForLog).join(' ') + '\r\n';
    out.write(header);
    err.write(header);

    const child = spawn(file, args, {
      cwd: this.paths.repoRoot,
      env,
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    if (child.stdout) child.stdout.pipe(out);
    if (child.stderr) child.stderr.pipe(err);

    child.on('error', (error) => {
      this.log(`[supervisor] ${name} spawn error: ${error.message}`);
    });
    child.on('exit', (code, signal) => {
      this.log(`[supervisor] ${name} exited code=${code} signal=${signal ?? 'none'}`);
      const current = this.children.get(name);
      if (current && current.child === child) this.children.delete(name);
      out.end();
      err.end();
    });

    this.children.set(name, { child, out, err });
    this.log(`[supervisor] spawned ${name} pid=${child.pid}`);
  }

  async waitForHealth(url, seconds, label, child) {
    const deadline = Date.now() + seconds * 1000;
    while (Date.now() < deadline) {
      if (child && (child.exitCode !== null || child.pid === undefined)) {
        this.log(`[supervisor] ${label} exited before becoming ready (code=${child.exitCode})`);
        return false;
      }
      if (await httpOk(url)) return true;
      await sleep(250);
    }
    return false;
  }

  failureMessage(lines) {
    return lines.filter(Boolean).join('\n');
  }

  async start({ skipModel = false } = {}) {
    fs.mkdirSync(this.paths.logsDir, { recursive: true });
    fs.mkdirSync(this.paths.tmpDir, { recursive: true });
    const env = buildChildEnv(this.paths);

    const modelUp = await isPortOpen(MODEL_PORT);
    const backendUp = await isPortOpen(BACKEND_PORT);
    this.reused = { model: modelUp, backend: false };
    this.log(`[supervisor] ports 8080=${modelUp ? 'in use' : 'free'} 8420=${backendUp ? 'in use' : 'free'}`);

    let backendProbe = null;
    let backendService = null;
    if (backendUp) {
      backendProbe = await httpJson(BACKEND_HEALTH_URL);
      backendService = backendIdentity(backendProbe);
      if (!backendService) {
        const excerpt = String(backendProbe.body || '').replace(/\s+/g, ' ').slice(0, 120);
        this.log(`backend: port busy by foreign process 8420 status=${backendProbe.status} body=${JSON.stringify(excerpt)}`);
        throw new Error(
          `端口 8420 被其它程序占用：${excerpt || '(no response body)'}\n`
          + '这不是 Aria 后端。请结束占用 8420 的进程，或换端口启动后再试。',
        );
      }
      this.reused.backend = true;
      this.log(`backend: reused verified 8420 service=${backendService.service} version=${backendService.version || '?'}`);
    }

    const wantsModel = !skipModel && env.ARIA_LLM === 'llama';
    if (wantsModel && !modelUp) {
      for (const file of [this.paths.modelExe, this.paths.modelFile]) {
        if (!fs.existsSync(file)) {
          throw new Error(`找不到：${file}`);
        }
      }
      const flashAttention = env.ARIA_LLAMA_FA || 'on';
      const device = env.ARIA_LLAMA_DEVICE || 'CUDA0';
      this.spawnChild({
        name: 'model',
        file: this.paths.modelExe,
        args: [
          '-m', this.paths.modelFile,
          '-ngl', '99',
          '-c', '32768',
          '-ctk', 'q8_0',
          '-ctv', 'q8_0',
          '-fa', flashAttention,
          '--device', device,
          '--jinja',
          '--host', '127.0.0.1',
          '--port', String(MODEL_PORT),
        ],
        outLog: this.paths.modelOutLog,
        errLog: this.paths.modelErrLog,
        env,
      });
      const modelChild = this.children.get('model')?.child;
      if (!(await this.waitForHealth(MODEL_HEALTH_URL, MODEL_READY_SECONDS, '模型', modelChild))) {
        const tail = readTail(this.paths.modelErrLog);
        await this.stopOwned();
        throw new Error(this.failureMessage([
          `模型在 ${MODEL_READY_SECONDS} 秒内没有就绪：${MODEL_HEALTH_URL}`,
          tail ? `--- model.err.log 末尾 ---\n${tail}` : '--- model.err.log 为空 ---',
        ]));
      }
      this.log('[supervisor] model ready');
    } else {
      this.log(`[supervisor] model: ${wantsModel
        ? 'reuse existing 8080'
        : skipModel ? 'skip (--backend-only)' : `skip (ARIA_LLM=${env.ARIA_LLM})`}`);
    }

    if (!backendUp) {
      if (!fs.existsSync(this.paths.pythonExe)) {
        await this.stopOwned();
        throw new Error(`缺少 Python 环境：${this.paths.pythonExe}\n  python -m venv .venv`);
      }
      try {
        execFileSync(this.paths.pythonExe, ['-c', 'import fastapi, uvicorn'], {
          cwd: this.paths.repoRoot,
          env,
          windowsHide: true,
          timeout: 15000,
          stdio: 'ignore',
        });
      } catch {
        await this.stopOwned();
        throw new Error('Python 环境缺少 fastapi 或 uvicorn。');
      }
      this.spawnChild({
        name: 'backend',
        file: this.paths.pythonExe,
        args: [
          '-m', 'uvicorn', 'src.backend.main:app',
          '--host', '0.0.0.0',
          '--port', String(BACKEND_PORT),
        ],
        outLog: this.paths.backendOutLog,
        errLog: this.paths.backendErrLog,
        env,
      });
      const backendChild = this.children.get('backend')?.child;
      if (!(await this.waitForHealth(BACKEND_HEALTH_URL, BACKEND_READY_SECONDS, '后端', backendChild))) {
        const tail = readTail(this.paths.backendErrLog);
        await this.stopOwned();
        throw new Error(this.failureMessage([
          `后端在 ${BACKEND_READY_SECONDS} 秒内没有就绪：${BACKEND_HEALTH_URL}`,
          tail ? `--- backend.err.log 末尾 ---\n${tail}` : '--- backend.err.log 为空 ---',
        ]));
      }
      this.log('[supervisor] backend ready');
      this.log('backend: started by us');
    }

    return { reused: { ...this.reused }, owned: this.ownedNames() };
  }

  async terminate(pid, force) {
    if (!pid) return;
    if (process.platform !== 'win32') {
      try { process.kill(pid, force ? 'SIGKILL' : 'SIGTERM'); } catch { }
      return;
    }
    const args = ['/PID', String(pid), '/T'];
    if (force) args.push('/F');
    await new Promise((resolve) => {
      execFile('taskkill.exe', args, { windowsHide: true, timeout: 5000 }, () => resolve());
    });
  }

  async waitForExit(pids, timeoutMs) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const alive = pids.filter((pid) => {
        try { process.kill(pid, 0); return true; } catch { return false; }
      });
      if (alive.length === 0) return true;
      await sleep(150);
    }
    return false;
  }

  async stopOwned() {
    if (this.children.size === 0) return { stopped: [] };
    const entries = [...this.children.entries()];
    const pids = entries.map(([, value]) => value.child.pid).filter(Boolean);
    this.log(`[supervisor] stopping owned children pids=${pids.join(',')}`);

    for (const pid of pids) await this.terminate(pid, false);
    if (!(await this.waitForExit(pids, 2000))) {
      for (const pid of pids) await this.terminate(pid, true);
      await this.waitForExit(pids, 3000);
    }

    for (const [name, value] of entries) {
      try { value.out.end(); } catch { }
      try { value.err.end(); } catch { }
      this.children.delete(name);
    }
    this.log('[supervisor] owned children stopped');
    return { stopped: pids };
  }

  requestExternalStop() {
    fs.writeFileSync(this.paths.stopRequest, 'stop', 'utf8');
    this.log('[supervisor] wrote var/stop.request for the external supervisor');
  }

  async waitUntilDown(seconds = 45) {
    const deadline = Date.now() + seconds * 1000;
    while (Date.now() < deadline) {
      const modelUp = await isPortOpen(MODEL_PORT);
      const backendUp = await isPortOpen(BACKEND_PORT);
      if (!modelUp && !backendUp) return true;
      await sleep(500);
    }
    return false;
  }

  // Consume stop.request only if this shell owns the stack; else leave it alone.
  startStopWatcher(onRequest) {
    if (this.watcher) return;
    let observed = false;
    this.watcher = setInterval(async () => {
      const exists = fs.existsSync(this.paths.stopRequest);
      if (!exists) {
        observed = false;
        return;
      }
      if (!this.hasOwnedChildren()) {
        if (!observed) {
          observed = true;
          this.log('[supervisor] var/stop.request observed; stack is not owned by this shell, leaving it untouched');
        }
        return;
      }
      observed = false;
      if (this.watcherBusy) return;
      this.watcherBusy = true;
      try {
        fs.unlinkSync(this.paths.stopRequest);
      } catch { }
      this.log('[supervisor] var/stop.request received; stopping owned children');
      try {
        await onRequest();
      } finally {
        this.watcherBusy = false;
      }
    }, 1000);
    this.watcher.unref?.();
  }

  dispose() {
    if (this.watcher) {
      clearInterval(this.watcher);
      this.watcher = null;
    }
  }
}

module.exports = {
  Supervisor,
  MODEL_PORT,
  BACKEND_PORT,
  MODEL_HEALTH_URL,
  BACKEND_HEALTH_URL,
  buildChildEnv,
  isPortOpen,
  httpOk,
  readTail,
};
