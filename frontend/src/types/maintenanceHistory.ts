export type MaintenanceType = 'repair' | 'inspection' | 'replacement'

export interface MaintenanceHistoryRecord {
  id: number
  asset_id: string
  asset_name: string
  maintenance_type: MaintenanceType
  fault_description: string
  maintenance_date: string
  resolution: string
  cost: number
  cost_cents: number
  cost_display: string
  handled_by: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface MaintenanceHistoryPayload {
  maintenance_type: MaintenanceType
  fault_description: string
  maintenance_date: string
  resolution: string
  cost: number
  handled_by: string
}
