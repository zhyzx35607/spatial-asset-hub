export type MaintenanceScheduleStatus = 'scheduled' | 'completed'
export type MaintenanceCalendarStatusFilter = MaintenanceScheduleStatus | 'all'
export type MaintenanceDueStatus = 'overdue' | 'upcoming'
export type MaintenanceDueStatusFilter = MaintenanceDueStatus | 'all'

export interface NextMaintenanceSchedule {
  id: number
  due_date: string
  task: string
  assignee: string
}

export interface MaintenanceSchedule {
  id: number
  asset_id: string
  asset_name: string
  asset_type: string
  room_id: number | null
  room_code: string | null
  room_name: string | null
  task: string
  assignee: string
  interval_days: number
  last_maintained_on: string | null
  maintenance_note: string
  due_date: string
  due_status?: MaintenanceDueStatus | null
  status: MaintenanceScheduleStatus
  created_by: string
  created_at: string
  completed_at: string | null
  completed_by: string | null
  completion_note?: string | null
  next_schedule_id: number | null
  next_schedule: NextMaintenanceSchedule | null
}

export interface MaintenanceAsset {
  asset_id: string
  name: string
  asset_type: string
  serial_number: string | null
  room_id: number | null
  room_code: string | null
  room_name: string | null
}

export interface MaintenanceAssetSchedules {
  asset: MaintenanceAsset
  schedules: MaintenanceSchedule[]
}

export interface MaintenanceCalendarFilters {
  from_date?: string
  to_date?: string
  room_id?: number | null
  status?: MaintenanceCalendarStatusFilter
  asset_type?: string
  due_status?: MaintenanceDueStatusFilter
}

export interface MaintenanceScheduleInput {
  asset_id: string
  task: string
  assignee: string
  interval_days: number
  last_maintained_on: string | null
  maintenance_note: string
  due_date: string
}

export interface MaintenanceCompletionInput {
  completion_note: string
}
