import { afterEach, expect, it, vi } from 'vitest'
import { spatialApi } from '../src/services/api'

afterEach(() => vi.unstubAllGlobals())

it('decodes encoded missing asset IDs from batch-download headers', async () => {
  const fetchMock = vi.fn().mockResolvedValue({
    ok: true,
    headers: new Headers({
      'X-Missing-Asset-Ids': 'EQ%2C%20%E8%B5%84%E4%BA%A7',
      'X-Exported-Count': '1',
    }),
    blob: async () => new Blob(['zip']),
  })
  vi.stubGlobal('fetch', fetchMock)

  await expect(spatialApi.downloadAssetOriginalFilesBatch(['EQ-101'])).resolves.toMatchObject({
    missingAssetIds: ['EQ, 资产'],
    exportedCount: 1,
  })
})

it('posts selected asset IDs to the package endpoint and reads the response filename', async () => {
  const fetchMock = vi.fn().mockResolvedValue({
    ok: true,
    headers: new Headers({
      'Content-Disposition': "attachment; filename*=UTF-8''asset-selected-package.zip",
    }),
    blob: async () => new Blob(['zip']),
  })
  vi.stubGlobal('fetch', fetchMock)

  await expect(spatialApi.downloadSelectedAssetPackage(['EQ-101', 'EQ-102'])).resolves.toMatchObject({
    filename: 'asset-selected-package.zip',
    blob: expect.any(Blob),
  })
  expect(fetchMock).toHaveBeenCalledWith('/api/assets/selected-package', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ asset_ids: ['EQ-101', 'EQ-102'] }),
  })
})

it('preserves structured missing-item details from a 409 package response', async () => {
  const detail = {
    message: '部分选中资产或关联文件缺失，无法生成离线交付包。',
    missing_assets: [{ asset_id: 'EQ-999', error: '资产 EQ-999 不存在。' }],
    missing_files: [{
      asset_id: 'EQ-101',
      asset_name: '激光测距仪',
      file_type: '原文件',
      error: '尚未登记原文件。',
    }],
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    ok: false,
    status: 409,
    json: async () => ({ detail }),
  }))

  await expect(spatialApi.downloadSelectedAssetPackage(['EQ-999', 'EQ-101'])).rejects.toMatchObject({
    message: detail.message,
    status: 409,
    detail,
  })
})
