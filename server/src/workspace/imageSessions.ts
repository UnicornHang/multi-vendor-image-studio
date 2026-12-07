import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import type { Router } from 'express';
import type { Pool, PoolClient } from 'pg';
import { handle, principal } from './auth.ts';
import { transaction } from './db.ts';
import { WorkspaceError, object, text, uuid } from './errors.ts';
import { page, pageInput } from './products.ts';
import { imageBody, storeUpload, sendMedia } from './media.ts';
import { reserve, finishHold, sessionChannel } from './generationWorker.ts';

const root = '/workspace/image-sessions';
const missing = () => new WorkspaceError(404,'not_found','会话、任务或图片不存在');
const conflict = (message: string) => new WorkspaceError(409,'session_conflict',message);
const stamp = (column: 'created_at'|'history_at') => `to_char(${column} AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS cursor_time`;
async function session(db: Pool|PoolClient, owner: string, id: string, lock=false) {
  const result = await db.query('SELECT id,title,revision::text FROM studio.image_sessions WHERE id=$1 AND merchant_id=$2'+(lock?' FOR UPDATE':''),[id,owner]);
  if (!result.rowCount) throw missing();
  return result.rows[0];
}
export function registerImageSessions(router: Router,pool: Pool,storage: string, wake: ()=>void) {
  router.get('/workspace/image-session-channels',handle(async(_req,res)=>{
    res.json([sessionChannel('gemini'),sessionChannel('openai')]);
  }));
  router.get(root,handle(async(req,res)=>{
    const {limit,afterTime,afterId}=pageInput(req);
    const result=await pool.query(`SELECT id,title,${stamp('created_at')} FROM studio.image_sessions WHERE merchant_id=$1
      AND ($2::timestamptz IS NULL OR (created_at,id)<($2,$3::uuid)) ORDER BY created_at DESC,id DESC LIMIT $4`,
      [res.locals.principal.merchant.id,afterTime,afterId,limit+1]);
    res.json(page(result.rows,limit));
  }));
  router.post(root,handle(async(req,res)=>{
    const body=object(req.body,['title']);
    const title=text(body.title??'','会话名称',255,false)||'未命名会话';
    const result=await pool.query('INSERT INTO studio.image_sessions(id,merchant_id,title) VALUES ($1,$2,$3) RETURNING id,title',[randomUUID(),res.locals.principal.merchant.id,title]);
    res.status(201).json(result.rows[0]);
  }));
  router.patch(root+'/:id',handle(async(req,res)=>{
    const title=text(object(req.body,['title']).title,'会话名称',255);
    if (!(await pool.query('UPDATE studio.image_sessions SET title=$3,revision=revision+1 WHERE id=$1 AND merchant_id=$2',[uuid(req.params.id),res.locals.principal.merchant.id,title])).rowCount) throw missing();
    res.status(204).end();
  }));
  router.get(root+'/:id',handle(async(req,res)=>{
    const owner=res.locals.principal.merchant.id, id=uuid(req.params.id);
    const head=await session(pool,owner,id);
    const {limit,afterTime,afterId}=pageInput(req);
    const tasks=await pool.query(`SELECT id,prompt,status,message,provider,model,aspect,candidate_count,completed,attempt,base_id,reference_ids,${stamp('history_at')},
      ARRAY(SELECT i.id FROM studio.session_images i WHERE i.task_id=t.id ORDER BY i.candidate_index) AS images
      FROM studio.image_tasks t WHERE session_id=$1 AND merchant_id=$2
      AND ($3::timestamptz IS NULL OR (history_at,id)<($3,$4::uuid)) ORDER BY history_at DESC,id DESC LIMIT $5`,[id,owner,afterTime,afterId,limit+1]);
    const refs=await pool.query('SELECT id,name FROM studio.session_images WHERE session_id=$1 AND task_id IS NULL AND NOT removed ORDER BY created_at,id',[id]);
    res.json({...head,references:refs.rows,tasks:page(tasks.rows,limit)});
  }));
  router.get(root+'/:id/events',handle(async(req,res)=>{
    const id=uuid(req.params.id), owner=res.locals.principal.merchant.id;
    let current=await session(pool,owner,id);
    res.set({'Content-Type':'text/event-stream','Cache-Control':'no-cache','X-Accel-Buffering':'no'});
    res.flushHeaders();
    let last=req.get('Last-Event-ID')??'';
    const end=Date.now()+30000;
    while (!res.destroyed) {
      if (current.revision!==last) {
        last=current.revision;
        res.write('id: '+last+'\ndata: '+JSON.stringify({revision:last})+'\n\n');
      }
      await delay(900);
      if (res.destroyed || Date.now()>end) break;
      const who=await principal(pool,req);
      if (!who || who.merchant.id!==owner || who.merchant.status!=='active') break;
      current=await session(pool,owner,id);
    }
    res.end();
  }));
  router.post(root+'/:id/references',imageBody,handle(async(req,res)=>{
    const id=uuid(req.params.id), owner=res.locals.principal.merchant.id;
    await session(pool,owner,id);
    const image=await storeUpload(req,owner,storage,pool,async(client,media)=>{
      await session(client,owner,id,true);
      const refs=await client.query('SELECT id FROM studio.session_images WHERE session_id=$1 AND task_id IS NULL AND NOT removed',[id]);
      if (refs.rows.length>=6) throw conflict('每个会话最多保存 6 张参考图');
      const row=await client.query('INSERT INTO studio.session_images(id,session_id,merchant_id,media_object_id,name) VALUES ($1,$2,$3,$4,$5) RETURNING id,name',[randomUUID(),id,owner,media.id,media.displayName]);
      return row.rows[0];
    });
    res.status(201).json(image);
  }));
  router.delete(root+'/:id/references/:image',handle(async(req,res)=>{
    const result=await pool.query('UPDATE studio.session_images SET removed=true WHERE session_id=$1 AND merchant_id=$2 AND id=$3 AND task_id IS NULL AND NOT removed',[uuid(req.params.id),res.locals.principal.merchant.id,uuid(req.params.image)]);
    if (!result.rowCount) throw missing();
    res.status(204).end();
  }));
  router.get(root+'/:id/images/:image/content',handle(async(req,res)=>{
    const row=await pool.query(`SELECT i.name AS display_name,m.storage_path,m.mime_type FROM studio.session_images i
      JOIN studio.media_objects m ON m.id=i.media_object_id WHERE i.id=$1 AND i.session_id=$2 AND i.merchant_id=$3`,[uuid(req.params.image),uuid(req.params.id),res.locals.principal.merchant.id]);
    if (!row.rowCount) throw missing();
    await sendMedia(req,res,storage,row.rows[0]);
  }));
  router.post(root+'/:id/images/:image/library',handle(async(req,res)=>{
    const row=await pool.query(`INSERT INTO studio.library_assets(id,merchant_id,media_object_id,display_name)
      SELECT $1,merchant_id,media_object_id,name FROM studio.session_images WHERE id=$2 AND session_id=$3 AND merchant_id=$4 AND task_id IS NOT NULL
      ON CONFLICT(merchant_id,media_object_id) DO UPDATE SET media_object_id=excluded.media_object_id RETURNING id,archived`,
      [randomUUID(),uuid(req.params.image),uuid(req.params.id),res.locals.principal.merchant.id]);
    if (!row.rowCount) throw missing();
    res.json(row.rows[0]);
  }));
  router.post(root+'/:id/images/:image/attach',handle(async(req,res)=>{
    const product=uuid(object(req.body,['product_id']).product_id);
    const row=await pool.query(`INSERT INTO studio.product_image_assets(id,merchant_id,product_id,media_object_id,display_name,origin_type,source_session_image_id)
      SELECT $1,i.merchant_id,p.id,i.media_object_id,i.name,'image_session_attach',i.id FROM studio.session_images i
      JOIN studio.products p ON p.id=$5 AND p.merchant_id=i.merchant_id WHERE i.id=$2 AND i.session_id=$3 AND i.merchant_id=$4 AND i.task_id IS NOT NULL
      ON CONFLICT(product_id,source_session_image_id) DO UPDATE SET source_session_image_id=excluded.source_session_image_id RETURNING id`,
      [randomUUID(),uuid(req.params.image),uuid(req.params.id),res.locals.principal.merchant.id,product]);
    if (!row.rowCount) throw missing();
    res.json(row.rows[0]);
  }));
  router.post(root+'/:id/generate',handle(async(req,res)=>{
    const owner=res.locals.principal.merchant.id, id=uuid(req.params.id);
    const body=object(req.body,['prompt','provider','aspect','candidate_count','base_id','reference_ids','request_key']);
    const prompt=text(body.prompt,'提示词',4000), key=uuid(body.request_key);
    const count=body.candidate_count??1, provider=body.provider??'gemini';
    const base=body.base_id==null?null:uuid(body.base_id).toLowerCase();
    const raw=body.reference_ids??[];
    if (!Array.isArray(raw) || raw.length>6 || !Number.isInteger(count) || Number(count)<1 || Number(count)>10 || (provider!=='gemini' && provider!=='openai')) throw new WorkspaceError(400,'invalid_task','候选数须为 1–10，参考图最多 6 张，请选择有效渠道');
    const channel=sessionChannel(provider as 'openai'|'gemini');
    const aspect=body.aspect??channel.defaultSize;
    if (typeof aspect!=='string') throw new WorkspaceError(400,'invalid_size','画幅无效');
    const refs=raw.map(value=>uuid(value).toLowerCase());
    if (new Set(refs).size!==refs.length || (provider==='openai' && (base||refs.length))) throw new WorkspaceError(400,'invalid_images','参考图须唯一，使用参考图或基图请选择 Gemini');
    const task=await transaction(pool,async client=>{
      await session(client,owner,id,true);
      const prior=(await client.query('SELECT * FROM studio.image_tasks WHERE session_id=$1 AND request_key=$2',[id,key])).rows[0];
      if (prior) {
        if (prior.prompt!==prompt || prior.provider!==provider || prior.aspect!==aspect || prior.candidate_count!==count || prior.base_id!==base || JSON.stringify(prior.reference_ids)!==JSON.stringify(refs)) throw conflict('该提交标识已有不同的生成参数');
        return prior.id;
      }
      if ((await client.query("SELECT id FROM studio.image_tasks WHERE session_id=$1 AND status IN ('queued','running','unknown')",[id])).rowCount) throw conflict('当前会话已有活动任务或待核对的调用');
      if (!channel.sizes.some(s=>s.value===aspect)) throw new WorkspaceError(400,'invalid_size','当前模型不支持这个画幅');
      const inputs=await client.query('SELECT id,task_id FROM studio.session_images WHERE session_id=$1 AND NOT removed AND id=ANY($2::uuid[])',[id,[...refs,...(base?[base]:[])]]);
      if (refs.some(r=>!inputs.rows.some(i=>i.id===r && !i.task_id)) || (base && !inputs.rows.some(i=>i.id===base && i.task_id))) throw missing();
      const taskId=randomUUID();
      await client.query('INSERT INTO studio.image_tasks(id,session_id,merchant_id,request_key,prompt,provider,base_id,reference_ids,candidate_count,model,aspect) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)',[taskId,id,owner,key,prompt,provider,base,refs,count,channel.model,aspect]);
      await reserve(client,owner,taskId,1);
      return taskId;
    });
    wake(); res.status(202).json({id:task});
  }));
  router.post(root+'/:id/tasks/:task/:command',handle(async(req,res)=>{
    const owner=res.locals.principal.merchant.id, id=uuid(req.params.id), task=uuid(req.params.task);
    const command=req.params.command;
    const input=object(req.body??{},['attempt','charged']);
    await transaction(pool,async client=>{
      const row=(await client.query('SELECT * FROM studio.image_tasks WHERE id=$1 AND session_id=$2 AND merchant_id=$3 FOR UPDATE',[task,id,owner])).rows[0];
      if (!row) throw missing();
      if (row.attempt!==input.attempt) throw conflict('任务状态已更新，请刷新');
      if (command==='cancel' && ['queued','running'].includes(row.status)) {
        const unknown=row.status==='running' && row.dispatch_started;
        await client.query('UPDATE studio.image_tasks SET status=$2,message=$3,lease=NULL WHERE id=$1',[task,unknown?'unknown':'cancelled',unknown?'已停止等待，需核对已发出的调用':'已取消']);
        await finishHold(client,task,row.attempt,unknown?'unknown':'released');
      } else if (command==='reconcile' && row.status==='unknown' && typeof input.charged==='boolean' && res.locals.principal.user.is_operator) {
        await finishHold(client,task,row.attempt,input.charged?'settled':'released');
        await client.query("UPDATE studio.image_tasks SET status='failed',message='供应商记录已核对' WHERE id=$1",[task]);
      } else if (command==='retry' && ['failed','cancelled'].includes(row.status) && row.attempt<3) {
        const busy=await client.query("SELECT 1 FROM studio.image_tasks WHERE session_id=$1 AND status IN ('queued','running','unknown')",[id]);
        if (busy.rowCount) throw conflict('当前会话已有活动任务');
        await client.query("UPDATE studio.image_tasks SET status='queued',message='',attempt=attempt+1,history_at=now() WHERE id=$1",[task]);
        await reserve(client,owner,task,row.attempt+1);
      } else throw conflict('当前状态不能执行此操作');
    });
    wake(); res.status(204).end();
  }));
}
