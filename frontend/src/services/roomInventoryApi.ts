import { requestJson } from './api'
import type { RoomInventory, RoomInventoryOutcome, RoomInventorySummary } from '../types/roomInventory'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

export const roomInventoryApi = {
  list: (status: 'in_progress' | 'completed' | 'all' = 'in_progress') =>
    requestJson<RoomInventorySummary[]>(`/api/room-inventories?status=${status}`),
  get: (id: number) => requestJson<RoomInventory>(`/api/room-inventories/${id}`),
  create: (scope: { room_id: number } | { floor_id: number }) =>
    requestJson<RoomInventory>('/api/room-inventories', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(scope),
    }),
  updateEntry: (inventoryId: number, entryId: number, payload: {
    status: Extract<RoomInventoryOutcome, 'found' | 'not_found' | 'location_mismatch'>
    observation: string
    observed_room_id?: number | null
  }) => requestJson<RoomInventory>(`/api/room-inventories/${inventoryId}/entries/${entryId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }),
  complete: (inventoryId: number) => requestJson<RoomInventory>(`/api/room-inventories/${inventoryId}/complete`, {
    method: 'POST',
  }),
  assetUrl: (assetId: string) => `${API_BASE}/assets/${encodeURIComponent(assetId)}`,
  exportUrl: (inventoryId: number) => `${API_BASE}/api/room-inventories/${inventoryId}/export.csv`,
}
