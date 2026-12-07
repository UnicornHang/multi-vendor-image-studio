import type { Page, ProductInput, SessionState, WorkspaceAsset, WorkspaceProduct, WorkspaceStatus } from '../../../shared/workspace/contracts';

const base = import.meta.env.VITE_API_BASE || '';
export class RequestError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}
function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('服务返回的数据格式无效，请重试');
  return value as Record<string, unknown>;
}
function string(value: unknown): string {
  if (typeof value !== 'string') throw new Error('服务返回了无效字段');
  return value;
}
function integer(value: unknown): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) throw new Error('服务返回了无效数值');
  return value;
}
function boolean(value: unknown): boolean {
  if (typeof value !== 'boolean') throw new Error('服务返回了无效状态');
  return value;
}
const nullable = (value: unknown) => value === null ? null : string(value);
function product(value: unknown): WorkspaceProduct {
  const row = record(value);
  return { id: string(row.id), name: string(row.name), category: nullable(row.category), source_note: nullable(row.source_note), revision: integer(row.revision), created_at: string(row.created_at), updated_at: string(row.updated_at) };
}
function asset(value: unknown): WorkspaceAsset {
  const row = record(value);
  return { id: string(row.id), product_id: string(row.product_id), display_name: string(row.display_name), origin_type: string(row.origin_type), mime_type: string(row.mime_type), byte_size: integer(row.byte_size), width: integer(row.width), height: integer(row.height), sha256: string(row.sha256), created_at: string(row.created_at), preview_url: string(row.preview_url), download_url: string(row.download_url) };
}
function page<T>(parse: (value: unknown) => T) {
  return (value: unknown): Page<T> => {
    const data = record(value);
    if (!Array.isArray(data.items)) throw new Error('服务返回了无效列表');
    return { items: data.items.map(parse), next_cursor: nullable(data.next_cursor) };
  };
}
export async function request<T>(url: string, parse: (value: unknown) => T, options: RequestInit = {}): Promise<T> {
  const response = await fetch(base + url, { ...options, credentials: 'include' });
  if (response.status === 204) return parse(null);
  const data: unknown = await response.json();
  if (!response.ok) {
    const body = record(data);
    const error = body.error ? record(body.error) : body;
    throw new RequestError(response.status, typeof error.message === 'string' ? error.message : `请求失败（${response.status}）`);
  }
  return parse(data);
}
export const json = (method: string, body: unknown): RequestInit => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const root = '/api/workspace/products';
export const mediaUrl = (url: string) => base + url;
export const workspaceApi = {
  library: (q: string, archived: boolean, after: string | null, folder: string, tag: string) => request('/api/workspace/library?' + new URLSearchParams({ q, folder, tag, archived: String(archived), ...(after ? { after } : {}) }), page(value => {
    const row = record(value);
    if (!Array.isArray(row.tags)) throw new Error('服务返回了无效标签');
    return { id: string(row.id), display_name: string(row.display_name), archived: boolean(row.archived), revision: integer(row.revision), folder_id:nullable(row.folder_id), tags:row.tags.map(string), preview_url: '/api/workspace/library/' + encodeURIComponent(string(row.id)) + '/content' };
  })),
  names: (kind:'folders'|'tags') => request('/api/workspace/library/'+kind, value => {
    if (!Array.isArray(value)) throw new Error('服务返回了无效的分类列表');
    return value.map(item=>({id:string(record(item).id),name:string(record(item).name)}));
  }),
  createName: (kind:'folders'|'tags',name:string) => request('/api/workspace/library/'+kind,()=>undefined,json('POST',{name})),
  renameName: (kind:'folders'|'tags',item:{id:string;name:string},name:string) => request('/api/workspace/library/'+kind+'/'+encodeURIComponent(item.id),()=>undefined,json('PATCH',{name,expected_name:item.name})),
  deleteName: (kind:'folders'|'tags',id:string) => request('/api/workspace/library/'+kind+'/'+encodeURIComponent(id),()=>undefined,{method:'DELETE'}),
  organize: (assets:{id:string;revision:number}[], change:{folder_id:string|null}|{tags:string[]}) => request('/api/workspace/library/organize',()=>undefined,json('POST',{assets,...change})),
  uploadLibrary: (files: File[], key: string, folder: string) => {
    const body = new FormData();
    for (const file of files) body.append('files', file);
    if (folder) body.append('folder_id', folder);
    return request('/api/workspace/library/uploads', value => {
      const ids = record(value).ids;
      if (!Array.isArray(ids) || ids.length !== files.length) throw new Error('上传结果不完整，请重试');
      return ids.map(string);
    }, { method: 'POST', headers: { 'Idempotency-Key': key }, body });
  },
  saveToLibrary: (asset_id: string) => request('/api/workspace/library/from-product', value => boolean(record(value).archived), json('POST', { asset_id })),
  archive: (item: { id: string; revision: number }, archived: boolean) => request('/api/workspace/library/' + encodeURIComponent(item.id), () => undefined, json('PATCH', { revision: item.revision, archived })),
  collect: (id: string, product_id: string) => request('/api/workspace/library/' + encodeURIComponent(id) + '/collect', value => string(record(value).asset_id), json('POST', { product_id })),
  status: () => request('/api/workspace/status', (value): WorkspaceStatus => {
    const data = record(value);
    return { configured: boolean(data.configured), ready: boolean(data.ready), message: string(data.message) };
  }),
  session: () => request('/api/auth/session', (value): SessionState => {
    const data = record(value);
    const user = data.user === null ? null : record(data.user);
    const merchant = data.merchant === null ? null : record(data.merchant);
    return { authenticated: boolean(data.authenticated), bootstrap_required: boolean(data.bootstrap_required), user: user ? { id: string(user.id), email: string(user.email), display_name: string(user.display_name), is_operator: boolean(user.is_operator) } : null, merchant: merchant ? { id: string(merchant.id), name: string(merchant.name), status: string(merchant.status) } : null };
  }),
  login: (email: string, password: string) => request('/api/auth/session', () => undefined, json('POST', { email, password })),
  bootstrap: (body: { admin_key: string; email: string; password: string; display_name: string; merchant_name: string }) => request('/api/auth/bootstrap', () => undefined, json('POST', body)),
  logout: () => request('/api/auth/session', () => undefined, { method: 'DELETE' }),
  products: (q = '', after = '') => request(`${root}?${new URLSearchParams({ q, ...(after ? { after } : {}) })}`, page(product)),
  create: (body: ProductInput) => request(root, product, json('POST', body)),
  update: (id: string, body: ProductInput & { revision: number }) => request(`${root}/${encodeURIComponent(id)}`, product, json('PATCH', body)),
  get: (id: string) => request(`${root}/${encodeURIComponent(id)}`, product),
  assets: (id: string, after = '') => request(`${root}/${encodeURIComponent(id)}/assets?${new URLSearchParams(after ? { after } : {})}`, page(asset)),
  upload: (id: string, file: File) => request(`${root}/${encodeURIComponent(id)}/assets?${new URLSearchParams({ name: file.name.slice(0, 160) || '上传图片' })}`, asset, {
    method: 'POST', headers: { 'Content-Type': file.type || ({ png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp' }[file.name.split('.').pop()?.toLowerCase() || ''] ?? 'application/octet-stream') }, body: file
  })
};
