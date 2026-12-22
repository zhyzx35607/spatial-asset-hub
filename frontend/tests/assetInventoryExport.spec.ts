import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import { spatialApi } from '../src/services/api'
import type { RoomInventoryAsset, RoomInventoryView } from '../src/types/roomAssets'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getRoomInventory: vi.fn(),
    downloadAssetInventoryCsv: vi.fn(),
    moveAssets: vi.fn(),
    uploadAssetOriginalFile: vi.fn(),
    downloadAssetOriginalFile: vi.fn(),
  },
}))

const asset = (assetId: string, name: string, tags: string[]): RoomInventoryAsset => ({
  asset_id: assetId,
  name,
  asset_type: '测量设备',
  serial_number: null,
  condition_status: 'normal',
  tags,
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

const assets = [
  asset('EQ-101', '激光测距仪', ['校准']),
  asset('EQ-102', '电子天平', ['归档']),
]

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
  assets,
}

const csvDownload = {
  blob: new Blob(['\uFEFF资产编号,资产名称,文件名,文件格式,文件大小（字节）,当前预览状态\r\n'], { type: 'text/csv' }),
  filename: '资产清单.csv',
}

const mountInventory = (live = true) => mount(RoomAssetInventoryPage, {
  props: {
    live,
    rooms: [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as never],
    floors: [],
    currentRole: 'requester',
    currentActor: 'requester.lin',
  },
  global: {
    stubs: {
      AssetContactSheet: true,
      AssetModelPreview: true,
      LinkedModelComparison: true,
      SceneAssetGallery: true,
    },
  },
})

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory)
  vi.mocked(spatialApi.downloadAssetInventoryCsv).mockResolvedValue(csvDownload)
  vi.stubGlobal('URL', {
    createObjectURL: vi.fn(() => 'blob:inventory-csv'),
    revokeObjectURL: vi.fn(),
  })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('资产清单 CSV 正式入口', () => {
  it('无需勾选即可下载全部可见资产并使用服务端文件名', async () => {
    const wrapper = mountInventory()
    await flushPromises()

    await wrapper.get('[data-testid="export-asset-inventory-csv"]').trigger('click')
    await flushPromises()

    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledTimes(1)
    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledWith(['EQ-101', 'EQ-102'])
    expect(URL.createObjectURL).toHaveBeenCalledWith(csvDownload.blob)
    const anchor = vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts[0] as HTMLAnchorElement
    expect(anchor.download).toBe('资产清单.csv')
    expect(anchor.href).toBe('blob:inventory-csv')
    await vi.waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:inventory-csv'))
    expect(wrapper.get('[role="status"]').text()).toBe('已导出 2 台设备的资产清单：资产清单.csv。')
    expect(spatialApi.moveAssets).not.toHaveBeenCalled()
    expect(spatialApi.uploadAssetOriginalFile).not.toHaveBeenCalled()
    expect(spatialApi.downloadAssetOriginalFile).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('只导出标签筛选后的可见资产，不包含已勾选但隐藏的设备', async () => {
    const wrapper = mountInventory()
    await flushPromises()

    await wrapper.get('input[aria-label="选择设备 电子天平（EQ-102）"]').setValue(true)
    const tag = wrapper.findAll('.tag-filter-option').find((label) => label.text() === '校准')!
    await tag.get('input').setValue(true)
    await wrapper.get('[data-testid="export-asset-inventory-csv"]').trigger('click')
    await flushPromises()

    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledTimes(1)
    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledWith(['EQ-101'])
    await vi.waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:inventory-csv'))
    expect(wrapper.get('[role="status"]').text()).toContain('已导出 1 台设备')
    wrapper.unmount()
  })

  it('导出当前状态筛选接口返回的资产', async () => {
    const wrapper = mountInventory()
    await flushPromises()
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValueOnce({
      ...inventory,
      status: 'available',
      assets: [assets[1]],
    })

    const status = wrapper.findAll('.filter-button').find((button) => button.text() === '未借出')!
    await status.trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="export-asset-inventory-csv"]').trigger('click')
    await flushPromises()

    expect(spatialApi.getRoomInventory).toHaveBeenLastCalledWith(1, 'available')
    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledTimes(1)
    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledWith(['EQ-102'])
    await vi.waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:inventory-csv'))
    wrapper.unmount()
  })

  it('空清单禁用导出且不请求下载', async () => {
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValueOnce({ ...inventory, assets: [] })
    const wrapper = mountInventory()
    await flushPromises()

    const button = wrapper.get('[data-testid="export-asset-inventory-csv"]')
    expect((button.element as HTMLButtonElement).disabled).toBe(true)
    await button.trigger('click')
    expect(spatialApi.downloadAssetInventoryCsv).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('加载房间清单时禁用导出', () => {
    vi.mocked(spatialApi.getRoomInventory).mockReturnValueOnce(new Promise(() => {}))
    const wrapper = mountInventory()

    expect((wrapper.get('[data-testid="export-asset-inventory-csv"]').element as HTMLButtonElement).disabled).toBe(true)
    expect(spatialApi.downloadAssetInventoryCsv).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('导出期间禁用重复请求，结束后恢复按钮', async () => {
    let finishExport!: (value: typeof csvDownload) => void
    vi.mocked(spatialApi.downloadAssetInventoryCsv).mockReturnValueOnce(new Promise((resolve) => {
      finishExport = resolve
    }))
    const wrapper = mountInventory()
    await flushPromises()

    const button = wrapper.get('[data-testid="export-asset-inventory-csv"]')
    await button.trigger('click')
    expect((button.element as HTMLButtonElement).disabled).toBe(true)
    expect(button.text()).toBe('正在导出清单…')
    await button.trigger('click')
    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledTimes(1)

    finishExport(csvDownload)
    await flushPromises()
    expect((button.element as HTMLButtonElement).disabled).toBe(false)
    await vi.waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:inventory-csv'))
    wrapper.unmount()
  })

  it('下载失败显示错误并允许重试，不生成下载链接', async () => {
    vi.mocked(spatialApi.downloadAssetInventoryCsv).mockRejectedValueOnce(new Error('清单导出失败'))
    const wrapper = mountInventory()
    await flushPromises()

    const button = wrapper.get('[data-testid="export-asset-inventory-csv"]')
    await button.trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe('清单导出失败')
    expect((button.element as HTMLButtonElement).disabled).toBe(false)
    expect(URL.createObjectURL).not.toHaveBeenCalled()

    await button.trigger('click')
    await flushPromises()

    expect(spatialApi.downloadAssetInventoryCsv).toHaveBeenCalledTimes(2)
    expect(URL.createObjectURL).toHaveBeenCalledWith(csvDownload.blob)
    await vi.waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:inventory-csv'))
    wrapper.unmount()
  })

  it('离线演示不展示服务端导出入口', () => {
    const wrapper = mountInventory(false)

    expect(wrapper.find('[data-testid="export-asset-inventory-csv"]').exists()).toBe(false)
    expect(spatialApi.downloadAssetInventoryCsv).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
