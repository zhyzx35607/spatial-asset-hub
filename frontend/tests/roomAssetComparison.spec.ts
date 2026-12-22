import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import { spatialApi } from '../src/services/api'
import type { RoomInventoryAsset, RoomInventoryView } from '../src/types/roomAssets'
import type { Room } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getRoomInventory: vi.fn(),
    moveAssets: vi.fn(),
    downloadAssetHandoffPack: vi.fn(),
  },
}))

const rooms: Room[] = [1, 2].map((id) => ({
  id, floor_id: 1, building_id: 1, campus_id: 1, room_code: `A10${id}`, room_name: `实验室 ${id}`,
  room_type: '实验室', layer_name: '', gross_area_sqm: 30, usable_area_sqm: 28, ownership_type: 'self_owned',
  certificate_no: '', status: 'occupied', department_id: null, department_name: null, workstation_capacity: 8,
  asset_original_value: 0, accumulated_depreciation: 0, net_book_value: 0, polygon_json: [], svg_path: '',
  centroid_x: 0, centroid_y: 0, version: 1,
}))

function asset(assetId: string, filename: string | null): RoomInventoryAsset {
  return {
    asset_id: assetId, name: `设备 ${assetId}`, asset_type: '测量设备', serial_number: null,
    condition_status: 'normal', tags: [], availability: 'available', due_status: 'none', borrower: null,
    current_holder: null, checkout_due_date: null, repair_record_count: 0, latest_repair_date: null,
    maintenance_status: null, maintenance_due_date: null, maintenance_order_id: null,
    assigned_room_id: 1, assigned_room_code: 'A101', assigned_room_name: '实验室 1', asset_url: `/assets/${assetId}`,
    model_preview: filename ? {
      filename, format: filename.split('.').pop()!.toUpperCase(), thumbnail_url: null, preview_url: null,
      download_url: `/models/${filename}`, triangle_count: 1,
    } : null,
  }
}

const inventory: RoomInventoryView = {
  room: {
    id: 1, room_code: 'A101', room_name: '实验室 1', room_type: '实验室', usable_area_sqm: 28,
    building_code: 'A', building_name: '研发楼', floor_label: '一层',
  },
  counts: { total: 5, available: 5, checked_out: 0, overdue: 0, upcoming: 0, maintenance: 0, unavailable: 0 },
  status: 'all',
  assets: [
    asset('EQ-1', 'first.OBJ'),
    asset('EQ-2', 'second.stl'),
    asset('EQ-3', 'third.obj'),
    asset('EQ-4', 'unsupported.glb'),
    asset('EQ-5', null),
  ],
}

function mountInventory() {
  return mount(RoomAssetInventoryPage, {
    props: { live: true, rooms, floors: [], currentRole: 'requester', currentActor: 'requester.lin' },
  })
}

