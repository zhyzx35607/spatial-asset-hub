import { requestJson } from './api'

export interface AssetQuickGuideManual {
  title: string
  url: string
}

export interface AssetQuickGuide {
  asset_id: string
  instructions: string
  manuals: AssetQuickGuideManual[]
}

export const assetQuickGuideApi = {
  get: (assetId: string) =>
    requestJson<AssetQuickGuide>(`/api/assets/${encodeURIComponent(assetId)}/quick-guide`),
  save: (assetId: string, guide: Pick<AssetQuickGuide, 'instructions' | 'manuals'>) =>
    requestJson<AssetQuickGuide>(`/api/assets/${encodeURIComponent(assetId)}/quick-guide`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(guide),
    }),
}
