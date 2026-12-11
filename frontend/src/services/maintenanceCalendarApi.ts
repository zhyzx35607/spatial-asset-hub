import { requestJson } from './api'
import type {
  MaintenanceAssetSchedules,
  MaintenanceCalendarFilters,
  MaintenanceSchedule,
  MaintenanceScheduleInput,
  NextMaintenanceScheduleInput,
} from '../types/maintenanceCalendar'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

function queryFor(filters: MaintenanceCalendarFilters): string {
  const params = new URLSearchParams()
  if (filters.from_date) params.set('from_date', filters.from_date)
  if (filters.to_date) params.set('to_date', filters.to_date)
  if (filters.room_id !== undefined && filters.room_id !== null) params.set('room_id', String(filters.room_id))
  if (filters.status) params.set('status', filters.status)
  return params.toString()
}

function jsonOptions(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

export const maintenanceCalendarApi = {
  list: (filters: MaintenanceCalendarFilters) => {
    const query = queryFor(filters)
    return requestJson<MaintenanceSchedule[]>(`/api/maintenance-calendar${query ? `?${query}` : ''}`)
  },
  forAsset: (assetId: string) =>
    requestJson<MaintenanceAssetSchedules>(`/api/maintenance-calendar/assets/${encodeURIComponent(assetId)}`),
  create: (payload: MaintenanceScheduleInput) =>
    requestJson<MaintenanceSchedule>('/api/maintenance-calendar', jsonOptions('POST', payload)),
  update: (id: number, payload: Omit<MaintenanceScheduleInput, 'asset_id'>) =>
    requestJson<MaintenanceSchedule>(`/api/maintenance-calendar/${id}`, jsonOptions('PUT', payload)),
  complete: (id: number, nextSchedule: NextMaintenanceScheduleInput | null) =>
    requestJson<MaintenanceSchedule>(`/api/maintenance-calendar/${id}/complete`, jsonOptions(
      'POST',
      nextSchedule ? { next_schedule: nextSchedule } : {},
    )),
  assetUrl: (assetId: string) => `${API_BASE}/assets/${encodeURIComponent(assetId)}`,
}
