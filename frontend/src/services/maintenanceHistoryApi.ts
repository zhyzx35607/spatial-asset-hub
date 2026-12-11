import { requestJson } from './api'
import type { MaintenanceHistoryPayload, MaintenanceHistoryRecord, MaintenanceType } from '../types/maintenanceHistory'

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
  list: (
    assetId: string,
    filters: { maintenance_type?: MaintenanceType | ''; start_date?: string; end_date?: string } = {},
  ) => {
    const query = new URLSearchParams()
    if (filters.maintenance_type) query.set('maintenance_type', filters.maintenance_type)
    if (filters.start_date) query.set('start_date', filters.start_date)
    if (filters.end_date) query.set('end_date', filters.end_date)
    const queryString = query.toString()
    const suffix = queryString ? `?${queryString}` : ''
    return requestJson<MaintenanceHistoryRecord[]>(`${assetPath(assetId)}${suffix}`)
  },
  create: (assetId: string, payload: MaintenanceHistoryPayload) =>
    requestJson<MaintenanceHistoryRecord>(assetPath(assetId), jsonOptions('POST', payload)),
  update: (assetId: string, recordId: number, payload: Partial<MaintenanceHistoryPayload>) =>
    requestJson<MaintenanceHistoryRecord>(`${assetPath(assetId)}/${recordId}`, jsonOptions('PATCH', payload)),
}
