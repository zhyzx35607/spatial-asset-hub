export type RepairRequestStatus = 'pending' | 'in_progress' | 'completed'

export interface RepairRequestRecord {
  id: number
  action: string
  status: RepairRequestStatus
  note: string
  actor: string
  created_at: string
}

export interface RepairRequest {
  id: number
  asset_id: string
  asset_name: string
  description: string
  status: RepairRequestStatus
  handler_note: string
  submitted_by: string
  submitted_at: string
  updated_at: string
  handled_by: string | null
  handled_at: string | null
  room_id: number | null
  submitted_room_id: number | null
  room_code: string | null
  room_name: string | null
  records: RepairRequestRecord[]
}
