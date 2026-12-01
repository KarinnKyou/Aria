'use strict';


// Keep this module Electron-free: plain node must be able to require it for path checks.
const fs = require('node:fs');
const path = require('node:path');

function isRepoRoot(dir) {
  return fs.existsSync(path.join(dir, '.venv', 'Scripts', 'python.exe'))
    && fs.existsSync(path.join(dir, 'src', 'backend', 'main.py'));
}

function isPackagedLayout() {
  if (__dirname.includes('app.asar')) return true;
  const resources = process.resourcesPath;
  return typeof resources === 'string' && __dirname.startsWith(resources + path.sep);
}

function findRepoRoot() {
  const override = (process.env.ARIA_HOME || '').trim();
  if (override) {
    const root = path.resolve(override);
    if (!isRepoRoot(root)) {
      throw new Error(
        `ARIA_HOME 指向的目录不是 Aria 仓库根：${root}\n`
        + '需要同时存在 .venv\\Scripts\\python.exe 与 src\\backend\\main.py。',
      );
    }
    return { repoRoot: root, source: 'ARIA_HOME' };
  }

  if (!isPackagedLayout()) {
    const root = path.resolve(__dirname, '..', '..');
    if (!isRepoRoot(root)) {
      throw new Error(
        `仓库根不完整：${root}\n`
        + '需要同时存在 .venv\\Scripts\\python.exe 与 src\\backend\\main.py。',
      );
    }
    return { repoRoot: root, source: 'dev-layout' };
  }

  const start = path.dirname(process.execPath);
  let dir = start;
  while (true) {
    if (isRepoRoot(dir)) return { repoRoot: dir, source: `exe-search:${dir}` };
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  throw new Error(
    `找不到 Aria 仓库根：从 ${start} 向上没有同时包含 .venv\\Scripts\\python.exe 与 src\\backend\\main.py 的目录。\n`
    + '请把 Aria.exe 放在 Aria 仓库内，或设置 ARIA_HOME 指向仓库根。',
  );
}

let resolved = null;
let pathError = null;
try {
  resolved = findRepoRoot();
} catch (error) {
  pathError = error;
}

const repoRoot = resolved ? resolved.repoRoot : '';
const appDir = path.resolve(__dirname, '..');

function resolveVaultDir(root = repoRoot) {
  const override = process.env.ARIA_VAULT;
  if (override && override.trim()) {
    return path.resolve(root, override.trim());
  }
  return path.join(root, 'var', 'vault');
}

function buildPaths(root) {
  const varDir = path.join(root, 'var');
  return {
    appDir,
    repoRoot: root,
    varDir,
    modelsDir: path.join(varDir, 'models'),
    logsDir: path.join(varDir, 'logs'),
    tmpDir: path.join(varDir, 'tmp'),
    stopRequest: path.join(varDir, 'stop.request'),
    vaultDir: resolveVaultDir(root),

    venvDir: path.join(root, '.venv'),
    pythonExe: path.join(root, '.venv', 'Scripts', 'python.exe'),

    modelExe: path.join(varDir, 'runtime', 'llama.cpp', 'llama-server.exe'),
    modelFile: path.join(varDir, 'models', 'Qwen3.5-9B-Q4_K_M.gguf'),
    modelOutLog: path.join(varDir, 'logs', 'model.out.log'),
    modelErrLog: path.join(varDir, 'logs', 'model.err.log'),
    backendOutLog: path.join(varDir, 'logs', 'backend.out.log'),
    backendErrLog: path.join(varDir, 'logs', 'backend.err.log'),
    shellLog: path.join(varDir, 'logs', 'desktop.log'),
  };
}

const paths = resolved ? buildPaths(repoRoot) : null;

// Never delete or truncate here: logs are append-only and var/ holds the live DB.
function ensureRuntimeDirs() {
  if (!paths) throw pathError;
  for (const dir of [paths.logsDir, paths.tmpDir]) {
    fs.mkdirSync(dir, { recursive: true });
  }
}

function describe() {
  if (!paths) {
    return { repoRoot: null, error: pathError ? pathError.message : 'unresolved' };
  }
  const checks = {
    repoRoot: paths.repoRoot,
    pythonExe: paths.pythonExe,
    modelExe: paths.modelExe,
    modelFile: paths.modelFile,
    logsDir: paths.logsDir,
    tmpDir: paths.tmpDir,
    stopRequest: paths.stopRequest,
    vaultDir: paths.vaultDir,
  };
  const result = {};
  for (const [name, value] of Object.entries(checks)) {
    result[name] = { path: value, exists: fs.existsSync(value) };
  }
  result.logFiles = fs
    .readdirSync(paths.logsDir, { withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => entry.name);
  return result;
}

module.exports = {
  paths,
  pathError,
  repoRootSource: resolved ? resolved.source : null,
  ensureRuntimeDirs,
  describe,
  resolveVaultDir,
  isRepoRoot,
  isPackagedLayout,
};
