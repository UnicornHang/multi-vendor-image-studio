import { randomUUID } from 'node:crypto';
import type { Router } from 'express';
import type { Pool, PoolClient } from 'pg';
import { handle } from './auth.ts';
import { transaction } from './db.ts';
import { WorkspaceError, object, text, uuid } from './errors.ts';

const base = '/workspace/library';
const missing = () => new WorkspaceError(404, 'not_found', '素材、标签或文件夹不存在');
type Kind = 'folders' | 'tags';
const table = { folders: 'studio.library_folders', tags: 'studio.library_tags' };
function name(value: unknown, kind: Kind) {
  return text(typeof value === 'string' ? value.trim().replace(/\s+/g,' ') : value, '名称', kind === 'folders' ? 120 : 80);
}
async function ensureName(client: Pool | PoolClient, owner: string, kind: Kind, value: string) {
  const result = await client.query(`INSERT INTO ${table[kind]}(id,merchant_id,name) VALUES($1,$2,$3)
    ON CONFLICT (merchant_id,lower(name)) DO UPDATE SET name=${table[kind].split('.')[1]}.name RETURNING id,name`,
    [randomUUID(),owner,value]);
  return result.rows[0];
}
export function registerOrganization(router: Router, pool: Pool) {
  for (const kind of ['folders','tags'] as const) {
    const route = base + '/' + kind;
    router.get(route, handle(async (_req,res) => {
      const rows = await pool.query(`SELECT id,name FROM ${table[kind]} WHERE merchant_id=$1 ORDER BY lower(name),id`,[res.locals.principal.merchant.id]);
      res.json(rows.rows);
    }));
    router.post(route, handle(async (req,res) => {
      const body = object(req.body,['name']);
      res.json(await ensureName(pool,res.locals.principal.merchant.id,kind,name(body.name,kind)));
    }));
    router.patch(route+'/:id',handle(async (req,res) => {
      const body = object(req.body,['name','expected_name']);
      const owner = res.locals.principal.merchant.id;
      const id = uuid(req.params.id);
      await transaction(pool,async client => {
        const old = await client.query(`SELECT name FROM ${table[kind]} WHERE id=$1 AND merchant_id=$2 FOR UPDATE`,[id,owner]);
        if (!old.rowCount) throw missing();
        if (old.rows[0].name !== body.expected_name) throw new WorkspaceError(409,'name_conflict','名称已更改，请刷新');
        try { await client.query(`UPDATE ${table[kind]} SET name=$3 WHERE id=$1 AND merchant_id=$2`,[id,owner,name(body.name,kind)]); }
        catch (err) {
          if ((err as {code?:string}).code === '23505') throw new WorkspaceError(409,'duplicate_name','该名称已存在');
          throw err;
        }
      });
      res.status(204).end();
    }));
    router.delete(route+'/:id',handle(async (req,res) => {
      const owner = res.locals.principal.merchant.id;
      const id = uuid(req.params.id);
      await transaction(pool,async client => {
        if (!(await client.query(`SELECT id FROM ${table[kind]} WHERE id=$1 AND merchant_id=$2 FOR UPDATE`,[id,owner])).rowCount) throw missing();
        if (kind === 'folders') {
          await client.query('UPDATE studio.library_assets SET folder_id=NULL,revision=revision+1 WHERE merchant_id=$1 AND folder_id=$2',[owner,id]);
        } else {
          await client.query('UPDATE studio.library_assets SET revision=revision+1 WHERE merchant_id=$1 AND id IN (SELECT asset_id FROM studio.library_asset_tags WHERE merchant_id=$1 AND tag_id=$2)',[owner,id]);
        }
        await client.query(`DELETE FROM ${table[kind]} WHERE merchant_id=$1 AND id=$2`,[owner,id]);
      });
      res.status(204).end();
    }));
  }

  router.post(base+'/organize',handle(async (req,res) => {
    const body = object(req.body,['assets','folder_id','tags']);
    if (!Array.isArray(body.assets) || !body.assets.length || body.assets.length>100) throw new WorkspaceError(400,'invalid_selection','请选择 1–100 张素材');
    const revisions = new Map<string,number>();
    for (const entry of body.assets) {
      const asset = object(entry,['id','revision']);
      const id = uuid(asset.id);
      if (revisions.has(id) || !Number.isSafeInteger(asset.revision) || Number(asset.revision)<1) throw new WorkspaceError(400,'invalid_selection','素材重复或版本无效');
      revisions.set(id,Number(asset.revision));
    }
    if (('folder_id' in body) === ('tags' in body)) throw new WorkspaceError(400,'invalid_action','请选择移动或设置标签');
    const owner = res.locals.principal.merchant.id;
    const ids = [...revisions.keys()];
    await transaction(pool,async client => {
      let folder: string | null = null;
      let tags: string[] = [];
      if ('folder_id' in body && body.folder_id !== null) {
        folder = uuid(body.folder_id);
        if (!(await client.query('SELECT id FROM studio.library_folders WHERE merchant_id=$1 AND id=$2 FOR SHARE',[owner,folder])).rowCount) throw missing();
      }
      if ('tags' in body) {
        if (!Array.isArray(body.tags) || body.tags.length>100) throw new WorkspaceError(400,'invalid_tags','标签列表无效');
        const names = new Set(body.tags.map(v=>name(v,'tags')));
        for (const tag of [...names].sort()) tags.push((await ensureName(client,owner,'tags',tag)).id);
        tags = [...new Set(tags)];
      }
      const selected = await client.query('SELECT id,revision,archived FROM studio.library_assets WHERE merchant_id=$1 AND id=ANY($2::uuid[]) ORDER BY id FOR UPDATE',[owner,ids]);
      if (selected.rowCount !== ids.length) throw missing();
      if (selected.rows.some(a=>a.archived || revisions.get(a.id)!==a.revision)) throw new WorkspaceError(409,'selection_changed','素材已变更或归档，请重新查询后选择');
      if ('tags' in body) {
        await client.query('DELETE FROM studio.library_asset_tags WHERE merchant_id=$1 AND asset_id=ANY($2::uuid[])',[owner,ids]);
        await client.query('INSERT INTO studio.library_asset_tags(merchant_id,asset_id,tag_id) SELECT $1,a,t FROM unnest($2::uuid[]) a CROSS JOIN unnest($3::uuid[]) t',[owner,ids,tags]);
        await client.query('UPDATE studio.library_assets SET revision=revision+1 WHERE merchant_id=$1 AND id=ANY($2::uuid[])',[owner,ids]);
      } else {
        await client.query('UPDATE studio.library_assets SET folder_id=$3,revision=revision+1 WHERE merchant_id=$1 AND id=ANY($2::uuid[])',[owner,ids,folder]);
      }
    });
    res.status(204).end();
  }));
}
