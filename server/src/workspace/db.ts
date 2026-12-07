import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import pg from 'pg';
import type { Pool, PoolClient } from 'pg';

export function createPool(connectionString: string): Pool {
  const pool = new pg.Pool({ connectionString, max: 8, connectionTimeoutMillis: 4000, statement_timeout: 15000, idleTimeoutMillis: 10000 });
  pool.on('error', () => console.error('[workspace] 数据库连接中断，后续请求将重新连接'));
  return pool;
}

export async function transaction<T>(pool: Pool, action: (client: PoolClient) => Promise<T>): Promise<T> {
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    const result = await action(client);
    await client.query('COMMIT');
    return result;
  } catch (error) {
    await client.query('ROLLBACK');
    throw error;
  } finally {
    client.release();
  }
}

export async function migrate(pool: Pool): Promise<void> {
  const files = ['schema.sql', 'library.sql', 'organization.sql', 'upload_keys.sql', 'sessions.sql', 'canvas.sql', 'candidates.sql'];
  await transaction(pool, async client => {
    await client.query("SELECT pg_advisory_xact_lock(hashtext('image-studio-schema'))");
    await client.query('CREATE SCHEMA IF NOT EXISTS studio');
    await client.query('CREATE TABLE IF NOT EXISTS studio.schema_migrations (version integer PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())');
    for (const [index, file] of files.entries()) {
      const version = index + 1;
      const sql = await readFile(new URL(file, import.meta.url), 'utf8');
      const checksum = createHash('sha256').update(sql).digest('hex');
      const existing = await client.query('SELECT checksum FROM studio.schema_migrations WHERE version = $1', [version]);
      if (existing.rowCount) {
        if (existing.rows[0].checksum !== checksum) throw new Error('已执行的迁移发生变化：' + file);
        continue;
      }
      await client.query(sql);
      await client.query('INSERT INTO studio.schema_migrations(version,checksum) VALUES ($1,$2)', [version,checksum]);
    }
  });
}
