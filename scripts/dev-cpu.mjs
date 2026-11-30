import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const python = join(projectRoot, 'backend', '.venv', 'Scripts', 'python.exe');

if (!existsSync(python)) {
  console.error('Backend environment not found. Run "npm run setup:backend" first.');
  process.exit(1);
}

const env = { ...process.env };
const envPath = join(projectRoot, '.env');

if (existsSync(envPath)) {
  const envBytes = readFileSync(envPath);
  let envFile;
  if (envBytes[0] === 0xff && envBytes[1] === 0xfe) {
    envFile = envBytes.subarray(2).toString('utf16le');
  } else if (envBytes[0] === 0xfe && envBytes[1] === 0xff) {
    const littleEndianBytes = Buffer.from(envBytes.subarray(2));
    for (let i = 0; i + 1 < littleEndianBytes.length; i += 2) {
      [littleEndianBytes[i], littleEndianBytes[i + 1]] = [
        littleEndianBytes[i + 1],
        littleEndianBytes[i],
      ];
    }
    envFile = littleEndianBytes.toString('utf16le');
  } else {
    envFile = envBytes.toString('utf8').replace(/^\uFEFF/, '');
  }
  for (const line of envFile.split(/\r?\n/)) {
    const match = line.match(/^\s*([\w.-]+)\s*=\s*(.*)\s*$/);
    if (!match || match[1].startsWith('#') || env[match[1]] !== undefined) continue;

    let value = match[2];
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    } else {
      value = value.replace(/\s+#.*$/, '').trim();
    }
    env[match[1]] = value;
  }
}

// CPU-only mode: force all device-dependent services off the GPU so
// contributors without a GPU can run the full app safely.
env.COMMIO_ASR_DEVICE = 'cpu';
env.TIPS_DEVICE = 'cpu';
env.VOICETUT_DEVICE = 'cpu';

env.COMMIO_PROJECT_ROOT = projectRoot;
env.COMMIO_TIPS_PYTHON = python;
env.PYTHON_DOTENV_DISABLED = '1';
env.NEXT_PUBLIC_BACKEND_URL ??= 'http://127.0.0.1:8000';
env.NEXT_PUBLIC_TIPS_SERVER_URL ??= 'http://127.0.0.1:8002';
env.TIPS_PORT ??= '8002';
env.VITE_API_GATEWAY_URL ??= 'http://127.0.0.1:3000';

const children = [];
let stopping = false;

function stopAll(exitCode = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (child.exitCode === null) child.kill();
  }
  process.exitCode = exitCode;
}

function start(label, executable, args, cwd) {
  const child = spawn(executable, args, {
    cwd,
    env,
    stdio: 'inherit',
    windowsHide: true,
  });
  children.push(child);

  child.on('error', (error) => {
    console.error(`[${label}] Failed to start: ${error.message}`);
    stopAll(1);
  });
  child.on('exit', (code, signal) => {
    if (stopping) return;
    if (code !== 0) {
      console.error(`[${label}] Exited with ${signal ?? `code ${code}`}.`);
    }
    stopAll(code ?? 1);
  });
}

process.on('SIGINT', () => stopAll());
process.on('SIGTERM', () => stopAll());

start(
  'frontend',
  process.execPath,
  [join(projectRoot, 'node_modules', 'vite', 'bin', 'vite.js'), '--host', '127.0.0.1'],
  projectRoot,
);
start(
  'gateway',
  process.execPath,
  [
    join(projectRoot, 'node_modules', 'next', 'dist', 'bin', 'next'),
    'dev',
    'api-gateway',
    '--hostname',
    '127.0.0.1',
    '-p',
    '3000',
  ],
  projectRoot,
);
start(
  'interview-backend',
  python,
  ['-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000'],
  join(projectRoot, 'backend'),
);
start(
  'tips-backend',
  python,
  ['server.py'],
  join(projectRoot, 'backend-tips', 'backend'),
);
