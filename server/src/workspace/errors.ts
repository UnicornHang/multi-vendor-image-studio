export class WorkspaceError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export function text(value: unknown, field: string, max: number, required = true): string {
  if (value === undefined && !required) return '';
  if (typeof value !== 'string' || (required && !value.trim()) || [...value.trim()].length > max) {
    throw new WorkspaceError(400, 'invalid_request', `${field}不能为空且不能超过 ${max} 个字符`);
  }
  return value.trim();
}

export function uuid(value: unknown): string {
  if (typeof value !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)) {
    throw new WorkspaceError(400, 'invalid_id', '资源 ID 无效');
  }
  return value;
}

export function object(value: unknown, keys: string[]): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new WorkspaceError(400, 'invalid_request', '请求必须是对象');
  const record = value as Record<string, unknown>;
  if (Object.keys(record).some(key => !keys.includes(key))) throw new WorkspaceError(400, 'invalid_request', '请求包含未支持的字段');
  return record;
}
