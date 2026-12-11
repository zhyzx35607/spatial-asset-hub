export type WarrantyStatus = 'none' | 'active' | 'upcoming' | 'expired'

export interface WarrantyAsset {
  asset_id: string
  name: string
  asset_type: string
  serial_number: string | null
  assigned_room_id: number | null
  assigned_room_code: string | null
  assigned_room_name: string | null
  condition_status?: string | null
  warranty_vendor: string | null
  warranty_start_date: string | null
  warranty_expiry_date: string | null
  warranty_status: WarrantyStatus
}

export interface WarrantyAssetPayload {
  asset_id?: string
  name?: string
  asset_type?: string
  serial_number?: string | null
  assigned_room_id?: number | null
  condition_status?: string | null
  warranty_vendor?: string | null
  warranty_start_date?: string | null
  warranty_expiry_date?: string | null
}
