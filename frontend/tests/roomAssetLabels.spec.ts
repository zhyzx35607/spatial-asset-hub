import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import { spatialApi } from '../src/services/api'
import type { RoomInventoryView } from '../src/types/roomAssets'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getRoomInventory: vi.fn(),
  },
}))

describe('房间设备二维码标签', () => {
  it('为所选实时设备发出可打印资产数据', async () => {
    const inventory: RoomInventoryView = {
      room: {
        id: 1,
        room_code: 'A101',
        room_name: '设备间',
        room_type: 'workroom',
        usable_area_sqm: 24,
        building_code: 'A',
        building_name: '一号楼',
        floor_label: '一层',
      },
      counts: { total: 2, available: 1, checked_out: 1, overdue: 1, upcoming: 0, maintenance: 0, unavailable: 0 },
      status: 'all',
      assets: [
        {
          asset_id: 'EQ-A101-001', name: '投影仪', asset_type: '投影设备', serial_number: 'SN-001',
          condition_status: 'normal', tags: [], availability: 'available', due_status: 'none', borrower: null, current_holder: null,
          checkout_due_date: null, repair_record_count: 0, latest_repair_date: null,
          maintenance_status: null, maintenance_due_date: null, maintenance_order_id: null,
          assigned_room_id: 1, assigned_room_code: 'A101', assigned_room_name: '设备间', asset_url: '/assets/EQ-A101-001',
        },
        {
          asset_id: 'EQ-A101-002', name: '相机', asset_type: '摄像设备', serial_number: 'SN-002',
          condition_status: 'normal', tags: [], availability: 'checked_out', due_status: 'overdue', borrower: '李明', current_holder: null,
          checkout_due_date: '2026-12-09', repair_record_count: 0, latest_repair_date: null,
          maintenance_status: 'in_progress', maintenance_due_date: '2026-12-12', maintenance_order_id: 4,
          assigned_room_id: 1, assigned_room_code: 'A101', assigned_room_name: '设备间', asset_url: '/assets/EQ-A101-002',
        },
      ],
    }
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory)
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true,
        rooms: [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as never],
        floors: [],
        currentRole: 'admin',
        currentActor: 'admin.lin',
      },
    })
    await flushPromises()

    await wrapper.get('[aria-label="勾选 EQ-A101-001 打印标签"]').setValue(true)
    await wrapper.get('[aria-label="勾选 EQ-A101-002 打印标签"]').setValue(true)
    expect((wrapper.get('button.move-button').element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.get('[data-testid="print-room-asset-labels"]').trigger('click')

    expect(wrapper.emitted('print-labels')).toEqual([[[
      expect.objectContaining({ asset_id: 'EQ-A101-001', assigned_room_id: 1, availability: 'available' }),
      expect.objectContaining({ asset_id: 'EQ-A101-002', current_holder: '李明', availability: 'overdue', due_status: 'overdue' }),
    ]]])
    wrapper.unmount()
  })
})
