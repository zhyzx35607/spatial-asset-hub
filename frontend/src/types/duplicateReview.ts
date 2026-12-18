export interface DuplicateReviewFile {
  asset_id: string
  file_name: string
  path: string
}

export interface DuplicateReviewGroup {
  sha256: string
  size_bytes: number
  match_basis: 'sha256+size'
  files: DuplicateReviewFile[]
}

export interface DuplicateReview {
  groups: DuplicateReviewGroup[]
}
