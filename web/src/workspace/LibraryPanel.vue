<script setup lang="ts">
import { onMounted, ref, computed } from 'vue';
import { ElMessage } from 'element-plus';
import { mediaUrl, workspaceApi as api } from './api';
import LibraryDefinitions from './LibraryDefinitions.vue';
import type { LibraryName, LibraryAsset, WorkspaceProduct } from '../../../shared/workspace/contracts';
const props = defineProps<{ product: WorkspaceProduct | null }>();
const emit = defineEmits<{ collected: [productId: string] }>();
const items = ref<LibraryAsset[]>([]);
const query = ref('');
const folder = ref('');
const tag = ref('');
const folders = ref<LibraryName[]>([]);
const tags = ref<LibraryName[]>([]);
const checked = ref<string[]>([]);
const target = ref('');
const replacement = ref<string[]>([]);
const selection = computed(()=>items.value.filter(i=>checked.value.includes(i.id)).map(i=>({id:i.id,revision:i.revision})));
async function refreshNames() {
  [folders.value,tags.value] = await Promise.all([api.names('folders'),api.names('tags')]);
  if (folder.value !== 'unfiled' && !folders.value.some(i=>i.id===folder.value)) folder.value='';
  if (!tags.value.some(i=>i.id===tag.value)) tag.value='';
  target.value=''; replacement.value=[];
}
function refreshAll() { return action(async()=>{ await refreshNames(); await load(); }); }
function organize(mode:'move'|'tags') {
  return action(async()=>{
    await api.organize(selection.value,mode==='move' ? {folder_id:target.value || null} : {tags:replacement.value});
    await load();
    ElMessage.success('已更新所选素材');
  });
}
const pendingUpload = ref<{ files: File[]; key: string; folder: string } | null>(null);
function submitUpload() {
  const batch = pendingUpload.value;
  if (!batch) return;
  return action(async () => {
    await api.uploadLibrary(batch.files, batch.key, batch.folder);
    pendingUpload.value = null;
    folder.value = batch.folder;
    tag.value = ''; query.value = ''; archived.value = false;
    await load();
    ElMessage.success('已上传 ' + batch.files.length + ' 张素材');
  });
}
function upload(event: Event) {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  input.value = '';
  if (!files.length) return;
  const key = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, '0')).join('');
  pendingUpload.value = { files, key, folder: folder.value === 'unfiled' ? '' : folder.value };
  void submitUpload();
}
const archived = ref(false);
const cursor = ref<string | null>(null);
const busy = ref(false);
const error = ref('');
async function action(fn: () => Promise<void>) {
  if (busy.value) return;
  error.value = ''; busy.value = true;
  try { await fn(); }
  catch (reason) { error.value = reason instanceof Error ? reason.message : '素材库操作失败'; }
  finally { busy.value = false; }
}
async function load(append = false) {
  if (!append) { checked.value=[]; items.value = []; cursor.value = null; }
  const result = await api.library(query.value, archived.value, append ? cursor.value : null,folder.value,tag.value);
  items.value = append ? items.value.concat(result.items) : result.items;
  cursor.value = result.next_cursor;
}
function toggle(item: LibraryAsset) {
  return action(async () => {
    await api.archive(item, !item.archived);
    await load();
  });
}
function collect(item: LibraryAsset) {
  const target = props.product;
  if (!target) return;
  return action(async () => {
    await api.collect(item.id, target.id);
    emit('collected', target.id);
    ElMessage.success('已加入「' + target.name + '」');
  });
}
onMounted(refreshAll);
</script>
<template>
  <section aria-label="全局素材库">
    <label>上传素材图片 <input type="file" multiple aria-label="上传素材图片" accept="image/png,image/jpeg,image/webp" :disabled="busy" @change="upload" /></label>
    <button v-if="pendingUpload && !busy" @click="submitUpload">重试上传（{{ pendingUpload.files.length }} 张）</button>
    <details><summary>管理文件夹与标签</summary>
      <LibraryDefinitions kind="folders" :items="folders" :disabled="busy" @changed="refreshAll" @failure="error=$event" />
      <LibraryDefinitions kind="tags" :items="tags" :disabled="busy" @changed="refreshAll" @failure="error=$event" />
    </details>
    <form class="library-tools" @submit.prevent="action(() => load())">
      <el-input v-model="query" aria-label="搜索素材名称" placeholder="搜索素材名称" :disabled="busy" @input="cursor = null" />
      <select v-model="folder" aria-label="筛选文件夹" :disabled="busy" @change="action(()=>load())"><option value="">全部文件夹</option><option value="unfiled">未整理</option><option v-for="f in folders" :key="f.id" :value="f.id">{{ f.name }}</option></select>
      <select v-model="tag" aria-label="筛选标签" :disabled="busy" @change="action(()=>load())"><option value="">全部标签</option><option v-for="t in tags" :key="t.id" :value="t.id">{{ t.name }}</option></select>
      <el-button native-type="submit" :disabled="busy">查询素材</el-button>
      <el-button :disabled="busy" :aria-pressed="archived" @click="archived = !archived; action(() => load())">{{ archived ? '返回可用素材' : '查看已归档' }}</el-button>
    </form>
    <fieldset v-if="!archived && items.length" :disabled="busy">
      <legend>整理素材（已选 {{ selection.length }}）</legend>
      <button @click="checked = items.slice(0,100).map(i=>i.id)">选择已加载素材（最多 100 张）</button>
      <button @click="checked=[]">清除选择</button>
      <select v-model="target" aria-label="目标文件夹"><option value="">未整理</option><option v-for="f in folders" :key="f.id" :value="f.id">{{ f.name }}</option></select>
      <button :disabled="!selection.length" @click="organize('move')">移动所选素材</button>
      <fieldset v-if="tags.length">
        <legend>所选素材的新标签</legend>
        <label v-for="t in tags" :key="t.id"><input v-model="replacement" type="checkbox" :value="t.name" />{{ t.name }}</label>
      </fieldset>
      <button :disabled="!selection.length" @click="organize('tags')">{{ replacement.length ? '替换所选素材标签' : '清除所选素材标签' }}</button>
    </fieldset>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-empty v-if="!busy && !error && !items.length" description="没有匹配的素材" :image-size="48" />
    <div class="library-grid" v-loading="busy">
      <article v-for="item in items" :key="item.id">
        <el-image :src="mediaUrl(item.preview_url)" fit="contain" :alt="item.display_name" :preview-src-list="[mediaUrl(item.preview_url)]" preview-teleported />
        <strong>{{ item.display_name }}</strong>
        <small>{{ folders.find(f=>f.id===item.folder_id)?.name ?? '未整理' }} {{ item.tags.join(' · ') }}</small>
        <label v-if="!archived"><input v-model="checked" type="checkbox" :value="item.id" :disabled="busy || (checked.length>=100 && !checked.includes(item.id))" />选择素材</label>
        <a :href="mediaUrl(item.preview_url)+'?download=1'">下载素材</a>
        <el-button :disabled="busy" @click="toggle(item)">{{ item.archived ? '恢复素材' : '归档素材' }}</el-button>
        <el-button v-if="!item.archived && product" :disabled="busy" @click="collect(item)">加入当前商品</el-button>
      </article>
    </div>
    <el-button v-if="cursor" :disabled="busy" @click="action(() => load(true))">更多素材</el-button>
  </section>
</template>
<style scoped>
.library-tools { display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-bottom:16px }
.library-tools .el-input { max-width:280px }
.library-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(160px,1fr)); gap:14px }
details, fieldset { margin:12px 0; }
fieldset { border:1px solid var(--line); border-radius:8px; display:flex; flex-wrap:wrap; gap:8px; align-items:center; min-width:0; }
select,button,input { max-width:100%; }
article { display:grid; gap:8px; padding:12px; border:1px solid var(--line); border-radius:8px; overflow-wrap:anywhere }
article .el-image { height:110px; width:100% }
article .el-button { margin-left:0 }
</style>
