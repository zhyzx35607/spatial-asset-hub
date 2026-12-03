export type RoomAuditStatus = 'in_progress' | 'completed'
export type RoomAuditOutcome = 'pending' | 'found' | 'not_found' | 'unexpected'

export interface RoomAuditCounts {
  expected: number
  found: number
  not_found: number
  pending: number
  unexpected: number
}

export interface RoomAuditEntry {
  id: number
  asset_id: string
  expected_room_id: number | null
  status: RoomAuditOutcome
  observation: string
  asset: CatalogAsset
}

export interface RoomAuditSummary {
  id: number
  room_id: number
  room_code: string
  room_name: string
  status: RoomAuditStatus
  created_at: string
  updated_at: string
  completed_at: string | null
  counts: RoomAuditCounts
}

export interface RoomAudit extends RoomAuditSummary {
  entries: RoomAuditEntry[]
}

export interface CatalogAsset {
  asset_id: string
  name: string
  asset_type: string
  serial_number: string | null
  assigned_room_id: number | null
  assigned_room_code: string | null
  assigned_room_name: string | null
}
