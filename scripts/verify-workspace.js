// Owns a disposable PostgreSQL cluster. It never connects to the development database.
import { execFileSync, spawn } from 'node:child_process';
import { mkdtemp, mkdir, rm, readFile } from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import net from 'node:net';
import http from 'node:http';
import { writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { randomBytes } from 'node:crypto';
import { createPool, migrate } from '../server/src/workspace/db.ts';

const root = fileURLToPath(new URL('../', import.meta.url));
const executable = name => process.platform === 'win32' ? `${name}.exe` : name;
let pgBin = process.env.STUDIO_PG_BIN;
if (!pgBin) {
  try {
    const command = process.platform === 'win32' ? 'where.exe' : 'which';
    pgBin = path.dirname(execFileSync(command, [executable('psql')], { encoding: 'utf8', windowsHide: true }).trim().split(/\r?\n/)[0]);
  } catch { throw new Error('找不到 PostgreSQL 工具。请设置 STUDIO_PG_BIN 为包含 initdb、pg_ctl、psql 的目录'); }
}
const temp = await mkdtemp(path.join(os.tmpdir(), 'studio-workspace-verify-'));
const data = path.join(temp, 'pgdata');
const pgLog = path.join(temp, 'postgres.log');
let started = false;
let partialCalls=0;
const interruptMarker=path.join(temp,'interrupted-call.txt');
const fakeProvider = http.createServer(async (req,res)=>{
  const chunks=[];
  for await (const chunk of req) chunks.push(chunk);
  const body=JSON.parse(Buffer.concat(chunks).toString());
  if(req.url==='/documents'){
    const input=JSON.parse(body.messages[1].content);
    const fixtures={
      creative_brief:{goal:'展示商品用途',key_messages:['突出材质'],required_elements:['产品细节']},
      visual_system:{style:['自然光'],colors:[{role:'主色',value:'#334455',label:'深蓝'}]},
      image_prompt:{design_goal:'突出商品轮廓','composition.layout':'居中构图','text.headline':'轻松出发'}
    };
    await new Promise(resolve=>setTimeout(resolve,150));
    const output=input.inputs.title==='测试异常返回'?'invalid':JSON.stringify(fixtures[input.inputs.kind]);
    res.setHeader('Content-Type','application/json');
    res.end(JSON.stringify({choices:[{message:{content:output}}]}));return;
  }
  const parts=body.contents?.[0]?.parts??[];
  const prompt=parts[0]?.text??body.prompt;
  res.setHeader('Content-Type','application/json');
  if (prompt==='test-interrupt') {
    await writeFile(interruptMarker,'received',{flag:'a'});
    return; // Hold the HTTP response until the backend process exits.
  }
  if (prompt==='test-rejected' || (prompt==='test-partial' && ++partialCalls===2)) {res.writeHead(400);res.end(JSON.stringify({error:{message:'invalid'}}));return;}
  if (prompt==='test-uncertain') {res.writeHead(503);res.end('{}');return;}
  if (prompt==='test-branch' && (parts.filter(p=>p.inlineData).length!==2 || body.generationConfig?.imageConfig?.aspectRatio!=='4:3')) {res.writeHead(400);res.end('{}');return;}
  const data=parts.find(p=>p.inlineData)?.inlineData.data??'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAEElEQVR4AQEFAPr/AP8AAP8FAAH/+lyI0QAAAABJRU5ErkJggg==';
  res.end(JSON.stringify({candidates:[{content:{parts:[{inlineData:{mimeType:'image/png',data}}]}}],data:[{b64_json:data}]}));
});
let currentChild;
const children = new Set();
// Windows pg_ctl may pass pipe handles to the daemon. No inherited pipe may
// keep execFileSync waiting after pg_ctl itself exits; server logs use -l.
const pg = (command, args) => execFileSync(path.join(pgBin, executable(command)), args, { windowsHide: true, stdio: 'ignore', timeout: 60000 });
async function freePort() {
  const server = net.createServer();
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve); });
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return port;
}
async function run(args, env) {
  const child = spawn(process.execPath, args, { cwd: root, env: { ...process.env, ...env }, stdio: 'inherit', windowsHide: true });
  currentChild = child; children.add(child);
  await new Promise((resolve, reject) => {
    child.on('error', reject);
    child.on('exit', code => { children.delete(child); currentChild = null; code === 0 ? resolve() : reject(new Error(`验证命令失败（退出码 ${code}）`)); });
  });
}
process.on('SIGINT', () => { currentChild?.kill(); });
process.on('SIGTERM', () => { currentChild?.kill(); });

