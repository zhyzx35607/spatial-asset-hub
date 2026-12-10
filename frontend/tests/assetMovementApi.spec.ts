import { afterEach, expect, it, vi } from 'vitest'
import { spatialApi } from '../src/services/api'

afterEach(() => vi.unstubAllGlobals())

it('将当前操作人和角色随搬迁请求发送给后端', async () => {
  const response = {
    moved_at: '2026-12-10T09:00:00Z',
    source_room: { id: 1, room_code: 'A101', room_name: '原实验室' },
    target_room: { id: 2, room_code: 'A102', room_name: '目标实验室' },
    assets: [{ asset_id: 'EQ-101', name: '激光测距仪', asset_type: '测量仪器', serial_number: 'SN-101' }],
  }
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => response })
  vi.stubGlobal('fetch', fetchMock)

  await spatialApi.moveAssets(
    { source_room_id: 1, target_room_id: 2, asset_ids: ['EQ-101'] },
    'manager.lin',
    'manager',
  )

  expect(fetchMock).toHaveBeenCalledWith('/api/asset-movements', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Actor': 'manager.lin', 'X-Role': 'manager' },
    body: JSON.stringify({ source_room_id: 1, target_room_id: 2, asset_ids: ['EQ-101'] }),
  })
})

it('按设备编号读取搬迁历史', async () => {
  const response = [{
    id: 8,
    asset_id: 'EQ 101',
    moved_at: '2026-12-10T09:00:00Z',
    source_room: { id: 1, room_code: 'A101', room_name: '原实验室' },
    target_room: { id: 2, room_code: 'A102', room_name: '目标实验室' },
    actor: 'manager.lin',
  }]
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => response })
  vi.stubGlobal('fetch', fetchMock)

  await expect(spatialApi.getAssetMovements('EQ 101')).resolves.toEqual(response)
  expect(fetchMock).toHaveBeenCalledWith('/api/assets/EQ%20101/movements', undefined)
})
