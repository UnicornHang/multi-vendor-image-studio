export interface SessionState {
  authenticated: boolean;
  bootstrap_required: boolean;
  user: { id: string; email: string; display_name: string; is_operator: boolean } | null;
  merchant: { id: string; name: string; status: string } | null;
}
export interface WorkspaceStatus { configured: boolean; ready: boolean; message: string }
export interface ProductInput { name: string; category: string; source_note: string }
export interface WorkspaceProduct {
  id: string;
  name: string;
  category: string | null;
  source_note: string | null;
  revision: number;
  created_at: string;
  updated_at: string;
}
export interface WorkspaceAsset {
  id: string;
  product_id: string;
  display_name: string;
  origin_type: string;
  mime_type: string;
  byte_size: number;
  width: number;
  height: number;
  sha256: string;
  created_at: string;
  preview_url: string;
  download_url: string;
}
export interface LibraryName { id:string; name:string }
export interface LibraryAsset { folder_id:string|null; tags:string[]; id: string; display_name: string; archived: boolean; revision: number; preview_url: string }
export interface Page<T> { items: T[]; next_cursor: string | null }
