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
    downloadAssetHandoffPack: vi.fn(),
    getAssetDuplicateReview: vi.fn(),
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
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('房间设备交接包与原文件上传', () => {
  it('只将选中的资产编号提交给交接包接口', async () => {
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors: [], currentRole: 'requester', currentActor: 'requester.lin' },
    })
    await flushPromises()

    await wrapper.get('input[aria-label="选择设备 电子天平（EQ-102）"]').setValue(true)
    await wrapper.get('[data-testid="export-selected-handoff-pack"]').trigger('click')
    await flushPromises()

    expect(spatialApi.downloadAssetHandoffPack).toHaveBeenCalledTimes(1)
    expect(spatialApi.downloadAssetHandoffPack).toHaveBeenCalledWith(['EQ-102'])
    expect(wrapper.get('[role="status"]').text()).toBe(
      '交接资产包已下载（全部文件均已归档）：已归档文件 1 个，缺失文件 0 个。详情见 ZIP 内“清单.csv”。',
    )
    expect(wrapper.get('button.download-link').text()).toBe('下载原文件')
    wrapper.unmount()
  })

  it('未选择资产时提示先选择设备且不调用接口', async () => {
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors: [], currentRole: 'requester', currentActor: 'requester.lin' },
    })
    await flushPromises()

    const exportButton = wrapper.get('[data-testid="export-selected-handoff-pack"]')
    expect((exportButton.element as HTMLButtonElement).disabled).toBe(false)
    await exportButton.trigger('click')
    expect(wrapper.get('[role="alert"]').text()).toContain('请先勾选至少一台设备')
    expect(spatialApi.downloadAssetHandoffPack).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('按需展示相同内容原文件并导出只读 CSV 核对表', async () => {
    vi.mocked(spatialApi.getAssetDuplicateReview).mockResolvedValue({
      groups: [{
        sha256: 'abc123def456',
        size_bytes: 2048,
        match_basis: 'sha256+size',
        files: [
          { asset_id: 'EQ-101', file_name: 'manual.pdf', path: '/assets/EQ-101/manual.pdf' },
          { asset_id: 'EQ-102', file_name: 'manual-copy.pdf', path: '/assets/EQ-102/manual-copy.pdf' },
        ],
      }],
    })
    const wrapper = mount(RoomAssetInventoryPage, {
      props: { live: true, rooms, floors: [], currentRole: 'requester', currentActor: 'requester.lin' },
    })
    await flushPromises()

    expect(spatialApi.getAssetDuplicateReview).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="toggle-duplicate-review"]').trigger('click')
    await flushPromises()

    expect(spatialApi.getAssetDuplicateReview).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-testid="duplicate-review-panel"]').text()).toContain('SHA-256 + 文件大小')
    expect(wrapper.get('[data-testid="duplicate-review-panel"]').text()).toContain('2,048 字节')
    expect(wrapper.get('[data-testid="duplicate-review-panel"]').text()).toContain('/assets/EQ-101/manual.pdf')
    expect(wrapper.get('[data-testid="duplicate-review-panel"]').text()).toContain('/assets/EQ-102/manual-copy.pdf')

    await wrapper.get('[data-testid="export-duplicate-review-csv"]').trigger('click')
    const csvBlob = vi.mocked(URL.createObjectURL).mock.calls[0][0] as Blob
    const csv = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(reader.error)
      reader.readAsText(csvBlob)
    })
    expect(csv).toContain('"重复组","匹配依据","SHA-256","文件大小（字节）","资产编号","文件名","原文件路径"')
    expect(csv).toContain('"重复组 1","SHA-256 + 文件大小","abc123def456","2048","EQ-101","manual.pdf","/assets/EQ-101/manual.pdf"')
    expect(csv).toContain('"重复组 1","SHA-256 + 文件大小","abc123def456","2048","EQ-102","manual-copy.pdf","/assets/EQ-102/manual-copy.pdf"')
    expect(spatialApi.moveAssets).not.toHaveBeenCalled()
    expect(spatialApi.uploadAssetOriginalFile).not.toHaveBeenCalled()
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
