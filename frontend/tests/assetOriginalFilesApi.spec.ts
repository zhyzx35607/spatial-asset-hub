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

it('posts selected asset IDs and parses the handoff pack response headers', async () => {
  const fetchMock = vi.fn().mockResolvedValue({
    ok: true,
    headers: new Headers({
      'Content-Disposition': "attachment; filename*=UTF-8''%E7%A9%BA%E9%97%B4%E8%B5%84%E6%BA%90%E4%BA%A4%E6%8E%A5%E5%8C%85.zip",
      'X-Missing-Asset-Ids': 'EQ%2C%20%E8%B5%84%E4%BA%A7',
      'X-Missing-Count': '3',
      'X-Exported-Count': '2',
    }),
    blob: async () => new Blob(['zip']),
  })
  vi.stubGlobal('fetch', fetchMock)

  await expect(spatialApi.downloadAssetHandoffPack(['EQ-101', 'EQ-102'])).resolves.toMatchObject({
    filename: '空间资源交接包.zip',
    missingAssetIds: ['EQ, 资产'],
    missingFileCount: 3,
    exportedCount: 2,
  })
  expect(fetchMock).toHaveBeenCalledWith('/api/assets/handoff-pack', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ asset_ids: ['EQ-101', 'EQ-102'] }),
  })
})

it('parses selected asset bundle count and missing asset headers', async () => {
  const fetchMock = vi.fn().mockResolvedValue({
    ok: true,
    headers: new Headers({
      'Content-Disposition': "attachment; filename*=UTF-8''asset-selected-bundle.zip",
      'X-Exported-Count': '2',
      'X-Missing-Asset-Ids': 'EQ-404',
      'X-Missing-Preview-Asset-Ids': 'EQ%2C%20%E8%B5%84%E4%BA%A7',
    }),
    blob: async () => new Blob(['zip']),
  })
  vi.stubGlobal('fetch', fetchMock)

  await expect(spatialApi.downloadSelectedAssetBundle(['EQ-101', 'EQ-404', 'EQ, 资产'])).resolves.toMatchObject({
    filename: 'asset-selected-bundle.zip',
    exportedCount: 2,
    missingAssetIds: ['EQ-404'],
    missingPreviewAssetIds: ['EQ, 资产'],
  })
  expect(fetchMock).toHaveBeenCalledWith('/api/assets/selected-bundle', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ asset_ids: ['EQ-101', 'EQ-404', 'EQ, 资产'] }),
  })
})
