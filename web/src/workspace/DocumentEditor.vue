<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import {documentSections,type DocumentCandidate,type DocumentFields,type DocumentKind,type DraftAction,type DocumentField,type FieldValue} from '../../../shared/workspace/documents';
import {request,json} from './api';

const props=defineProps<{root:string;nodeId:string;kind:DocumentKind;revision:number;disabled:boolean}>();
const emit=defineEmits<{changed:[]}>();
interface Review {revision:number;published:DocumentFields;candidate:DocumentCandidate|null;generating:boolean}
const path=computed(()=>props.root+'/nodes/'+props.nodeId+'/candidate');
const sections=computed(()=>documentSections[props.kind]);
const review=ref<Review|null>(null),busy=ref(false),error=ref(''),mode=ref<DraftAction>('complete');
const draft=ref<Record<string,string>>({}), selected=ref<string[]>([]);
const editingBase=ref<DocumentFields>({});
const locked=computed(()=>props.disabled||busy.value);
let sequence=0;
function printable(value:FieldValue|undefined) {
  if(value===undefined)return '';
  if(Array.isArray(value))return value.map(v=>typeof v==='string'?v:JSON.stringify(v)).join('\n');
  return String(value);
}
type Color={role:string;label:string;value:string};
function palette(key:string):Color[]{
  return (draft.value[key]??'').split('\n').filter(Boolean).map(line=>JSON.parse(line));
}
function setColor(key:string,index:number,change:Partial<Color>|null){
  const colors=palette(key);
  if(change===null)colors.splice(index,1);
  else colors[index]={...(colors[index]??{role:'',label:'',value:'#334455'}),...change};
  draft.value[key]=printable(colors);
}
function preview(value:FieldValue|undefined){
  if(Array.isArray(value))return value.map(v=>typeof v==='string'?v:[v.role,v.value,v.label].filter(Boolean).join(' · ')).join('\n');
  if(typeof value==='boolean')return value?'是':'否';
  return printable(value);
}
function update(next:Review){
  review.value=next;
  editingBase.value=next.published;
  draft.value=Object.fromEntries(Object.entries(next.published).map(([k,v])=>[k,printable(v)]));
  selected.value=[];
}
function valueOf(f:DocumentField,value:string):FieldValue {
  if(f.format==='boolean')return value==='true';
  if(f.format==='percent')return Number(value);
  if(f.format==='lines')return value.split('\n').map(v=>v.trim()).filter(Boolean);
  if(f.format==='palette'){
    try{return value.split('\n').filter(s=>s.trim()).map(s=>JSON.parse(s));}
    catch{throw new Error('色板每行须填写一个包含 role、value、label 的 JSON 对象');}
  }
  return value;
}
const dirty=computed(()=>sections.value.some(s=>s.fields.some(f=>(draft.value[f.key]??'')!==printable(editingBase.value[f.key]))));
const editedElsewhere=computed(()=>sections.value.some(s=>s.fields.some(f=>printable(editingBase.value[f.key])!==printable(review.value?.published[f.key]))));
const differences=computed(()=>sections.value.map(s=>({...s,fields:s.fields.filter(f=>printable(review.value?.published[f.key])!==printable(review.value?.candidate?.fields[f.key]))})).filter(s=>s.fields.length));
async function perform(fn:()=>Promise<void>){
  if(busy.value)return;
  busy.value=true;error.value='';sequence++;
  try{await fn();}catch(e){error.value=e instanceof Error?e.message:'文稿操作失败';}finally{busy.value=false;}
}
async function refresh(){
  const ticket=++sequence;
  try{
    const next=await request(path.value,v=>v as Review);
    if(ticket===sequence){if(dirty.value && review.value){review.value=next;selected.value=[];}else update(next);}
  }catch(e){if(ticket===sequence)error.value=e instanceof Error?e.message:'文稿读取失败';}
}
watch(()=>props.revision,refresh,{immediate:true});
async function save(){
  return perform(async()=>{
    const document:DocumentFields={};
    for(const s of sections.value)for(const f of s.fields){
      const v=draft.value[f.key]?.trim();
      if(v)document[f.key]=valueOf(f,v);
    }
    await request(props.root+'/changes',()=>undefined,json('POST',{revision:props.revision,operations:[{op:'edit_document',id:props.nodeId,expected_document:editingBase.value,document}]}));
    update(await request(path.value,v=>v as Review));emit('changed');
  });
}
function generate(){return perform(async()=>{
  update(await request(path.value,v=>v as Review,json('POST',{revision:props.revision,action:mode.value,expected_candidate_id:review.value?.candidate?.id??null})));
});}
function decide(decision:'discard'|'apply',keys:string[]=[]){return perform(async()=>{
  const candidate_id=review.value?.candidate?.id;
  update(await request(path.value+'/'+decision,v=>v as Review,json('POST',decision==='apply'?{revision:props.revision,candidate_id,sections:keys}:{candidate_id})));
  if(decision==='apply')emit('changed');
});}
</script>
<template>
<section class="documents" aria-label="节点文稿">
<h4>节点文稿</h4>
<p v-if="error" role="alert">{{error}}</p>
<button v-if="error || review?.generating" :disabled="busy" @click="refresh();emit('changed')">刷新文稿状态</button>
<template v-if="review">
<fieldset :disabled="locked"><legend>正式文稿</legend>
<details v-for="s in sections" :key="s.key"><summary>{{s.label}}</summary>
  <div v-for="f in s.fields" :key="f.key">
  <fieldset v-if="f.format==='palette'"><legend>{{f.label}}</legend>
    <div v-for="(color,index) in palette(f.key)" :key="index" class="color-row">
      <input type="color" :aria-label="'颜色 '+(index+1)" :value="color.value" @input="setColor(f.key,index,{value:($event.target as HTMLInputElement).value})"/>
      <input :aria-label="'颜色用途 '+(index+1)" placeholder="用途" :value="color.role" @input="setColor(f.key,index,{role:($event.target as HTMLInputElement).value})"/>
      <input :aria-label="'颜色名称 '+(index+1)" placeholder="名称" :value="color.label" @input="setColor(f.key,index,{label:($event.target as HTMLInputElement).value})"/>
      <button @click="setColor(f.key,index,null)">移除颜色</button>
    </div>
    <button :disabled="palette(f.key).length>=32" @click="setColor(f.key,palette(f.key).length,{})">添加颜色</button>
  </fieldset>
  <label v-else>{{f.label}}
    <select v-if="f.format==='boolean'||f.format==='picture'" v-model="draft[f.key]">
      <option value="">未填写</option>
      <template v-if="f.format==='boolean'"><option value="true">是</option><option value="false">否</option></template>
      <template v-else><option value="none">无</option><option value="allowed">允许</option><option value="required">必须</option></template>
    </select>
    <input v-else-if="f.format==='percent'" type="number" min="1" max="100" :value="draft[f.key]" @input="draft[f.key]=($event.target as HTMLInputElement).value"/>
    <textarea v-else v-model="draft[f.key]" rows="2" :placeholder="f.format==='lines'?'每行一项':undefined"/>
  </label></div>
