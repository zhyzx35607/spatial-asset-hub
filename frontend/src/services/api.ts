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
import type { DuplicateReview } from '../types/duplicateReview'
import type { SpatialModelDuplicateReview } from '../types/spatialModelDuplicateReview'
import type { AssetTypeInventoryFile } from '../utils/assetTypeInventory'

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
    throw await responseError(resp)
  }
  return (await resp.json()) as T
}

async function responseError(resp: Response): Promise<Error & { status?: number; detail?: unknown }> {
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
  }
  const error = new Error(message) as Error & { status?: number; detail?: unknown }
  error.status = resp.status
  error.detail = detail
  return error
}

async function requestBlob(path: string, init?: RequestInit): Promise<{ blob: Blob; headers: Headers }> {
  const resp = await fetch(`${API_BASE}${path}`, init)
  if (!resp.ok) throw await responseError(resp)
  return { blob: await resp.blob(), headers: resp.headers }
}

function responseFilename(headers: Headers, fallback: string): string {
  const disposition = headers.get('Content-Disposition')
  if (!disposition) return fallback
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  const quotedName = disposition.match(/filename="([^"]+)"/i)?.[1]
  const plainName = disposition.match(/filename=([^;]+)/i)?.[1]?.trim()
  let filename = fallback
  try {
    filename = encodedName ? decodeURIComponent(encodedName.replace(/^"|"$/g, '')) : quotedName || plainName || fallback
  } catch {
    filename = quotedName || plainName || fallback
  }
  return filename.replace(/\\/g, '/').split('/').pop() || fallback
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
  downloadAssetInventoryCsv: async (assetIds: string[]) => {
    const { blob, headers } = await requestBlob('/api/assets/inventory/export.csv', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_ids: assetIds }),
    })
    return { blob, filename: responseFilename(headers, '资产清单.csv') }
  },
  moveAssets: (payload: { source_room_id: number; target_room_id: number; asset_ids: string[] }, actor: string, role: Role) =>
    requestJson<AssetMovementResult>('/api/asset-movements', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Actor': actor, 'X-Role': role },
      body: JSON.stringify(payload),
    }),
  getAssetMovements: (assetId: string) =>
    requestJson<AssetMovementRecord[]>(`/api/assets/${encodeURIComponent(assetId)}/movements`),
  getAssetDuplicateReview: () => requestJson<DuplicateReview>('/api/assets/duplicate-review'),
  getSpatialModelDuplicateReview: () =>
    requestJson<SpatialModelDuplicateReview>('/api/assets/spatial-model-duplicate-review'),
  getAssetTypeInventory: () => requestJson<{ files: AssetTypeInventoryFile[] }>('/api/assets/type-inventory'),
  uploadAssetOriginalFile: (assetId: string, file: File) => {
    const body = new FormData()
    body.append('file', file)
    return requestJson<{ asset_id: string; file_name: string; size: number }>(
      `/api/assets/${encodeURIComponent(assetId)}/original-file`,
      { method: 'PUT', body },
    )
  },
  downloadAssetOriginalFile: async (assetId: string) => {
    const { blob, headers } = await requestBlob(`/api/assets/${encodeURIComponent(assetId)}/original-file`)
    const fallback = `${assetId.replace(/[\\/]/g, '_')}-原文件`
    return { blob, filename: responseFilename(headers, fallback) }
  },
  downloadAssetOriginalFilesBatch: async (assetIds: string[]) => {
    const { blob, headers } = await requestBlob('/api/assets/original-files/batch-download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_ids: assetIds }),
    })
    const missingAssetIds = (headers.get('X-Missing-Asset-Ids') || '')
      .split(',')
      .map((assetId) => {
        const trimmedAssetId = assetId.trim()
        try {
          return decodeURIComponent(trimmedAssetId)
        } catch {
          return trimmedAssetId
        }
      })
      .filter(Boolean)
    const exportedCountHeader = headers.get('X-Exported-Count')
    const exportedCount = exportedCountHeader === null ? 0 : Number.parseInt(exportedCountHeader, 10)
    return { blob, missingAssetIds, exportedCount: Number.isFinite(exportedCount) ? exportedCount : 0 }
  },
  downloadAssetHandoffPack: async (assetIds: string[]) => {
    const { blob, headers } = await requestBlob('/api/assets/handoff-pack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_ids: assetIds }),
    })
    const missingAssetIds = (headers.get('X-Missing-Asset-Ids') || '')
      .split(',')
      .map((assetId) => {
        const trimmedAssetId = assetId.trim()
        try {
          return decodeURIComponent(trimmedAssetId)
        } catch {
          return trimmedAssetId
        }
      })
      .filter(Boolean)
    const exportedCountHeader = headers.get('X-Exported-Count')
    const exportedCount = exportedCountHeader === null ? 0 : Number.parseInt(exportedCountHeader, 10)
    const missingCountHeader = headers.get('X-Missing-Count')
    const missingFileCount = missingCountHeader === null ? 0 : Number.parseInt(missingCountHeader, 10)
    return {
      blob,
      filename: responseFilename(headers, '空间资源交接包.zip'),
      missingAssetIds,
      exportedCount: Number.isFinite(exportedCount) ? exportedCount : 0,
      missingFileCount: Number.isFinite(missingFileCount) ? missingFileCount : 0,
    }
  },
  downloadSelectedAssetBundle: async (assetIds: string[]) => {
    const { blob, headers } = await requestBlob('/api/assets/selected-bundle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_ids: assetIds }),
    })
    const missingPreviewAssetIds = (headers.get('X-Missing-Preview-Asset-Ids') || '')
      .split(',')
      .map((assetId) => {
        const trimmedAssetId = assetId.trim()
        try {
          return decodeURIComponent(trimmedAssetId)
        } catch {
          return trimmedAssetId
        }
      })
      .filter(Boolean)
    const missingAssetIds = (headers.get('X-Missing-Asset-Ids') || '')
      .split(',')
      .map((assetId) => {
        const trimmedAssetId = assetId.trim()
        try {
          return decodeURIComponent(trimmedAssetId)
        } catch {
          return trimmedAssetId
        }
      })
      .filter(Boolean)
    const exportedCountHeader = headers.get('X-Exported-Count')
    const exportedCount = exportedCountHeader === null ? 0 : Number.parseInt(exportedCountHeader, 10)
    return {
      blob,
      filename: responseFilename(headers, '所选空间资产.zip'),
      missingPreviewAssetIds,
      missingAssetIds,
      exportedCount: Number.isFinite(exportedCount) ? exportedCount : 0,
    }
  },
  getQuotas: () => requestJson<QuotaSummary>('/api/quotas'),
  getOverview: () => requestJson<DashboardOverview>('/api/analytics/overview'),
  getWorkflows: () => requestJson<WorkflowOrder[]>('/api/workflows'),
  getWorkflowAudits: (orderId: number) =>
    requestJson<AuditLog[]>(`/api/workflows/${orderId}/audits`),
  getCheckoutAssets: (availability: CheckoutAvailability | 'all' = 'all') =>
    requestJson<CheckoutAsset[]>(`/api/checkout/assets?availability=${availability}`),
  getCheckoutAsset: (roomId: number) =>
    requestJson<CheckoutDetail>(`/api/checkout/assets/${roomId}`),
  getEquipmentCheckoutAssets: (
    availability: CheckoutAvailability | 'all' = 'all',
    filters: {
      asset_type?: string
      tag?: string
      file_format?: string
      preview_status?: 'available' | 'missing'
    } = {},
  ) => {
    const params = new URLSearchParams({ availability })
    const assetType = filters.asset_type?.trim()
    const tag = filters.tag?.trim()
    const fileFormat = filters.file_format?.trim()
    if (assetType) params.set('asset_type', assetType)
    if (tag) params.set('tag', tag)
    if (fileFormat) params.set('file_format', fileFormat)
    if (filters.preview_status) params.set('preview_status', filters.preview_status)
    return requestJson<EquipmentCheckoutAsset[]>(`/api/equipment-checkout/assets?${params.toString()}`)
  },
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
