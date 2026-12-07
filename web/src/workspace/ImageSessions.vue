<script setup lang="ts">
import { ref,onMounted,onBeforeUnmount,computed } from 'vue';
import { ElMessage } from 'element-plus';
import { sessions } from './sessionApi';
import { uuid } from './uuid';
import type { Detail,Summary,Task,Channel } from './sessionApi';
const props=defineProps<{merchant:string;operator:boolean;productId?:string}>();
const emit=defineEmits<{saved:[];attached:[id:string]}>();
const list=ref<Summary[]>([]), cursor=ref<string|null>(null), detail=ref<Detail|null>(null);
const title=ref(''), selected=ref(''), prompt=ref(''), provider=ref('gemini'), count=ref(1);
const channels=ref<Channel[]>([]), aspect=ref('1:1');
const channel=computed(()=>channels.value.find(c=>c.provider===provider.value));
function changeProvider(id:string){provider.value=id;aspect.value=channel.value?.defaultSize??'';base.value='';refs.value=[];}
const refs=ref<string[]>([]),base=ref(''),error=ref(''), busy=ref(false);
const older=ref<Task[]>([]), historyCursor=ref<string|null>(null);
const tasks=computed(()=>[...(detail.value?.tasks.items??[]),...older.value].filter((t,i,a)=>a.findIndex(v=>v.id===t.id)===i));
const active=computed(()=>tasks.value.some(t=>['queued','running','unknown'].includes(t.status)));
const labels:Record<string,string>={queued:'排队中',running:'生成中',unknown:'待核对',succeeded:'已完成',failed:'失败',cancelled:'已取消'};
const storageKey='studio.image-session.'+props.merchant;
let stream:EventSource|null=null, version=0, lastPayload='', requestKey='', disposed=false;
async function action(fn:()=>Promise<void>) {
  if(busy.value) return;
  busy.value=true;error.value='';
  try {await fn();} catch(e){error.value=e instanceof Error?e.message:'会话请求失败';} finally{busy.value=false;}
}
async function refresh(id:string) {
  const sequence=++version, next=await sessions.detail(id);
  if(disposed||id!==selected.value||sequence!==version) return;
  if(detail.value?.tasks.items[0]?.id!==next.tasks.items[0]?.id) older.value=[];
  detail.value=next;
  if(!older.value.length) historyCursor.value=next.tasks.next_cursor;
}
async function open(id:string) {
  if(disposed) return;
  stream?.close();stream=null; selected.value=id; detail.value=null;
  refs.value=[];base.value='';older.value=[];historyCursor.value=null;lastPayload='';prompt.value='';
  sessionStorage.setItem(storageKey,id);
  await refresh(id);
  if(selected.value!==id) return;
  stream=new EventSource(sessions.events(id),{withCredentials:true});
  stream.onmessage=e=>{
    if(JSON.parse(e.data).revision!==detail.value?.revision) void refresh(id).catch(()=>{error.value='会话更新失败，请重新打开会话';});
  };
}
async function reloadList(append=false) {
  const result=await sessions.list(append?cursor.value??'':'');
  list.value=append?[...list.value,...result.items]:result.items;cursor.value=result.next_cursor;
}
async function create(){await action(async()=>{
  const item=await sessions.create(title.value); title.value=''; await reloadList(); await open(item.id);
});}
async function history(){await action(async()=>{
  if(!historyCursor.value)return;
  const next=await sessions.detail(selected.value,historyCursor.value);
  older.value.push(...next.tasks.items);historyCursor.value=next.tasks.next_cursor;
});}
function upload(e:Event) {
  const input=e.target as HTMLInputElement,file=input.files?.[0]; input.value='';
  if(file) void action(async()=>{const image=await sessions.reference(selected.value,file);refs.value.push(image.id);await refresh(selected.value);});
}
function submit(){return action(async()=>{
  const data={prompt:prompt.value,provider:provider.value,aspect:aspect.value,candidate_count:count.value,base_id:base.value||null,reference_ids:refs.value};
  const payload=JSON.stringify(data);
  if(payload!==lastPayload){lastPayload=payload;requestKey=uuid();}
  await sessions.generate(selected.value,{...data,request_key:requestKey});
  lastPayload='';prompt.value='';await refresh(selected.value);
});}
function command(task:Task,cmd:string,charged?:boolean){return action(async()=>{await sessions.command(selected.value,task,cmd,charged);await refresh(selected.value);});}
function save(image:string){return action(async()=>{const r=await sessions.save(selected.value,image);emit('saved');ElMessage.success(r.archived?'素材已在归档中':'已收藏到素材库');});}
function attach(image:string){return action(async()=>{const product=props.productId;if(product){await sessions.attach(selected.value,image,product);emit('attached',product);ElMessage.success('已加入当前商品');}});}
onMounted(()=>action(async()=>{channels.value=await sessions.channels();await reloadList();const saved=sessionStorage.getItem(storageKey);if(saved||list.value[0]) await open(saved||list.value[0].id);}));
onBeforeUnmount(()=>{disposed=true;selected.value='';stream?.close();});
</script>
<template>
<section aria-label="连续生图会话">
  <div class="controls">
    <input v-model="title" aria-label="会话名称" maxlength="255" placeholder="会话名称" />
    <button :disabled="busy" @click="create">新建生图会话</button>
    <button v-if="detail" :disabled="busy||!title.trim()" @click="action(async()=>{await sessions.rename(selected,title);await reloadList();await refresh(selected);title=''})">重命名当前会话</button>
    <select aria-label="选择生图会话" :value="selected" :disabled="busy" @change="action(()=>open(($event.target as HTMLSelectElement).value))">
      <option v-if="!selected" value="">选择会话</option>
      <option v-if="detail && !list.some(s=>s.id===selected)" :value="selected">{{detail.title}}</option>
      <option v-for="s in list" :key="s.id" :value="s.id">{{s.title}}</option>
    </select>
    <button v-if="cursor" @click="action(()=>reloadList(true))">更多会话</button>
  </div>
  <p v-if="error" role="alert">{{error}}</p>
  <template v-if="detail">
    <h3>{{detail.title}}</h3>
    <label>生成渠道 <select :value="provider" @change="changeProvider(($event.target as HTMLSelectElement).value)"><option value="gemini">Gemini 图像</option><option value="openai">OpenAI 兼容</option></select></label>
    <label>画幅 <select v-model="aspect"><option v-for="s in channel?.sizes" :key="s.value" :value="s.value">{{s.label}}</option></select></label>
    <div v-if="provider==='gemini'" class="controls">
      <label>上传会话参考图 <input type="file" accept="image/png,image/jpeg,image/webp" :disabled="busy" @change="upload"/></label>
      <span v-for="r in detail.references" :key="r.id"><label><input v-model="refs" type="checkbox" :value="r.id"/>{{r.name}}</label>
        <button :disabled="busy" :aria-label="'移除参考图 '+r.name" @click="action(async()=>{await sessions.removeReference(selected,r.id);refs=refs.filter(id=>id!==r.id);await refresh(selected)})">移除</button>
      </span>
      <button v-if="base" @click="base=''">取消使用基图</button>
    </div>
    <label class="prompt">本轮提示词<textarea v-model="prompt" maxlength="4000" rows="3"/></label>
    <label>候选图数量 <input type="number" min="1" max="10" v-model.number="count"/></label>
    <button :disabled="busy||active||!prompt.trim()" @click="submit">提交生图任务</button>
    <article v-for="t in tasks" :key="t.id">
      <strong>{{t.prompt}}</strong> · {{labels[t.status]}}（{{t.completed}}/{{t.candidate_count}}）
      <small>{{t.model}} · {{t.aspect}}</small>
      <span v-if="t.message">{{t.message}}</span>
      <button v-if="['queued','running'].includes(t.status)" :disabled="busy" @click="command(t,'cancel')">取消任务</button>
      <button v-if="['failed','cancelled'].includes(t.status)&&t.attempt<3" :disabled="busy||active" @click="command(t,'retry')">重试剩余候选</button>
      <span v-if="t.status==='unknown' && operator">核对供应商记录后
        <button :disabled="busy" @click="command(t,'reconcile',true)">确认已计费</button>
        <button :disabled="busy" @click="command(t,'reconcile',false)">确认未计费</button>
      </span>
      <div class="images"><figure v-for="(image,index) in t.images" :key="image">
        <img :src="sessions.content(selected,image)" :alt="'候选图 '+(index+1)" />
        <figcaption>候选 {{index+1}}</figcaption>
        <a :href="sessions.content(selected,image)+'?download=1'">下载候选图</a>
        <button :aria-pressed="base===image" @click="provider!=='gemini' && changeProvider('gemini');base=image">{{base===image?'当前基图':'以此图继续'}}</button>
        <button :disabled="busy" @click="save(image)">收藏候选图</button>
        <button v-if="productId" :disabled="busy" @click="attach(image)">加入商品图库</button>
      </figure></div>
    </article>
    <button v-if="historyCursor" :disabled="busy" @click="history">更早任务</button>
  </template>
</section>
</template>
<style scoped>
.controls,.images { display:flex;flex-wrap:wrap;gap:.6rem;align-items:center }
.controls,.prompt,article { margin:.8rem 0 } .prompt { display:grid;gap:.4rem }
article { border-top:1px solid var(--line);padding-top:.8rem;overflow-wrap:anywhere }
input,select,textarea {max-width:100%;box-sizing:border-box} input[type=number]{width:4rem}
figure {max-width:12rem;margin:.5rem 0;display:grid;gap:.3rem} figure img {width:100%;max-height:12rem;object-fit:contain}
</style>