</details>
  <p v-if="editedElsewhere">正式文稿已在其他页面修改。可复制本地草稿，再载入最新正文。</p>
  <button v-if="editedElsewhere" @click="update(review)">载入最新正文</button>
  <button :disabled="!dirty||editedElsewhere" @click="save">保存正式文稿</button>
</fieldset>
<fieldset :disabled="locked||dirty"><legend>文稿候选</legend>
<label>生成方式 <select v-model="mode"><option value="complete">补全空缺</option><option value="rewrite">改写现稿</option><option value="replace">根据资料重写</option></select></label>
<button :disabled="review.generating" @click="generate">{{review.generating?'正在生成候选':'生成文稿候选'}}</button>
<template v-if="review.candidate">
<p v-if="review.candidate.outdated">候选已过期，请重新生成后采纳。</p>
<p v-if="!differences.length">候选与正式文稿相同。</p>
<div v-for="s in differences" :key="s.key" class="diff">
<label><input type="checkbox" v-model="selected" :value="s.key"/>采纳{{s.label}}</label>
<div v-for="f in s.fields" :key="f.key"><strong>{{f.label}}</strong><div class="compare">
<div><small>当前</small><pre>{{preview(review.published[f.key])||'未填写'}}</pre></div>
<div><small>候选</small><pre>{{preview(review.candidate.fields[f.key])||'移除此项'}}</pre></div>
</div></div></div>
<button :disabled="review.candidate.outdated||!selected.length" @click="decide('apply',selected)">采纳所选章节</button>
<button :disabled="review.candidate.outdated" @click="decide('apply')">采纳全部候选</button>
<button @click="decide('discard')">丢弃候选</button>
</template></fieldset>
</template>
</section>
</template>
<style scoped>
.documents,fieldset,.compare>div {min-width:0}fieldset{border:1px solid var(--line);margin:.6rem 0;padding:.65rem;border-radius:6px}
details,button{margin:.35rem 0}summary{cursor:pointer}details label{display:grid;gap:.25rem;margin:.4rem 0}
textarea{resize:vertical;max-width:100%}.diff{border-top:1px solid var(--line);margin-top:.6rem;padding-top:.5rem}
.color-row{display:flex;gap:.3rem;align-items:center;flex-wrap:wrap}.color-row input{max-width:100%}
.compare{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,12rem),1fr));gap:.5rem}
pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:.25rem 0;font:inherit}
</style>
