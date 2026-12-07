import { randomUUID, createHash } from 'node:crypto';
import path from 'node:path';
import { mkdir, open, unlink, stat } from 'node:fs/promises';
import express from 'express';
import sharp from 'sharp';
import type { Metadata } from 'sharp';
import type { Pool, PoolClient } from 'pg';
import type { Request, Response } from 'express';
import { WorkspaceError, text } from './errors.ts';
import { transaction } from './db.ts';

export const imageBody = express.raw({ type: ['image/png', 'image/jpeg', 'image/webp'], limit: '20mb' });
type Media = { id: string; displayName: string; mime_type: string; byte_size: number; width: number; height: number; sha256: string };
type Upload = { bytes: Buffer; name: string; mime: string; hash?: string };
type SaveMedia = (upload: Upload) => Promise<Media>;

export async function withMediaUpload<T>(merchantId: string, storageRoot: string, pool: Pool, action: (client: PoolClient, save: SaveMedia) => Promise<T>): Promise<T> {
  const staged = new Map<string,string>();
  try {
    return await transaction(pool, client => action(client, async ({ bytes, name, mime, hash }) => {
      if (!Buffer.isBuffer(bytes) || !bytes.length || bytes.length > 20 * 1024 * 1024) {
        throw new WorkspaceError(400, 'invalid_image', '请上传 PNG、JPEG 或 WebP 图片，单张最大 20 MB');
      }
      const displayName = text(name, '图片名称', 160);
      let metadata: Metadata;
      try {
        const image = sharp(bytes, { limitInputPixels: 40_000_000 });
        metadata = await image.metadata();
        if (!['png','jpeg','webp'].includes(metadata.format ?? '') || (metadata.pages ?? 1) > 1) throw new Error();
        await image.stats();
      } catch { throw new WorkspaceError(400, 'invalid_image', '图片无法解码、超过 4000 万像素或不是支持的静态格式'); }
      const mime_type = 'image/' + metadata.format;
      if (mime !== mime_type) throw new WorkspaceError(400, 'image_type_mismatch', '图片类型与实际文件不一致');
      const id = randomUUID();
      const relative = merchantId + '/' + id + '.' + metadata.format;
      const destination = path.join(storageRoot, relative);
      await mkdir(path.dirname(destination), { recursive: true });
      const file = await open(destination, 'wx');
      staged.set(id, destination);
      try { await file.writeFile(bytes); } finally { await file.close(); }
      const sha256 = hash ?? createHash('sha256').update(bytes).digest('hex');
      await client.query('INSERT INTO studio.media_objects(id, merchant_id, storage_path, mime_type, byte_size, width, height, sha256) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)',
        [id, merchantId, relative, mime_type, bytes.length, metadata.width, metadata.height, sha256]);
      return { id, displayName, mime_type, byte_size: bytes.length, width: metadata.width, height: metadata.height, sha256 };
    }));
  } catch (error) {
    // A lost COMMIT response can leave committed rows. Delete only known unreferenced files.
    if (staged.size) {
      const referenced = await pool.query('SELECT id FROM studio.media_objects WHERE id=ANY($1::uuid[])', [[...staged.keys()]]).catch(() => null);
      if (referenced) {
        for (const { id } of referenced.rows) staged.delete(id);
        await Promise.all([...staged.values()].map(file => unlink(file).catch(() => console.error('[workspace] 图片回滚清理失败'))));
      }
    }
    throw error;
  }
}

export function storeUpload<T>(req: Request, merchantId: string, storageRoot: string, pool: Pool, attach: (client: PoolClient, media: Media) => Promise<T>) {
  const name = text(req.query.name ?? '上传图片', '图片名称', 160);
  return withMediaUpload(merchantId, storageRoot, pool, async (client, save) =>
    attach(client, await save({ name, bytes: req.body, mime: req.get('content-type')?.split(';')[0] ?? '' })));
}
export async function sendMedia(req: Request,res: Response,storageRoot: string,row: { display_name:string; storage_path:string; mime_type:string }) {
    const filename = path.resolve(storageRoot, row.storage_path);
    if (!filename.startsWith(path.resolve(storageRoot) + path.sep)) throw new WorkspaceError(500, 'invalid_storage', '媒体路径无效');
    try { await stat(filename); } catch { throw new WorkspaceError(404, 'media_missing', '图片文件缺失，请从备份恢复'); }
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Cache-Control', 'private, no-store');
    res.type(row.mime_type);
    if (req.query.download === '1') res.attachment(`${row.display_name.replace(/[\r\n/\\]/g, '_')}.${row.mime_type.split('/')[1]}`);
    res.sendFile(filename, error => { if (error && !res.headersSent) res.status(404).json({ error: { code: 'media_missing', message: '图片文件读取失败' } }); });
}
