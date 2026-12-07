import path from 'node:path';
import { fileURLToPath } from 'node:url';
import express from 'express';
import type { Pool } from 'pg';
import type { ErrorRequestHandler } from 'express';
import { createPool } from './db.ts';
import { registerAuth, requirePrincipal } from './auth.ts';
import { registerLibrary } from './library.ts';
import { registerProducts } from './products.ts';
import { registerCanvas } from './canvas.ts';
import { registerDocumentCandidates } from './documentCandidates.ts';
import { WorkspaceError } from './errors.ts';

import { generationWorker } from './generationWorker.ts';
import { registerImageSessions } from './imageSessions.ts';

export interface WorkspaceOptions {
  databaseUrl?: string;
  pool?: Pool;
  storageRoot?: string;
  bootstrapKey?: string;
  allowedOrigins?: string[];
  secureCookie?: boolean;
}

export function createWorkspace(options: WorkspaceOptions = {}) {
  const databaseUrl = options.databaseUrl ?? process.env.STUDIO_DATABASE_URL;
  const pool = options.pool ?? (databaseUrl ? createPool(databaseUrl) : null);
  const serverRoot = fileURLToPath(new URL('../../', import.meta.url));
  const storageRoot = path.resolve(serverRoot, options.storageRoot ?? process.env.STUDIO_STORAGE_ROOT ?? 'data/media');
  const allowedOrigins = options.allowedOrigins ?? (process.env.STUDIO_ALLOWED_ORIGINS ?? 'http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8787,http://localhost:8787').split(',').map(item => item.trim()).filter(Boolean);
  const router = express.Router();
  router.use(['/workspace', '/auth'], (req, res, next) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Idempotency-Key');
    const origin = req.get('origin');
    res.removeHeader('Access-Control-Allow-Origin');
    if (origin && allowedOrigins.includes(origin)) {
      res.setHeader('Access-Control-Allow-Origin', origin);
      res.setHeader('Access-Control-Allow-Credentials', 'true');
      res.vary('Origin');
    }
    if (req.method === 'OPTIONS') return void res.status(204).end();
    if (['GET', 'HEAD'].includes(req.method)) return next();
    let source = origin;
    if (!source && req.get('referer')) {
      try { source = new URL(req.get('referer')!).origin; } catch { /* Rejected below. */ }
    }
    if (!source || !allowedOrigins.includes(source)) return next(new WorkspaceError(403, 'origin_forbidden', '请求来源未获允许，请检查 STUDIO_ALLOWED_ORIGINS'));
    next();
  });
  router.get('/workspace/status', async (_req, res) => {
    if (!pool) return res.json({ configured: false, ready: false, message: '请在 server/.env 配置 STUDIO_DATABASE_URL 并执行 npm run db:migrate' });
    try {
      const result = await pool.query('SELECT version FROM studio.schema_migrations WHERE version = 7');
      res.json({ configured: true, ready: Boolean(result.rowCount), message: result.rowCount ? '商品工作台已就绪' : '请执行 npm run db:migrate' });
    } catch {
      res.status(503).json({ configured: true, ready: false, message: '数据库不可用或尚未迁移，请检查连接并执行 npm run db:migrate' });
    }
  });
  const worker = pool ? generationWorker(pool,storageRoot) : null;
  if (pool && worker) {
    registerAuth(router, pool, { bootstrapKey: options.bootstrapKey ?? process.env.STUDIO_BOOTSTRAP_KEY ?? '', secureCookie: options.secureCookie ?? process.env.STUDIO_COOKIE_SECURE === '1' });
    router.use('/workspace', requirePrincipal(pool));
    registerImageSessions(router,pool,storageRoot,worker.wake);
    registerProducts(router, pool, storageRoot);
    registerCanvas(router,pool);
    registerDocumentCandidates(router,pool);
    registerLibrary(router, pool, storageRoot);
  } else {
    router.use(['/workspace', '/auth'], (_req, _res, next) => next(new WorkspaceError(503, 'workspace_unconfigured', '商品工作台尚未配置数据库')));
  }
  const errors: ErrorRequestHandler = (error: unknown, _req, res, next) => {
    if (res.headersSent) return next(error);
    if (error instanceof WorkspaceError) return void res.status(error.status).json({ error: { code: error.code, message: error.message } });
    const code = error && typeof error === 'object' && 'code' in error ? String(error.code) : '';
    if (code==='23505' && error && typeof error==='object' && 'constraint' in error && error.constraint==='image_session_active') {
      return void res.status(409).json({ error: { code:'session_conflict', message:'当前会话已有活动任务，请刷新' } });
    }
    const errorType = error && typeof error === 'object' && 'type' in error ? String(error.type) : '';
    if (errorType === 'entity.too.large') return void res.status(413).json({ error: { code: 'image_too_large', message: _req.is('multipart/form-data') ? '每批图片总大小不能超过 50 MB' : '图片不能超过 20 MB' } });
    const unavailable = ['ECONNREFUSED', 'ENOTFOUND', 'ETIMEDOUT', '42P01', '3F000', '57P01', '53300', '28P01'].includes(code) || code.startsWith('08');
    console.error(`[workspace] 请求失败（${code || 'internal'}）`);
    res.status(unavailable ? 503 : 500).json({ error: { code: unavailable ? 'database_unavailable' : 'workspace_error', message: unavailable ? '数据库暂不可用或尚未迁移，请稍后重试' : '商品工作台操作失败，请检查服务日志后重试' } });
  };
  router.use(errors);
  return { router, pool, start: () => worker?.start(), close: async () => { await worker?.stop(); if (pool && !options.pool) await pool.end(); } };
}
