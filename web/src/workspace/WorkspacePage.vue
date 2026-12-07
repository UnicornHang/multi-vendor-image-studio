<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';
import { ElMessage } from 'element-plus';
import UiCard from '../components/UiCard.vue';
import type { ProductInput, SessionState, WorkspaceAsset, WorkspaceProduct, WorkspaceStatus } from '../../../shared/workspace/contracts';
import { mediaUrl, RequestError, workspaceApi as api } from './api';

import LibraryPanel from './LibraryPanel.vue';
import ImageSessions from './ImageSessions.vue';
import ProductCanvas from './ProductCanvas.vue';
const canvasOpen = ref(false);
const sessionsOpen = ref(false);
const libraryOpen = ref(false);
const libraryVersion = ref(0);
const status = ref<WorkspaceStatus | null>(null);
const session = ref<SessionState | null>(null);
const error = ref('');
const busy = ref(false);
const loading = ref(true);
const products = ref<WorkspaceProduct[]>([]);
const assets = ref<WorkspaceAsset[]>([]);
const selected = ref<WorkspaceProduct | null>(null);
const productCursor = ref<string | null>(null);
const assetCursor = ref<string | null>(null);
const query = ref('');
const appliedQuery = ref('');
const assetsLoading = ref(false);
const showCreate = ref(false);
const login = reactive({ email: '', password: '', admin_key: '', display_name: '', merchant_name: '' });
const draft = reactive<ProductInput>({ name: '', category: '', source_note: '' });
const newProduct = reactive<ProductInput>({ name: '', category: '', source_note: '' });
let selectionVersion = 0;

