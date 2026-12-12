import type {
  AuditLog,
  AssetLabelPreview,
  AssetLabelRequest,
  Building,
  CheckoutAsset,
  CheckoutAvailability,
  CheckoutDetail,
  CheckoutDueItem,
  CheckoutLoan,
  DashboardOverview,
  Department,
  DxfParseResult,
  EquipmentCheckoutAsset,
  EquipmentCheckoutDetail,
  EquipmentCheckoutLoan,
  EquipmentCheckoutLoanFilters,
  EquipmentCheckoutLoanRow,
  Floor,
  FloorplanPin,
  FloorplanRecord,
  QuotaSummary,
  Role,
  Room,
  WorkflowOrder,
  WorkflowType,
} from '../types/spatial'
import type {
  AssetMovementRecord,
  AssetMovementResult,
  RoomAssetStatus,
  RoomInventoryView,
} from '../types/roomAssets'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

function equipmentLoanQuery(filters: EquipmentCheckoutLoanFilters = {}): string {
  const params = new URLSearchParams()
  const borrower = filters.borrower?.trim()
  if (borrower) params.set('borrower', borrower)
  if (filters.due_from) params.set('due_from', filters.due_from)
  if (filters.due_to) params.set('due_to', filters.due_to)
  if (filters.status) params.set('status', filters.status)
  return params.toString()
}

export async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, init)
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`
    let detail: unknown
    try {
      const err = await resp.json()
      detail = err?.detail
      if (typeof detail === 'string') message = detail
      else if (detail && typeof detail === 'object' && 'message' in detail) {
        message = String(detail.message)
      }
    } catch {
      // ignore non-json error body
    }
    const error = new Error(message) as Error & { status?: number; detail?: unknown }
    error.status = resp.status
    error.detail = detail
    throw error
  }
  return (await resp.json()) as T
}

async function requestPdf(path: string, payload: AssetLabelRequest): Promise<Blob> {
  const resp = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`
    try {
      const err = await resp.json()
      if (err?.detail) message = String(err.detail)
    } catch {
      // ignore non-json error body
    }
    throw new Error(message)
  }
  return resp.blob()
}

