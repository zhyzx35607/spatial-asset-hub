import { describe, expect, it } from 'vitest'
import {
  buildAssetTypeInventoryCsv,
  filterAssetTypeInventoryFiles,
  type AssetTypeInventoryFile,
} from '../src/utils/assetTypeInventory'

const files: AssetTypeInventoryFile[] = [
  {
    asset_id: 'AS-101',
    asset_name: '示波器',
    file_name: 'manual.pdf',
    file_type: '说明书',
    path: 'assets/AS-101/manual.pdf',
    category: '测量仪器',
  },
  {
    asset_id: 'AS-102',
    asset_name: '测量仪',
    file_name: 'device.obj',
    file_type: '3D模型',
    path: 'assets/AS-102/device.obj',
    category: '测量仪器',
  },
  {
    asset_id: 'AS-103',
    asset_name: '示波器附件',
    file_name: 'archived.pdf',
    file_type: '说明书-归档',
    path: 'assets/AS-103/archived.pdf',
    category: '测量仪器',
  },
]

const csvHeader = '文件类型,资源名称,资产编号,文件名,相对路径,资源类别'

describe('资源类型文件清单', () => {
  it('“全部”保留所有文件，其他类型只精确匹配 file_type', () => {
    expect(filterAssetTypeInventoryFiles(files, '全部')).toEqual(files)
    expect(filterAssetTypeInventoryFiles(files, '说明书')).toEqual([files[0]])
    expect(filterAssetTypeInventoryFiles(files, '不存在')).toEqual([])
  })

  it('导出带 BOM 和 CRLF 的中文表头，并转义 CSV 单元格及防公式注入', () => {
    const csv = buildAssetTypeInventoryCsv([{
      ...files[0],
      asset_name: '光谱仪, "A"',
      file_name: '=1+1',
    }])

    expect(csv.startsWith(`\uFEFF${csvHeader}\r\n`)).toBe(true)
    expect(csv.split('\r\n')).toHaveLength(2)
    expect(csv.split('\r\n')[1]).toBe(
      '说明书,"光谱仪, ""A""",AS-101,\'=1+1,assets/AS-101/manual.pdf,测量仪器',
    )
  })

  it('没有文件时仍导出只有表头的 CSV', () => {
    expect(buildAssetTypeInventoryCsv([])).toBe(`\uFEFF${csvHeader}`)
  })
})