async function openComparison(wrapper: ReturnType<typeof mountInventory>) {
  await wrapper.get('[data-testid="model-comparison-select-EQ-1"]').setValue(true)
  await wrapper.get('[data-testid="model-comparison-select-EQ-2"]').setValue(true)
  await wrapper.get('[data-testid="start-model-comparison"]').trigger('click')
  await flushPromises()
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory)
  vi.mocked(spatialApi.downloadAssetHandoffPack).mockResolvedValue({
    blob: new Blob(['zip'], { type: 'application/zip' }),
    filename: '空间资源交接包.zip',
    missingAssetIds: [],
    exportedCount: 1,
    missingFileCount: 0,
  })
  vi.stubGlobal('URL', {
    createObjectURL: vi.fn(() => 'blob:download'),
    revokeObjectURL: vi.fn(),
  })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const source = String(input).endsWith('.stl')
      ? 'solid model\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid model'
      : 'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3'
    return { ok: true, arrayBuffer: async () => new TextEncoder().encode(source).buffer } as Response
  }))
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('房间设备联动模型对比选择', () => {
  it('仅展示兼容模型，限制恰好两台且取消选择后释放名额', async () => {
    const wrapper = mountInventory()
    await flushPromises()

    const startButton = wrapper.get('[data-testid="start-model-comparison"]')
    const selectionStatus = wrapper.get('[data-testid="model-comparison-selection-status"]')
    const first = wrapper.get('[data-testid="model-comparison-select-EQ-1"]')
    const second = wrapper.get('[data-testid="model-comparison-select-EQ-2"]')
    const third = wrapper.get('[data-testid="model-comparison-select-EQ-3"]')
    expect(wrapper.findAll('.comparison-asset-options input')).toHaveLength(3)
    expect(wrapper.find('[data-testid="model-comparison-select-EQ-4"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="model-comparison-select-EQ-5"]').exists()).toBe(false)
    expect(selectionStatus.attributes('aria-live')).toBe('polite')
    expect(selectionStatus.attributes('role')).toBeUndefined()
    expect((startButton.element as HTMLButtonElement).disabled).toBe(true)

    await first.setValue(true)
    expect((startButton.element as HTMLButtonElement).disabled).toBe(true)
    await second.setValue(true)
    expect((startButton.element as HTMLButtonElement).disabled).toBe(false)
    expect((third.element as HTMLInputElement).disabled).toBe(true)
    expect((first.element as HTMLInputElement).disabled).toBe(false)
    expect(selectionStatus.text()).toContain('已选 2 台设备')

    await first.setValue(false)
    expect((third.element as HTMLInputElement).disabled).toBe(false)
    expect((startButton.element as HTMLButtonElement).disabled).toBe(true)
    await third.setValue(true)
    expect((startButton.element as HTMLButtonElement).disabled).toBe(false)
    await wrapper.get('.comparison-selection .refresh-button').trigger('click')
    expect(wrapper.findAll('.comparison-asset-options input:checked')).toHaveLength(0)
    expect((startButton.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.findAll('input[aria-label^="选择设备 "]:checked')).toHaveLength(0)
    wrapper.unmount()
  })

  it('申请人可以比较但没有搬迁入口，比较下载与交接包导出互不影响', async () => {
    const wrapper = mountInventory()
    await flushPromises()

    const batchSelection = wrapper.get('input[aria-label="选择设备 设备 EQ-4（EQ-4）"]')
    await batchSelection.setValue(true)
    await openComparison(wrapper)

    expect(wrapper.find('button.move-button').exists()).toBe(false)
    expect(wrapper.findAll('[data-testid="linked-model-comparison"] svg[role="img"]')).toHaveLength(2)
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(fetch).toHaveBeenNthCalledWith(1, '/models/first.OBJ')
    expect(fetch).toHaveBeenNthCalledWith(2, '/models/second.stl')
    expect(spatialApi.downloadAssetHandoffPack).not.toHaveBeenCalled()
    expect((batchSelection.element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.findAll('input[aria-label^="选择设备 "]:checked')).toHaveLength(1)

    await wrapper.get('[data-testid="close-model-comparison"]').trigger('click')
    expect(wrapper.find('[data-testid="linked-model-comparison"]').exists()).toBe(false)
    expect(wrapper.findAll('.comparison-asset-options input:checked')).toHaveLength(2)
    await wrapper.get('[data-testid="export-selected-handoff-pack"]').trigger('click')
    await flushPromises()

    expect(spatialApi.downloadAssetHandoffPack).toHaveBeenCalledTimes(1)
    expect(spatialApi.downloadAssetHandoffPack).toHaveBeenCalledWith(['EQ-4'])
    expect(wrapper.get('[role="status"]').text()).toBe(
      '交接资产包已下载（全部文件均已归档）：已归档文件 1 个，缺失文件 0 个。详情见 ZIP 内“清单.csv”。',
    )
    expect(wrapper.get('[data-testid="model-comparison-selection-status"]').text()).toContain('已选 2 台设备')
    expect(spatialApi.moveAssets).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['refresh', 'status', 'room', 'offline'] as const)('%s 后清空比较选择并关闭已打开的模型', async (change) => {
    const wrapper = mountInventory()
    await flushPromises()
    await openComparison(wrapper)
    expect(wrapper.find('[data-testid="linked-model-comparison"]').exists()).toBe(true)

    if (change === 'refresh') {
      await wrapper.get('.inventory-toolbar .toolbar-actions button.refresh-button:last-child').trigger('click')
    } else if (change === 'status') {
      await wrapper.get('.status-filters button:nth-child(2)').trigger('click')
    } else if (change === 'room') {
      await wrapper.get('select[aria-label="选择房间"]').setValue(2)
    } else {
      await wrapper.setProps({ live: false })
      await flushPromises()
      expect(wrapper.find('[data-testid="linked-model-comparison"]').exists()).toBe(false)
      await wrapper.setProps({ live: true })
    }
    await flushPromises()

    expect(wrapper.find('[data-testid="linked-model-comparison"]').exists()).toBe(false)
    expect(wrapper.findAll('.comparison-asset-options input:checked')).toHaveLength(0)
    expect((wrapper.get('[data-testid="start-model-comparison"]').element as HTMLButtonElement).disabled).toBe(true)
    expect(spatialApi.getRoomInventory).toHaveBeenLastCalledWith(change === 'room' ? 2 : 1, change === 'status' ? 'available' : 'all')
    wrapper.unmount()
  })
})
