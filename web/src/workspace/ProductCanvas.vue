<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { json,request,RequestError } from './api';
import { uuid } from './uuid';
import { nodeLabels,connectionRule } from '../../../shared/workspace/canvas';
import type { NodeKind,ProductCanvas } from '../../../shared/workspace/canvas';
import type { WorkspaceAsset } from '../../../shared/workspace/contracts';
import CanvasBoard from './CanvasBoard.vue';
import DocumentEditor from './DocumentEditor.vue';
import {isDocumentKind} from '../../../shared/workspace/documents';

const props=defineProps<{productId:string;assets:WorkspaceAsset[];moreAssets:boolean}>();
const emit=defineEmits<{more:[]}>();
const root='/api/workspace/products/'+encodeURIComponent(props.productId)+'/canvas';
const doc=ref<ProductCanvas|null>(null), busy=ref(false), conflict=ref(false), error=ref(''), loaded=ref(false);
const selected=ref(''),kind=ref<NodeKind>('product_source'),newName=ref(''),target=ref('');
const name=ref(''),x=ref(0),y=ref(0),binding=ref('');
const group=ref(''),groupTitle=ref(''),members=ref<string[]>([]);
const node=computed(()=>doc.value?.nodes.find(n=>n.id===selected.value));
const locked=computed(()=>busy.value||conflict.value);
const targets=computed(()=> doc.value && node.value ? doc.value.nodes.filter(n=>connectionRule(doc.value!,node.value!,n)) : []);
watch(node,n=>{
  name.value=n?.title??'';x.value=n?.position_x??0;y.value=n?.position_y??0;
  binding.value=n?.bound_asset_id??'';target.value='';
});
watch([doc,group],()=>{
  const g=doc.value?.groups.find(item=>item.id===group.value);
  if(!g){group.value='';groupTitle.value='';members.value=[];return;}
  groupTitle.value=g.title;members.value=doc.value!.nodes.filter(n=>n.group_id===g.id).map(n=>n.id);
});
async function perform(fn:()=>Promise<void>){
  if(busy.value)return;
  busy.value=true; error.value='';
  try{await fn();}catch(e){
    conflict.value=e instanceof RequestError && e.status===409;
    error.value=e instanceof Error?e.message:'画布操作失败';
  }finally{busy.value=false;}
}
function adopt(next:ProductCanvas|null) {
  doc.value=next;
  if(!next?.nodes.some(n=>n.id===selected.value))selected.value=next?.nodes[0]?.id??'';
  conflict.value=false;loaded.value=true;
}
function load(){return perform(async()=>adopt(await request(root,v=>v as ProductCanvas|null)));}
function create(){return perform(async()=>adopt(await request(root,v=>v as ProductCanvas,{method:'POST'})));}
type Edit=Record<string,unknown>;
function change(ops:Edit[],after?:()=>void){
  if(!doc.value||locked.value||!ops.length)return;
  const revision=doc.value.revision;
  return perform(async()=>{
    adopt(await request(root+'/changes',v=>v as ProductCanvas,json('POST',{revision,operations:ops})));
    after?.();
  });
}
function history(action:'undo'|'redo'){
  if(!doc.value||locked.value)return;
  const revision=doc.value.revision;
  return perform(async()=>adopt(await request(root+'/'+action,v=>v as ProductCanvas,json('POST',{revision}))));
}
function addNode(){
  if(!doc.value)return;
  const id=uuid(),n=doc.value.nodes.length;
  return change([{op:'create_node',id,node_type:kind.value,title:newName.value.trim()||nodeLabels[kind.value],
    position_x:(n%3)*202,position_y:Math.floor(n/3)*118}],()=>{selected.value=id;newName.value='';});
}
function saveNode(){
  if(!node.value)return;
  return change([{op:'edit_node',id:selected.value,title:name.value,position_x:x.value,position_y:y.value,
    ...(node.value.node_type==='image_asset'?{bound_asset_id:binding.value||null}:{})}]);
}
function addGroup(){
  const id=uuid();
  return change([{op:'create_group',id,title:groupTitle.value}],()=>{group.value=id;});
}
function saveGroup(){
  if(!doc.value||!group.value)return;
  const ops:Edit[]=[];
  if(doc.value.groups.find(g=>g.id===group.value)?.title!==groupTitle.value)ops.push({op:'rename_group',id:group.value,title:groupTitle.value});
  for(const n of doc.value.nodes){
    const member=members.value.includes(n.id);
    if(member!==(n.group_id===group.value))ops.push({op:'edit_node',id:n.id,group_id:member?group.value:null});
  }
  return change(ops);
}
onMounted(load);
</script>
<template>
<section aria-label="手动画布" class="canvas-editor">
  <div role="alert" v-if="error">{{error}}</div>
  <button v-if="error || doc" :disabled="busy" @click="load">载入最新画布</button>
  <button v-if="loaded && !doc" :disabled="locked" @click="create">创建空画布</button>
  <template v-if="doc">
    <span role="status">画布版本 {{doc.revision}}</span>
    <button :disabled="locked||!doc.can_undo" @click="history('undo')">撤销画布编辑</button>
    <button :disabled="locked||!doc.can_redo" @click="history('redo')">重做画布编辑</button>
    <fieldset :disabled="locked">
      <legend>添加节点</legend>
      <select aria-label="节点类型" v-model="kind"><option v-for="(label,k) in nodeLabels" :key="k" :value="k">{{label}}</option></select>
      <input v-model="newName" aria-label="新节点名称" placeholder="节点名称" maxlength="255"/>
      <button @click="addNode">添加到画布</button>
    </fieldset>
    <CanvasBoard :doc="doc" :disabled="locked" :selected="selected" @select="selected=$event" @move="(id,px,py)=>change([{op:'edit_node',id,position_x:px,position_y:py}])"/>
    <fieldset v-if="node" :disabled="locked">
      <legend>节点属性</legend>
      <label>名称 <input v-model="name" aria-label="所选节点名称" maxlength="255"/></label>
      <label>X <input v-model.number="x" type="number" aria-label="节点横坐标"/></label>
      <label>Y <input v-model.number="y" type="number" aria-label="节点纵坐标"/></label>
      <template v-if="node.node_type==='image_asset'">
        <label>商品图片 <select v-model="binding" aria-label="绑定商品图片"><option value="">未绑定</option>
          <option v-if="binding && !assets.some(a=>a.id===binding)" :value="binding">已绑定图片</option>
          <option v-for="a in assets" :key="a.id" :value="a.id">{{a.display_name}}</option></select></label>
        <button v-if="moreAssets" @click="emit('more')">加载更多绑定图片</button>
      </template>
      <button :disabled="!name.trim()" @click="saveNode">保存节点属性</button>
      <button @click="change([{op:'delete_node',id:selected}])">删除所选节点</button>
    </fieldset>
    <DocumentEditor v-if="node && isDocumentKind(node.node_type)" :key="node.id" :root="root" :node-id="node.id" :kind="node.node_type" :revision="doc.revision" :disabled="locked" @changed="load"/>
    <fieldset v-if="node" :disabled="locked">
      <legend>从「{{node.title}}」连线</legend>
      <select v-model="target" aria-label="连线目标"><option value="">选择目标节点</option><option v-for="n in targets" :key="n.id" :value="n.id">{{n.title}}</option></select>
      <button :disabled="!target" @click="change([{op:'connect',id:uuid(),source_node_id:selected,target_node_id:target}])">连接节点</button>
    </fieldset>
    <ul v-if="doc.edges.length" aria-label="已有连线"><li v-for="edge in doc.edges" :key="edge.id">
      {{doc.nodes.find(n=>n.id===edge.source_node_id)?.title}} → {{doc.nodes.find(n=>n.id===edge.target_node_id)?.title}}
      <button :disabled="locked" @click="change([{op:'disconnect',id:edge.id}])">断开连线</button></li></ul>
    <fieldset :disabled="locked">
      <legend>画布分组</legend>
      <select v-model="group" aria-label="选择画布分组"><option value="">新分组</option><option v-for="g in doc.groups" :key="g.id" :value="g.id">{{g.title}}</option></select>
      <input v-model="groupTitle" aria-label="画布分组名称" placeholder="分组名称" maxlength="255"/>
      <button v-if="!group" :disabled="!groupTitle.trim()" @click="addGroup">创建分组</button>
      <template v-else>
        <label v-for="n in doc.nodes" :key="n.id"><input type="checkbox" v-model="members" :value="n.id" />{{n.title}}</label>
        <button :disabled="!groupTitle.trim()" @click="saveGroup">保存分组</button>
        <button @click="change([{op:'dissolve_group',id:group}])">解散分组</button>
      </template>
    </fieldset>
  </template>
</section>
</template>
<style scoped>
.canvas-editor {min-width:0;font-size:.9rem}
fieldset {min-width:0;display:flex;align-items:center;flex-wrap:wrap;gap:.5rem;border:1px solid var(--line);border-radius:6px;margin:.75rem 0;padding:.65rem}
label {display:inline-flex;align-items:center;gap:.3rem;max-width:100%}
input,select,button {max-width:100%;box-sizing:border-box}
input[type=number]{width:6rem}button{cursor:pointer}button:disabled{cursor:default}
[role=alert]{color:var(--el-color-danger);padding:.4rem 0}
li {overflow-wrap:anywhere}
</style>
