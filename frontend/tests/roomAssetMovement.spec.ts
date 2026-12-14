import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import { spatialApi } from '../src/services/api'
import type { RoomInventoryAsset, RoomInventoryView } from '../src/types/roomAssets'
import type { Floor, Room } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getRoomInventory: vi.fn(),
    moveAssets: vi.fn(),
  },
}))

const rooms: Room[] = [
  {
    id: 1, floor_id: 1, building_id: 1, campus_id: 1, room_code: 'A101', room_name: '原实验室',
    room_type: '实验室', layer_name: '', gross_area_sqm: 30, usable_area_sqm: 28, ownership_type: 'self_owned',
    certificate_no: '', status: 'occupied', department_id: null, department_name: null, workstation_capacity: 8,
    asset_original_value: 0, accumulated_depreciation: 0, net_book_value: 0, polygon_json: [], svg_path: '',
    centroid_x: 0, centroid_y: 0, version: 1,
  },
  {
    id: 2, floor_id: 1, building_id: 1, campus_id: 1, room_code: 'A102', room_name: '目标实验室',
    room_type: '实验室', layer_name: '', gross_area_sqm: 30, usable_area_sqm: 28, ownership_type: 'self_owned',
    certificate_no: '', status: 'occupied', department_id: null, department_name: null, workstation_capacity: 8,
    asset_original_value: 0, accumulated_depreciation: 0, net_book_value: 0, polygon_json: [], svg_path: '',
    centroid_x: 0, centroid_y: 0, version: 1,
  },
]

const floors: Floor[] = [{
  id: 1, building_id: 1, building_code: 'A', building_name: '研发楼', floor_number: 1,
  floor_label: '1层', elevation_m: 0, dxf_source_name: null, svg_view_box: '', room_count: 2,
  total_usable_area_sqm: 56,
}]

const inventory: RoomInventoryView = {
  room: {
    id: 1, room_code: 'A101', room_name: '原实验室', room_type: '实验室', usable_area_sqm: 28,
    building_code: 'A', building_name: '研发楼', floor_label: '1层',
  },
  counts: { total: 1, available: 1, checked_out: 0, overdue: 0, upcoming: 0, maintenance: 0, unavailable: 0 },
  status: 'all',
  assets: [{
    asset_id: 'EQ-101', name: '激光测距仪', asset_type: '测量设备', serial_number: null, condition_status: 'normal', tags: [],
    availability: 'available', due_status: 'none', borrower: null, current_holder: null, checkout_due_date: null,
    repair_record_count: 0, latest_repair_date: null,
    maintenance_status: null, maintenance_due_date: null, maintenance_order_id: null, assigned_room_id: 1,
    assigned_room_code: 'A101', assigned_room_name: '原实验室', asset_url: '/assets/EQ-101',
  }],
}

const asset = (asset_id: string, name: string): RoomInventoryAsset => ({
  asset_id, name, asset_type: '测量设备', serial_number: null, condition_status: 'normal', tags: [],
  availability: 'available', due_status: 'none', borrower: null, current_holder: null, checkout_due_date: null,
  repair_record_count: 0, latest_repair_date: null,
  maintenance_status: null, maintenance_due_date: null, maintenance_order_id: null, assigned_room_id: 1,
  assigned_room_code: 'A101', assigned_room_name: '原实验室', asset_url: `/assets/${asset_id}`,
})

beforeEach(() => {
  vi.mocked(spatialApi.getRoomInventory).mockClear()
  vi.mocked(spatialApi.moveAssets).mockClear()
  vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory)
  vi.mocked(spatialApi.moveAssets).mockResolvedValue({
    moved_at: '2026-12-10T09:00:00Z',
    source_room: { id: 1, room_code: 'A101', room_name: '原实验室' },
    target_room: { id: 2, room_code: 'A102', room_name: '目标实验室' },
    assets: [{ asset_id: 'EQ-101', name: '激光测距仪', asset_type: '测量仪器', serial_number: 'SN-101' }],
  })
})

