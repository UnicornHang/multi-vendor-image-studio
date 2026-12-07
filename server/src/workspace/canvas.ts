import { randomUUID } from 'node:crypto';
import type { Router } from 'express';
import type { Pool, PoolClient } from 'pg';
import { handle } from './auth.ts';
import { transaction } from './db.ts';
import { object, text, uuid, WorkspaceError } from './errors.ts';
import { connectionRule, nodeLabels } from '../../../shared/workspace/canvas.ts';
import type { CanvasDocument, NodeKind } from '../../../shared/workspace/canvas.ts';
import { isDocumentKind } from '../../../shared/workspace/documents.ts';
import { parseFields } from './documentFields.ts';

const missing = () => new WorkspaceError(404, 'canvas_missing', '商品、画布或绑定图片不存在');
const invalid = (msg: string) => new WorkspaceError(400, 'invalid_canvas', msg);
const conflict = () => new WorkspaceError(409, 'canvas_conflict', '画布已由其他页面更新，请载入最新版本再编辑');
const empty = (): CanvasDocument => ({nodes: [], edges: [], groups: []});

function coordinate(value: unknown) {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || Math.abs(value)>1000000) throw invalid('节点坐标无效');
  return value;
}
function byId<T extends {id:string}>(items:T[], value:unknown):T {
  const id = uuid(value).toLowerCase();
  const item = items.find(i => i.id === id);
  if (!item) throw invalid('指定的画布元素不存在');
  return item;
}
function newId(doc: CanvasDocument, value: unknown) {
  const id = uuid(value).toLowerCase();
  if ([...doc.nodes,...doc.edges,...doc.groups].some(item => item.id===id)) throw invalid('画布元素 ID 重复');
  return id;
}
async function applyOperation(doc:CanvasDocument, raw:unknown, client:PoolClient, product:string, owner:string) {
  if (!raw || typeof raw!=='object' || !('op' in raw)) throw invalid('缺少画布操作');
  const fields = (...keys:string[]) => object(raw,['op',...keys]);
  switch (raw.op) {
    case 'edit_document': {
      const b=fields('id','document','expected_document');
      const node=byId(doc.nodes,b.id);
      if(!isDocumentKind(node.node_type)) throw invalid('请选择文稿节点');
      const current=parseFields(node.node_type,node.document??{});
      if('expected_document' in b){
        const expected=parseFields(node.node_type,b.expected_document);
        if(JSON.stringify(current)!==JSON.stringify(expected))throw conflict();
      }
      const next=parseFields(node.node_type,b.document);
      if(JSON.stringify(current)!==JSON.stringify(next)){
        node.document=next;
        node.document_origin=['generated','collaborative'].includes(node.document_origin??'seed')?'collaborative':'authored';
      }
      return;
    }
    case 'create_node': {
      const b=fields('id','node_type','title','position_x','position_y');
      if (typeof b.node_type!=='string' || !Object.hasOwn(nodeLabels,b.node_type)) throw invalid('节点类型无效');
      doc.nodes.push({id:newId(doc,b.id),node_type:b.node_type as NodeKind,title:text(b.title,'节点名称',255),
        position_x:coordinate(b.position_x),position_y:coordinate(b.position_y),group_id:null,bound_asset_id:null});
      return;
    }
    case 'edit_node': {
      const b=fields('id','title','position_x','position_y','group_id','bound_asset_id');
      const node=byId(doc.nodes,b.id);
      if ('title' in b) node.title=text(b.title,'节点名称',255);
      if ('position_x' in b) node.position_x=coordinate(b.position_x);
      if ('position_y' in b) node.position_y=coordinate(b.position_y);
      if ('group_id' in b) node.group_id=b.group_id===null ? null : byId(doc.groups,b.group_id).id;
      if ('bound_asset_id' in b) {
        if (node.node_type!=='image_asset') throw invalid('只有商品图片节点可以绑定图片');
        const asset=b.bound_asset_id===null ? null : uuid(b.bound_asset_id);
        if (asset && !(await client.query('SELECT 1 FROM studio.product_image_assets WHERE id=$1 AND product_id=$2 AND merchant_id=$3',[asset,product,owner])).rowCount) throw missing();
        node.bound_asset_id=asset;
      }
      return;
    }
    case 'delete_node': {
      const node=byId(doc.nodes,fields('id').id);
      doc.nodes=doc.nodes.filter(n=>n!==node);
      doc.edges=doc.edges.filter(e=>e.source_node_id!==node.id && e.target_node_id!==node.id);
      return;
    }
    case 'connect': {
      const b=fields('id','source_node_id','target_node_id');
      const source=byId(doc.nodes,b.source_node_id), target=byId(doc.nodes,b.target_node_id);
      const contract=connectionRule(doc,source,target);
      if (!contract) throw invalid('连线不符合节点输入规则、已存在或会形成循环');
      doc.edges.push({id:newId(doc,b.id),source_node_id:source.id,target_node_id:target.id,...contract});
      return;
    }
    case 'disconnect': {
      const edge=byId(doc.edges,fields('id').id);
      doc.edges=doc.edges.filter(e=>e!==edge);
      return;
    }
    case 'create_group': {
      const b=fields('id','title');
      doc.groups.push({id:newId(doc,b.id),title:text(b.title,'分组名称',255)});
      return;
    }
    case 'rename_group': {
      const b=fields('id','title');
      byId(doc.groups,b.id).title=text(b.title,'分组名称',255);
      return;
    }
    case 'dissolve_group': {
      const group=byId(doc.groups,fields('id').id);
      for (const node of doc.nodes) if (node.group_id===group.id) node.group_id=null;
      doc.groups=doc.groups.filter(g=>g!==group);
      return;
    }
    default: throw invalid('不支持的画布操作');
  }
}

