import { createHash, randomBytes, randomUUID, timingSafeEqual } from 'node:crypto';
import bcrypt from 'bcryptjs';
import type { Pool } from 'pg';
import type { Request, Response, Router, RequestHandler } from 'express';
import { transaction } from './db.ts';
import { WorkspaceError, object, text } from './errors.ts';

export interface Principal {
  user: { id: string; email: string; display_name: string; is_operator: boolean };
  merchant: { id: string; name: string; status: string };
}
export interface AuthOptions { bootstrapKey: string; secureCookie: boolean }
export type AsyncHandler = (req: Request, res: Response) => Promise<unknown>;
export const handle = (fn: AsyncHandler): RequestHandler => (req, res, next) => { Promise.resolve(fn(req, res)).catch(next); };
const cookieName = 'studio_session';
const ttlSeconds = 14 * 24 * 60 * 60;
const unknownHash = bcrypt.hashSync('unavailable-password', 12);
const digest = (value: string) => createHash('sha256').update(value).digest('hex');

function token(req: Request): string {
  const value = (req.headers.cookie || '').split(';').map(item => item.trim()).find(item => item.startsWith(`${cookieName}=`))?.slice(cookieName.length + 1) || '';
  return /^[a-f0-9]{64}$/.test(value) ? value : '';
}
function email(value: unknown): string {
  const normalized = text(value, '邮箱', 320).toLowerCase();
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalized)) throw new WorkspaceError(400, 'invalid_email', '请输入有效邮箱');
  return normalized;
}
function password(value: unknown): string {
  if (typeof value !== 'string' || [...value].length < 8 || Buffer.byteLength(value) > 72) throw new WorkspaceError(400, 'invalid_password', '密码至少 8 个字符，最多 72 字节');
  return value;
}
function setCookie(res: Response, value: string, secure: boolean): void {
  res.cookie(cookieName, value, { httpOnly: true, sameSite: 'strict', secure, path: '/', maxAge: value ? ttlSeconds * 1000 : 0 });
}
async function limitAttempt(pool: Pool, key: string, limit: number): Promise<void> {
  const result = await pool.query<{ attempts: number }>(`INSERT INTO studio.auth_attempts(key, attempts) VALUES ($1, 1)
    ON CONFLICT(key) DO UPDATE SET
      attempts = CASE WHEN studio.auth_attempts.window_start < now() - interval '15 minutes' THEN 1 ELSE studio.auth_attempts.attempts + 1 END,
      window_start = CASE WHEN studio.auth_attempts.window_start < now() - interval '15 minutes' THEN now() ELSE studio.auth_attempts.window_start END
    RETURNING attempts`, [digest(key)]);
  if (result.rows[0].attempts > limit) throw new WorkspaceError(429, 'rate_limited', '尝试次数过多，请在 15 分钟后重试');
}

export async function principal(pool: Pool, req: Request): Promise<Principal | null> {
  const value = token(req);
  if (!value) return null;
  const result = await pool.query(`SELECT u.id, u.email, u.display_name, u.is_operator,
    m.id AS merchant_id, m.name AS merchant_name, m.status AS merchant_status
    FROM studio.auth_sessions s JOIN studio.users u ON u.id = s.user_id JOIN studio.merchants m ON m.id = u.merchant_id
    WHERE s.token_hash = $1 AND s.revoked_at IS NULL AND s.expires_at > now() AND u.status = 'active'`, [digest(value)]);
  const row = result.rows[0];
  return row ? {
    user: { id: row.id, email: row.email, display_name: row.display_name, is_operator: row.is_operator },
    merchant: { id: row.merchant_id, name: row.merchant_name, status: row.merchant_status }
  } : null;
}

