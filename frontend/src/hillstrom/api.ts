import { API_BASE } from '../api'

const BASE = `${API_BASE}/api/v1/hillstrom`
const DATASET_KEY = 'decisionflow_hillstrom_dataset_id'
const EXPERIMENT_KEY = 'decisionflow_hillstrom_experiment_id'

let activeDatasetId: string | null = sessionStorage.getItem(DATASET_KEY) || 'demo'
export const getActiveDataset = (): string | null => activeDatasetId
export const setActiveDataset = (id: string | null) => {
  const next = id || 'demo'
  if (next !== activeDatasetId) sessionStorage.removeItem(EXPERIMENT_KEY)
  activeDatasetId = next
  sessionStorage.setItem(DATASET_KEY, activeDatasetId)
  window.dispatchEvent(new Event('decisionflow-dataset-change'))
}
export const getActiveExperiment = (): string | null => sessionStorage.getItem(EXPERIMENT_KEY)
export const setActiveExperiment = (id: string | null) => {
  if (id) sessionStorage.setItem(EXPERIMENT_KEY, id)
  else sessionStorage.removeItem(EXPERIMENT_KEY)
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function qs(params?: Record<string, any>): string {
  if (!params) return ''
  const s = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
      .map(([k, v]) => [k, String(v)]),
  ).toString()
  return s ? `?${s}` : ''
}

async function handle<T>(r: Response): Promise<T> {
  const data = await r.json().catch(() => ({}))
  if (!r.ok) {
    const detail = typeof data.detail === 'string' ? data.detail
      : (data.errors?.length ? data.errors.map((e: any) => e.message).join('；') : JSON.stringify(data.detail || ''))
    throw new ApiError(r.status, detail || `请求失败 (${r.status})`)
  }
  return data as T
}

export async function apiGet<T = any>(path: string, params?: Record<string, any>): Promise<T> {
  const r = await fetch(`${BASE}${path}${qs(params)}`, {
    headers: activeDatasetId ? { 'X-Hillstrom-Dataset': activeDatasetId } : {},
  })
  return handle<T>(r)
}

export async function apiPost<T = any>(path: string, body: unknown): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(activeDatasetId ? { 'X-Hillstrom-Dataset': activeDatasetId } : {}) },
    body: JSON.stringify(body),
  })
  return handle<T>(r)
}

export async function apiDelete<T = any>(path: string): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    method: 'DELETE',
    headers: activeDatasetId ? { 'X-Hillstrom-Dataset': activeDatasetId } : {},
  })
  return handle<T>(r)
}

export async function apiForm<T = any>(path: string, form: FormData): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: activeDatasetId ? { 'X-Hillstrom-Dataset': activeDatasetId } : {},
    body: form,
  })
  return handle<T>(r)
}

export async function apiUpload<T = any>(form: FormData): Promise<T> {
  return apiForm<T>('/data/imports/preview', form)
}

export function apiDownloadUrl(path: string, params?: Record<string, any>): string {
  return `${BASE}${path}${qs(params)}`
}

export const usd = (v: number | null | undefined, digits = 4): string => {
  if (v == null) return 'N/A'
  const fixed = Math.abs(v).toFixed(digits)
  const [intPart, decPart] = fixed.split('.')
  return `${v < 0 ? '-' : ''}$${Number(intPart).toLocaleString('en-US')}${decPart ? '.' + decPart : ''}`
}
export const pct = (v: number | null | undefined, digits = 2): string =>
  v == null ? 'N/A' : `${(v * 100).toFixed(digits)}%`