try {
  const port = await freePort();
  console.log('[verify] 初始化独立 PostgreSQL 测试集群（仅监听 127.0.0.1）');
  pg('initdb', ['-D', data, '-U', 'studio_test', '-A', 'trust', '--encoding=UTF8', '--locale=C']);
  pg('pg_ctl', ['-D', data, '-l', pgLog, '-o', `-h 127.0.0.1 -p ${port} -F`, '-w', 'start']);
  started = true;
  const databaseUrl = `postgresql://studio_test@127.0.0.1:${port}/postgres`;
  await new Promise(resolve=>fakeProvider.listen(0,'127.0.0.1',resolve));
  const channelsFile=path.join(temp,'test-channels.json');
  const baseUrl='http://127.0.0.1:'+fakeProvider.address().port;
  await writeFile(channelsFile,JSON.stringify([['gemini','gemini-image'],['openai','images_generations']].map(([provider,mode])=>({provider,mode,baseUrl,path:'/generate',apiKey:'local-test'}))));
  const providerEnv={CHANNELS_FILE:channelsFile,ALLOWED_UPSTREAM_HOSTS:'127.0.0.1',DATA_DIR:path.join(temp,'legacy-data'),QUOTA_TRIAL_UNITS:'100',
    AGENT_BASE_URL:baseUrl,AGENT_PATH:'/documents',AGENT_API_KEY:'local-test',AGENT_MODEL:'test-document'};
  await run(['--test', 'server/test/workspace.integration.js'], { ...providerEnv, STUDIO_TEST_DATABASE_URL: databaseUrl, STUDIO_TEST_PROVIDER:'local' });
  if (!process.argv.includes('--api-only')) {
    const admin = createPool(databaseUrl);
    try { await admin.query('CREATE DATABASE studio_browser'); } finally { await admin.end(); }
    const browserUrl = `postgresql://studio_test@127.0.0.1:${port}/studio_browser`;
    const pool = createPool(browserUrl);
    try { await migrate(pool); } finally { await pool.end(); }
    await mkdir(path.join(temp, 'browser-media'));
    const apiPort = await freePort(); const webPort = await freePort();
    console.log('[verify] 在全新数据库运行 Vue 浏览器验收');
    await run(['web/node_modules/@playwright/test/cli.js', 'test', '--config', 'web/playwright.workspace.config.ts'], {
      ...providerEnv, STUDIO_DATABASE_URL: browserUrl, STUDIO_E2E_INTERRUPT_MARKER:interruptMarker,
      STUDIO_STORAGE_ROOT: path.join(temp, 'browser-media'),
      DATA_DIR: path.join(temp, 'legacy-data'),
      STUDIO_E2E_API_PORT: String(apiPort), STUDIO_E2E_WEB_PORT: String(webPort),
      STUDIO_BOOTSTRAP_KEY: randomBytes(24).toString('hex'),
      STUDIO_ALLOWED_ORIGINS: `http://127.0.0.1:${webPort}`,
      STUDIO_COOKIE_SECURE: '0'
    });
  }
  console.log('[verify] 商品工作台验收通过');
} catch (error) {
  console.error(error instanceof Error ? error.message : '验证失败');
  if (!started) {
    try { console.error((await readFile(pgLog, 'utf8')).slice(-2500)); } catch { /* Startup may not have produced a log. */ }
  }
  process.exitCode = 1;
} finally {
  if (fakeProvider.listening) await new Promise(resolve=>fakeProvider.close(resolve));
  for (const child of children) child.kill();
  if (started) {
    try { pg('pg_ctl', ['-D', data, '-m', 'fast', '-w', 'stop']); }
    catch { console.error(`[verify] 测试 PostgreSQL 未能停止，数据保留在 ${temp}`); process.exitCode = 1; started = false; }
  }
  // Only delete the mkdtemp-owned directory after its PostgreSQL has stopped.
  const resolved = path.resolve(temp);
  if (process.exitCode !== 1 && resolved.startsWith(path.resolve(os.tmpdir()) + path.sep) && path.basename(resolved).startsWith('studio-workspace-verify-')) {
    await rm(resolved, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  } else { console.log(`[verify] 验证文件保留在 ${temp}`); }
}