export function registerAuth(router: Router, pool: Pool, options: AuthOptions): void {
  router.get('/auth/session', handle(async (req, res) => {
    const identity = await principal(pool, req);
    const count = await pool.query('SELECT EXISTS(SELECT 1 FROM studio.users) AS initialized');
    res.json({ authenticated: Boolean(identity), bootstrap_required: !count.rows[0].initialized, user: identity?.user ?? null, merchant: identity?.merchant ?? null });
  }));
  router.post('/auth/bootstrap', handle(async (req, res) => {
    await limitAttempt(pool, `bootstrap:${req.ip}`, 10);
    if (options.bootstrapKey.length < 16) throw new WorkspaceError(503, 'bootstrap_unconfigured', '请先配置至少 16 位的 STUDIO_BOOTSTRAP_KEY');
    const body = object(req.body, ['admin_key', 'email', 'password', 'display_name', 'merchant_name']);
    const key = typeof body.admin_key === 'string' ? body.admin_key : '';
    if (!timingSafeEqual(Buffer.from(digest(key), 'hex'), Buffer.from(digest(options.bootstrapKey), 'hex'))) throw new WorkspaceError(403, 'invalid_bootstrap_key', '初始化密钥错误');
    const address = email(body.email);
    const secret = await bcrypt.hash(password(body.password), 12);
    const display = text(body.display_name, '显示名称', 160);
    const merchant = text(body.merchant_name, '商家名称', 160);
    const userId = randomUUID();
    const merchantId = randomUUID();
    const sessionToken = randomBytes(32).toString('hex');
    await transaction(pool, async client => {
      await client.query("SELECT pg_advisory_xact_lock(hashtext('image-studio-bootstrap'))");
      if ((await client.query('SELECT 1 FROM studio.users LIMIT 1')).rowCount) throw new WorkspaceError(409, 'already_initialized', '账号已初始化，请使用邮箱和密码登录');
      await client.query('INSERT INTO studio.merchants(id, name) VALUES ($1, $2)', [merchantId, merchant]);
      await client.query('INSERT INTO studio.users(id, merchant_id, email, password_hash, display_name, is_operator) VALUES ($1,$2,$3,$4,$5,true)', [userId, merchantId, address, secret, display]);
      await client.query("INSERT INTO studio.auth_sessions(token_hash, user_id, expires_at) VALUES ($1,$2,now() + interval '14 days')", [digest(sessionToken), userId]);
    });
    setCookie(res, sessionToken, options.secureCookie);
    res.status(201).json({ authenticated: true });
  }));
  router.post('/auth/session', handle(async (req, res) => {
    await limitAttempt(pool, `login-ip:${req.ip}`, 100);
    const body = object(req.body, ['email', 'password']);
    const address = email(body.email);
    const value = password(body.password);
    await limitAttempt(pool, `login:${req.ip}:${address}`, 10);
    const users = await pool.query('SELECT id, password_hash, status FROM studio.users WHERE email = $1', [address]);
    const user = users.rows[0];
    const matches = await bcrypt.compare(value, user?.password_hash || unknownHash);
    if (!user || !matches || user.status !== 'active') throw new WorkspaceError(401, 'invalid_credentials', '邮箱或密码错误');
    const sessionToken = randomBytes(32).toString('hex');
    await pool.query("INSERT INTO studio.auth_sessions(token_hash, user_id, expires_at) VALUES ($1,$2,now() + interval '14 days')", [digest(sessionToken), user.id]);
    setCookie(res, sessionToken, options.secureCookie);
    res.json({ authenticated: true });
  }));
  router.delete('/auth/session', handle(async (req, res) => {
    const value = token(req);
    if (value) await pool.query('UPDATE studio.auth_sessions SET revoked_at = now() WHERE token_hash = $1 AND revoked_at IS NULL', [digest(value)]);
    setCookie(res, '', options.secureCookie);
    res.status(204).end();
  }));
}

export function requirePrincipal(pool: Pool): RequestHandler {
  return (req, res, next) => {
    principal(pool, req).then(identity => {
      if (!identity) throw new WorkspaceError(401, 'authentication_required', '请先登录商品工作台');
      if (identity.merchant.status !== 'active') throw new WorkspaceError(403, 'merchant_suspended', '当前商家已停用');
      res.locals.principal = identity;
      next();
    }).catch(next);
  };
}
