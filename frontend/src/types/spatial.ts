import type { AssetModelPreview } from './roomAssets'

export type Role = 'admin' | 'manager' | 'requester' | 'auditor'

export type OwnershipType = 'self_owned' | 'leased_in' | 'shared_equity'

export type RoomStatus =
  | 'vacant'
  | 'occupied'
  | 'reserved'
  | 'maintenance'
  | 'leased_out'
  | 'retired'

export type WorkflowType =
  | 'ownership_registration'
  | 'space_configuration'
  | 'usage_allocation'
  | 'maintenance_order'
  | 'asset_disposal'

export type WorkflowStatus =
  | 'draft'
  | 'submitted'
  | 'approved'
  | 'rejected'
  | 'executed'

export type ColorMode = 'status' | 'department' | 'quota_heat' | 'ownership'

export type CheckoutAvailability = 'available' | 'checked_out' | 'overdue' | 'upcoming'

export type AssetLabelLayout = 'small' | 'sheet'
export type AssetLabelPaper = 'a4' | 'letter'

export interface AssetLabelRequest {
  asset_ids: string[]
  base_url: string
  layout: AssetLabelLayout
  paper_size: AssetLabelPaper
  start_position: number
  label_width_mm: number
  label_height_mm: number
  show_name: boolean
  show_code: boolean
}

export interface AssetLabelRecord {
  asset_id: string
  name: string
  asset_url: string
  qr_svg: string
}

export interface AssetLabelPreview {
  layout: AssetLabelLayout
  paper_size: AssetLabelPaper | 'label'
  labels: AssetLabelRecord[]
  page_width_mm: number
  page_height_mm: number
  label_width_mm: number
  label_height_mm: number
  columns: number
  rows: number
  labels_per_page: number
  start_position: number
  column_gap_mm: number
  row_gap_mm: number
  margin_left_mm: number
  margin_top_mm: number
  pages: number
}

export interface CheckoutLoan {
  id: number
  room_id: number
  borrower: string
  due_date: string
  handoff_note: string
  checked_out_at: string
  returned_at: string | null
  return_note: string | null
}

export interface CheckoutAsset extends Room {
  availability?: CheckoutAvailability
  due_status?: 'overdue' | 'upcoming' | null
  current_holder?: string | null
  checkout_due_date?: string | null
}

export interface CheckoutDetail {
  asset: CheckoutAsset
  current_loan: CheckoutLoan | null
  history: CheckoutLoan[]
}

export interface CheckoutDueItem extends CheckoutLoan {
  loan_id: number
  room_code: string
  room_name: string
  status: 'overdue' | 'upcoming'
  overdue_days: number
}

export interface EquipmentCheckoutLoan {
  id: number
  asset_id: string
  borrower: string
  handled_by?: string | null
  contact_note?: string | null
  due_date: string
  handoff_note: string
  checked_out_at: string
  returned_at: string | null
  return_note: string | null
  return_handled_by?: string | null
  due_date_updated_at?: string | null
  due_date_updated_by?: string | null
  due_date_change_note?: string | null
}

export type EquipmentLoanStatus = 'all' | 'checked_out' | 'upcoming' | 'overdue' | 'returned'

export interface EquipmentCheckoutLoanFilters {
  borrower?: string
  due_from?: string
  due_to?: string
  status?: EquipmentLoanStatus
}

export interface EquipmentCheckoutLoanRow extends EquipmentCheckoutLoan {
  loan_id?: number
  name: string
  asset_type: string
  serial_number: string | null
  assigned_room_id: number | null
  assigned_room_code: string | null
  assigned_room_name?: string | null
  status: Exclude<EquipmentLoanStatus, 'all'>
  overdue_days: number
}

export interface EquipmentCheckoutAsset {
  asset_id: string
  name: string
  asset_type: string
  tags?: string[] | string
  model_preview?: AssetModelPreview | null
  serial_number: string
  assigned_room_id: number | null
  assigned_room_code: string | null
  assigned_room_name: string | null
  availability: CheckoutAvailability
  due_status: 'overdue' | 'upcoming' | null
  current_holder: string | null
  checkout_due_date: string | null
  current_loan_id: number | null
}

export interface EquipmentCheckoutDetail {
  asset: EquipmentCheckoutAsset
  current_loan: EquipmentCheckoutLoan | null
  history: EquipmentCheckoutLoan[]
}

export interface Building {
  id: number
  campus_id: number
  code: string
  name: string
  structure_type: string
  total_floors: number
  built_year: number
  gross_area_sqm: number
}

