import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AssetContactSheet from '../src/components/AssetContactSheet.vue'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import { spatialApi } from '../src/services/api'
import type { RoomInventoryAsset, RoomInventoryView } from '../src/types/roomAssets'
import type { Room } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: { getRoomInventory: vi.fn(), uploadAssetOriginalFile: vi.fn() },
}))

beforeEach(() => {
  vi.clearAllMocks()
})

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

function imageAsset(assetId: string, name: string, modelId?: number): RoomInventoryAsset {
  return {
    ...asset(assetId, name, modelId),
    image_preview: {
      filename: `${assetId}.png`,
      thumbnail_url: `/api/assets/${encodeURIComponent(assetId)}/original-file/thumbnail`,
    },
  }
}

function roomInventory(assets: RoomInventoryAsset[]): RoomInventoryView {
  return {
    room: {
      id: 1, room_code: 'A101', room_name: '设备间', room_type: 'workroom', usable_area_sqm: 24,
      building_code: 'A', building_name: '一号楼', floor_label: '一层',
    },
    counts: { total: assets.length, available: assets.length, checked_out: 0, overdue: 0, upcoming: 0, maintenance: 0, unavailable: 0 },
    status: 'all', assets,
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

describe('设备图片与模型联系表', () => {
  it('从清单选择图片和模型设备并让名称与各自预览对应', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    const assets = [asset('EQ-001', '工作站', 41), imageAsset('EQ-002', '相机'), asset('EQ-003', '未选择的显示器', 43)]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(roomInventory(assets))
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
      const thumbnailPath = selectedAsset.image_preview?.thumbnail_url || selectedAsset.model_preview?.thumbnail_url
      const thumbnailSrc = cards[index].get('img').attributes('src')
      if (selectedAsset.image_preview) {
        expect(thumbnailSrc).toMatch(new RegExp(`^https://api.example.test/spatial${thumbnailPath}\\?contact_sheet_version=\\d+$`))
      } else {
        expect(thumbnailSrc).toBe(`https://api.example.test/spatial${thumbnailPath}`)
      }
      expect(cards[index].get('img').attributes('alt')).toContain(selectedAsset.name)
      expect(cards[index].get('.asset-id').text()).toBe(selectedAsset.asset_id)
    }
    expect(sheet.text()).not.toContain('未选择的显示器')
    expect((sheet.get('[data-testid="download-asset-contact-sheet"]').element as HTMLButtonElement).disabled).toBe(false)

    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').setValue(false)
    expect(sheet.findAll('.contact-sheet-card').map((card) => card.get('strong').text())).toEqual(['相机'])
    wrapper.unmount()
  })

  it('表头批选仅包含图片、同步半选状态，并保留手选模型及其他操作的选择', async () => {
    const assets = [imageAsset('EQ-001', '相机'), asset('EQ-002', '工作站', 42), imageAsset('EQ-003', '扫描仪', 43)]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(roomInventory(assets))
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true, rooms: [
          { id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room,
          { id: 2, room_code: 'A102', room_name: '库房', floor_id: 1 } as Room,
        ],
        floors: [], currentRole: 'admin', currentActor: 'admin.lin',
      },
    })
    await flushPromises()
    const selectImages = wrapper.get('[data-testid="asset-contact-sheet-select-visible-images"]')
    const headerInput = selectImages.element as HTMLInputElement
    expect(headerInput.disabled).toBe(false)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)
    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-002"]').setValue(true)
    await wrapper.get('[aria-label="勾选 EQ-002 打印标签"]').setValue(true)
    await wrapper.get('[aria-label="选择设备 工作站（EQ-002）"]').setValue(true)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)

    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').setValue(true)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(true)
    await selectImages.setValue(true)
    expect(headerInput.checked).toBe(true)
    expect(headerInput.indeterminate).toBe(false)
    expect(wrapper.findAll('.contact-sheet-card .asset-id').map((element) => element.text())).toEqual(assets.map((selectedAsset) => selectedAsset.asset_id))

    await selectImages.setValue(false)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)
    expect(wrapper.findAll('.contact-sheet-card .asset-id').map((element) => element.text())).toEqual(['EQ-002'])
    for (const selectedAsset of assets) {
      const isModelOnly = selectedAsset.asset_id === 'EQ-002'
      expect((wrapper.get(`[data-testid="asset-contact-sheet-select-${selectedAsset.asset_id}"]`).element as HTMLInputElement).checked).toBe(isModelOnly)
      expect((wrapper.get(`[aria-label="勾选 ${selectedAsset.asset_id} 打印标签"]`).element as HTMLInputElement).checked).toBe(isModelOnly)
      expect((wrapper.get(`[aria-label="选择设备 ${selectedAsset.name}（${selectedAsset.asset_id}）"]`).element as HTMLInputElement).checked).toBe(isModelOnly)
    }
    expect((wrapper.get('[data-testid="print-room-asset-labels"]').element as HTMLButtonElement).disabled).toBe(false)
    expect((wrapper.get('[data-testid="export-selected-handoff-pack"]').element as HTMLButtonElement).disabled).toBe(false)
    expect((wrapper.get('button.move-button').element as HTMLButtonElement).disabled).toBe(false)
    wrapper.unmount()
  })

  it('标签筛选限制批选范围，取消保留隐藏图片，且无图片结果禁用批选', async () => {
    const assets = [
      { ...imageAsset('EQ-001', '相机'), tags: ['可见'] },
      { ...imageAsset('EQ-002', '扫描仪'), tags: ['隐藏'] },
      { ...asset('EQ-003', '工作站', 43), tags: ['可见'] },
      { ...asset('EQ-004', '无预览设备'), tags: ['无图'] },
    ]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(roomInventory(assets))
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true, rooms: [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room],
        floors: [], currentRole: 'requester', currentActor: 'requester.lin',
      },
    })
    await flushPromises()
    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-002"]').setValue(true)
    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-003"]').setValue(true)
    const tagInput = (tag: string) => wrapper.findAll('.tag-filter-option').find((option) => option.text() === tag)!.get('input')
    const selectImages = wrapper.get('[data-testid="asset-contact-sheet-select-visible-images"]')
    await tagInput('可见').setValue(true)
    expect((selectImages.element as HTMLInputElement).checked).toBe(false)
    expect((selectImages.element as HTMLInputElement).indeterminate).toBe(false)
    await selectImages.setValue(true)
    expect(wrapper.findAll('.contact-sheet-card .asset-id').map((element) => element.text())).toEqual(['EQ-001', 'EQ-003'])
    await selectImages.setValue(false)
    expect(wrapper.findAll('.contact-sheet-card .asset-id').map((element) => element.text())).toEqual(['EQ-003'])

    await tagInput('可见').setValue(false)
    expect(wrapper.findAll('.contact-sheet-card .asset-id').map((element) => element.text())).toEqual(['EQ-002', 'EQ-003'])
    expect((wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').element as HTMLInputElement).checked).toBe(false)
    expect((wrapper.get('[data-testid="asset-contact-sheet-select-EQ-002"]').element as HTMLInputElement).checked).toBe(true)
    expect((selectImages.element as HTMLInputElement).indeterminate).toBe(true)

    await tagInput('无图').setValue(true)
    expect((selectImages.element as HTMLInputElement).disabled).toBe(true)
    expect((selectImages.element as HTMLInputElement).checked).toBe(false)
    expect((selectImages.element as HTMLInputElement).indeterminate).toBe(false)
    expect((wrapper.get('[data-testid="download-asset-contact-sheet"]').element as HTMLButtonElement).disabled).toBe(true)
    await tagInput('无图').setValue(false)
    expect(wrapper.findAll('.contact-sheet-card .asset-id').map((element) => element.text())).toEqual(['EQ-002', 'EQ-003'])
    wrapper.unmount()
  })

  it('全选当前结果包含图片、模型和缺图设备，并同步全选与半选状态', async () => {
    const assets = [imageAsset('EQ-001', '相机'), asset('EQ-002', '工作站', 42), asset('EQ-003', '无预览设备')]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(roomInventory(assets))
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true, rooms: [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room],
        floors: [], currentRole: 'admin', currentActor: 'admin.lin',
      },
    })
    await flushPromises()
    const selectAssets = wrapper.get('[data-testid="asset-contact-sheet-select-visible-assets"]')
    const headerInput = selectAssets.element as HTMLInputElement
    expect(wrapper.text()).toContain('全选当前结果')
    expect(headerInput.disabled).toBe(false)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)
    await wrapper.get('[aria-label="勾选 EQ-002 打印标签"]').setValue(true)
    await wrapper.get('[aria-label="选择设备 工作站（EQ-002）"]').setValue(true)

    await selectAssets.setValue(true)
    expect(headerInput.checked).toBe(true)
    expect(headerInput.indeterminate).toBe(false)
    const cards = wrapper.findAll('.contact-sheet-card')
    expect(cards.map((card) => card.get('.asset-id').text())).toEqual(assets.map((selectedAsset) => selectedAsset.asset_id))
    expect(cards.map((card) => card.get('strong').text())).toEqual(assets.map((selectedAsset) => selectedAsset.name))
    expect(cards[0].get('img').attributes('src')).toContain('/api/assets/EQ-001/original-file/thumbnail')
    expect(cards[1].get('img').attributes('src')).toBe('/api/asset-models/42/thumbnail')
    expect(cards[2].find('img').exists()).toBe(false)
    expect(cards[2].get('.thumbnail-placeholder').text()).toBe('暂无预览图')
    expect((wrapper.get('[data-testid="asset-contact-sheet-select-visible-images"]').element as HTMLInputElement).checked).toBe(true)

    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-003"]').setValue(false)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(true)
    await selectAssets.setValue(true)
    expect(headerInput.checked).toBe(true)
    expect(headerInput.indeterminate).toBe(false)
    await selectAssets.setValue(false)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(0)
    expect((wrapper.get('[data-testid="download-asset-contact-sheet"]').element as HTMLButtonElement).disabled).toBe(true)
    for (const selectedAsset of assets) {
      expect((wrapper.get(`[data-testid="asset-contact-sheet-select-${selectedAsset.asset_id}"]`).element as HTMLInputElement).checked).toBe(false)
      expect((wrapper.get(`[aria-label="勾选 ${selectedAsset.asset_id} 打印标签"]`).element as HTMLInputElement).checked).toBe(selectedAsset.asset_id === 'EQ-002')
      expect((wrapper.get(`[aria-label="选择设备 ${selectedAsset.name}（${selectedAsset.asset_id}）"]`).element as HTMLInputElement).checked).toBe(selectedAsset.asset_id === 'EQ-002')
    }
    wrapper.unmount()
  })

  it('全选当前结果仅作用于标签筛选范围，取消保留隐藏选择且缺图结果仍可批选', async () => {
    const assets = [
      { ...imageAsset('EQ-001', '隐藏相机'), tags: ['隐藏'] },
      { ...imageAsset('EQ-002', '相机'), tags: ['可见'] },
      { ...asset('EQ-003', '工作站', 43), tags: ['可见'] },
      { ...asset('EQ-004', '无预览设备'), tags: ['可见', '无图'] },
      { ...asset('EQ-005', '未选择的显示器'), tags: ['隐藏'] },
    ]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(roomInventory(assets))
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true, rooms: [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room],
        floors: [], currentRole: 'requester', currentActor: 'requester.lin',
      },
    })
    await flushPromises()
    const tagInput = (tag: string) => wrapper.findAll('.tag-filter-option').find((option) => option.text() === tag)!.get('input')
    const selectedIds = () => wrapper.findAll('.contact-sheet-card .asset-id').map((element) => element.text())
    const selectAssets = wrapper.get('[data-testid="asset-contact-sheet-select-visible-assets"]')
    const headerInput = selectAssets.element as HTMLInputElement
    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').setValue(true)
    await tagInput('可见').setValue(true)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)
    await selectAssets.setValue(true)
    expect(headerInput.checked).toBe(true)
    expect(headerInput.indeterminate).toBe(false)
    expect(selectedIds()).toEqual(['EQ-002', 'EQ-003', 'EQ-004'])
    await selectAssets.setValue(false)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)
    expect(selectedIds()).toEqual([])

    await tagInput('可见').setValue(false)
    expect(selectedIds()).toEqual(['EQ-001'])
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(true)
    expect((wrapper.get('[data-testid="asset-contact-sheet-select-EQ-005"]').element as HTMLInputElement).checked).toBe(false)
    await tagInput('无图').setValue(true)
    expect(headerInput.disabled).toBe(false)
    expect(headerInput.checked).toBe(false)
    expect(headerInput.indeterminate).toBe(false)
    expect((wrapper.get('[data-testid="asset-contact-sheet-select-visible-images"]').element as HTMLInputElement).disabled).toBe(true)
    await selectAssets.setValue(true)
    expect(selectedIds()).toEqual(['EQ-004'])
    expect(wrapper.get('.contact-sheet-card .thumbnail-placeholder').text()).toBe('暂无预览图')
    expect((wrapper.get('[data-testid="download-asset-contact-sheet"]').element as HTMLButtonElement).disabled).toBe(false)
    await selectAssets.setValue(false)
    expect(selectedIds()).toEqual([])
    await tagInput('无图').setValue(false)
    expect(selectedIds()).toEqual(['EQ-001'])
    wrapper.unmount()
  })

  it('切换房间或设备状态后不会沿用此前批选的设备', async () => {
    const inventory = roomInventory([imageAsset('EQ-001', '相机'), asset('EQ-002', '无预览设备')])
    const nextRoomInventory = {
      ...inventory,
      room: { ...inventory.room, id: 2, room_code: 'A102', room_name: '库房' },
      assets: inventory.assets.map((selectedAsset) => ({
        ...selectedAsset, assigned_room_id: 2, assigned_room_code: 'A102', assigned_room_name: '库房',
      })),
    }
    vi.mocked(spatialApi.getRoomInventory)
      .mockResolvedValueOnce(inventory)
      .mockResolvedValueOnce(nextRoomInventory)
      .mockResolvedValueOnce({ ...nextRoomInventory, status: 'available' })
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true, rooms: [
          { id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room,
          { id: 2, room_code: 'A102', room_name: '库房', floor_id: 1 } as Room,
        ],
        floors: [], currentRole: 'admin', currentActor: 'admin.lin',
      },
    })
    await flushPromises()
    const selectAssets = () => wrapper.get('[data-testid="asset-contact-sheet-select-visible-assets"]')
    await selectAssets().setValue(true)
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(2)
    await wrapper.get('select[aria-label="选择房间"]').setValue('2')
    await flushPromises()
    expect(spatialApi.getRoomInventory).toHaveBeenLastCalledWith(2, 'all')
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(0)
    expect((selectAssets().element as HTMLInputElement).checked).toBe(false)
    expect((selectAssets().element as HTMLInputElement).indeterminate).toBe(false)

    await selectAssets().setValue(true)
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(2)
    await wrapper.findAll('.status-filters button').find((button) => button.text() === '未借出')!.trigger('click')
    await flushPromises()
    expect(spatialApi.getRoomInventory).toHaveBeenLastCalledWith(2, 'available')
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(0)
    expect((selectAssets().element as HTMLInputElement).checked).toBe(false)
    expect((selectAssets().element as HTMLInputElement).indeterminate).toBe(false)
    wrapper.unmount()
  })

  it('缩略图和名称使用原生详情链接，并编码缺失详情地址的资产编号', () => {
    const assets = [
      { ...asset('EQ-001', '工作站', 41), asset_url: '/assets/catalog-entry?view=details&source=sheet' },
      { ...imageAsset('图像/相机 2#&', '相机图片'), asset_url: '' },
    ]
    const wrapper = mount(AssetContactSheet, { props: { assets } })
    const links = wrapper.findAll('.contact-sheet-link')

    expect(links.map((link) => link.attributes('href'))).toEqual([
      assets[0].asset_url,
      `/assets/${encodeURIComponent(assets[1].asset_id)}`,
    ])
    for (const [index, link] of links.entries()) {
      expect(link.element.tagName).toBe('A')
      expect(link.attributes('target')).toBe('_blank')
      expect(link.attributes('rel')).toBe('noopener')
      expect(link.attributes('aria-label')).toContain(assets[index].asset_id)
      expect(link.get('strong').text()).toBe(assets[index].name)
      expect(link.get('img').attributes('alt')).toContain(assets[index].name)
    }
    wrapper.unmount()
  })

  it('优先图片原文件预览，替换失败图片后可恢复，并保留模型回退', async () => {
    const selectedAsset = imageAsset('EQ-001', '相机', 41)
    const wrapper = mount(AssetContactSheet, { props: { assets: [selectedAsset] } })
    const originalSrc = wrapper.get('img').attributes('src')
    expect(originalSrc).toMatch(/^\/api\/assets\/EQ-001\/original-file\/thumbnail\?contact_sheet_version=\d+$/)
    await wrapper.get('img').trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)

    const replacement = {
      ...selectedAsset,
      image_preview: { ...selectedAsset.image_preview!, filename: 'replacement.png' },
    }
    await wrapper.setProps({ assets: [replacement] })
    const replacementSrc = wrapper.get('img').attributes('src')
    expect(replacementSrc).not.toBe(originalSrc)
    expect(replacementSrc).toMatch(/^\/api\/assets\/EQ-001\/original-file\/thumbnail\?contact_sheet_version=\d+$/)

    await wrapper.get('img').trigger('error')
    await wrapper.setProps({ assets: [{ ...replacement }] })
    expect(wrapper.get('img').attributes('src')).not.toBe(replacementSrc)

    await wrapper.setProps({ assets: [{ ...replacement, image_preview: { ...replacement.image_preview, thumbnail_url: `${replacement.image_preview.thumbnail_url}?size=small` } }] })
    expect(wrapper.get('img').attributes('src')).toMatch(/\?size=small&contact_sheet_version=\d+$/)

    await wrapper.setProps({ assets: [{ ...replacement, image_preview: null }] })
    expect(wrapper.get('img').attributes('src')).toBe(selectedAsset.model_preview?.thumbnail_url)
    wrapper.unmount()
  })

  it('上传替换图片后自动刷新清单并保留联系表勾选与标签筛选', async () => {
    const original = { ...imageAsset('EQ-001', '相机图片'), tags: ['图片'] }
    const model = { ...asset('EQ-002', '工作站', 42), tags: ['模型'] }
    const replacement = {
      ...original,
      image_preview: { ...original.image_preview!, filename: 'replacement.png' },
    }
    vi.mocked(spatialApi.getRoomInventory)
      .mockResolvedValueOnce(roomInventory([original, model]))
      .mockResolvedValueOnce(roomInventory([replacement, model]))
    const file = new File(['replacement'], 'replacement.png', { type: 'image/png' })
    vi.mocked(spatialApi.uploadAssetOriginalFile).mockResolvedValue({
      asset_id: original.asset_id, file_name: file.name, size: file.size,
    })
    const wrapper = mount(RoomAssetInventoryPage, {
      props: {
        live: true, rooms: [{ id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room],
        floors: [], currentRole: 'admin', currentActor: 'admin.lin',
      },
    })
    await flushPromises()
    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').setValue(true)
    await wrapper.get('[data-testid="asset-contact-sheet-select-EQ-002"]').setValue(true)
    const imageTagInput = () => wrapper.findAll('.tag-filter-option').find((option) => option.text() === '图片')!.get('input')
    await imageTagInput().setValue(true)
    const originalSrc = wrapper.get('.contact-sheet-card img').attributes('src')
    await wrapper.get('.contact-sheet-card img').trigger('error')

    const uploadInput = wrapper.get('input[aria-label="上传或替换资产 EQ-001 的原文件"]')
    Object.defineProperty(uploadInput.element, 'files', { configurable: true, value: [file] })
    await uploadInput.trigger('change')
    await flushPromises()

    expect(spatialApi.uploadAssetOriginalFile).toHaveBeenCalledWith(original.asset_id, file)
    expect(spatialApi.getRoomInventory).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('原文件已上传：replacement.png')
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(1)
    const replacementSrc = wrapper.get('.contact-sheet-card img').attributes('src')
    expect(replacementSrc).not.toBe(originalSrc)
    expect(replacementSrc).toMatch(/^\/api\/assets\/EQ-001\/original-file\/thumbnail\?contact_sheet_version=\d+$/)
    expect((wrapper.get('[data-testid="asset-contact-sheet-select-EQ-001"]').element as HTMLInputElement).checked).toBe(true)

    await imageTagInput().setValue(false)
    expect(wrapper.findAll('.contact-sheet-card').map((card) => card.get('strong').text())).toEqual([original.name, model.name])
    wrapper.unmount()
  })

  it('空选择禁用下载，缺失或加载失败的缩略图保留名称和占位提示', async () => {
    const wrapper = mount(AssetContactSheet, { props: { assets: [] } })
    expect((wrapper.get('button').element as HTMLButtonElement).disabled).toBe(true)
    const htmlButton = wrapper.get('[data-testid="download-asset-html-catalog"]')
    expect(htmlButton.text()).toBe('下载离线 HTML 目录')
    expect((htmlButton.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.findAll('.contact-sheet-card')).toHaveLength(0)

    await wrapper.setProps({ assets: [asset('EQ-001', '没有模型'), asset('EQ-002', '加载失败', 42)] })
    expect((htmlButton.element as HTMLButtonElement).disabled).toBe(false)
    await wrapper.get('img').trigger('error')

    const cards = wrapper.findAll('.contact-sheet-card')
    expect(cards.map((card) => card.get('strong').text())).toEqual(['没有模型', '加载失败'])
    expect(cards.map((card) => card.get('.thumbnail-placeholder').text())).toEqual(['暂无预览图', '暂无预览图'])
    expect(wrapper.findAll('img')).toHaveLength(0)
    wrapper.unmount()
  })

  it('下载 SVG 将图片和模型缩略图内嵌，并附带绝对详情链接', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const assets = [
      { ...imageAsset('EQ-001', '相机 & 镜头 <A>', 41), asset_url: '/assets/EQ-001?view=details&source=sheet' },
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

    expect(fetchThumbnail.mock.calls).toEqual([
      [expect.stringMatching(/^https:\/\/api\.example\.test\/spatial\/api\/assets\/EQ-001\/original-file\/thumbnail\?contact_sheet_version=\d+$/), { cache: 'no-store' }],
      ['https://api.example.test/spatial/api/asset-models/42/thumbnail', { cache: 'no-store' }],
    ])
    expect(createObjectUrl).toHaveBeenCalledTimes(1)
    const downloadedBlob = createObjectUrl.mock.calls[0][0]
    expect(downloadedBlob.type).toBe('image/svg+xml;charset=utf-8')
    const svg = new DOMParser().parseFromString(await readBlob(downloadedBlob), 'image/svg+xml')
    expect(svg.querySelector('parsererror')).toBeNull()
    const cards = Array.from(svg.querySelectorAll('g'))
    expect(cards).toHaveLength(3)
    const detailLinks = Array.from(svg.querySelectorAll('a'))
    expect(detailLinks.map((link) => link.getAttribute('href'))).toEqual(assets.map((selectedAsset) => `${window.location.origin}${selectedAsset.asset_url}`))
    expect(detailLinks.every((link) => link.getAttribute('target') === '_blank' && link.getAttribute('rel') === 'noopener')).toBe(true)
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

  it('下载离线 HTML 目录内嵌图片与模型缩略图、转义元数据并按名称搜索', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const camera = imageAsset('EQ-001', '相机 & LENS <A> "甲" \'乙\' </script><script>未转义</script>', 41)
    const assets: RoomInventoryAsset[] = [
      {
        ...camera,
        asset_type: '设备 <精密>', serial_number: 'SN-"001" & <new>',
        condition_status: 'observing', availability: 'checked_out', due_status: 'overdue', maintenance_status: 'in_progress',
        assigned_room_name: '设备间 <东> "A"', assigned_room_code: 'A101 & B', tags: ['需校准 & 检查', '唯有元数据'],
        model_preview: { ...camera.model_preview!, triangle_count: 0, dimensions: [0, 2, 3], unit_label: 'm' },
      },
      asset('EQ-002', '工作站 Desktop', 42),
      { ...asset('EQ-003', '没有预览的设备'), asset_type: '', assigned_room_code: null, assigned_room_name: null },
      asset('EQ-004', '预览读取失败', 44),
    ]
    const fetchThumbnail = vi.fn()
      .mockResolvedValueOnce({ ok: true, blob: async () => ({ type: 'image/png', arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer }) })
      .mockResolvedValueOnce({ ok: true, blob: async () => ({ type: 'image/jpeg', arrayBuffer: async () => new Uint8Array([4, 5, 6]).buffer }) })
      .mockResolvedValueOnce({ ok: false })
    vi.stubGlobal('fetch', fetchThumbnail)
    const createObjectUrl = vi.fn((_blob: Blob) => 'blob:asset-html-catalog')
    const revokeObjectUrl = vi.fn()
    vi.stubGlobal('URL', { createObjectURL: createObjectUrl, revokeObjectURL: revokeObjectUrl })
    const downloads: Array<{ href: string; filename: string }> = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push({ href: this.href, filename: this.download })
    })
    const roomLabel = 'A101 <东> & "设备间"'
    const wrapper = mount(AssetContactSheet, { props: { assets, roomLabel } })

    await wrapper.get('[data-testid="download-asset-html-catalog"]').trigger('click')
    await flushPromises()

    expect(fetchThumbnail.mock.calls).toEqual([
      [expect.stringMatching(/^https:\/\/api\.example\.test\/spatial\/api\/assets\/EQ-001\/original-file\/thumbnail\?contact_sheet_version=\d+$/), { cache: 'no-store' }],
      ['https://api.example.test/spatial/api/asset-models/42/thumbnail', { cache: 'no-store' }],
      ['https://api.example.test/spatial/api/asset-models/44/thumbnail', { cache: 'no-store' }],
    ])
    expect(createObjectUrl).toHaveBeenCalledTimes(1)
    const downloadedBlob = createObjectUrl.mock.calls[0][0]
    expect(downloadedBlob.type).toBe('text/html;charset=utf-8')
    const html = await readBlob(downloadedBlob)
    const catalog = new DOMParser().parseFromString(html, 'text/html')
    expect(catalog.title).toBe('设备预览目录')
    expect(catalog.querySelector('header p')?.textContent).toBe(`${roomLabel} · 4 台设备`)
    const cards = Array.from(catalog.querySelectorAll<HTMLElement>('.asset-card'))
    expect(cards).toHaveLength(assets.length)
    expect(cards.map((card) => card.querySelector('h2')?.textContent)).toEqual(assets.map((selectedAsset) => selectedAsset.name))
    expect(cards.map((card) => card.dataset.search)).toEqual(assets.map((selectedAsset) => selectedAsset.name))
    expect(cards.map((card) => card.querySelector('img')?.getAttribute('src'))).toEqual([
      'data:image/png;base64,AQID', 'data:image/jpeg;base64,BAUG', undefined, undefined,
    ])
    expect(cards[0].querySelector('img')?.getAttribute('alt')).toBe(`${assets[0].name} 预览图`)
    expect(cards[2].querySelector('.missing-preview')?.textContent).toBe('暂无预览图')
    expect(cards[3].querySelector('.missing-preview')?.textContent).toBe('预览图无法读取，未嵌入')
    expect(Array.from(cards[0].querySelectorAll('dd')).map((field) => field.textContent)).toEqual([
      'EQ-001', '设备间 <东> "A" · A101 & B', '设备 <精密>', '观察使用 · 已逾期 · 维修中',
      '需校准 & 检查、唯有元数据', 'SN-"001" & <new>', 'EQ-001.obj · OBJ · 0 三角形 · 尺寸 0 × 2 × 3 m',
    ])
    expect(Array.from(cards[2].querySelectorAll('dd')).map((field) => field.textContent)).toEqual([
      'EQ-003', '未知', '未知', '正常使用 · 未借出', '无', '—', '—',
    ])
    expect(catalog.querySelectorAll('script')).toHaveLength(1)
    expect(catalog.querySelectorAll('script[src], link[rel="stylesheet"], img:not([src^="data:"])')).toHaveLength(0)
    expect(html.endsWith('</script></body></html>')).toBe(true)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(downloads).toEqual([{ href: 'blob:asset-html-catalog', filename: '设备预览目录.html' }])

    const searchInput = catalog.querySelector<HTMLInputElement>('#catalog-search')!
    const searchScript = catalog.querySelector('script')!
    expect(searchInput.type).toBe('search')
    new Function('document', searchScript.textContent || '')(catalog)
    const search = (query: string) => {
      searchInput.value = query
      searchInput.dispatchEvent(new Event('input'))
      return cards.filter((card) => !card.hidden).map((card) => card.querySelector('h2')?.textContent)
    }
    expect(search(' lens ')).toEqual([assets[0].name])
    expect(catalog.querySelector('#result-count')?.textContent).toBe('显示 1 台设备')
    expect(search('DESKTOP')).toEqual([assets[1].name])
    expect(search('EQ-001')).toEqual([])
    expect(search('唯有元数据')).toEqual([])
    expect(catalog.querySelector('#result-count')?.textContent).toBe('显示 0 台设备')
    expect(search('')).toEqual(assets.map((selectedAsset) => selectedAsset.name))
    expect(catalog.querySelector('#result-count')?.textContent).toBe('显示 4 台设备')
    await vi.advanceTimersByTimeAsync(1000)
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:asset-html-catalog')
    wrapper.unmount()
  })

  it.each(['网络请求拒绝', '响应不是图片'])('HTML 目录遇到%s仍导出条目及明确占位', async (failure) => {
    const fetchThumbnail = failure === '网络请求拒绝'
      ? vi.fn().mockRejectedValue(new Error('无法连接预览服务'))
      : vi.fn().mockResolvedValue({ ok: true, blob: async () => ({ type: 'text/html' }) })
    vi.stubGlobal('fetch', fetchThumbnail)
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const createObjectUrl = vi.fn((_blob: Blob) => 'blob:failed-preview-catalog')
    vi.stubGlobal('URL', { createObjectURL: createObjectUrl, revokeObjectURL: vi.fn() })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const wrapper = mount(AssetContactSheet, { props: { assets: [asset('EQ-001', '保留的设备', 41)] } })

    await wrapper.get('[data-testid="download-asset-html-catalog"]').trigger('click')
    await flushPromises()

    expect(createObjectUrl).toHaveBeenCalledTimes(1)
    const catalog = new DOMParser().parseFromString(await readBlob(createObjectUrl.mock.calls[0][0]), 'text/html')
    expect(catalog.querySelector('h2')?.textContent).toBe('保留的设备')
    expect(catalog.querySelector('.missing-preview')?.textContent).toBe('预览图无法读取，未嵌入')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect((wrapper.get('[data-testid="download-asset-html-catalog"]').element as HTMLButtonElement).disabled).toBe(false)
    await vi.advanceTimersByTimeAsync(1000)
    wrapper.unmount()
  })

  it.each(['download-asset-contact-sheet', 'download-asset-html-catalog'])('生成 %s 时禁用两种下载避免并发导出', async (downloadTestId) => {
    let completeFetch!: () => void
    vi.stubGlobal('fetch', vi.fn(() => new Promise((resolve) => {
      completeFetch = () => resolve({
        ok: true, blob: async () => ({ type: 'image/png', arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer }),
      })
    })))
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const createObjectUrl = vi.fn((_blob: Blob) => 'blob:pending-export')
    vi.stubGlobal('URL', { createObjectURL: createObjectUrl, revokeObjectURL: vi.fn() })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const wrapper = mount(AssetContactSheet, { props: { assets: [asset('EQ-001', '设备', 41)] } })

    await wrapper.get(`[data-testid="${downloadTestId}"]`).trigger('click')

    for (const button of wrapper.findAll('button')) {
      expect((button.element as HTMLButtonElement).disabled).toBe(true)
      await button.trigger('click')
    }
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(createObjectUrl).not.toHaveBeenCalled()
    completeFetch()
    await flushPromises()
    expect(createObjectUrl).toHaveBeenCalledTimes(1)
    expect(wrapper.findAll('button').every((button) => !(button.element as HTMLButtonElement).disabled)).toBe(true)
    await vi.advanceTimersByTimeAsync(1000)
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
