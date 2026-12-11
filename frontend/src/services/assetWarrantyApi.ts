import { requestJson } from './api'
import type { WarrantyAsset, WarrantyAssetPayload, WarrantyStatus } from '../types/assetWarranty'

export const assetWarrantyApi = {
  list: (query = '', status: WarrantyStatus | 'all' = 'all') => {
    const params = new URLSearchParams()
    if (query.trim()) params.set('q', query.trim())
    if (status !== 'all') params.set('warranty_status', status)
    return requestJson<WarrantyAsset[]>(`/api/assets?${params.toString()}`)
  },
  get: (assetId: string) =>
    requestJson<WarrantyAsset>(`/api/assets/${encodeURIComponent(assetId)}`),
  create: (payload: WarrantyAssetPayload) => requestJson<WarrantyAsset>('/api/assets', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }),
  update: (assetId: string, payload: WarrantyAssetPayload) =>
    requestJson<WarrantyAsset>(`/api/assets/${encodeURIComponent(assetId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
}
