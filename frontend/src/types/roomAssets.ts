export type RoomAssetStatus = 'all' | 'available' | 'checked_out' | 'maintenance' | 'overdue' | 'upcoming'

export interface AssetModelPreview {
  filename: string
  format: string
  thumbnail_url: string | null
  preview_url: string | null
  download_url: string
  triangle_count: number | null
  dimensions?: number[] | null
  unit_label?: string | null
}

export interface AssetImagePreview {
  filename: string
  thumbnail_url: string
}

export interface RoomInventoryAsset {
  asset_id: string
  name: string
  asset_type: string
  serial_number: string | null
  condition_status: string
  tags: string[]
  availability: 'available' | 'checked_out'
  due_status: 'none' | 'overdue' | 'upcoming'
  borrower: string | null
  current_holder: string | null
  checkout_due_date: string | null
  repair_record_count: number
  latest_repair_date: string | null
  maintenance_status: string | null
  maintenance_due_date: string | null
  maintenance_order_id: number | null
  assigned_room_id: number
  assigned_room_code: string | null
  assigned_room_name: string | null
  asset_url: string
  image_preview?: AssetImagePreview | null
  model_preview?: AssetModelPreview | null
}

export interface RoomInventoryCounts {
  total: number
  available: number
  checked_out: number
  overdue: number
  upcoming: number
  maintenance: number
  unavailable: number
}

export interface RoomInventoryRoom {
  id: number
  room_code: string
  room_name: string
  room_type: string
  usable_area_sqm: number
  building_code: string
  building_name: string
  floor_label: string
}

export interface RoomInventoryView {
  room: RoomInventoryRoom
  counts: RoomInventoryCounts
  status: RoomAssetStatus
  assets: RoomInventoryAsset[]
}

export interface AssetMovementRoom {
  id: number | null
  room_code: string
  room_name: string
}

export interface AssetMovementRecord {
  id: number
  asset_id: string
  moved_at: string
  source_room_id: number | null
  source_room_code: string
  source_room_name: string
  target_room_id: number | null
  target_room_code: string
  target_room_name: string
  source_room: AssetMovementRoom
  target_room: AssetMovementRoom
  actor: string
}

export interface AssetMovementResult {
  moved_at: string
  source_room: AssetMovementRoom
  target_room: AssetMovementRoom
  assets: Array<{ asset_id: string; name: string; asset_type: string; serial_number: string }>
}
