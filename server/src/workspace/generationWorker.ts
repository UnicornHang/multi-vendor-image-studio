import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import type { Pool, PoolClient } from 'pg';
import { runGeneration } from '../services/generate.js';
import { resolveChannel, channelApiKey } from '../services/channels.js';
import { getMode } from '../adapters/index.js';
import { modeCapabilities } from '../adapters/registry.js';
import { transaction } from './db.ts';
import { withMediaUpload } from './media.ts';
import { WorkspaceError } from './errors.ts';

export function sessionChannel(provider:'openai'|'gemini') {
  const mode=provider==='gemini'?'gemini-image':'images_generations';
  const channel=resolveChannel(provider,mode)!;
  const adapter=getMode(provider,mode)!.mode;
  const sizes=modeCapabilities(adapter,channel.model).aspect_detail as {label:string;value:string}[];
  return {provider,mode,model:channel.model,sizes,defaultSize:adapter.defaults.aspect};
}

export async function reserve(client: PoolClient, owner: string, task: string, attempt: number) {
  const raw = process.env.QUOTA_TRIAL_UNITS;
  const trial = raw && /^\d+$/.test(raw) && Number(raw)<=2147483647 ? Number(raw) : 100;
  await client.query('INSERT INTO studio.generation_accounts VALUES ($1,$2) ON CONFLICT DO NOTHING',[owner,trial]);
  const account = await client.query('SELECT units FROM studio.generation_accounts WHERE merchant_id=$1 FOR UPDATE',[owner]);
  const used = await client.query("SELECT count(*)::int AS n FROM studio.generation_holds WHERE merchant_id=$1 AND status<>'released'",[owner]);
  if (account.rows[0].units <= used.rows[0].n) throw new WorkspaceError(409,'quota_exhausted','商家生图额度已用完');
  await client.query("INSERT INTO studio.generation_holds(task_id,attempt,merchant_id,status,start_completed) SELECT id,$2,$3,'reserved',completed FROM studio.image_tasks WHERE id=$1",[task,attempt,owner]);
}
export async function finishHold(client: PoolClient, task: string, attempt: number, state: 'settled'|'released'|'unknown') {
  await client.query(`UPDATE studio.generation_holds h SET status=CASE WHEN $3='released' AND t.completed>h.start_completed THEN 'settled' ELSE $3 END
    FROM studio.image_tasks t WHERE t.id=h.task_id AND h.task_id=$1 AND h.attempt=$2 AND h.status IN ('reserved','unknown')`,[task,attempt,state]);
}

