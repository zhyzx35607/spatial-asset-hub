export interface AssetTypeInventoryFile {
  asset_id: string
  asset_name: string
  file_name: string
  file_type: string
  path: string
  category: string
}

const CSV_HEADER = ['文件类型', '资源名称', '资产编号', '文件名', '相对路径', '资源类别']

export function filterAssetTypeInventoryFiles(
  files: AssetTypeInventoryFile[],
  selectedType: string,
): AssetTypeInventoryFile[] {
  return selectedType === '全部'
    ? files
    : files.filter((file) => file.file_type === selectedType)
}

function csvCell(value: string): string {
  const safeValue = /^[\u0000-\u0020\uFEFF]*[=+\-@]/.test(value) ? `'${value}` : value
  return /[",\r\n]/.test(safeValue)
    ? `"${safeValue.replace(/"/g, '""')}"`
    : safeValue
}

export function buildAssetTypeInventoryCsv(files: AssetTypeInventoryFile[]): string {
  const rows = [
    CSV_HEADER,
    ...files.map((file) => [
      file.file_type,
      file.asset_name,
      file.asset_id,
      file.file_name,
      file.path,
      file.category,
    ]),
  ]

  return `\uFEFF${rows.map((row) => row.map(csvCell).join(',')).join('\r\n')}`
}
