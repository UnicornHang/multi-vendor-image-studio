import { randomUUID } from 'node:crypto';
import type { Router } from 'express';
import type { Pool } from 'pg';
import { handle } from './auth.ts';
import { transaction } from './db.ts';
import { page, pageInput } from './products.ts';
import { WorkspaceError, object, text, uuid } from './errors.ts';

import { imageBody, storeUpload, sendMedia } from './media.ts';
import { registerLibraryUploads } from './libraryUploads.ts';
import { registerOrganization } from './organization.ts';

const root = '/workspace/library';
const missing = () => new WorkspaceError(404, 'not_found', '素材或商品不存在');

export function registerLibrary(router: Router, pool: Pool, storageRoot: string) {
  registerOrganization(router,pool);
  registerLibraryUploads(router,pool,storageRoot);
  router.get(root, handle(async (req, res) => {
    const { limit, afterTime, afterId } = pageInput(req);
    const archived = req.query.archived ?? 'false';
    if (archived !== 'true' && archived !== 'false') throw new WorkspaceError(400, 'invalid_filter', '归档筛选无效');
    const q = text(req.query.q ?? '', '素材名称', 160, false);
    const result = await pool.query(`SELECT l.id, l.display_name, l.archived, l.revision, a.product_id, l.source_asset_id, l.folder_id, ARRAY(SELECT t.name FROM studio.library_asset_tags at JOIN studio.library_tags t ON t.id=at.tag_id WHERE at.asset_id=l.id ORDER BY lower(t.name)) AS tags,
      to_char(l.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS cursor_time
      FROM studio.library_assets l LEFT JOIN studio.product_image_assets a ON a.id=l.source_asset_id AND a.merchant_id=l.merchant_id
      WHERE l.merchant_id=$1 AND l.archived=$2 AND strpos(lower(l.display_name),lower($3))>0
      AND ($4::timestamptz IS NULL OR (l.created_at,l.id)<($4::timestamptz,$5::uuid))
      AND ($7::text IS NULL OR ($7='unfiled' AND l.folder_id IS NULL) OR l.folder_id::text=$7)
      AND ($8::uuid IS NULL OR EXISTS(SELECT 1 FROM studio.library_asset_tags at WHERE at.asset_id=l.id AND at.tag_id=$8))
      ORDER BY l.created_at DESC,l.id DESC LIMIT $6`, [res.locals.principal.merchant.id, archived, q, afterTime, afterId, limit+1, req.query.folder === 'unfiled' ? 'unfiled' : req.query.folder ? uuid(req.query.folder) : null, req.query.tag ? uuid(req.query.tag) : null]);
    res.json(page(result.rows, limit));
  }));

  router.post(root + '/upload',imageBody,handle(async (req,res) => {
    const owner = res.locals.principal.merchant.id;
    const row = await storeUpload(req,owner,storageRoot,pool,async (client,media) => {
      const result = await client.query('INSERT INTO studio.library_assets(id,merchant_id,media_object_id,display_name) VALUES ($1,$2,$3,$4) RETURNING id',[randomUUID(),owner,media.id,media.displayName]);
      return result.rows[0];
    });
    res.status(201).json(row);
  }));
  router.get(root+'/:id/content',handle(async (req,res) => {
    const result = await pool.query(`SELECT a.display_name,m.mime_type,m.storage_path FROM studio.library_assets a
      JOIN studio.media_objects m ON m.id=a.media_object_id AND m.merchant_id=a.merchant_id WHERE a.id=$1 AND a.merchant_id=$2`,
      [uuid(req.params.id),res.locals.principal.merchant.id]);
    if (!result.rowCount) throw missing();
    await sendMedia(req,res,storageRoot,result.rows[0]);
  }));
  router.post(root + '/from-product', handle(async (req, res) => {
    const body = object(req.body, ['asset_id']);
    const result = await pool.query(`INSERT INTO studio.library_assets(id,merchant_id,media_object_id,source_asset_id,display_name)
      SELECT $1,a.merchant_id,a.media_object_id,a.id,a.display_name FROM studio.product_image_assets a
      WHERE a.id=$2 AND a.merchant_id=$3
      ON CONFLICT (merchant_id,media_object_id) DO UPDATE SET media_object_id=excluded.media_object_id
      RETURNING id,archived`, [randomUUID(), uuid(body.asset_id), res.locals.principal.merchant.id]);
    if (!result.rowCount) throw missing();
    res.json(result.rows[0]);
  }));

  router.patch(root + '/:id', handle(async (req,res) => {
    const body = object(req.body, ['revision','archived']);
    if (!Number.isSafeInteger(body.revision) || typeof body.archived !== 'boolean') throw new WorkspaceError(400,'invalid_request','请提供素材版本和归档状态');
    const id = uuid(req.params.id);
    const owner = res.locals.principal.merchant.id;
    const result = await pool.query('UPDATE studio.library_assets SET archived=$3,revision=revision+1 WHERE id=$1 AND merchant_id=$2 AND revision=$4 RETURNING id', [id,owner,body.archived,body.revision]);
    if (!result.rowCount) {
      if (!(await pool.query('SELECT 1 FROM studio.library_assets WHERE id=$1 AND merchant_id=$2',[id,owner])).rowCount) throw missing();
      throw new WorkspaceError(409,'revision_conflict','素材已变更，请刷新后再操作');
    }
    res.status(204).end();
  }));

  router.post(root + '/:id/collect', handle(async (req,res) => {
    const owner = res.locals.principal.merchant.id;
    const id = uuid(req.params.id);
    const target = uuid(object(req.body,['product_id']).product_id);
    const assetId = await transaction(pool, async client => {
      const library = await client.query('SELECT * FROM studio.library_assets WHERE id=$1 AND merchant_id=$2 FOR SHARE',[id,owner]);
      const item = library.rows[0];
      if (!item || !(await client.query('SELECT 1 FROM studio.products WHERE id=$1 AND merchant_id=$2',[target,owner])).rowCount) throw missing();
      if (item.archived) throw new WorkspaceError(409,'archived','请恢复素材后再加入商品');
      const source = await client.query('SELECT id FROM studio.product_image_assets WHERE id=$1 AND product_id=$2 AND merchant_id=$3',[item.source_asset_id,target,owner]);
      if (source.rowCount) return source.rows[0].id;
      const result = await client.query(`INSERT INTO studio.product_image_assets(id,merchant_id,product_id,media_object_id,display_name,origin_type,source_library_id)
        VALUES ($1,$2,$3,$4,$5,'library',$6) ON CONFLICT(product_id,source_library_id)
        DO UPDATE SET source_library_id=excluded.source_library_id RETURNING id`,[randomUUID(),owner,target,item.media_object_id,item.display_name,id]);
      return result.rows[0].id;
    });
    res.json({ asset_id: assetId });
  }));
}
