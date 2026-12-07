import { randomUUID } from 'node:crypto';
import { imageBody, storeUpload, sendMedia } from './media.ts';
import type { Pool, QueryResultRow } from 'pg';
import type { Request, Response, Router } from 'express';
import { handle } from './auth.ts';
import type { Principal } from './auth.ts';

import { WorkspaceError, object, text, uuid } from './errors.ts';

const notFound = () => new WorkspaceError(404, 'not_found', '商品或图片不存在');
const merchant = (res: Response) => (res.locals.principal as Principal).merchant.id;
const productFields = 'id, name, category, source_note, revision, created_at, updated_at';
const cursorTime = `to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS cursor_time`;
export function pageInput(req: Request): { limit: number; afterTime: string | null; afterId: string | null } {
  const rawLimit = req.query.limit ?? '24';
  if (typeof rawLimit !== 'string' || !/^\d+$/.test(rawLimit)) throw new WorkspaceError(400, 'invalid_page', '分页参数无效');
  const limit = Number(rawLimit);
  if (limit < 1 || limit > 100) throw new WorkspaceError(400, 'invalid_page', '每页数量须为 1–100');
  if (!req.query.after) return { limit, afterTime: null, afterId: null };
  try {
    if (typeof req.query.after !== 'string' || req.query.after.length > 256) throw new Error();
    const decoded: unknown = JSON.parse(Buffer.from(req.query.after, 'base64url').toString());
    const item = object(decoded, ['time', 'id']);
    if (typeof item.time !== 'string' || !/^\d{4}-\d{2}-\d{2}T/.test(item.time) || !Number.isFinite(Date.parse(item.time))) throw new Error();
    return { limit, afterTime: item.time, afterId: uuid(item.id) };
  } catch { throw new WorkspaceError(400, 'invalid_cursor', '分页游标无效，请刷新列表'); }
}
export function page(rows: QueryResultRow[], limit: number, project = (row: QueryResultRow) => row) {
  const selected = rows.slice(0, limit);
  const last = selected.at(-1);
  return {
    items: selected.map(({ cursor_time, ...row }) => project(row)),
    next_cursor: rows.length > limit && last ? Buffer.from(JSON.stringify({ time: last.cursor_time, id: last.id })).toString('base64url') : null
  };
}
function asset(row: QueryResultRow) {
  const base = `/api/workspace/products/${row.product_id}/assets/${row.id}`;
  return { ...row, preview_url: `${base}/content`, download_url: `${base}/content?download=1` };
}