export function generationWorker(pool: Pool, storageRoot: string) {
  let timer: ReturnType<typeof setInterval> | undefined;
  let active: Promise<void> | undefined;
  let lastWarning = 0;
  async function step() {
    // Expired calls may already have been billed. Never resend them automatically.
    await transaction(pool,async client=>{
      await client.query("UPDATE studio.image_tasks SET status='queued',lease=NULL WHERE status='running' AND NOT dispatch_started AND lease_until<now()");
      const expired = await client.query("UPDATE studio.image_tasks SET status='unknown',lease=NULL,message='服务中断，请核对供应商调用记录' WHERE status='running' AND lease_until<now() RETURNING id,attempt");
      for (const row of expired.rows) await finishHold(client,row.id,row.attempt,'unknown');
    });
    const token = randomUUID();
    const result = await pool.query(`UPDATE studio.image_tasks t SET status='running', dispatch_started=false, lease=$1, lease_until=now()+interval '30 seconds'
      FROM (SELECT j.id FROM studio.image_tasks j JOIN studio.merchants m ON m.id=j.merchant_id
        WHERE j.status='queued' AND m.status='active' ORDER BY j.created_at,j.id LIMIT 1 FOR UPDATE OF j SKIP LOCKED) next
      WHERE t.id=next.id RETURNING t.*`,[token]);
    const task = result.rows[0];
    if (!task) return;
    const controller = new AbortController();
    const beat = setInterval(()=>{
      void pool.query("UPDATE studio.image_tasks SET lease_until=now()+interval '30 seconds' WHERE id=$1 AND lease=$2 AND status='running'",[task.id,token])
        .then(r=>{ if (!r.rowCount) controller.abort(); }).catch(()=>controller.abort());
    },3000);
    let dispatched = false;
    try {
      const gemini = task.provider==='gemini';
      const mode = gemini ? 'gemini-image' : 'images_generations';
      const channel = resolveChannel(task.provider,mode);
      const apiKey = channelApiKey(channel);
      if (!channel || !apiKey) throw new Error('missing_key');
      const ids: string[] = [task.base_id,...task.reference_ids].filter(Boolean);
      const refs = await pool.query(`SELECT m.storage_path,m.mime_type FROM unnest($1::uuid[]) WITH ORDINALITY AS r(id,ord)
        JOIN studio.session_images i ON i.id=r.id AND i.session_id=$2 JOIN studio.media_objects m ON m.id=i.media_object_id ORDER BY ord`,[ids,task.session_id]);
      if (refs.rows.length!==ids.length) throw new Error('missing_image');
      const inlineImages = [];
      for (const row of refs.rows) inlineImages.push({mimeType:row.mime_type,data:(await readFile(path.join(storageRoot,row.storage_path))).toString('base64')});
      const index = task.completed+1;
      const ready = await pool.query("UPDATE studio.image_tasks SET dispatch_started=true WHERE id=$1 AND status='running' AND lease=$2 AND lease_until>now() RETURNING id",[task.id,token]);
      if (!ready.rowCount) return;
      dispatched = true;
      const response = await runGeneration({
        provider:task.provider, mode, config:{...channel,apiKey,model:task.model,aspect:task.aspect,responseFormat:gemini?'':'b64_json',n:1},
        prompt:task.prompt, inlineImages, signal:controller.signal
      });
      const src = response.items[0]?.src;
      const match = typeof src==='string' && /^data:(image\/(?:png|jpeg|webp));base64,([A-Za-z0-9+/=\s]+)$/.exec(src);
      if (!match || match[2].length>28_000_000) throw new Error('invalid_result');
      await withMediaUpload(task.merchant_id,storageRoot,pool,async (client,save)=>{
        const locked = await client.query("SELECT id FROM studio.image_tasks WHERE id=$1 AND lease=$2 AND status='running' FOR UPDATE",[task.id,token]);
        if (!locked.rowCount) return;
        const name = task.prompt.slice(0,70)+' · '+index;
        const media = await save({name,bytes:Buffer.from(match[2],'base64'),mime:match[1]});
        await client.query('INSERT INTO studio.session_images(id,session_id,merchant_id,media_object_id,name,task_id,candidate_index) VALUES ($1,$2,$3,$4,$5,$6,$7)',
          [randomUUID(),task.session_id,task.merchant_id,media.id,name,task.id,index]);
        const done = index===task.candidate_count;
        await client.query("UPDATE studio.image_tasks SET completed=$2,status=$3,lease=NULL,lease_until=NULL WHERE id=$1",[task.id,index,done?'succeeded':'queued']);
        if (done) await finishHold(client,task.id,task.attempt,'settled');
      });
    } catch (err) {
      const status = err && typeof err==='object' && 'status' in err ? Number(err.status) : 0;
      const rejected = status>=400 && status<500 && ![408,499].includes(status) && !(err instanceof WorkspaceError);
      const uncertain = dispatched && !rejected;
      const message = uncertain ? '供应商调用结果待核对，请检查供应商记录' :
        !dispatched && err instanceof Error && err.message==='missing_key' ? '请配置服务端生图渠道密钥后重试' : '生成失败，请检查输入图片或服务端渠道配置后重试';
      await transaction(pool,async client=>{
        const changed = await client.query("UPDATE studio.image_tasks SET status=$3,message=$4,lease=NULL WHERE id=$1 AND lease=$2 AND status='running'",[task.id,token,uncertain?'unknown':'failed',message]);
        if (changed.rowCount) await finishHold(client,task.id,task.attempt,uncertain?'unknown':'released');
      });
    } finally { clearInterval(beat); }
  }
  function wake() {
    if (!timer || active) return;
    active = step().catch(()=>{
      if (Date.now()-lastWarning>60000) { console.warn('[workspace] 生图队列暂不可用，请检查数据库连接和迁移版本'); lastWarning=Date.now(); }
    }).finally(()=>{ active=undefined; });
  }
  return {
    start() { if (!timer) { timer=setInterval(wake,1000); timer.unref(); wake(); } },
    async stop() { clearInterval(timer); timer=undefined; await active; },
    wake
  };
}
