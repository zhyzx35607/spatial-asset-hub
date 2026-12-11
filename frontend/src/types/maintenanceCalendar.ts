export type MaintenanceScheduleStatus = 'scheduled' | 'completed'
export type MaintenanceCalendarStatusFilter = MaintenanceScheduleStatus | 'all'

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
  due_date: string
  task: string
  assignee: string
  status: MaintenanceScheduleStatus
  created_by: string
  created_at: string
  completed_at: string | null
  completed_by: string | null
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
}

export interface MaintenanceScheduleInput {
  asset_id: string
  due_date: string
  task: string
  assignee: string
}

export interface NextMaintenanceScheduleInput {
  due_date: string
  task: string
  assignee: string
}
