import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import { spatialApi } from '../src/services/api'
import type { RoomInventoryAsset, RoomInventoryView } from '../src/types/roomAssets'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getRoomInventory: vi.fn(),
    moveAssets: vi.fn(),
    uploadAssetOriginalFile: vi.fn(),
    downloadAssetOriginalFile: vi.fn(),
    downloadAssetOriginalFilesBatch: vi.fn(),
  },
}))

const asset = (assetId: string, name: string): RoomInventoryAsset => ({
  asset_id: assetId,
  name,
  asset_type: '测量设备',
  serial_number: null,
  condition_status: 'normal',
  tags: [],
  availability: 'available',
  due_status: 'none',
  borrower: null,
  current_holder: null,
  checkout_due_date: null,
  repair_record_count: 0,
  latest_repair_date: null,
  maintenance_status: null,
  maintenance_due_date: null,
  maintenance_order_id: null,
  assigned_room_id: 1,
  assigned_room_code: 'A101',
  assigned_room_name: '设备间',
  asset_url: `/assets/${assetId}`,
})

const inventory: RoomInventoryView = {
  room: {
    id: 1,
    room_code: 'A101',
    room_name: '设备间',
    room_type: '实验室',
    usable_area_sqm: 24,
    building_code: 'A',
    building_name: '一号楼',
    floor_label: '一层',
  },
  counts: { total: 2, available: 2, checked_out: 0, overdue: 0, upcoming: 0, maintenance: 0, unavailable: 0 },
  status: 'all',
  assets: [asset('EQ-101', '激光测距仪'), asset('EQ-102', '电子天平')],
}

const rooms = [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as never]

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory)
  vi.mocked(spatialApi.uploadAssetOriginalFile).mockResolvedValue({
    asset_id: 'EQ-101',
    file_name: 'manual.pdf',
    size: 6,
  })
  vi.mocked(spatialApi.downloadAssetOriginalFilesBatch).mockResolvedValue({
    blob: new Blob(['zip'], { type: 'application/zip' }),
    missingAssetIds: [],
    exportedCount: 1,
  })
  vi.stubGlobal('URL', {
    createObjectURL: vi.fn(() => 'blob:download'),
    revokeObjectURL: vi.fn(),
  })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('房间设备原文件下载与上传', () => {
  it('只将选中的资产编号提交给批量下载接口', async () => {
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors: [], currentRole: 'requester', currentActor: 'requester.lin' },
    })
    await flushPromises()

    await wrapper.get('input[aria-label="选择设备 电子天平（EQ-102）"]').setValue(true)
    await wrapper.get('button.download-button').trigger('click')
    await flushPromises()

    expect(spatialApi.downloadAssetOriginalFilesBatch).toHaveBeenCalledTimes(1)
    expect(spatialApi.downloadAssetOriginalFilesBatch).toHaveBeenCalledWith(['EQ-102'])
    expect(wrapper.get('[role="status"]').text()).toContain('批量下载完成，共导出 1 个文件')
    expect(wrapper.get('[role="status"]').text()).toContain(
      '导出说明.csv 列出资产编号、资产名称、标签、来源房间、详情链接、归档文件名和导出状态',
    )
    expect(wrapper.get('button.download-link').text()).toBe('下载原文件')
    wrapper.unmount()
  })

  it('未选择资产时禁用批量下载且不调用接口', async () => {
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors: [], currentRole: 'requester', currentActor: 'requester.lin' },
    })
    await flushPromises()

    expect((wrapper.get('button.download-button').element as HTMLButtonElement).disabled).toBe(true)
    expect(spatialApi.downloadAssetOriginalFilesBatch).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['admin', 'manager'] as const)('%s 可上传指定资产的原文件并看到成功状态', async (currentRole) => {
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors: [], currentRole, currentActor: `${currentRole}.lin` },
    })
    await flushPromises()

    const file = new File(['manual'], 'manual.pdf', { type: 'application/pdf' })
    const uploadInput = wrapper.get('input[aria-label="上传或替换资产 EQ-101 的原文件"]')
    Object.defineProperty(uploadInput.element, 'files', { configurable: true, value: [file] })
    await uploadInput.trigger('change')
    await flushPromises()

    expect(spatialApi.uploadAssetOriginalFile).toHaveBeenCalledTimes(1)
    expect(spatialApi.uploadAssetOriginalFile).toHaveBeenCalledWith('EQ-101', file)
    expect(wrapper.get('[role="status"]').text()).toContain('资产 EQ-101 的原文件已上传：manual.pdf（6 字节）')
    wrapper.unmount()
  })
})