function resetAccount() {
  canvasOpen.value = false;
  sessionsOpen.value = false;
  libraryOpen.value = false;
  selectionVersion++;
  selected.value = null; products.value = []; assets.value = [];
  productCursor.value = null; assetCursor.value = null;
  showCreate.value = false; query.value = ''; appliedQuery.value = '';
  Object.assign(draft, { name: '', category: '', source_note: '' });
  Object.assign(newProduct, { name: '', category: '', source_note: '' });
}
async function action(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true; error.value = '';
  try { await fn(); }
  catch (reason) {
    if (reason instanceof RequestError && reason.status === 401 && session.value?.authenticated) {
      resetAccount(); session.value = null;
      try { session.value = await api.session(); } catch { /* Error below remains actionable. */ }
    }
    error.value = reason instanceof Error ? reason.message : '操作失败，请重试';
  } finally { busy.value = false; }
}
async function loadProducts(append = false) {
  if (!append) appliedQuery.value = query.value.trim();
  const result = await api.products(appliedQuery.value, append ? productCursor.value ?? '' : '');
  products.value = append ? [...products.value, ...result.items] : result.items;
  productCursor.value = result.next_cursor;
}
async function refresh() {
  loading.value = true;
  await action(async () => {
    status.value = await api.status();
    if (!status.value.ready) return;
    const previous = session.value?.user?.id;
    session.value = await api.session();
    if (previous !== session.value.user?.id || !session.value.authenticated) resetAccount();
    if (session.value.authenticated) await loadProducts();
  });
  loading.value = false;
}
async function authenticate() {
  await action(async () => {
    if (session.value?.bootstrap_required) await api.bootstrap({ ...login });
    else await api.login(login.email, login.password);
    login.password = ''; login.admin_key = '';
    resetAccount(); session.value = await api.session();
    await loadProducts();
    ElMessage.success('已登录商品工作台');
  });
}
async function logout() {
  await action(async () => { await api.logout(); resetAccount(); session.value = await api.session(); });
}
async function selectProduct(product: WorkspaceProduct) {
  const version = ++selectionVersion;
  selected.value = product;
  Object.assign(draft, { name: product.name, category: product.category ?? '', source_note: product.source_note ?? '' });
  assets.value = []; assetCursor.value = null; assetsLoading.value = true; error.value = '';
  try {
    const result = await api.assets(product.id);
    if (version === selectionVersion) { assets.value = result.items; assetCursor.value = result.next_cursor; }
  } catch (reason) { if (version === selectionVersion) error.value = reason instanceof Error ? reason.message : '图片加载失败'; }
  finally { if (version === selectionVersion) assetsLoading.value = false; }
}
async function createProduct() {
  await action(async () => {
    const product = await api.create({ ...newProduct });
    showCreate.value = false; query.value = '';
    Object.assign(newProduct, { name: '', category: '', source_note: '' });
    await loadProducts(); await selectProduct(product);
    ElMessage.success('商品已创建');
  });
}
async function saveProduct() {
  await action(async () => {
    if (!selected.value) return;
    const saved = await api.update(selected.value.id, { ...draft, revision: selected.value.revision });
    selected.value = saved;
    products.value = products.value.map(item => item.id === saved.id ? saved : item);
    ElMessage.success('商品资料已保存');
  });
}
async function reloadProduct() {
  await action(async () => { if (selected.value) await selectProduct(await api.get(selected.value.id)); });
}
async function upload(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0]; input.value = '';
  if (!file || !selected.value) return;
  if (file.size > 20 * 1024 * 1024) { error.value = '图片不能超过 20 MB'; return; }
  const productId = selected.value.id;
  await action(async () => {
    const uploaded = await api.upload(productId, file);
    if (selected.value?.id === productId) assets.value = [uploaded, ...assets.value];
    ElMessage.success('图片已保存');
  });
}
async function moreAssets() {
  const id = selected.value?.id;
  const version = selectionVersion;
  await action(async () => {
    if (!id || !assetCursor.value) return;
    const result = await api.assets(id, assetCursor.value);
    if (version === selectionVersion) { assets.value.push(...result.items); assetCursor.value = result.next_cursor; }
  });
}
function saveImage(image: WorkspaceAsset) {
  return action(async () => {
    const archived = await api.saveToLibrary(image.id);
    libraryVersion.value++;
    ElMessage.success(archived ? '素材已在归档中，可在素材库恢复' : '图片已收藏到素材库');
  });
}
async function refreshAssets(productId: string) {
  const version = selectionVersion;
  try {
    const result = await api.assets(productId);
    if (productId === selected.value?.id && version === selectionVersion) {
      assets.value = result.items;
      assetCursor.value = result.next_cursor;
    }
  } catch (reason) { error.value = reason instanceof Error ? reason.message : '图片刷新失败'; }
}
onMounted(refresh);
</script>