export const spatialApi = {
  checkHealth: () => requestJson<{ status: string }>('/api/health'),
  getBuildings: () => requestJson<Building[]>('/api/buildings'),
  getFloors: () => requestJson<Floor[]>('/api/floors'),
  getRoom: (roomId: number) => requestJson<Room>(`/api/rooms/${roomId}`),
  getFloorplan: (floorId: number) =>
    requestJson<FloorplanRecord | null>(`/api/floors/${floorId}/floorplan`),
  uploadFloorplan: (floorId: number, file: File) => {
    const body = new FormData()
    body.append('file', file)
    return requestJson<FloorplanRecord & { image_replaced?: boolean }>(`/api/floors/${floorId}/floorplan`, {
      method: 'POST',
      body,
    })
  },
  addFloorplanPin: (floorId: number, payload: { asset_id: string; x: number; y: number }) =>
    requestJson<FloorplanPin>(`/api/floors/${floorId}/floorplan/pins`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateFloorplanPin: (pinId: number, payload: { x: number; y: number }) =>
    requestJson<FloorplanPin>(`/api/floorplan-pins/${pinId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  removeFloorplanPin: (pinId: number) =>
    requestJson<{ removed: boolean; pin_id: number }>(`/api/floorplan-pins/${pinId}`, { method: 'DELETE' }),
  getDepartments: () => requestJson<Department[]>('/api/departments'),
  getRooms: (floorId?: number) =>
    requestJson<Room[]>(floorId ? `/api/rooms?floor_id=${floorId}` : '/api/rooms'),
  getRoomInventory: (roomId: number, status: RoomAssetStatus = 'all') => {
    const params = new URLSearchParams({ status })
    return requestJson<RoomInventoryView>(`/api/rooms/${roomId}/inventory?${params}`)
  },
  moveAssets: (payload: { source_room_id: number; target_room_id: number; asset_ids: string[] }, actor: string, role: Role) =>
    requestJson<AssetMovementResult>('/api/asset-movements', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Actor': actor, 'X-Role': role },
      body: JSON.stringify(payload),
    }),
  getAssetMovements: (assetId: string) =>
    requestJson<AssetMovementRecord[]>(`/api/assets/${encodeURIComponent(assetId)}/movements`),
  getQuotas: () => requestJson<QuotaSummary>('/api/quotas'),
  getOverview: () => requestJson<DashboardOverview>('/api/analytics/overview'),
  getWorkflows: () => requestJson<WorkflowOrder[]>('/api/workflows'),
  getWorkflowAudits: (orderId: number) =>
    requestJson<AuditLog[]>(`/api/workflows/${orderId}/audits`),
  getCheckoutAssets: (availability: CheckoutAvailability | 'all' = 'all') =>
    requestJson<CheckoutAsset[]>(`/api/checkout/assets?availability=${availability}`),
  getCheckoutAsset: (roomId: number) =>
    requestJson<CheckoutDetail>(`/api/checkout/assets/${roomId}`),
  getEquipmentCheckoutAssets: (availability: CheckoutAvailability | 'all' = 'all') =>
    requestJson<EquipmentCheckoutAsset[]>(`/api/equipment-checkout/assets?availability=${availability}`),
  getEquipmentCheckoutAsset: (assetId: string) =>
    requestJson<EquipmentCheckoutDetail>(`/api/equipment-checkout/assets/${encodeURIComponent(assetId)}`),
  checkoutEquipmentAsset: (
    assetId: string,
    payload: { borrower: string; due_date: string; handoff_note: string; contact_note: string },
  ) =>
    requestJson<EquipmentCheckoutLoan>(`/api/equipment-checkout/assets/${encodeURIComponent(assetId)}/checkout`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateEquipmentCheckoutDueDate: (
    loanId: number,
    payload: { due_date: string; change_note: string },
  ) =>
    requestJson<EquipmentCheckoutLoan>(`/api/equipment-checkout/loans/${loanId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  returnEquipmentCheckout: (loanId: number, payload: { return_note: string }) =>
    requestJson<EquipmentCheckoutLoan>(`/api/equipment-checkout/loans/${loanId}/return`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  getEquipmentCheckoutLoans: (filters: EquipmentCheckoutLoanFilters = {}) => {
    const query = equipmentLoanQuery(filters)
    return requestJson<EquipmentCheckoutLoanRow[]>(`/api/equipment-checkout/loans${query ? `?${query}` : ''}`)
  },
  equipmentCheckoutReceiptUrl: (loanId: number) =>
    `${API_BASE}/api/equipment-checkout/loans/${loanId}/receipt.html`,
  equipmentCurrentLoansCsvUrl: () => `${API_BASE}/api/equipment-checkout/loans.csv`,
  equipmentLoansCsvUrl: (filters: EquipmentCheckoutLoanFilters = {}) => {
    const query = equipmentLoanQuery(filters)
    return `${API_BASE}/api/equipment-checkout/loans.csv${query ? `?${query}` : ''}`
  },
  equipmentAssetDetailUrl: (assetId: string) => `${API_BASE}/assets/${encodeURIComponent(assetId)}`,
  previewAssetLabels: (payload: AssetLabelRequest) =>
    requestJson<AssetLabelPreview>('/api/asset-labels/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  downloadAssetLabelsPdf: (payload: AssetLabelRequest) => requestPdf('/api/asset-labels/pdf', payload),
  getDueCheckoutAssets: (view: 'overdue' | 'upcoming') =>
    requestJson<CheckoutDueItem[]>(`/api/checkout/due?view=${view}`),
  checkoutAsset: (roomId: number, payload: { borrower: string; due_date: string; handoff_note: string }) =>
    requestJson<CheckoutLoan>(`/api/checkout/assets/${roomId}/checkout`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  returnCheckout: (loanId: number, return_note: string) =>
    requestJson<CheckoutLoan>(`/api/checkout/loans/${loanId}/return`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ return_note }),
    }),
  checkoutReceiptUrl: (loanId: number) => `${API_BASE}/api/checkout/loans/${loanId}/receipt.html`,
  currentLoansCsvUrl: () => `${API_BASE}/api/checkout/loans.csv`,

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
