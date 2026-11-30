import type {
  AuditLog,
  Building,
  DashboardOverview,
  Department,
  DxfParseResult,
  Floor,
  QuotaSummary,
  Role,
  Room,
  WorkflowOrder,
  WorkflowType,
} from '../types/spatial'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

export async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, init)
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`
    try {
      const err = await resp.json()
      if (err?.detail) message = String(err.detail)
    } catch {
      // ignore non-json error body
    }
    const error = new Error(message) as Error & { status?: number }
    error.status = resp.status
    throw error
  }
  return (await resp.json()) as T
}

export const spatialApi = {
  checkHealth: () => requestJson<{ status: string }>('/api/health'),
  getBuildings: () => requestJson<Building[]>('/api/buildings'),
  getFloors: () => requestJson<Floor[]>('/api/floors'),
  getDepartments: () => requestJson<Department[]>('/api/departments'),
  getRooms: (floorId?: number) =>
    requestJson<Room[]>(floorId ? `/api/rooms?floor_id=${floorId}` : '/api/rooms'),
  getQuotas: () => requestJson<QuotaSummary>('/api/quotas'),
  getOverview: () => requestJson<DashboardOverview>('/api/analytics/overview'),
  getWorkflows: () => requestJson<WorkflowOrder[]>('/api/workflows'),
  getWorkflowAudits: (orderId: number) =>
    requestJson<AuditLog[]>(`/api/workflows/${orderId}/audits`),

  createWorkflow: (
    payload: {
      workflow_type: WorkflowType
      title: string
      room_id: number
      target_department_id: number | null
      applicant: string
      reason: string
      payload: Record<string, unknown>
      auto_submit: boolean
    },
    actor: string,
    role: Role,
  ) =>
    requestJson<WorkflowOrder>('/api/workflows', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Actor': actor,
        'X-Role': role,
      },
      body: JSON.stringify(payload),
    }),

  transitionWorkflow: (
    orderId: number,
    action: 'submit' | 'approve' | 'reject' | 'execute',
    expectedVersion: number,
    comment: string,
    actor: string,
    role: Role,
  ) =>
    requestJson<WorkflowOrder>(`/api/workflows/${orderId}/transition`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Actor': actor,
        'X-Role': role,
      },
      body: JSON.stringify({
        action,
        expected_version: expectedVersion,
        comment,
      }),
    }),

  parseDxfJson: (dxfContent: string, scaleToMeter = 1.0, usableRatio = 0.82) =>
    requestJson<DxfParseResult>('/api/dxf/parse-json', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        dxf_content: dxfContent,
        scale_to_meter: scaleToMeter,
        usable_ratio: usableRatio,
      }),
    }),

  importDxfToFloor: (
    floorId: number,
    dxfContent: string,
    sourceName: string,
    replaceExisting: boolean,
    actor: string,
    role: Role,
  ) =>
    requestJson<Room[]>(`/api/floors/${floorId}/import-dxf`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Actor': actor,
        'X-Role': role,
      },
      body: JSON.stringify({
        dxf_content: dxfContent,
        source_name: sourceName,
        replace_existing: replaceExisting,
      }),
    }),
}