describe('房间设备批量搬迁权限', () => {
  it('管理员确认设备与目标房间后，携带当前操作人和角色执行搬迁', async () => {
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors, currentRole: 'admin', currentActor: 'admin.lin' },
    })
    await flushPromises()

    await wrapper.get('input[aria-label="选择设备 激光测距仪（EQ-101）"]').setValue(true)
    await wrapper.get('button.move-button').trigger('click')
    expect(wrapper.get('[role="dialog"]').text()).toContain('激光测距仪')
    expect(wrapper.get('[role="dialog"]').text()).toContain('A102 · 目标实验室')
    await wrapper.get('[role="dialog"] button.move-button').trigger('click')
    await flushPromises()

    expect(spatialApi.moveAssets).toHaveBeenCalledWith(
      { source_room_id: 1, target_room_id: 2, asset_ids: ['EQ-101'] },
      'admin.lin',
      'admin',
    )
    wrapper.unmount()
  })

  it('批量确认三台设备后提交，并显示目标房间的最新清单', async () => {
    const sourceInventory: RoomInventoryView = {
      ...inventory,
      counts: { ...inventory.counts, total: 3, available: 3 },
      assets: [
        inventory.assets[0],
        asset('EQ-102', '电子天平'),
        asset('EQ-103', '温湿度记录仪'),
      ],
    }
    const targetInventory: RoomInventoryView = {
      ...sourceInventory,
      room: {
        ...sourceInventory.room,
        id: 2,
        room_code: 'A102',
        room_name: '目标实验室',
      },
      assets: sourceInventory.assets.map((roomAsset) => ({
        ...roomAsset,
        assigned_room_id: 2,
        assigned_room_code: 'A102',
        assigned_room_name: '目标实验室',
      })),
    }
    vi.mocked(spatialApi.getRoomInventory)
      .mockResolvedValueOnce(sourceInventory)
      .mockResolvedValueOnce(targetInventory)
    vi.mocked(spatialApi.moveAssets).mockResolvedValue({
      moved_at: '2026-12-10T09:00:00Z',
      source_room: { id: 1, room_code: 'A101', room_name: '原实验室' },
      target_room: { id: 2, room_code: 'A102', room_name: '目标实验室' },
      assets: sourceInventory.assets.map(({ asset_id, name, asset_type, serial_number }) => ({
        asset_id, name, asset_type, serial_number: serial_number ?? '',
      })),
    })

    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors, currentRole: 'admin', currentActor: 'admin.lin' },
    })
    await flushPromises()

    for (const [name, id] of [
      ['激光测距仪', 'EQ-101'],
      ['电子天平', 'EQ-102'],
      ['温湿度记录仪', 'EQ-103'],
    ]) {
      await wrapper.get(`input[aria-label="选择设备 ${name}（${id}）"]`).setValue(true)
    }
    await wrapper.get('button.move-button').trigger('click')

    const dialog = wrapper.get('[role="dialog"]')
    for (const name of ['激光测距仪', '电子天平', '温湿度记录仪']) {
      expect(dialog.text()).toContain(name)
    }
    expect(dialog.text()).toContain('A102 · 目标实验室')
    await dialog.get('button.move-button').trigger('click')
    await flushPromises()

    expect(spatialApi.moveAssets).toHaveBeenCalledWith(
      { source_room_id: 1, target_room_id: 2, asset_ids: ['EQ-101', 'EQ-102', 'EQ-103'] },
      'admin.lin',
      'admin',
    )
    expect(spatialApi.getRoomInventory).toHaveBeenNthCalledWith(2, 2, 'all')
    expect(wrapper.text()).toContain('已将 3 台设备移动到 A102 · 目标实验室')
    expect(wrapper.get('.selected-room-line').text()).toContain('A102 · 目标实验室')
    expect(wrapper.text()).toContain('EQ-101')
    expect(wrapper.text()).toContain('EQ-102')
    expect(wrapper.text()).toContain('EQ-103')
    wrapper.unmount()
  })

  it('普通申请人可选择设备下载原文件，但看不到搬迁入口', async () => {
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors, currentRole: 'requester', currentActor: 'requester.lin' },
    })
    await flushPromises()

    expect(wrapper.find('input[aria-label="选择设备 激光测距仪（EQ-101）"]').exists()).toBe(true)
    expect(wrapper.find('button.download-button').exists()).toBe(true)
    expect(wrapper.find('button.move-button').exists()).toBe(false)
    expect(spatialApi.moveAssets).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
