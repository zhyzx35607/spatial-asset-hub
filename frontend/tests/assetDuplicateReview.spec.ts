import { afterEach, expect, it, vi } from 'vitest'
import { spatialApi } from '../src/services/api'

afterEach(() => vi.unstubAllGlobals())

it('requests duplicate review groups from the read-only asset review endpoint', async () => {
  const review = {
    groups: [{
      sha256: 'abc123',
      size_bytes: 32,
      match_basis: 'sha256',
      files: [{ asset_id: 'EQ-101', file_name: 'manual.pdf', path: '/assets/EQ-101/manual.pdf' }],
    }],
  }
  const fetchMock = vi.fn().mockResolvedValue({
    ok: true,
    json: async () => review,
  })
  vi.stubGlobal('fetch', fetchMock)

  await expect(spatialApi.getAssetDuplicateReview()).resolves.toEqual(review)
  expect(fetchMock).toHaveBeenCalledWith('/api/assets/duplicate-review', undefined)
})
