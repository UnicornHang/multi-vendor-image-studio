import '../src/config.js';
import { createPool, migrate } from '../src/workspace/db.ts';

if (!process.env.STUDIO_DATABASE_URL) {
  console.error('请在 server/.env 设置 STUDIO_DATABASE_URL（使用独立数据库，不要指向 ProductFlow 开发库）');
  process.exitCode = 1;
} else {
  const pool = createPool(process.env.STUDIO_DATABASE_URL);
  try {
    await migrate(pool);
    console.log('[migrate] 工作台 schema 已更新到版本 7');
  } catch {
    console.error('[migrate] 数据库迁移失败，请检查连接、权限及已执行迁移的一致性');
    process.exitCode = 1;
  } finally {
    await pool.end();
  }
}