export type CanvasState = {id:string;revision:number;history_position:number;history_tip:number;schema_version:number};
function projection(row:CanvasState,doc:CanvasDocument) {
  return {id:row.id,schema_version:row.schema_version,revision:row.revision,...doc,
    can_undo:row.history_position>0,can_redo:row.history_position<row.history_tip};
}
export async function appendCanvasEdit(client:PoolClient,row:CanvasState,doc:CanvasDocument) {
  const pos=row.history_position+1;
  if(row.history_tip>=pos) await client.query('DELETE FROM studio.canvas_history WHERE canvas_id=$1 AND position >= $2',[row.id,pos]);
  await client.query('INSERT INTO studio.canvas_history VALUES($1,$2,$3)',[row.id,pos,doc]);
  await client.query('UPDATE studio.product_canvases SET revision=revision+1,history_position=$2,history_tip=$2 WHERE id=$1',[row.id,pos]);
  return projection({...row,revision:row.revision+1,history_position:pos,history_tip:pos},doc);
}
export function registerCanvas(router:Router,pool:Pool) {
  const root='/workspace/products/:product/canvas';
  router.get(root,handle(async(req,res)=>{
    const r=await pool.query(`SELECT c.id,c.revision,c.history_position,c.history_tip,c.schema_version,h.document
      FROM studio.products p LEFT JOIN studio.product_canvases c ON c.product_id=p.id
      LEFT JOIN studio.canvas_history h ON h.canvas_id=c.id AND h.position=c.history_position
      WHERE p.id=$1 AND p.merchant_id=$2`,[uuid(req.params.product),res.locals.principal.merchant.id]);
    if (!r.rowCount) throw missing();
    const row=r.rows[0];
    res.json(row.id ? projection(row,row.document) : null);
  }));
  router.post(root,handle(async(req,res)=>{
    const row=await transaction(pool,async client=>{
      const owner=res.locals.principal.merchant.id, product=uuid(req.params.product);
      if (!(await client.query('SELECT id FROM studio.products WHERE id=$1 AND merchant_id=$2',[product,owner])).rowCount) throw missing();
      const created=await client.query('INSERT INTO studio.product_canvases(id,product_id,merchant_id) VALUES($1,$2,$3) ON CONFLICT(product_id) DO NOTHING RETURNING *',[randomUUID(),product,owner]);
      if (!created.rowCount) throw conflict();
      await client.query('INSERT INTO studio.canvas_history VALUES($1,0,$2)',[created.rows[0].id,empty()]);
      return created.rows[0];
    });
    res.status(201).json(projection(row,empty()));
  }));
  router.post(root+'/:action',handle(async(req,res)=>{
    const action=req.params.action;
    const changes=action==='changes';
    if (!changes && action!=='undo' && action!=='redo') throw missing();
    const body=object(req.body,changes?['revision','operations']:['revision']);
    if (!Number.isSafeInteger(body.revision)) throw invalid('缺少画布版本');
    const product=uuid(req.params.product), owner=res.locals.principal.merchant.id;
    const result=await transaction(pool,async client=>{
      const state=await client.query<CanvasState>('SELECT * FROM studio.product_canvases WHERE product_id=$1 AND merchant_id=$2 FOR UPDATE',[product,owner]);
      const row=state.rows[0];
      if (!row) throw missing();
      if (body.revision!==row.revision) throw conflict();
      let pos=row.history_position;
      if (!changes) {
        pos+=action==='undo'?-1:1;
        if (pos<0 || pos>row.history_tip) throw new WorkspaceError(409,'history_boundary','没有可撤销或重做的操作');
      }
      const snapshot=await client.query<{document:CanvasDocument}>('SELECT document FROM studio.canvas_history WHERE canvas_id=$1 AND position=$2',[row.id,pos]);
      const doc=snapshot.rows[0].document;
      if (changes) {
        if (!Array.isArray(body.operations) || !body.operations.length) throw invalid('缺少画布操作');
        const before=JSON.stringify(doc);
        for (const op of body.operations) await applyOperation(doc,op,client,product,owner);
        if (JSON.stringify(doc)===before) return projection(row,doc);
      }
      await client.query('DELETE FROM studio.canvas_document_candidates WHERE canvas_id=$1 AND NOT(node_id=ANY($2::uuid[]))',[row.id,doc.nodes.map(n=>n.id)]);
      if(changes) return appendCanvasEdit(client,row,doc);
      row.revision++;
      row.history_position=pos;
      await client.query('UPDATE studio.product_canvases SET revision=$2,history_position=$3,history_tip=$4 WHERE id=$1',[row.id,row.revision,pos,row.history_tip]);
      return projection(row,doc);
    });
    res.json(result);
  }));
}
