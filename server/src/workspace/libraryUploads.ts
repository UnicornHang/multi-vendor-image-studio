import express from 'express';
import type { Router } from 'express';
import type { Pool } from 'pg';
import { createHash, randomUUID } from 'node:crypto';
import { handle } from './auth.ts';
import { text, uuid, WorkspaceError } from './errors.ts';
import { withMediaUpload } from './media.ts';

const maxTotalBytes = 50 * 1024 * 1024;
const invalid = (message: string) => new WorkspaceError(400, 'invalid_upload', message);

export function registerLibraryUploads(router: Router, pool: Pool, storageRoot: string) {
  // Allow a small amount of additional space for multipart headers and boundaries.
  const multipart = express.raw({ type: 'multipart/form-data', limit: maxTotalBytes + 1024 * 1024 });
  router.post('/workspace/library/uploads', multipart, handle(async (req, res) => {
    if (!Buffer.isBuffer(req.body)) throw invalid('请用表单上传图片');
    let form: FormData;
    try {
      form = await new Response(new Uint8Array(req.body.buffer as ArrayBuffer, req.body.byteOffset, req.body.length), { headers: { 'Content-Type': req.get('content-type')! } }).formData();
    } catch { throw invalid('上传表单无效'); }
    const files = form.getAll('files');
    if (!files.length || files.length > 20) throw invalid('每批请选择 1 到 20 张图片');
    const folders = form.getAll('folder_id');
    if (folders.length > 1) throw invalid('每批只能选择一个文件夹');
    const folder = folders[0] ? uuid(folders[0]).toLowerCase() : null;
    const key = text(req.get('Idempotency-Key') ?? '', '上传请求标识', 160, false);
    const owner = res.locals.principal.merchant.id;
    let total = 0;
    const uploads: { bytes: Buffer; name: string; mime: string; hash: string }[] = [];
    for (const file of files) {
      if (typeof file === 'string' || !file.size || file.size > 20 * 1024 * 1024) throw invalid('每张图片须有内容且不能超过 20 MB');
      total += file.size;
      if (total > maxTotalBytes) throw new WorkspaceError(413, 'upload_too_large', '每批图片总大小不能超过 50 MB');
      const bytes = Buffer.from(await file.arrayBuffer());
      const name = text(file.name, '图片名称', 160);
      uploads.push({ bytes, name, mime: file.type, hash: createHash('sha256').update(bytes).digest('hex') });
    }
    const signature = createHash('sha256').update(JSON.stringify([folder, uploads.map(f => [f.name, f.mime, f.hash])])).digest('hex');
    const ids = await withMediaUpload(owner, storageRoot, pool, async (client, save) => {
      if (key) {
        await client.query('SELECT pg_advisory_xact_lock(hashtextextended($1,0))', [owner + '/' + key]);
        const prior = (await client.query('SELECT request_hash,asset_ids FROM studio.library_upload_keys WHERE merchant_id=$1 AND request_key=$2', [owner, key])).rows[0];
        if (prior) {
          if (prior.request_hash !== signature) throw new WorkspaceError(409, 'idempotency_conflict', '相同的请求标识已用于另一批图片');
          return prior.asset_ids as string[];
        }
      }
      if (folder && !(await client.query('SELECT id FROM studio.library_folders WHERE merchant_id=$1 AND id=$2 FOR KEY SHARE', [owner, folder])).rowCount) {
        throw new WorkspaceError(404, 'not_found', '目标文件夹不存在');
      }
      const assetIds: string[] = [];
      for (const upload of uploads) {
        const media = await save(upload);
        const id = randomUUID();
        await client.query('INSERT INTO studio.library_assets(id,merchant_id,media_object_id,display_name,folder_id) VALUES ($1,$2,$3,$4,$5)', [id,owner,media.id,media.displayName,folder]);
        assetIds.push(id);
      }
      if (key) await client.query('INSERT INTO studio.library_upload_keys(merchant_id,request_key,request_hash,asset_ids) VALUES ($1,$2,$3,$4)', [owner,key,signature,assetIds]);
      return assetIds;
    });
    res.status(201).json({ ids });
  }));
}
