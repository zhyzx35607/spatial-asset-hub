import { requestJson } from './api'
import type { RepairRequest, RepairRequestStatus } from '../types/repairRequests'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

export interface RepairRequestFilters {
  room_id?: number | null
  status?: RepairRequestStatus | ''
}

function filterQuery(filters: RepairRequestFilters): string {
  const params = new URLSearchParams()
  if (filters.room_id != null) params.set('room_id', String(filters.room_id))
  if (filters.status) params.set('status', filters.status)
  return params.toString()
}

export const repairRequestsApi = {
  list: (filters: RepairRequestFilters = {}) => {
    const query = filterQuery(filters)
    return requestJson<RepairRequest[]>(`/api/repair-requests${query ? `?${query}` : ''}`)
  },
  listForAsset: (assetId: string) =>
    requestJson<RepairRequest[]>(`/api/assets/${encodeURIComponent(assetId)}/repair-requests`),
  create: (payload: { asset_id: string; description: string }) =>
    requestJson<RepairRequest>('/api/repair-requests', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  update: (requestId: number, payload: { status: RepairRequestStatus; note: string }) =>
    requestJson<RepairRequest>(`/api/repair-requests/${requestId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  assetUrl: (assetId: string) => `${API_BASE}/assets/${encodeURIComponent(assetId)}`,
}
