import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssetContactSheet from '../src/components/AssetContactSheet.vue'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import { spatialApi } from '../src/services/api'
import type { RoomInventoryAsset, RoomInventoryView } from '../src/types/roomAssets'
import type { Room } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: { getRoomInventory: vi.fn() },
}))

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.useRealTimers()
})

function asset(assetId: string, name: string, modelId?: number): RoomInventoryAsset {
  return {
    asset_id: assetId, name, asset_type: '设备', serial_number: null, condition_status: 'normal', tags: [],
    availability: 'available', due_status: 'none', borrower: null, current_holder: null,
    checkout_due_date: null, repair_record_count: 0, latest_repair_date: null,
    maintenance_status: null, maintenance_due_date: null, maintenance_order_id: null,
    assigned_room_id: 1, assigned_room_code: 'A101', assigned_room_name: '设备间', asset_url: `/assets/${assetId}`,
    model_preview: modelId ? {
      filename: `${assetId}.obj`, format: 'OBJ', thumbnail_url: `/api/asset-models/${modelId}/thumbnail`,
      preview_url: `/api/asset-models/${modelId}/preview`, download_url: `/api/asset-models/${modelId}/download`,
      triangle_count: 12,
    } : null,
  }
}

function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(reader.error)
    reader.readAsText(blob)
  })
}

