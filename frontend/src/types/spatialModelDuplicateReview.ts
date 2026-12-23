export interface SpatialModelDuplicateReviewFile {
  model_id: number
  asset_id: string
  file_name: string
  format: string
  size_bytes: number
  path: string
  recommendation: 'keep' | 'cleanup_candidate'
}

export interface SpatialModelDuplicateReviewGroup {
  sha256: string
  size_bytes: number
  duplicate_count: number
  files: SpatialModelDuplicateReviewFile[]
}

export interface SpatialModelDuplicateReview {
  read_only: true
  algorithm: 'sha256'
  scope: 'stored_spatial_models'
  groups: SpatialModelDuplicateReviewGroup[]
}
