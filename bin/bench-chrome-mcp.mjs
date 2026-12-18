#!/usr/bin/env bun
import { detectBrowserPlatform, getInstalledBrowsers, install, resolveBuildId } from '@puppeteer/browsers';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, renameSync, rmSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, relative, sep } from 'node:path';

const cacheDir = process.env.PUPPETEER_CACHE_DIR ?? join(homedir(), '.cache', 'puppeteer');
const chromeDir = join(cacheDir, 'chrome');
const platform = detectBrowserPlatform();
const unpackTimeout = 120_000;

function age(path) {
  return Date.now() - (statSync(path, { throwIfNoEntry: false })?.mtimeMs ?? Date.now());
}

function archives(buildId) {
  return (existsSync(chromeDir) ? readdirSync(chromeDir) : [])
    .filter(name => name.startsWith(`${buildId}-`))
    .map(name => join(chromeDir, name));
}

async function installStable() {
  mkdirSync(chromeDir, { recursive: true });
  for (const name of readdirSync(cacheDir)) {
    const path = join(cacheDir, name);
    if (name.startsWith('.install-') && age(path) > 3_600_000) {
      rmSync(path, { recursive: true, force: true });
    }
  }

  // Download and unpack privately; publish only a complete build to the shared cache.
  const staging = mkdtempSync(join(cacheDir, '.install-'));
  try {
    const build = await install({
      browser: 'chrome',
      buildId: await resolveBuildId('chrome', platform, 'stable'),
      cacheDir: staging,
    });
    const executable = relative(staging, build.executablePath);
    const buildDir = executable.split(sep)[1];
    const cachedExecutable = join(cacheDir, executable);
    const stale = archives(build.buildId).filter(path => age(path) >= unpackTimeout);
    const replace = !existsSync(cachedExecutable) || stale.length > 0;
    for (const path of stale) rmSync(path, { force: true });

    if (!archives(build.buildId).length) {
      if (replace) {
        try { renameSync(join(chromeDir, buildDir), join(staging, 'died')); } catch {}
      }
      try { renameSync(join(staging, 'chrome', buildDir), join(chromeDir, buildDir)); } catch {}
    }

    // Another installer may still own the archive. Never hand off a partial build.
    const ready = () => existsSync(cachedExecutable) && !archives(build.buildId).length;
    while (!ready() && archives(build.buildId).some(path => age(path) < unpackTimeout)) {
      await Bun.sleep(500);
    }
    if (ready()) return cachedExecutable;
    throw new Error(`Chrome for Testing did not reach ${chromeDir}: install it with bunx @puppeteer/browsers install chrome@stable --path ${cacheDir}`);
  } finally {
    rmSync(staging, { recursive: true, force: true });
  }
}

const executable = (await getInstalledBrowsers({ cacheDir }))
  .filter(build => build.browser === 'chrome' && build.platform === platform
    && !archives(build.buildId).length && existsSync(build.executablePath))
  .sort((a, b) => a.buildId.localeCompare(b.buildId, 'en', { numeric: true }))
  .at(-1)?.executablePath ?? await installStable();

let args = process.argv.slice(2);
const source = process.env.CHROME_MCP_SEED_COOKIES;
const domains = process.env.CHROME_MCP_SEED_DOMAINS;
const profileArgs = [];
if (source && domains) {
  const result = spawnSync('bench-browser-profile', ['dir', '--source', source, '--domains', domains], {
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  if (result.status !== 0 || !result.stdout.trim()) {
    throw new Error('Cookie seeding failed; check bench-browser-profile and the configured allowlist');
  }
  const profile = result.stdout.trim();
  process.on('exit', () => rmSync(profile, { recursive: true, force: true }));
  args = args.filter(arg => arg !== '--isolated');
  profileArgs.push('--userDataDir', profile, '--chromeArg=--password-store=basic', '--chromeArg=--use-mock-keychain');
}

const server = spawn(process.execPath, ['x', ...args, '--executablePath', executable, ...profileArgs], {
  stdio: 'inherit',
});
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => server.kill(signal));
}
server.on('exit', code => process.exit(code ?? 1));
