// Local development only: a separate password-protected PostgreSQL cluster.
import { execFileSync } from 'node:child_process';
import { mkdir, readFile, writeFile, unlink, access } from 'node:fs/promises';
import path from 'node:path';
import net from 'node:net';
import { fileURLToPath } from 'node:url';
import { randomBytes } from 'node:crypto';
import { createPool, migrate } from '../server/src/workspace/db.ts';

const root = fileURLToPath(new URL('../', import.meta.url));
const local = path.join(root, 'server', 'data-workspace-local');
const data = path.join(local, 'pgdata');
const runtimeFile = path.join(local, 'runtime.json');
const envFile = path.join(root, 'server', '.env');
const mode = process.argv[2] ?? 'setup';
if (!['setup', 'start', 'stop'].includes(mode)) throw new Error('支持的操作：setup / start / stop');
const exe = name => process.platform === 'win32' ? `${name}.exe` : name;
const readOrEmpty = file => readFile(file, 'utf8').catch(error => { if (error.code === 'ENOENT') return ''; throw error; });
const value = (content, key) => content.match(new RegExp(`^\\s*${key}\\s*=\\s*(.*?)\\s*$`, 'm'))?.[1]?.replace(/^["'](.*)["']$/, '$1') ?? '';
function line(content, key, next) {
  const pattern = new RegExp(`^\\s*${key}\\s*=.*$`, 'm');
  return pattern.test(content) ? content.replace(pattern, () => `${key}=${next}`) : `${content.trimEnd()}\n${key}=${next}\n`;
}
async function unusedPort() {
  const probe = net.createServer();
  await new Promise((resolve, reject) => { probe.once('error', reject); probe.listen(0, '127.0.0.1', resolve); });
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  return port;
}

try {
  let config;
  const existing = await readOrEmpty(runtimeFile);
  let env = await readOrEmpty(envFile);
  if (existing) {
    config = JSON.parse(existing);
    if (typeof config.pgBin !== 'string' || !Number.isInteger(config.port) || config.port < 1024 || config.port > 65535 || typeof config.databaseUrl !== 'string') throw new Error('本地数据库配置无效');
  } else {
    if (mode !== 'setup') throw new Error('请先运行 npm run workspace:setup');
    if (process.env.STUDIO_DATABASE_URL || value(env, 'STUDIO_DATABASE_URL')) throw new Error('已配置外部数据库，保留现有配置；请直接执行 npm run db:migrate');
    let pgBin = process.env.STUDIO_PG_BIN;
    if (!pgBin) {
      try { pgBin = path.dirname(execFileSync(process.platform === 'win32' ? 'where.exe' : 'which', [exe('psql')], { encoding: 'utf8', windowsHide: true }).trim().split(/\r?\n/)[0]); }
      catch { throw new Error('请安装 PostgreSQL，或设置 STUDIO_PG_BIN 为其 bin 目录'); }
    }
    const port = await unusedPort();
    const password = randomBytes(24).toString('hex');
    config = { pgBin, port, databaseUrl: `postgresql://studio:${password}@127.0.0.1:${port}/image_studio` };
    await mkdir(local, { recursive: true });
    await writeFile(runtimeFile, JSON.stringify(config, null, 2), { flag: 'wx', mode: 0o600 });
  }
  const pg = (command, args) => execFileSync(path.join(config.pgBin, exe(command)), args, { windowsHide: true, stdio: 'ignore', timeout: 60000 });
  if (mode !== 'stop') {
    const configuredUrl = process.env.STUDIO_DATABASE_URL || value(env, 'STUDIO_DATABASE_URL');
    if (configuredUrl && configuredUrl !== config.databaseUrl) throw new Error('当前配置指向其他数据库，未修改该配置；请直接执行 npm run db:migrate');
  }
  if (mode === 'stop') {
    pg('pg_ctl', ['-D', data, '-m', 'fast', '-w', 'stop']);
    console.log('[workspace-db] 本地工作台数据库已停止，数据保留');
  } else {
    const initialized = await access(path.join(data, 'PG_VERSION')).then(() => true, () => false);
    if (!initialized) {
      const passwordFile = path.join(local, 'init-password');
      await writeFile(passwordFile, new URL(config.databaseUrl).password, { mode: 0o600 });
      try { pg('initdb', ['-D', data, '-U', 'studio', '-A', 'scram-sha-256', '--pwfile', passwordFile, '--encoding=UTF8', '--locale=C']); }
      finally { await unlink(passwordFile); }
    }
    let running = false;
    try { pg('pg_ctl', ['-D', data, 'status']); running = true; } catch { /* A stopped owned cluster can be started. */ }
    if (!running) pg('pg_ctl', ['-D', data, '-l', path.join(local, 'postgres.log'), '-o', `-h 127.0.0.1 -p ${config.port}`, '-w', 'start']);
    if (mode === 'setup') {
      const adminUrl = new URL(config.databaseUrl); adminUrl.pathname = '/postgres';
      const admin = createPool(adminUrl.toString());
      try {
        if (!(await admin.query("SELECT 1 FROM pg_database WHERE datname='image_studio'")).rowCount) await admin.query('CREATE DATABASE image_studio');
      } finally { await admin.end(); }
      const pool = createPool(config.databaseUrl);
      try { await migrate(pool); } finally { await pool.end(); }
      env = line(env, 'STUDIO_DATABASE_URL', config.databaseUrl);
      if (!value(env, 'STUDIO_BOOTSTRAP_KEY')) env = line(env, 'STUDIO_BOOTSTRAP_KEY', randomBytes(24).toString('hex'));
      await writeFile(envFile, env, { mode: 0o600 });
      console.log('[workspace-db] 独立数据库和 schema 已就绪；配置已写入 server/.env');
      console.log('[workspace-db] 运行 npm run dev，在“商品工作台”使用 server/.env 中的 STUDIO_BOOTSTRAP_KEY 初始化账号');
    } else { console.log('[workspace-db] 本地工作台数据库已启动'); }
  }
} catch (error) {
  // Do not print connection strings or child-process arguments containing secrets.
  console.error(`[workspace-db] ${error instanceof Error && !('status' in error) ? error.message : 'PostgreSQL 操作失败，请检查本地数据库日志与端口'}`);
  process.exitCode = 1;
}
