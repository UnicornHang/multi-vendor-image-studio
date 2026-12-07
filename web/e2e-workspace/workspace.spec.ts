import { test, expect } from '@playwright/test';
import { exerciseCanvas } from './canvas';
import { spawn } from 'node:child_process';
import type { ChildProcess } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';

const root = fileURLToPath(new URL('../../', import.meta.url));
const apiPort = Number(process.env.STUDIO_E2E_API_PORT);
const apiUrl = `http://127.0.0.1:${apiPort}`;
let backend: ChildProcess | undefined;
let backendOutput = '';
async function startBackend() {
  backendOutput = '';
  backend = spawn(process.execPath, ['server/src/index.js'], {
    cwd: root, windowsHide: true,
    env: { ...process.env, HOST: '127.0.0.1', PORT: String(apiPort) },
    stdio: ['ignore', 'pipe', 'pipe']
  });
  backend.stdout?.on('data', data => { backendOutput = (backendOutput + String(data)).slice(-3000); });
  backend.stderr?.on('data', data => { backendOutput = (backendOutput + String(data)).slice(-3000); });
  backend.on('error', error => { backendOutput += error.message; });
  await expect.poll(async () => {
    if (backend?.exitCode !== null) throw new Error(`后端未能启动：${backendOutput}`);
    try { return (await fetch(`${apiUrl}/api/health`)).status; } catch { return 0; }
  }, { timeout: 20000 }).toBe(200);
}
async function stopBackend() {
  const child = backend;
  if (!child || child.exitCode !== null) return;
  await new Promise<void>(resolve => { child.once('exit', () => resolve()); child.kill('SIGTERM'); });
  backend = undefined;
}
test.beforeAll(startBackend);
test.afterAll(stopBackend);

