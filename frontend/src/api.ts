export interface Page<T> { items: T[]; page: number; size: number; total: number }

export function pageQuery(page = 1, size = 20) {
  if (![page, size].every(n => Number.isSafeInteger(n) && n > 0) || page > 2147483647 || size > 100)
    throw new RangeError('页码须为 1 至 2147483647 的整数，每页 1 至 100 条')
  return new URLSearchParams({ page: String(page), size: String(size) })
}

const messages: Record<number, string> = {
  0: '无法连接服务，请检查网络后重试。', 401: '会话已过期或未登录，请重新登录。',
  403: '没有访问权限。', 404: '资源不存在或不可见。', 409: '数据状态已变化，请刷新后再操作。',
  422: '请检查标出的字段。', 429: '请求过于频繁，请稍后重试。', 503: '服务暂时不可用，请稍后重试。'
}

interface FieldIssue { loc: (string | number)[]; type: string }

function isFieldIssue(value: unknown): value is FieldIssue {
  const { loc, type } = record(value)
  return typeof type === 'string' && Array.isArray(loc) &&
    loc.every(part => typeof part === 'string' || Number.isSafeInteger(part))
}

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, readonly requestId?: string,
    readonly fields: FieldIssue[] = [], readonly retryAfter?: string) {
    super(messages[status] ?? '服务响应异常，请稍后再试。')
  }
}

function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

export async function requestData<T>(path: `/${string}`, decode: (data: unknown) => T, onUnauthorized?: () => void,
  method = 'GET', payload?: object | FormData, csrf?: string) {
  let response: Response
  const headers: Record<string, string> = { Accept: 'application/json' }
  const body = payload instanceof FormData ? payload : payload ? JSON.stringify(payload) : undefined
  if (payload && !(payload instanceof FormData)) headers['Content-Type'] = 'application/json'
  if (csrf) headers['X-CSRF-Token'] = csrf
  try {
    response = await fetch(`/api/v1${path}`, { method, headers, body, credentials: 'same-origin', mode: 'same-origin', cache: 'no-store' })
  } catch { throw new ApiError(0, 'NETWORK_ERROR') }
  const json = record(await response.json().catch(() => null))
  const id = response.headers.get('X-Request-ID') ?? json.request_id
  const requestId = typeof id === 'string' && /^[a-zA-Z0-9_-]{1,80}$/.test(id) ? id : undefined
  if (!response.ok) {
    const error = record(json.error)
    const fields = response.status === 422 && Array.isArray(error.fields) ? error.fields.filter(isFieldIssue) : []
    if (response.status === 401) onUnauthorized?.()
    throw new ApiError(response.status, typeof error.code === 'string' ? error.code : `HTTP_${response.status}`,
      requestId, fields, response.headers.get('Retry-After') ?? undefined)
  }
  try { return decode(json.data) } catch { throw new ApiError(response.status, 'INVALID_RESPONSE', requestId) }
}

export const getData = requestData

export async function requestBinary(path: `/${string}`, onUnauthorized?: () => void, method = 'GET', csrf?: string) {
  let response: Response
  const headers: Record<string, string> = {}
  if (csrf) headers['X-CSRF-Token'] = csrf
  try {
    response = await fetch(`/api/v1${path}`, { method, headers, credentials: 'same-origin', mode: 'same-origin', cache: 'no-store' })
  } catch { throw new ApiError(0, 'NETWORK_ERROR') }
  if (!response.ok) {
    const body = record(await response.json().catch(() => null))
    const error = record(body.error)
    const requestId = response.headers.get('X-Request-ID') ?? (typeof body.request_id === 'string' ? body.request_id : undefined)
    if (response.status === 401) onUnauthorized?.()
    throw new ApiError(response.status, typeof error.code === 'string' ? error.code : `HTTP_${response.status}`,
      typeof requestId === 'string' ? requestId : undefined, [], response.headers.get('Retry-After') ?? undefined)
  }
  return {
    blob: await response.blob(),
    disposition: response.headers.get('Content-Disposition') ?? undefined,
    contentType: response.headers.get('Content-Type') ?? undefined
  }
}

export function getStatus(onUnauthorized: () => void) {
  return getData('/status', data => {
    const { status } = record(data)
    if (typeof status !== 'string') throw new TypeError('status')
    return { ready: status === 'ok' }
  }, onUnauthorized)
}