<template>
  <div class="workspace-page" aria-label="商品工作台" v-loading="loading">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" role="alert" />
    <UiCard v-if="!status?.ready" title="商品工作台连接" icon="🔌" :collapsible="false">
      <p>{{ status?.message || '暂时无法连接商品工作台，请检查后端与数据库后重试。' }}</p>
      <p class="muted">已有的适配器、基础生图和漫画助手可从左侧菜单继续使用。</p>
      <el-button :loading="busy" @click="refresh">重新连接</el-button>
    </UiCard>
    <UiCard v-else-if="!session?.authenticated" :title="session?.bootstrap_required ? '初始化工作台账号' : '登录商品工作台'" icon="🔑" :collapsible="false">
        <el-form class="account-form" label-position="top" :disabled="busy" @submit.prevent="authenticate">
          <el-form-item v-if="session?.bootstrap_required" label="初始化密钥">
            <el-input v-model="login.admin_key" type="password" show-password autocomplete="off" aria-label="初始化密钥" />
          </el-form-item>
          <el-form-item label="邮箱"><el-input v-model="login.email" type="email" autocomplete="username" aria-label="邮箱" /></el-form-item>
          <el-form-item label="密码"><el-input v-model="login.password" type="password" show-password :autocomplete="session?.bootstrap_required ? 'new-password' : 'current-password'" aria-label="密码" /></el-form-item>
          <template v-if="session?.bootstrap_required">
            <el-form-item label="显示名称"><el-input v-model="login.display_name" maxlength="160" aria-label="显示名称" /></el-form-item>
            <el-form-item label="商家名称"><el-input v-model="login.merchant_name" maxlength="160" aria-label="商家名称" /></el-form-item>
          </template>
          <el-button type="primary" native-type="submit" :loading="busy">{{ session?.bootstrap_required ? '初始化并登录' : '登录' }}</el-button>
        </el-form>
    </UiCard>
    <template v-else>
      <div class="workspace-toolbar">
        <div><strong>{{ session.merchant?.name }}</strong><span class="muted"> · {{ session.user?.display_name }}</span></div>
        <el-button :disabled="busy" @click="logout">退出登录</el-button>
      </div>
      <el-button @click="sessionsOpen=!sessionsOpen">{{ sessionsOpen?'收起连续生图':'打开连续生图' }}</el-button>
      <UiCard v-if="sessionsOpen && session.merchant" title="连续生图" :collapsible="false"><ImageSessions :merchant="session.merchant.id" :operator="!!session.user?.is_operator" :product-id="selected?.id" @saved="libraryVersion++" @attached="refreshAssets"/></UiCard>
      <el-button @click="libraryOpen = !libraryOpen">{{ libraryOpen ? '收起素材库' : '打开素材库' }}</el-button>
      <UiCard v-if="libraryOpen" title="全局素材库" :collapsible="false"><LibraryPanel :key="libraryVersion" :product="selected" @collected="refreshAssets" /></UiCard>
      <div class="workspace-columns">
        <UiCard title="商品" icon="📦" :collapsible="false">
          <form class="workspace-search" @submit.prevent="action(() => loadProducts())">
            <el-input v-model="query" clearable aria-label="搜索商品" placeholder="搜索商品名称" :disabled="busy" />
            <el-button native-type="submit" :disabled="busy">搜索</el-button>
          </form>
          <el-button type="primary" :disabled="busy" @click="showCreate = true">新建商品</el-button>
          <el-empty v-if="!products.length" :description="appliedQuery ? '没有匹配的商品' : '创建第一个商品，保存资料与参考图'" :image-size="70" />
          <div class="product-list">
            <button v-for="product in products" :key="product.id" class="product-row" :class="{ selected: selected?.id === product.id }" :disabled="busy" :aria-pressed="selected?.id === product.id" @click="selectProduct(product)">
              <strong>{{ product.name }}</strong><span class="muted">{{ product.category || '未设置类目' }}</span>
            </button>
          </div>
          <el-button v-if="productCursor" :loading="busy" @click="action(() => loadProducts(true))">加载更多商品</el-button>
        </UiCard>
        <div class="workspace-detail">
          <el-empty v-if="!selected" description="选择商品，编辑资料和管理图片" />
          <template v-else>
            <el-button :aria-expanded="canvasOpen" @click="canvasOpen=!canvasOpen">{{canvasOpen?'收起手动画布':'打开手动画布'}}</el-button>
            <UiCard v-if="canvasOpen" title="商品创意画布" :collapsible="false">
              <ProductCanvas :key="selected.id" :product-id="selected.id" :assets="assets" :more-assets="!!assetCursor" @more="moreAssets"/>
            </UiCard>
            <UiCard title="商品资料" icon="📝" :collapsible="false">
                <el-form label-position="top" :disabled="busy" @submit.prevent="saveProduct">
                  <el-form-item label="商品名称"><el-input v-model="draft.name" maxlength="160" aria-label="商品名称" /></el-form-item>
                  <el-form-item label="类目"><el-input v-model="draft.category" maxlength="160" aria-label="类目" /></el-form-item>
                  <el-form-item label="商品说明"><el-input v-model="draft.source_note" type="textarea" :rows="4" maxlength="20000" aria-label="商品说明" /></el-form-item>
                  <el-button type="primary" native-type="submit" :loading="busy">保存资料</el-button>
                  <el-button :disabled="busy" @click="reloadProduct">重新载入资料</el-button>
                </el-form>
            </UiCard>
            <UiCard title="商品图片" icon="🖼️" :collapsible="false">
              <label class="upload-label"><span>上传图片（PNG / JPEG / WebP，最大 20 MB）</span><input type="file" accept="image/png,image/jpeg,image/webp" :disabled="busy || assetsLoading" aria-label="上传商品图片" @change="upload" /></label>
              <div v-loading="assetsLoading" class="asset-grid">
                <article v-for="image in assets" :key="image.id" class="asset-item">
                  <el-image :src="mediaUrl(image.preview_url)" :alt="image.display_name" fit="contain" :preview-src-list="[mediaUrl(image.preview_url)]" preview-teleported><template #error><span>图片读取失败</span></template></el-image>
                  <strong>{{ image.display_name }}</strong><span class="muted">{{ image.width }} × {{ image.height }} · {{ Math.ceil(image.byte_size / 1024) }} KB</span>
                  <el-button :disabled="busy" @click="saveImage(image)">收藏到素材库</el-button>
                  <a :href="mediaUrl(image.download_url)">下载图片</a>
                </article>
              </div>
              <el-empty v-if="!assets.length && !assetsLoading" description="还没有图片，上传商品图或参考图" :image-size="70" />
              <el-button v-if="assetCursor" :loading="busy" @click="moreAssets">加载更多图片</el-button>
            </UiCard>
          </template>
        </div>
      </div>
    </template>
    <el-dialog v-model="showCreate" title="新建商品" width="min(92vw, 520px)" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy">
      <el-form label-position="top" :disabled="busy" @submit.prevent="createProduct">
        <el-form-item label="商品名称"><el-input v-model="newProduct.name" maxlength="160" aria-label="新商品名称" /></el-form-item>
        <el-form-item label="类目"><el-input v-model="newProduct.category" maxlength="160" aria-label="新商品类目" /></el-form-item>
        <el-form-item label="商品说明"><el-input v-model="newProduct.source_note" type="textarea" :rows="3" maxlength="20000" aria-label="新商品说明" /></el-form-item>
        <el-button type="primary" native-type="submit" :loading="busy">创建商品</el-button>
      </el-form>
    </el-dialog>
  </div>