export interface Floor {
  id: number
  building_id: number
  building_code: string
  building_name: string
  floor_number: number
  floor_label: string
  elevation_m: number
  dxf_source_name: string | null
  svg_view_box: string
  room_count: number
  total_usable_area_sqm: number
}

export interface FloorplanPin {
  id: number
  floorplan_id: number
  asset_id: string
  x: number
  y: number
  asset?: {
    id?: string
    asset_id: string
    name: string
    asset_type: string
    serial_number: string | null
    asset_url?: string
    assigned_room_id: number | null
    assigned_room_code: string | null
    assigned_room_name: string | null
    floor_id?: number | null
    floor_label?: string | null
    building_id?: number | null
    building_code?: string | null
    building_name?: string | null
  }
}

export interface FloorplanRecord {
  id: number
  floor_id: number
  image_url: string
  image_name?: string
  pins: FloorplanPin[]
}

export interface Department {
  id: number
  code: string
  name: string
  category: string
  authorized_headcount: number
  per_capita_quota_sqm: number
  shared_allowance_sqm: number
  cost_center: string
}

export interface Room {
  id: number
  floor_id: number
  building_id: number
  campus_id: number
  room_code: string
  room_name: string
  room_type: string
  layer_name: string
  gross_area_sqm: number
  usable_area_sqm: number
  ownership_type: OwnershipType
  certificate_no: string
  status: RoomStatus
  department_id: number | null
  department_name: string | null
  workstation_capacity: number
  asset_original_value: number
  accumulated_depreciation: number
  net_book_value: number
  polygon_json: Array<{ x: number; y: number }>
  svg_path: string
  centroid_x: number
  centroid_y: number
  version: number
  availability?: CheckoutAvailability
  due_status?: 'overdue' | 'upcoming' | null
  current_holder?: string | null
  checkout_due_date?: string | null
}

export interface DepartmentQuotaItem {
  department_id: number
  department_code: string
  department_name: string
  category: string
  authorized_headcount: number
  per_capita_quota_sqm: number
  shared_allowance_sqm: number
  standard_quota_sqm: number
  occupied_usable_area_sqm: number
  occupied_gross_area_sqm: number
  assigned_room_count: number
  workstation_count: number
  delta_sqm: number
  utilization_pct: number
  over_quota_rate_pct: number
  alert_level: 'compliant' | 'warning' | 'over_quota' | 'critical'
}

export interface QuotaSummary {
  total_standard_quota_sqm: number
  total_occupied_usable_sqm: number
  over_quota_department_count: number
  warning_department_count: number
  compliant_department_count: number
  items: DepartmentQuotaItem[]
}

export interface WorkflowOrder {
  id: number
  workflow_no: string
  workflow_type: WorkflowType
  title: string
  room_id: number
  room_code: string
  room_name: string
  target_department_id: number | null
  target_department_name: string | null
  status: WorkflowStatus
  applicant: string
  approver: string | null
  reason: string
  payload: Record<string, unknown>
  version: number
  created_at: string
  updated_at: string
}

export interface AuditLog {
  id: number
  entity_type: string
  entity_id: number
  workflow_no: string | null
  action: string
  from_status: string | null
  to_status: string | null
  actor: string
  actor_role: string
  version_snapshot: number
  comment: string
  diff_json: Record<string, unknown>
  created_at: string
}

export interface ParsedDxfRoom {
  index: number
  room_code: string
  room_name: string
  layer: string
  vertices: Array<{ x: number; y: number }>
  gross_area_sqm: number
  usable_area_sqm: number
  centroid: { x: number; y: number }
  svg_points: string
  svg_path: string
  label_matched: boolean
}

export interface DxfFeature { kind: string; layer: string; vertices: Array<{ x: number; y: number }>; label: string | null }

export interface DxfParseResult {
  features: DxfFeature[]
  view_box: string
  bounds: Record<string, number>
  scale_to_meter: number
  units: string
  total_gross_area_sqm: number
  total_usable_area_sqm: number
  unmatched_labels: string[]
  warnings: string[]
  rooms: ParsedDxfRoom[]
}

export interface DashboardOverview {
  campus_count: number
  building_count: number
  floor_count: number
  room_count: number
  total_gross_area_sqm: number
  total_usable_area_sqm: number
  occupied_usable_area_sqm: number
  vacant_usable_area_sqm: number
  overall_occupancy_rate_pct: number
  total_workstations: number
  total_original_value: number
  total_net_book_value: number
  pending_approval_count: number
  over_quota_dept_count: number
  status_breakdown: Record<string, number>
  floor_utilization: Array<{
    floor_id: number
    building_name: string
    floor_label: string
    room_count: number
    usable_sqm: number
    active_sqm: number
    utilization_pct: number
  }>
}
