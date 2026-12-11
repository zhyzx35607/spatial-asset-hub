import { requestJson } from './api'
import type { MaintenanceHistoryPayload, MaintenanceHistoryRecord } from '../types/maintenanceHistory'

function assetPath(assetId: string): string {
  return `/api/assets/${encodeURIComponent(assetId)}/maintenance-history`
}

function jsonOptions(method: 'POST' | 'PATCH', payload: Partial<MaintenanceHistoryPayload>): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }
}

export const maintenanceHistoryApi = {
  list: (assetId: string) => requestJson<MaintenanceHistoryRecord[]>(assetPath(assetId)),
  create: (assetId: string, payload: MaintenanceHistoryPayload) =>
    requestJson<MaintenanceHistoryRecord>(assetPath(assetId), jsonOptions('POST', payload)),
  update: (assetId: string, recordId: number, payload: Partial<MaintenanceHistoryPayload>) =>
    requestJson<MaintenanceHistoryRecord>(`${assetPath(assetId)}/${recordId}`, jsonOptions('PATCH', payload)),
}
