import { requestJson } from './api'

export interface FloorplanMapAsset {
  asset_id: string
  id?: string
  name: string
  asset_type: string
  serial_number: string | null
  condition_status?: string | null
  current_loan_id?: number | null
  borrower?: string | null
  due_date?: string | null
  asset_url?: string
}

export interface FloorplanMapPin {
  id: number
  room_id: number
  asset_id: string
  x: number
  y: number
  asset: FloorplanMapAsset
}

export interface RoomFloorplanMap {
  id: number
  room_id: number
  image_name: string
  image_url: string
  pins: FloorplanMapPin[]
}

export const floorplanMapApi = {
  get: (roomId: number) =>
    requestJson<RoomFloorplanMap | null>(`/api/rooms/${roomId}/floorplan-map`),
  upload: (roomId: number, file: File) => {
    const body = new FormData()
    body.append('file', file)
    return requestJson<RoomFloorplanMap>(`/api/rooms/${roomId}/floorplan-map`, {
      method: 'POST',
      body,
    })
  },
  addPin: (roomId: number, payload: { asset_id: string; x: number; y: number }) =>
    requestJson<FloorplanMapPin>(`/api/rooms/${roomId}/floorplan-map/pins`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  movePin: (pinId: number, payload: { x: number; y: number }) =>
    requestJson<FloorplanMapPin>(`/api/floorplan-map-pins/${pinId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  removePin: (pinId: number) =>
    requestJson<{ removed: boolean; pin_id: number }>(`/api/floorplan-map-pins/${pinId}`, {
      method: 'DELETE',
    }),
}
