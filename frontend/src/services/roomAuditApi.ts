import { requestJson } from './api'
import type { CatalogAsset, CatalogAssetFilters, RoomAudit, RoomAuditOutcome, RoomAuditSummary } from '../types/roomAudit'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

export const roomAuditApi = {
  list: (status: 'in_progress' | 'completed' | 'all' = 'in_progress') =>
    requestJson<RoomAuditSummary[]>(`/api/room-audits?status=${status}`),
  get: (id: number) => requestJson<RoomAudit>(`/api/room-audits/${id}`),
  create: (room_id: number) => requestJson<RoomAudit>('/api/room-audits', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ room_id }),
  }),
  updateEntry: (auditId: number, entryId: number, payload: { status: Extract<RoomAuditOutcome, 'found' | 'not_found'>; observation: string }) =>
    requestJson<RoomAudit>(`/api/room-audits/${auditId}/entries/${entryId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  addUnexpected: (auditId: number, payload: { asset_id: string; observation: string }) =>
    requestJson<RoomAudit>(`/api/room-audits/${auditId}/unexpected`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  complete: (auditId: number) => requestJson<RoomAudit>(`/api/room-audits/${auditId}/complete`, {
    method: 'POST',
  }),
  searchAssets: (query: string, exact = false, roomId?: number, filters: CatalogAssetFilters = {}) => {
    const params = new URLSearchParams()
    if (exact) params.set('id', query)
    else if (query) params.set('q', query)
    if (roomId) params.set('room_id', String(roomId))
    if (filters.asset_type?.trim()) params.set('asset_type', filters.asset_type.trim())
    if (filters.tag?.trim()) params.set('tag', filters.tag.trim())
    return requestJson<CatalogAsset[]>(`/api/assets?${params.toString()}`)
  },
  getAsset: (assetId: string) => requestJson<CatalogAsset>(`/api/assets/${encodeURIComponent(assetId)}`),
  assetUrl: (assetId: string) => `${API_BASE}/assets/${encodeURIComponent(assetId)}`,
  exportUrl: (auditId: number) => `${API_BASE}/api/room-audits/${auditId}/export.csv`,
}