</template>

<style scoped>
.workspace-page, .workspace-detail { display: grid; gap: 18px; min-width: 0; }
.workspace-toolbar, .workspace-search { display: flex; gap: 12px; align-items: center; justify-content: space-between; }
.workspace-search { margin-bottom: 14px; }
.workspace-columns { display: grid; grid-template-columns: minmax(230px, 0.75fr) minmax(0, 2fr); gap: 20px; align-items: start; }
.account-form { max-width: 440px; }
.muted { color: var(--txt-dim); font-size: 13px; }
.product-list { display: grid; gap: 8px; margin: 16px 0; }
.product-row { display: grid; gap: 6px; width: 100%; padding: 14px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--txt); text-align: left; cursor: pointer; overflow-wrap: anywhere; }
.product-row.selected { border-color: var(--accent); background: var(--el-color-primary-light-9); }
.product-row:focus-visible { outline: 2px solid var(--accent-2); outline-offset: 3px; }
.product-row:disabled { opacity: .6; cursor: wait; }
.upload-label { display: grid; gap: 12px; font-size: 13px; margin-bottom: 18px; }
.upload-label input { max-width: 100%; }
.asset-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 14px; }
.asset-item { display: grid; gap: 8px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius-sm); min-width: 0; overflow-wrap: anywhere; }
.asset-item .el-image { width: 100%; height: 160px; background: var(--bg-soft); border-radius: 6px; }
.asset-item a { color: var(--accent-2); }
@media (max-width: 1100px) { .workspace-columns { grid-template-columns: 1fr; } }
</style>
