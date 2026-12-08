import { requestJson } from './api'
import type { Role } from '../types/spatial'
import type {
  EquipmentCondition,
  MaintenanceOrder,
  MaintenanceStatus,
} from '../types/maintenanceOrders'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

interface MaintenanceFilters {
  room_id?: number | null
  assignee?: string
  status?: MaintenanceStatus | ''
}

function filterQuery(filters: MaintenanceFilters): string {
  const params = new URLSearchParams()
  if (filters.room_id) params.set('room_id', String(filters.room_id))
  if (filters.assignee) params.set('assignee', filters.assignee)
  if (filters.status) params.set('status', filters.status)
  return params.toString()
}

function actorHeaders(actor: string, role: Role): HeadersInit {
  return { 'X-Actor': actor, 'X-Role': role }
}

export const maintenanceOrdersApi = {
  list: (filters: MaintenanceFilters) => {
    const query = filterQuery(filters)
    return requestJson<MaintenanceOrder[]>(`/api/maintenance-orders${query ? `?${query}` : ''}`)
  },
  get: (orderId: number) =>
    requestJson<MaintenanceOrder>(`/api/maintenance-orders/${orderId}`),
  create: (
    payload: {
      asset_id: string
      description: string
      discovered_at: string
      assignee: string
      photo: File | null
    },
    actor: string,
    role: Role,
  ) => {
    const body = new FormData()
    body.set('asset_id', payload.asset_id)
    body.set('description', payload.description)
    body.set('discovered_at', payload.discovered_at)
    body.set('assignee', payload.assignee)
    if (payload.photo) body.set('photo', payload.photo)
    return requestJson<MaintenanceOrder>('/api/maintenance-orders', {
      method: 'POST',
      headers: actorHeaders(actor, role),
      body,
    })
  },
  accept: (orderId: number, actor: string, role: Role) =>
    requestJson<MaintenanceOrder>(`/api/maintenance-orders/${orderId}/accept`, {
      method: 'POST',
      headers: actorHeaders(actor, role),
    }),
  addRecord: (orderId: number, note: string, actor: string, role: Role) =>
    requestJson<MaintenanceOrder>(`/api/maintenance-orders/${orderId}/records`, {
      method: 'POST',
      headers: { ...actorHeaders(actor, role), 'Content-Type': 'application/json' },
      body: JSON.stringify({ note }),
    }),
  complete: (
    orderId: number,
    payload: { actual_cost_cents: number; asset_status: EquipmentCondition; note: string },
    actor: string,
    role: Role,
  ) =>
    requestJson<MaintenanceOrder>(`/api/maintenance-orders/${orderId}/complete`, {
      method: 'POST',
      headers: { ...actorHeaders(actor, role), 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  photoUrl: (path: string) => `${API_BASE}${path}`,
  exportUrl: (filters: MaintenanceFilters) => {
    const query = filterQuery(filters)
    return `${API_BASE}/api/maintenance-orders.csv${query ? `?${query}` : ''}`
  },
}