export function registerProducts(router: Router, pool: Pool, storageRoot: string): void {
  router.get('/workspace/products', handle(async (req, res) => {
    const { limit, afterTime, afterId } = pageInput(req);
    const q = req.query.q === undefined ? '' : text(req.query.q, '搜索内容', 255, false);
    const result = await pool.query(`SELECT ${productFields}, ${cursorTime} FROM studio.products
      WHERE merchant_id = $1 AND ($2 = '' OR strpos(lower(name), lower($2)) > 0)
      AND ($3::timestamptz IS NULL OR (created_at, id) < ($3::timestamptz, $4::uuid))
      ORDER BY created_at DESC, id DESC LIMIT $5`, [merchant(res), q, afterTime, afterId, limit + 1]);
    res.json(page(result.rows, limit));
  }));
  router.post('/workspace/products', handle(async (req, res) => {
    const body = object(req.body, ['name', 'category', 'source_note']);
    const values = [randomUUID(), merchant(res), text(body.name, '商品名称', 160), text(body.category, '类目', 160, false) || null, text(body.source_note, '商品说明', 20000, false) || null];
    const result = await pool.query(`INSERT INTO studio.products(id, merchant_id, name, category, source_note) VALUES ($1,$2,$3,$4,$5) RETURNING ${productFields}`, values);
    res.status(201).json(result.rows[0]);
  }));
  router.get('/workspace/products/:productId', handle(async (req, res) => {
    const result = await pool.query(`SELECT ${productFields} FROM studio.products WHERE id = $1 AND merchant_id = $2`, [uuid(req.params.productId), merchant(res)]);
    if (!result.rowCount) throw notFound();
    res.json(result.rows[0]);
  }));
  router.patch('/workspace/products/:productId', handle(async (req, res) => {
    const body = object(req.body, ['name', 'category', 'source_note', 'revision']);
    if (!Number.isSafeInteger(body.revision) || Number(body.revision) < 1) throw new WorkspaceError(400, 'invalid_revision', '缺少有效的商品版本');
    const id = uuid(req.params.productId);
    const result = await pool.query(`UPDATE studio.products SET name=$3, category=$4, source_note=$5, revision=revision+1, updated_at=now()
      WHERE id=$1 AND merchant_id=$2 AND revision=$6 RETURNING ${productFields}`,
    [id, merchant(res), text(body.name, '商品名称', 160), text(body.category, '类目', 160, false) || null, text(body.source_note, '商品说明', 20000, false) || null, body.revision]);
    if (!result.rowCount) {
      if (!(await pool.query('SELECT 1 FROM studio.products WHERE id=$1 AND merchant_id=$2', [id, merchant(res)])).rowCount) throw notFound();
      throw new WorkspaceError(409, 'revision_conflict', '商品已被其他页面修改。当前草稿已保留，请重新载入后核对再保存');
    }
    res.json(result.rows[0]);
  }));

  router.get('/workspace/products/:productId/assets', handle(async (req, res) => {
    const productId = uuid(req.params.productId);
    if (!(await pool.query('SELECT 1 FROM studio.products WHERE id=$1 AND merchant_id=$2', [productId, merchant(res)])).rowCount) throw notFound();
    const { limit, afterTime, afterId } = pageInput(req);
    const result = await pool.query(`SELECT a.id, a.product_id, a.display_name, a.origin_type, a.created_at,
      to_char(a.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS cursor_time,
      m.mime_type, m.byte_size, m.width, m.height, m.sha256
      FROM studio.product_image_assets a JOIN studio.media_objects m ON m.id=a.media_object_id AND m.merchant_id=a.merchant_id
      WHERE a.product_id=$1 AND a.merchant_id=$2 AND ($3::timestamptz IS NULL OR (a.created_at,a.id) < ($3::timestamptz,$4::uuid))
      ORDER BY a.created_at DESC, a.id DESC LIMIT $5`, [productId, merchant(res), afterTime, afterId, limit + 1]);
    res.json(page(result.rows, limit, asset));
  }));
  router.post('/workspace/products/:productId/assets', imageBody, handle(async (req, res) => {
    const productId = uuid(req.params.productId);
    const merchantId = merchant(res);
    if (!(await pool.query('SELECT 1 FROM studio.products WHERE id=$1 AND merchant_id=$2', [productId, merchantId])).rowCount) throw notFound();
    const result = await storeUpload(req, merchantId, storageRoot, pool, async (client, media) => {
      const row = await client.query(`INSERT INTO studio.product_image_assets(id,merchant_id,product_id,media_object_id,display_name)
        VALUES ($1,$2,$3,$4,$5) RETURNING id,product_id,display_name,origin_type,created_at`,
        [randomUUID(),merchantId,productId,media.id,media.displayName]);
      return asset({ ...row.rows[0], mime_type:media.mime_type, byte_size:media.byte_size, width:media.width, height:media.height,sha256:media.sha256 });
    });
    res.status(201).json(result);
  }));
  router.get('/workspace/products/:productId/assets/:assetId/content', handle(async (req, res) => {
    const result = await pool.query(`SELECT a.display_name, m.storage_path, m.mime_type FROM studio.product_image_assets a
      JOIN studio.media_objects m ON m.id=a.media_object_id AND m.merchant_id=a.merchant_id
      WHERE a.id=$1 AND a.product_id=$2 AND a.merchant_id=$3`, [uuid(req.params.assetId), uuid(req.params.productId), merchant(res)]);
    if (!result.rowCount) throw notFound();
    const row = result.rows[0];
    await sendMedia(req,res,storageRoot,row);
  }));
}