test('初始化/登录、商品编辑、图片下载、真实后端重启和旧菜单回归', async ({ page }, info) => {
  test.setTimeout(100000);
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/#/workspace');
  await page.getByLabel('邮箱', { exact: true }).fill('browser@studio.test');
  await page.getByLabel('密码', { exact: true }).fill('browser-password-2026');
  if (await page.getByRole('heading', { name: '初始化工作台账号', exact: true }).isVisible()) {
    await page.getByLabel('初始化密钥', { exact: true }).fill(process.env.STUDIO_BOOTSTRAP_KEY!);
    await page.getByLabel('显示名称', { exact: true }).fill('浏览器验收');
    await page.getByLabel('商家名称', { exact: true }).fill('迁移验收商家');
    await page.getByRole('button', { name: '初始化并登录', exact: true }).click();
  } else { await page.getByRole('button', { name: '登录', exact: true }).click(); }
  await expect(page.getByText('迁移验收商家', { exact: true })).toBeVisible();
  const productName = `${info.project.name} 保温杯`;
  await page.getByRole('button', { name: '新建商品', exact: true }).click();
  await page.getByLabel('新商品名称', { exact: true }).fill(productName);
  await page.getByLabel('新商品类目', { exact: true }).fill('家居');
  await page.getByLabel('新商品说明', { exact: true }).fill('银色杯身，黑色杯盖');
  await page.getByRole('button', { name: '创建商品', exact: true }).click();
  await expect(page.getByLabel('商品名称', { exact: true })).toHaveValue(productName);
  await page.getByLabel('商品说明', { exact: true }).fill('编辑后的商品说明');
  await page.getByRole('button', { name: '保存资料', exact: true }).click();
  await expect(page.getByText('商品资料已保存', { exact: true })).toBeVisible();
  const png = Buffer.from(await page.evaluate(() => {
    const canvas = document.createElement('canvas'); canvas.width = 64; canvas.height = 48;
    const context = canvas.getContext('2d')!; context.fillStyle = '#21d4a4'; context.fillRect(0, 0, 64, 48);
    return canvas.toDataURL('image/png').split(',')[1];
  }), 'base64');
  await page.getByLabel('上传商品图片').setInputFiles({ name: 'reference.png', mimeType: 'image/png', buffer: png });
  await expect(page.getByRole('link', { name: '下载图片', exact: true })).toBeVisible();
  await expect(page.getByAltText('reference.png', { exact: true })).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('link', { name: '下载图片', exact: true }).click();
  const download = await downloadPromise;
  const downloadedPath = await download.path();
  expect(downloadedPath).toBeTruthy();
  const downloaded = await readFile(downloadedPath!);
  expect(createHash('sha256').update(downloaded).digest('hex')).toBe(createHash('sha256').update(png).digest('hex'));
  await page.getByRole('button', { name:'收藏到素材库' }).click();
  await page.getByRole('button', { name:'打开素材库' }).click();
  const library = page.getByRole('region', { name:'全局素材库' });
  const card = library.locator('article').first();
  await expect(card).toBeVisible();
  await card.getByRole('button',{name:'归档素材'}).click();
  await library.getByRole('button',{name:'查看已归档'}).click();
  await library.getByRole('button',{name:'恢复素材'}).first().click();
  await library.getByRole('button',{name:'返回可用素材'}).click();
  await expect(card).toBeVisible();
  const folderName=info.project.name+' 宣传素材';
  await library.getByText('管理文件夹与标签',{exact:true}).click();
  await library.getByLabel('文件夹名称',{exact:true}).fill(folderName);
  await library.getByRole('button',{name:'新建文件夹',exact:true}).click();
  await expect(library.getByLabel('目标文件夹').locator('option').filter({hasText:folderName})).toHaveCount(1);
  await expect(library.getByLabel('上传素材图片')).toBeEnabled();
  const secondName = info.project.name + '-第二张.png';
  // Drop the first HTTP response after PostgreSQL has already committed the files.
  await page.route('**/api/workspace/library/uploads', async route => {
    const committed = await route.fetch();
    expect(committed.status()).toBe(201);
    await route.abort('failed');
  }, {times:1});
  await library.getByLabel('上传素材图片',{exact:true}).setInputFiles([
    {name:info.project.name+'.png',mimeType:'image/png',buffer:png},
    {name:secondName,mimeType:'image/png',buffer:png}
  ]);
  await library.getByRole('button',{name:'重试上传（2 张）'}).click();
  await expect(library.getByText(secondName,{exact:true})).toHaveCount(1);
  await expect(library.getByText(secondName,{exact:true})).toBeVisible();
  const direct=library.locator('article').filter({has:page.getByText(info.project.name+'.png',{exact:true})});
  await direct.getByRole('checkbox').check();
  await library.getByLabel('目标文件夹').selectOption({label:folderName});
  await library.getByRole('button',{name:'移动所选素材'}).click();
  await library.getByLabel('筛选文件夹').selectOption({label:folderName});
  await expect(library.locator('article')).toHaveCount(1);
  await expect(direct.getByText(folderName,{exact:true})).toBeVisible();
  const tagName=info.project.name+' 标签';
  await library.getByLabel('标签名称',{exact:true}).fill(tagName);
  await library.getByRole('button',{name:'新建标签',exact:true}).click();
  await library.getByRole('group',{name:'所选素材的新标签',exact:true}).getByRole('checkbox',{name:tagName,exact:true}).check();
  await direct.getByRole('checkbox').check();
  await library.getByRole('button',{name:'替换所选素材标签'}).click();
  await library.getByLabel('筛选标签').selectOption({label:tagName});
  await expect(direct.locator('small')).toContainText(tagName);
  await page.getByRole('button',{name:'收起素材库'}).click();
  await exerciseCanvas(page,productName);
  await page.getByRole('button',{name:'打开连续生图'}).click();
  const sessions = page.getByRole('region',{name:'连续生图会话'});
  const title = info.project.name+' 设计稿';
  await sessions.getByLabel('会话名称',{exact:true}).fill(title);
  await sessions.getByRole('button',{name:'新建生图会话'}).click();
  await expect(sessions.getByRole('heading',{name:title})).toBeVisible();
  await sessions.getByLabel('上传会话参考图').setInputFiles({name:'风格.png',mimeType:'image/png',buffer:png});
  await expect(sessions.getByRole('checkbox',{name:'风格.png'})).toBeChecked();
  await sessions.getByLabel('本轮提示词').fill('设计两个候选');
  await sessions.getByLabel('候选图数量').fill('2');
  await sessions.getByRole('button',{name:'提交生图任务'}).click();
  await expect(sessions.locator('figure')).toHaveCount(2);
  await sessions.getByRole('button',{name:'以此图继续'}).first().click();
  await sessions.getByLabel('画幅').selectOption('4:3');
  await sessions.getByLabel('本轮提示词').fill('test-branch');
  await sessions.getByLabel('候选图数量').fill('1');
  await sessions.getByRole('button',{name:'提交生图任务'}).click();
  const branch=sessions.locator('article').filter({hasText:'test-branch'});
  await expect(branch.getByAltText('候选图 1')).toBeVisible();
  await branch.getByRole('button',{name:'收藏候选图'}).click();
  await branch.getByRole('button',{name:'加入商品图库'}).click();
  await expect(page.getByRole('link',{name:'下载图片',exact:true})).toHaveCount(2);
  const interrupt=info.project.name==='desktop';
  if (interrupt) {
    await sessions.getByLabel('本轮提示词').fill('test-interrupt');
    await sessions.getByRole('button',{name:'提交生图任务'}).click();
    await expect.poll(()=>readFile(process.env.STUDIO_E2E_INTERRUPT_MARKER!,'utf8').catch(()=>'' )).toBe('received');
  }
  await page.getByRole('button',{name:'收起连续生图'}).click();
  await page.screenshot({ path: info.outputPath('workspace.png'), fullPage: true });
  // A real process exit/start, using the same database and media directory.
  await stopBackend(); await startBackend();
  await page.reload();
  await expect(page.getByText('迁移验收商家', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: new RegExp(productName) }).click();
  await expect(page.getByLabel('商品说明', { exact: true })).toHaveValue('编辑后的商品说明');
  await page.getByRole('button',{name:'打开手动画布'}).click();
  const restoredCanvas=page.getByRole('region',{name:'手动画布'});
  await expect(restoredCanvas.getByRole('status')).toHaveText('画布版本 12');
  await restoredCanvas.getByRole('button',{name:'画布节点 提示卡'}).click();
  const restoredEditor=restoredCanvas.getByRole('region',{name:'节点文稿'});
  await restoredEditor.getByRole('button',{name:'丢弃候选'}).click();
  await expect(restoredEditor.getByRole('button',{name:'丢弃候选'})).toHaveCount(0);
  await restoredEditor.locator('summary').filter({hasText:'构图'}).click();
  await expect(restoredEditor.getByRole('textbox',{name:'布局',exact:true})).toHaveValue('居中构图');
  await expect(restoredCanvas.getByRole('list',{name:'已有连线'})).toContainText('资料卡 → 提示卡');
  await restoredCanvas.getByLabel('选择画布分组').selectOption({label:'主图方案'});
  await expect(restoredCanvas.getByRole('checkbox',{name:'资料卡'})).toBeChecked();
  await page.getByRole('button',{name:'收起手动画布'}).click();
  await expect(page.getByRole('link', { name: '下载图片', exact: true })).toHaveCount(2);
  await page.getByRole('button',{name:'打开连续生图'}).click();
  await expect(sessions.getByRole('heading',{name:title})).toBeVisible();
  await expect(sessions.locator('figure')).toHaveCount(3);
  if (interrupt) {
    const interrupted=sessions.locator('article').filter({hasText:'test-interrupt'});
    await expect(interrupted).toContainText('待核对',{timeout:45000});
    expect(await readFile(process.env.STUDIO_E2E_INTERRUPT_MARKER!,'utf8')).toBe('received');
    await interrupted.getByRole('button',{name:'确认未计费'}).click();
    await expect(interrupted).toContainText('供应商记录已核对');
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole('menuitem', { name: '适配器', exact: true }).click();
  await expect(page.getByRole('heading', { level: 1, name: '适配器', exact: true })).toBeVisible();
  await page.getByRole('menuitem', { name: '基础生图', exact: true }).click();
  await expect(page.getByRole('heading', { level: 1, name: '基础生图', exact: true })).toBeVisible();
  await page.getByRole('menuitem', { name: '商品工作台', exact: true }).click();
  await page.getByRole('button', { name: '退出登录', exact: true }).click();
  await expect(page.getByRole('heading', { name: '登录商品工作台', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: '登录商品工作台', exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});
