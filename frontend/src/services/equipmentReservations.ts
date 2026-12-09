import { requestJson } from './api'

export type EquipmentReservationCheckoutStatus = 'available' | 'checked_out'
export type EquipmentReservationListStatus = 'upcoming' | 'all' | 'cancelled'
export type EquipmentReservationAdminStatus = 'active' | 'all' | 'cancelled'

export interface EquipmentReservationCheckout {
  status: EquipmentReservationCheckoutStatus
  current_holder: string | null
  due_date: string | null
}

export interface EquipmentReservationAsset {
  asset_id: string
  name: string
  asset_type: string
  serial_number: string
  reservation_enabled: boolean
  checkout: EquipmentReservationCheckout
}

export interface EquipmentReservation {
  id: number
  asset_id: string
  asset_name: string
  username: string
  starts_at: string
  ends_at: string
  purpose: string
  created_at: string
  cancelled_at: string | null
  cancelled_by: string | null
}

export interface EquipmentReservationSchedule {
  asset: EquipmentReservationAsset
  reservations: EquipmentReservation[]
}

export interface CreateEquipmentReservation {
  starts_at: string
  ends_at: string
  purpose: string
}

export interface EquipmentReservationConflictDetail {
  message: string
  asset_id: string
  conflicts: EquipmentReservation[]
}

export type EquipmentReservationRequestError = Error & {
  status?: number
  detail?: unknown
}

function reservationPath(path: string): string {
  return `/api/equipment-reservations${path}`
}

function withQuery(path: string, values: Record<string, string | undefined>): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(values)) {
    if (value) params.set(key, value)
  }
  const query = params.toString()
  return `${path}${query ? `?${query}` : ''}`
}

function reservationRequest<T>(path: string, init?: RequestInit): Promise<T> {
  return requestJson<T>(reservationPath(path), init).catch((cause: unknown) => {
    const error = cause as EquipmentReservationRequestError
    if (!error.message || /^HTTP \d+$/.test(error.message)) {
      error.message = `设备预约请求失败（HTTP ${error.status ?? '未知'}）。`
    }
    throw error
  })
}

export const equipmentReservationsApi = {
  /** 已开放预约的设备；管理员可通过单项日程检查未开放设备的设置。 */
  listAssets: () => reservationRequest<EquipmentReservationAsset[]>('/assets'),

  getSchedule: (assetId: string) =>
    reservationRequest<EquipmentReservationSchedule>(`/assets/${encodeURIComponent(assetId)}/schedule`),

  setEnabled: (assetId: string, enabled: boolean) =>
    reservationRequest<{ asset_id: string; reservation_enabled: boolean }>(
      `/assets/${encodeURIComponent(assetId)}/settings`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled }),
      },
    ),

  create: (assetId: string, payload: CreateEquipmentReservation) =>
    reservationRequest<EquipmentReservation>(
      `/assets/${encodeURIComponent(assetId)}/reservations`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),

  listMine: (status: EquipmentReservationListStatus = 'upcoming') =>
    reservationRequest<EquipmentReservation[]>(
      withQuery('/my', { status }),
    ),

  cancel: (reservationId: number) =>
    reservationRequest<EquipmentReservation>(`/${reservationId}`, { method: 'DELETE' }),

  listForManagers: (filters: {
    status?: EquipmentReservationAdminStatus
    asset_id?: string
  } = {}) =>
    reservationRequest<EquipmentReservation[]>(
      withQuery('/admin/reservations', {
        status: filters.status,
        asset_id: filters.asset_id,
      }),
    ),
}
