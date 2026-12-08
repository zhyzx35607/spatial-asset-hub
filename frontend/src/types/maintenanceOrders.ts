export type MaintenanceStatus = 'pending' | 'in_progress' | 'completed'

export type EquipmentCondition =
  | 'normal'
  | 'observing'
  | 'unavailable'
  | 'assessment_required'

export interface MaintenancePhoto {
  id: number
  file_name: string
  content_type: string
  url: string
}

export interface MaintenanceRecord {
  id: number
  actor: string
  action: string
  note: string
  created_at: string
}

export interface MaintenanceOrder {
  id: number
  order_no: string
  asset_id: string
  asset_name: string | null
  asset_type: string | null
  room_id: number | null
  room_code: string
  description: string
  discovered_at: string
  assignee: string
  status: MaintenanceStatus
  actual_cost_cents: number | null
  completed_asset_status: EquipmentCondition | null
  current_asset_status: EquipmentCondition | null
  asset_status_label: string
  created_by: string
  created_at: string
  updated_at: string
  completed_at: string | null
  photos: MaintenancePhoto[]
  records?: MaintenanceRecord[]
}
