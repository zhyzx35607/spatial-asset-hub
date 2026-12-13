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