describe('设备模型联系表', () => {
  it('从清单选择多个设备并让名称与各自模型预览对应', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    const assets = [asset('EQ-001', '工作站', 41), asset('EQ-002', '相机', 42), asset('EQ-003', '未选择的显示器', 43)]
    const inventory: RoomInventoryView = {
      room: {
        id: 1, room_code: 'A101', room_name: '设备间', room_type: 'workroom', usable_area_sqm: 24,
        building_code: 'A', building_name: '一号楼', floor_label: '一层',
      },
      counts: { total: 3, available: 3, checked_out: 0, overdue: 0, upcoming: 0, maintenance: 0, unavailable: 0 },
      status: 'all', assets,
    }
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory)
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true, rooms: [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room],
        floors: [], currentRole: 'admin', currentActor: 'admin.lin',
      },
    })
    await flushPromises()
    const sheet = wrapper.get('[data-testid="asset-contact-sheet"]')
    expect((sheet.get('button').element as HTMLButtonElement).disabled).toBe(true)

    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').setValue(true)
    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-002"]').setValue(true)

    const cards = sheet.findAll('.contact-sheet-card')
    expect(cards).toHaveLength(2)
    for (const [index, selectedAsset] of assets.slice(0, 2).entries()) {
      expect(cards[index].get('strong').text()).toBe(selectedAsset.name)
      expect(cards[index].get('img').attributes('src')).toBe(`https://api.example.test/spatial${selectedAsset.model_preview?.thumbnail_url}`)
      expect(cards[index].get('img').attributes('alt')).toContain(selectedAsset.name)
      expect(cards[index].get('.asset-id').text()).toBe(selectedAsset.asset_id)
    }
    expect(sheet.text()).not.toContain('未选择的显示器')
    expect((sheet.get('[data-testid="download-asset-contact-sheet"]').element as HTMLButtonElement).disabled).toBe(false)

    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').setValue(false)
    expect(sheet.findAll('.contact-sheet-card').map((card) => card.get('strong').text())).toEqual(['相机'])
    wrapper.unmount()
  })

  it('空选择禁用下载，缺失或加载失败的缩略图保留名称和占位提示', async () => {
    const wrapper = mount(AssetContactSheet, { props: { assets: [] } })
    expect((wrapper.get('button').element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(0)

    await wrapper.setProps({ assets: [asset('EQ-001', '没有模型'), asset('EQ-002', '加载失败', 42)] })
    await wrapper.get('img').trigger('error')

    const cards = wrapper.findAll('.contact-sheet-card')
    expect(cards.map((card) => card.get('strong').text())).toEqual(['没有模型', '加载失败'])
    expect(cards.map((card) => card.get('.thumbnail-placeholder').text())).toEqual(['暂无预览图', '暂无预览图'])
    expect(wrapper.findAll('img')).toHaveLength(0)
    wrapper.unmount()
  })

  it('下载 SVG 将所选设备名称与真实缩略图数据成对内嵌', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const assets = [
      asset('EQ-001', '相机 & 镜头 <A>', 41),
      asset('EQ-002', '工作站二号——用于三维空间设备资产管理与模型联合预览的超长名称完整显示回归测试', 42),
      asset('EQ-003', '没有预览的设备'),
    ]
    const fetchThumbnail = vi.fn()
      .mockResolvedValueOnce({ ok: true, blob: async () => ({ type: 'image/png', arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer }) })
      .mockResolvedValueOnce({ ok: true, blob: async () => ({ type: 'image/png', arrayBuffer: async () => new Uint8Array([4, 5, 6]).buffer }) })
    vi.stubGlobal('fetch', fetchThumbnail)
    const createObjectUrl = vi.fn((_blob: Blob) => 'blob:asset-contact-sheet')
    const revokeObjectUrl = vi.fn()
    vi.stubGlobal('URL', { createObjectURL: createObjectUrl, revokeObjectURL: revokeObjectUrl })
    const downloads: Array<{ href: string; filename: string }> = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push({ href: this.href, filename: this.download })
    })
    const wrapper = mount(AssetContactSheet, { props: { assets, roomLabel: 'A101 · 设备间' } })

    await wrapper.get('[data-testid="download-asset-contact-sheet"]').trigger('click')
    await flushPromises()

    expect(fetchThumbnail.mock.calls.map(([url]) => url)).toEqual([
      'https://api.example.test/spatial/api/asset-models/41/thumbnail',
      'https://api.example.test/spatial/api/asset-models/42/thumbnail',
    ])
    expect(createObjectUrl).toHaveBeenCalledTimes(1)
    const downloadedBlob = createObjectUrl.mock.calls[0][0]
    expect(downloadedBlob.type).toBe('image/svg+xml;charset=utf-8')
    const svg = new DOMParser().parseFromString(await readBlob(downloadedBlob), 'image/svg+xml')
    expect(svg.querySelector('parsererror')).toBeNull()
    const cards = Array.from(svg.querySelectorAll('g'))
    expect(cards).toHaveLength(3)
    expect(cards.map((card) => card.querySelector('title')?.textContent)).toEqual(assets.map((selectedAsset) => `${selectedAsset.name} · ${selectedAsset.asset_id}`))
    for (const [index, selectedAsset] of assets.entries()) {
      const visibleLabels = Array.from(cards[index].querySelectorAll('text')).map((label) => label.textContent)
      expect(visibleLabels).toContain(selectedAsset.name)
      expect(visibleLabels).toContain(selectedAsset.asset_id)
    }
    expect(cards.map((card) => card.querySelector('image')?.getAttribute('href'))).toEqual([
      'data:image/png;base64,AQID', 'data:image/png;base64,BAUG', undefined,
    ])
    expect(cards[2].textContent).toContain('暂无预览图')
    expect(svg.documentElement.textContent).toContain('A101 · 设备间')
    expect(downloads).toEqual([{ href: 'blob:asset-contact-sheet', filename: '设备联系表.svg' }])
    await vi.advanceTimersByTimeAsync(1000)
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:asset-contact-sheet')
    wrapper.unmount()
  })

  it('缩略图读取失败时显示错误而不下载不完整联系表', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false }))
    const createObjectUrl = vi.fn()
    vi.stubGlobal('URL', { createObjectURL: createObjectUrl })
    const wrapper = mount(AssetContactSheet, { props: { assets: [asset('EQ-001', '相机', 41)] } })

    await wrapper.get('[data-testid="download-asset-contact-sheet"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain('相机')
    expect(createObjectUrl).not.toHaveBeenCalled()
    expect((wrapper.get('button').element as HTMLButtonElement).disabled).toBe(false)
    wrapper.unmount()
  })
})
