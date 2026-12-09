export type RoomInventoryStatus = 'in_progress' | 'completed'
export type RoomInventoryOutcome = 'pending' | 'found' | 'not_found' | 'location_mismatch'

export interface RoomInventoryCounts {
  expected: number
  found: number
  not_found: number
  pending: number
  unverified: number
  location_mismatch: number
}

export interface RoomInventoryEntry {
  id: number
  asset_id: string
  expected_room_id: number | null
  current_assigned_room_id: number | null
  current_assigned_room_code: string | null
  current_assigned_room_name: string | null
  is_expected: boolean
  status: RoomInventoryOutcome
  observed_room_id: number | null
  observed_room_code: string | null
  observed_room_name: string | null
  observation: string
  asset: {
    asset_id: string
    name: string
    asset_type: string
    serial_number: string | null
    assigned_room_id: number | null
    assigned_room_code: string | null
    assigned_room_name: string | null
  }
  asset_url: string
}

export interface RoomInventorySummary {
  id: number
  scope_type: 'room' | 'floor'
  room_id: number | null
  floor_id: number | null
  scope_label: string
  room_code?: string | null
  room_name?: string | null
  status: RoomInventoryStatus
  created_at: string
  updated_at: string
  completed_at: string | null
  counts: RoomInventoryCounts
}

export interface RoomInventory extends RoomInventorySummary {
  entries: RoomInventoryEntry[]
}
