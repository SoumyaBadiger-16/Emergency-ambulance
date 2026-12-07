export type RunMetrics = {
  completed_vehicles: number
  mean_vehicle_wait_s: number | null
  maximum_vehicle_wait_s: number | null
  mean_queue_vehicles: number
  maximum_queue_vehicles: number
  queue_sample_count: number
  cross_street_mean_wait_s?: number | null
}

export type Run = {
  id: string
  scenario_id: string
  policy: string
  seed: number
  status: string
  created_at: string
  config: Record<string, unknown>
  metrics: RunMetrics
}

export type Snapshot = { seq?: number; sim_time_s: number; phase: string; queue_count: number; mean_wait_s: number }
export type VehicleType = 'car' | 'bus' | 'two-wheeler' | 'ambulance'
export type VehicleFrame = {
  sequence: number
  sim_time_s: number
  payload: { vehicles: [string, number, number, number, number, VehicleType][]; truncated_count: number; coordinate_system: string }
}
export type SimulationEvent = { event_key: string; synthetic_vehicle_id: string; status: string; sim_time_s: number; details: Record<string, unknown> }
export type Envelope<T> = { items: T[]; total: number }
export type SystemEvent = {
  id: number
  event_id: string
  run_id: string | null
  sim_time_s: number
  source_module: string
  category: string
  explanation: string
  evidence: Record<string, unknown>
  created_at: string
}
export type VisionStatus = {
  status: string
  reason: string
  detector: string | null
  detections: unknown[]
  inference_time_ms: number | null
  frames_per_second: number | null
  evaluation: unknown
}

export type AssistantResponse = {
  answer: string
  citations: { run_id: string; source: string; scenario_id?: string }[]
  doc_citations?: { chunk_id: string; source: string; section: string; rrf_score: number }[]
  verified_numbers?: number[]
  workflow_trace?: string[]
  injection_detected?: boolean
  retrieval_mode?: string
  engine?: string
  limitations: string[]
}

const base = import.meta.env.VITE_API_BASE ?? 'http://127.0.0.1:8000/api/v1'

export function wsBaseUrl(): string {
  return base.replace(/^http/, 'ws')
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${base}${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail?.error ?? body.error ?? `Request failed (${response.status})`)
  }
  return response.json() as Promise<T>
}

export const api = {
  health: () => request<{ status: string; database: string; engine: string; sumo_available: boolean; websocket?: boolean }>('/health'),
  scenarios: () => request<Envelope<Record<string, unknown>>>('/scenarios'),
  runs: () => request<Envelope<Run>>('/runs'),
  run: (id: string) => request<Run>(`/runs/${id}`),
  snapshots: (id: string, limit = 5000) => request<Envelope<Snapshot>>(`/runs/${id}/snapshots?limit=${limit}`),
  snapshotsAfter: (id: string, afterSeq: number, limit = 500) =>
    request<Envelope<Snapshot>>(`/runs/${id}/snapshots?after_seq=${afterSeq}&limit=${limit}`),
  frames: (id: string, afterSeq = -1, limit = 5000) =>
    request<Envelope<VehicleFrame>>(`/runs/${id}/frames?after_seq=${afterSeq}&limit=${limit}`),
  events: (id: string) => request<Envelope<SimulationEvent>>(`/runs/${id}/events`),
  systemEvents: (category = 'all', limit = 200) =>
    request<Envelope<SystemEvent>>(`/system-events?category=${encodeURIComponent(category)}&limit=${limit}`),
  visionStatus: () => request<VisionStatus>('/vision/status'),
  createRun: (seed: number, policy: string) => request<Run>('/runs', { method: 'POST', body: JSON.stringify({ seed, policy }) }),
  createRunAsync: (seed: number, policy: string) => request<Run>('/runs/async', { method: 'POST', body: JSON.stringify({ seed, policy }) }),
  corridor: (seed: number) => request<Record<string, unknown>>('/virtual-corridor/demo', { method: 'POST', body: JSON.stringify({ seed }) }),
  reliabilityHarness: (seed: number) => request<{ harness: string; checks: Record<string, boolean>; details: Record<string, unknown> }>('/reliability/harness', { method: 'POST', body: JSON.stringify({ seed }) }),
  forecast: (id: string, evaluate = false, horizonS = 60) =>
    request<Record<string, unknown>>(`/forecasts/${id}?evaluate=${evaluate}&horizon_s=${horizonS}`),
  comparisons: () => request<Envelope<{ scenario_id: string; seed: number; policies: Record<string, { run_id: string; mean_wait_s: number | null; mean_queue_vehicles: number }>; paired_comparison: { fixed_time_minus_rule_adaptive_wait_s: number; lower_wait_policy: string } | null }>>('/comparisons'),
  exportCsv: async (id: string) => {
    const response = await fetch(`${base}/runs/${id}/snapshots.csv`)
    if (!response.ok) throw new Error(`CSV export failed (${response.status})`)
    return response.blob()
  },
  assistantIndex: () => request<{ total_chunks: number; run_summary_chunks: number; doc_chunks: number }>('/assistant/index'),
  assistantReindex: () => request<{ indexed_chunks: number; total_chunks: number; run_summary_chunks: number; doc_chunks: number }>('/assistant/reindex', { method: 'POST' }),
  ask: (question: string, run_id?: string) => request<AssistantResponse>('/assistant/query', { method: 'POST', body: JSON.stringify({ question, run_id }) }),
}
