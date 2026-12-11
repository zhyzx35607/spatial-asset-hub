export interface MaintenanceHistoryRecord {
  id: number
  asset_id: string
  asset_name: string
  fault_description: string
  maintenance_date: string
  resolution: string
  cost: number
  cost_cents: number
  cost_display: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface MaintenanceHistoryPayload {
  fault_description: string
  maintenance_date: string
  resolution: string
  cost: number
}
