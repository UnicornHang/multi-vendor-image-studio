<script setup lang="ts">
import { ref } from 'vue';
import type { LibraryName } from '../../../shared/workspace/contracts';
import { workspaceApi as api } from './api';
const props = defineProps<{ kind: 'folders'|'tags'; items: LibraryName[]; disabled: boolean }>();
const emit = defineEmits<{ changed: []; failure: [message:string] }>();
const title = props.kind === 'folders' ? '文件夹' : '标签';
const selected = ref('');
const draft = ref('');
const busy = ref(false);
function choose() { draft.value = props.items.find(i=>i.id===selected.value)?.name ?? ''; }
async function mutate(remove=false) {
  if (busy.value) return;
  busy.value=true;
  try {
    const item=props.items.find(i=>i.id===selected.value);
    if (remove && item) await api.deleteName(props.kind,item.id);
    else if (item) await api.renameName(props.kind,item,draft.value);
    else await api.createName(props.kind,draft.value);
    selected.value=''; draft.value=''; emit('changed');
  } catch (error) { emit('failure',error instanceof Error ? error.message : '操作失败'); }
  finally { busy.value=false; }
}
</script>
<template>
  <fieldset :disabled="busy || disabled"><legend>{{ title }}管理</legend>
    <select v-model="selected" :aria-label="'管理'+title" @change="choose">
      <option value="">新建{{ title }}</option><option v-for="item in items" :key="item.id" :value="item.id">{{ item.name }}</option>
    </select>
    <input v-model="draft" :aria-label="title+'名称'" :placeholder="title+'名称'" />
    <button :disabled="!draft.trim()" @click="mutate()">{{ selected ? '重命名' : '新建' }}{{ title }}</button>
    <el-popconfirm v-if="selected" :title="'删除这个'+title+'？素材将保留。'" @confirm="mutate(true)">
      <template #reference><button>删除{{ title }}</button></template>
    </el-popconfirm>
  </fieldset>
</template>
