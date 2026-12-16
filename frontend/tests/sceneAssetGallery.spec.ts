import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RoomAssetInventoryPage from '../src/components/RoomAssetInventoryPage.vue'
import SceneAssetGallery from '../src/components/SceneAssetGallery.vue'
import { spatialApi } from '../src/services/api'
import type { RoomAssetStatus, RoomInventoryAsset, RoomInventoryView } from '../src/types/roomAssets'
import type { Room } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getRoomInventory: vi.fn(),
    downloadAssetOriginalFile: vi.fn(),
    downloadAssetOriginalFilesBatch: vi.fn(),
  },
}))

enableAutoUnmount(afterEach)

const rooms = [
  { id: 1, room_code: 'A101', room_name: '设备间', floor_id: 1 } as Room,
  { id: 2, room_code: 'A102', room_name: '检测间', floor_id: 1 } as Room,
]

function asset(assetId: string, name: string, modelId?: number): RoomInventoryAsset {
  return {
    asset_id: assetId, name, asset_type: '测量设备', serial_number: `SN-${assetId}`, tags: [],
    condition_status: 'normal', availability: 'available', due_status: 'none',
    borrower: null, current_holder: null, checkout_due_date: null,
    repair_record_count: 0, latest_repair_date: null, maintenance_status: null,
    maintenance_due_date: null, maintenance_order_id: null,
    assigned_room_id: 1, assigned_room_code: 'A101', assigned_room_name: '设备间',
    asset_url: `/assets/${assetId}`,
    model_preview: modelId ? {
      filename: `${assetId}.obj`, format: 'OBJ', triangle_count: 12,
      thumbnail_url: `/api/asset-models/${modelId}/thumbnail`,
      preview_url: `/api/asset-models/${modelId}/preview`,
      download_url: `/api/asset-models/${modelId}/download`,
    } : null,
  }
}

function inventory(assets: RoomInventoryAsset[], roomId = 1, status: RoomAssetStatus = 'all'): RoomInventoryView {
  const room = rooms.find((item) => item.id === roomId)!
  return {
    room: {
      id: room.id, room_code: room.room_code, room_name: room.room_name,
      room_type: '实验室', usable_area_sqm: 24,
      building_code: 'A', building_name: '一号楼', floor_label: '一层',
    },
    counts: {
      total: assets.length, available: assets.length, checked_out: 0,
      overdue: 0, upcoming: 0, maintenance: 0, unavailable: 0,
    },
    status,
    assets,
  }
}

function mountInventory() {
  return mount(RoomAssetInventoryPage, {
    props: { live: true, rooms, floors: [], currentRole: 'requester', currentActor: 'requester.lin' },
  })
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('URL', {
    createObjectURL: vi.fn(() => 'blob:scene-asset-original'),
    revokeObjectURL: vi.fn(),
  })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe('房间场景资产画廊', () => {
  it('按资产编号对应各自的模型缩略图、基本信息与详情，同时保留原设备表格', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    const assets = [asset('EQ-202', '热成像巡检仪', 42), asset('EQ-101', '研发工作站', 41)]
    assets[0].model_preview = {
      ...assets[0].model_preview!, dimensions: [2, 1, 0], unit_label: '模型单位（文件未声明物理单位）',
    }
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory(assets))
    const wrapper = mountInventory()
    await flushPromises()

    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    expect(gallery.findAll('[data-testid="scene-asset-card"]')).toHaveLength(2)
    for (const selectedAsset of assets) {
      const card = gallery.get(`[data-testid="scene-asset-card"][data-asset-id="${selectedAsset.asset_id}"]`)
      expect(card.text()).toContain(selectedAsset.name)
      expect(card.text()).toContain(selectedAsset.asset_id)
      expect(card.text()).toContain(selectedAsset.asset_type)
      expect(card.text()).toContain(selectedAsset.serial_number)
      expect(card.text()).toContain(selectedAsset.model_preview?.filename)
      expect(card.get('img').attributes('src')).toBe(`https://api.example.test/spatial${selectedAsset.model_preview?.thumbnail_url}`)
      expect(card.get('img').attributes('alt')).toContain(selectedAsset.name)
      expect(card.findAll('a').some((link) => link.attributes('href') === selectedAsset.asset_url)).toBe(true)
      const downloadLink = card.get(`[data-testid="scene-asset-download-${selectedAsset.asset_id}"]`)
      expect(downloadLink.element.tagName).toBe('A')
      expect(downloadLink.attributes('href')).toBe(`https://api.example.test/spatial${selectedAsset.model_preview?.download_url}`)
      expect(downloadLink.attributes('download')).toBe(selectedAsset.model_preview?.filename)
      expect(downloadLink.text()).toBe('下载原文件')
    }
    expect(gallery.get('[data-asset-id="EQ-202"]').text()).toContain('2 × 1 × 0 模型单位（文件未声明物理单位）')
    expect(gallery.get('[data-asset-id="EQ-101"]').text()).not.toContain('模型尺寸')

    const table = wrapper.get('table.asset-table')
    expect(table.findAll('tbody tr')).toHaveLength(2)
    expect(table.findAll('button.download-link').map((button) => button.text())).toEqual(['下载原文件', '下载原文件'])
    expect(wrapper.get('[data-testid="download-selected-original-files"]').text()).toBe('下载所选原文件')
    expect(spatialApi.getRoomInventory).toHaveBeenCalledWith(1, 'all')
  })

  it('模型没有缩略图、资产没有模型及图片加载失败时仍显示对应资产和清楚的占位提示', async () => {
    const unsupportedAsset = asset('EQ-PLY', '不可预览的点云', 44)
    unsupportedAsset.model_preview = {
      ...unsupportedAsset.model_preview!, filename: 'point-cloud.ply', format: 'PLY',
      thumbnail_url: null, preview_url: null,
    }
    const assets = [unsupportedAsset, asset('EQ-NONE', '尚未导入模型'), asset('EQ-BROKEN', '缩略图加载失败', 45)]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory(assets))
    const wrapper = mountInventory()
    await flushPromises()

    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    await gallery.get('[data-asset-id="EQ-BROKEN"] img').trigger('error')

    for (const selectedAsset of assets) {
      const card = gallery.get(`[data-testid="scene-asset-card"][data-asset-id="${selectedAsset.asset_id}"]`)
      expect(card.text()).toContain(selectedAsset.name)
      expect(card.text()).toContain(selectedAsset.asset_id)
      expect(card.text()).toMatch(/暂无预览|无预览图|未上传模型|暂不支持预览|预览图加载失败/)
      expect(card.find('img').exists()).toBe(false)
      const downloadControl = card.get(`[data-testid="scene-asset-download-${selectedAsset.asset_id}"]`)
      expect(downloadControl.text()).toBe('下载原文件')
      if (selectedAsset.model_preview) {
        expect(downloadControl.attributes('href')).toBe(selectedAsset.model_preview.download_url)
      } else {
        expect(downloadControl.element.tagName).toBe('BUTTON')
        expect(downloadControl.attributes('disabled')).toBeDefined()
      }
    }
    expect(gallery.findAll('[data-testid="scene-asset-card"]')).toHaveLength(3)
  })

  it('空房间保留画廊区域并明确提示没有资产，而不是显示其他房间或示例模型', async () => {
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory([]))
    const wrapper = mountInventory()
    await flushPromises()

    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    expect(gallery.findAll('[data-testid="scene-asset-card"]')).toHaveLength(0)
    expect(gallery.text()).toMatch(/暂无.*(?:资产|设备)|没有.*(?:资产|设备)/)
    expect(gallery.find('img').exists()).toBe(false)
    expect(gallery.get('[data-testid="scene-asset-no-downloadable-models"]').text()).toContain('没有可下载的关联模型')
    expect(gallery.get('[data-testid="scene-asset-download-selected-models"]').attributes('disabled')).toBeDefined()
  })

  it('标签筛选同时更新画廊和表格，清除筛选后恢复各自的预览', async () => {
    const assets = [asset('EQ-CAMERA', '检测相机', 42), asset('EQ-WORKSTATION', '设计工作站', 41)]
    assets[0].tags = ['检测']
    assets[1].tags = ['设计']
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory(assets))
    const wrapper = mountInventory()
    await flushPromises()

    const tagFilter = wrapper.findAll('.tag-filter-option').find((label) => label.text() === '设计')!.get('input')
    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    await gallery.get('[data-testid="scene-asset-select-model-EQ-CAMERA"]').setValue(true)
    expect(gallery.text()).toContain('已选 1 / 2 个可见关联模型')

    await tagFilter.setValue(true)
    expect(gallery.findAll('[data-testid="scene-asset-card"]').map((card) => card.attributes('data-asset-id'))).toEqual(['EQ-WORKSTATION'])
    expect(wrapper.get('table.asset-table').findAll('tbody tr')).toHaveLength(1)
    expect(gallery.text()).not.toContain('检测相机')
    expect(gallery.text()).toContain('已选 0 / 1 个可见关联模型')

    await tagFilter.setValue(false)
    expect(gallery.findAll('[data-testid="scene-asset-card"]').map((card) => card.attributes('data-asset-id'))).toEqual(['EQ-CAMERA', 'EQ-WORKSTATION'])
    expect(gallery.text()).toContain('已选 0 / 2 个可见关联模型')
    expect((gallery.get('[data-testid="scene-asset-select-model-EQ-CAMERA"]').element as HTMLInputElement).checked).toBe(false)
    expect(gallery.get('[data-asset-id="EQ-CAMERA"] img').attributes('src')).toBe('/api/asset-models/42/thumbnail')
    expect(wrapper.get('table.asset-table').findAll('tbody tr')).toHaveLength(2)
    expect(spatialApi.getRoomInventory).toHaveBeenCalledTimes(1)
  })

  it.each(['status', 'room'] as const)('%s 切换后清空旧画廊，响应完成后只显示新结果', async (change) => {
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValueOnce(inventory([asset('EQ-OLD', '旧场景资产', 41)]))
    const wrapper = mountInventory()
    await flushPromises()
    expect(wrapper.get('[data-testid="scene-asset-gallery"]').text()).toContain('旧场景资产')

    const nextRoomId = change === 'room' ? 2 : 1
    const nextStatus = change === 'status' ? 'available' : 'all'
    const nextAsset = { ...asset('EQ-NEW', '新场景资产', 42), assigned_room_id: nextRoomId }
    const nextInventory = inventory([nextAsset], nextRoomId, nextStatus)
    let finishLoading = () => {}
    vi.mocked(spatialApi.getRoomInventory).mockReturnValueOnce(new Promise((resolve) => {
      finishLoading = () => resolve(nextInventory)
    }))

    if (change === 'room') {
      await wrapper.get('select[aria-label="选择房间"]').setValue(2)
    } else {
      await wrapper.get('.status-filters button:nth-child(2)').trigger('click')
    }
    expect(wrapper.find('[data-testid="scene-asset-card"][data-asset-id="EQ-OLD"]').exists()).toBe(false)
    expect(spatialApi.getRoomInventory).toHaveBeenLastCalledWith(nextRoomId, nextStatus)

    finishLoading()
    await flushPromises()
    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    expect(gallery.findAll('[data-testid="scene-asset-card"]').map((card) => card.attributes('data-asset-id'))).toEqual(['EQ-NEW'])
    expect(gallery.text()).not.toContain('旧场景资产')
    expect(gallery.get('img').attributes('src')).toBe('/api/asset-models/42/thumbnail')
  })

  it('切换房间加载失败时显示错误，不恢复旧房间或示例资产', async () => {
    vi.mocked(spatialApi.getRoomInventory)
      .mockResolvedValueOnce(inventory([asset('EQ-OLD', '旧房间资产', 41)]))
      .mockRejectedValueOnce(new Error('新房间加载失败'))
    const wrapper = mountInventory()
    await flushPromises()

    await wrapper.get('select[aria-label="选择房间"]').setValue(2)
    await flushPromises()

    expect(wrapper.text()).toContain('新房间加载失败')
    expect(wrapper.text()).not.toContain('旧房间资产')
    expect(wrapper.find('[data-testid="scene-asset-card"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="scene-asset-gallery"]').exists()).toBe(false)
    expect(spatialApi.getRoomInventory).toHaveBeenLastCalledWith(2, 'all')
  })

  it('画廊下载对应模型文件，不调用独立的资产原文件接口，且无预览模型也可下载', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    const unsupportedAsset = asset('EQ-PLY', '点云模型', 44)
    unsupportedAsset.model_preview = {
      ...unsupportedAsset.model_preview!, filename: 'point-cloud.ply', format: 'PLY',
      thumbnail_url: null, preview_url: null,
    }
    const assets = [asset('EQ-OBJ', '三角模型', 41), unsupportedAsset]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory(assets))
    const wrapper = mountInventory()
    await flushPromises()

    const requestedModels: Array<{ href: string | undefined; filename: string | undefined }> = []
    for (const selectedAsset of assets) {
      const downloadLink = wrapper.get(`[data-testid="scene-asset-download-${selectedAsset.asset_id}"]`)
      downloadLink.element.addEventListener('click', (event) => {
        event.preventDefault()
        requestedModels.push({ href: downloadLink.attributes('href'), filename: downloadLink.attributes('download') })
      })
      await downloadLink.trigger('click')
    }

    expect(requestedModels).toEqual([
      { href: 'https://api.example.test/spatial/api/asset-models/41/download', filename: 'EQ-OBJ.obj' },
      { href: 'https://api.example.test/spatial/api/asset-models/44/download', filename: 'point-cloud.ply' },
    ])
    expect(spatialApi.downloadAssetOriginalFile).not.toHaveBeenCalled()
    expect(spatialApi.downloadAssetOriginalFilesBatch).not.toHaveBeenCalled()
    expect(URL.createObjectURL).not.toHaveBeenCalled()
    expect(wrapper.get('[data-testid="scene-asset-card"][data-asset-id="EQ-PLY"]').find('img').exists()).toBe(false)
  })

  it('批量下载只提交所选关联模型，并使用服务端 ZIP 文件名保存响应 Blob', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    const assets = [
      asset('EQ-OBJ', '三角模型', 41),
      asset('EQ-STL', '立体模型', 42),
      asset('EQ-MANUAL', '仅有说明书的设备'),
    ]
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory(assets))
    const archive = new Blob(['zip archive'], { type: 'application/zip' })
    const response = {
      ok: true,
      headers: new Headers({ 'Content-Disposition': "attachment; filename*=UTF-8''Room%20Models.zip" }),
      blob: vi.fn().mockResolvedValue(archive),
    } as unknown as Response
    const fetchMock = vi.fn().mockResolvedValue(response)
    vi.stubGlobal('fetch', fetchMock)
    const savedFiles: Array<{ href: string; filename: string }> = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      savedFiles.push({ href: this.href, filename: this.download })
    })

    const wrapper = mountInventory()
    await flushPromises()
    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')

    expect(gallery.findAll('input[type="checkbox"]')).toHaveLength(2)
    expect(gallery.text()).toContain('请选择要下载的模型')
    expect(gallery.get('[data-testid="scene-asset-download-selected-models"]').attributes('disabled')).toBeDefined()
    await gallery.get('[data-testid="scene-asset-select-model-EQ-STL"]').setValue(true)
    expect(gallery.text()).toContain('已选 1 / 2 个可见关联模型')

    await gallery.get('[data-testid="scene-asset-download-selected-models"]').trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledWith('https://api.example.test/spatial/api/rooms/1/model-files/batch-download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_ids: ['EQ-STL'] }),
    })
    expect(response.blob).toHaveBeenCalledTimes(1)
    expect(URL.createObjectURL).toHaveBeenCalledWith(archive)
    expect(savedFiles).toEqual([{ href: 'blob:scene-asset-original', filename: 'Room Models.zip' }])
    expect(gallery.get('[role="status"]').text()).toContain('Room Models.zip')
    expect(spatialApi.downloadAssetOriginalFile).not.toHaveBeenCalled()
    expect(spatialApi.downloadAssetOriginalFilesBatch).not.toHaveBeenCalled()
  })

  it('没有关联模型时显示提示并禁用模型 ZIP 下载', async () => {
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory([asset('EQ-MANUAL', '仅有说明书的设备')]))
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountInventory()
    await flushPromises()

    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    expect(gallery.get('[data-testid="scene-asset-no-downloadable-models"]').text()).toContain('没有可下载的关联模型')
    expect(gallery.findAll('input[type="checkbox"]')).toHaveLength(0)
    expect(gallery.get('[data-testid="scene-asset-download-selected-models"]').attributes('disabled')).toBeDefined()
    await gallery.get('[data-testid="scene-asset-download-selected-models"]').trigger('click')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('保留批量下载接口返回的中文错误详情', async () => {
    const apiMessage = '所选模型不属于当前房间，无法打包下载。'
    const response = {
      ok: false,
      status: 409,
      json: vi.fn().mockResolvedValue({ detail: apiMessage }),
    } as unknown as Response
    const fetchMock = vi.fn().mockResolvedValue(response)
    vi.stubGlobal('fetch', fetchMock)
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory([asset('EQ-OBJ', '房间模型', 41)]))

    const wrapper = mountInventory()
    await flushPromises()
    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    await gallery.get('[data-testid="scene-asset-select-model-EQ-OBJ"]').setValue(true)
    await gallery.get('[data-testid="scene-asset-download-selected-models"]').trigger('click')
    await flushPromises()

    expect(gallery.get('[data-testid="scene-asset-batch-download-error"]').text()).toBe(apiMessage)
  })

  it('忽略旧场景的批量下载错误，且新场景不继承旧选择或反馈', async () => {
    let rejectRequest!: (reason?: unknown) => void
    const fetchMock = vi.fn(() => new Promise<Response>((_resolve, reject) => {
      rejectRequest = reject
    }))
    vi.stubGlobal('fetch', fetchMock)

    const oldAsset = asset('EQ-OLD', '旧房间模型', 41)
    const nextAsset = { ...asset('EQ-NEW', '新房间模型', 42), assigned_room_id: 2 }
    const wrapper = mount(SceneAssetGallery, {
      props: {
        assets: [oldAsset], roomLabel: 'A101 · 设备间', roomId: 1,
        emptyMessage: '当前房间场景暂无关联资产。',
      },
    })
    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    await gallery.get('[data-testid="scene-asset-select-model-EQ-OLD"]').setValue(true)
    await gallery.get('[data-testid="scene-asset-download-selected-models"]').trigger('click')
    expect(fetchMock).toHaveBeenCalledWith('/api/rooms/1/model-files/batch-download', expect.objectContaining({
      body: JSON.stringify({ asset_ids: ['EQ-OLD'] }),
    }))

    await wrapper.setProps({ assets: [nextAsset], roomLabel: 'A102 · 检测间', roomId: 2 })
    rejectRequest(new Error('旧房间模型下载失败'))
    await flushPromises()

    expect(gallery.text()).toContain('请选择要下载的模型')
    expect(gallery.text()).not.toContain('旧房间模型')
    expect(gallery.text()).not.toContain('旧房间模型下载失败')
    expect(gallery.find('[data-testid="scene-asset-batch-download-error"]').exists()).toBe(false)
    expect((gallery.get('[data-testid="scene-asset-select-model-EQ-NEW"]').element as HTMLInputElement).checked).toBe(false)
  })

  it('场景切换后不保存旧场景的批量下载结果', async () => {
    let resolveBlob!: (blob: Blob) => void
    const archive = new Blob(['old room archive'], { type: 'application/zip' })
    const response = {
      ok: true,
      headers: new Headers(),
      blob: vi.fn(() => new Promise<Blob>((resolve) => {
        resolveBlob = resolve
      })),
    } as unknown as Response
    const fetchMock = vi.fn().mockResolvedValue(response)
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(SceneAssetGallery, {
      props: {
        assets: [asset('EQ-OLD', '旧房间模型', 41)], roomLabel: 'A101 · 设备间', roomId: 1,
        emptyMessage: '当前房间场景暂无关联资产。',
      },
    })
    const gallery = wrapper.get('[data-testid="scene-asset-gallery"]')
    await gallery.get('[data-testid="scene-asset-select-model-EQ-OLD"]').setValue(true)
    await gallery.get('[data-testid="scene-asset-download-selected-models"]').trigger('click')
    await flushPromises()

    await wrapper.setProps({
      assets: [{ ...asset('EQ-NEW', '新房间模型', 42), assigned_room_id: 2 }],
      roomLabel: 'A102 · 检测间', roomId: 2,
    })
    resolveBlob(archive)
    await flushPromises()

    expect(URL.createObjectURL).not.toHaveBeenCalled()
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled()
    expect(gallery.find('p[role="status"]').exists()).toBe(false)
  })

  it('无模型资产禁用画廊模型下载，但仍能从表格独立下载资产原文件', async () => {
    const selectedAsset = asset('EQ-MANUAL', '只有说明书的设备')
    const file = { blob: new Blob(['manual'], { type: 'application/pdf' }), filename: '设备说明书.pdf' }
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory([selectedAsset]))
    vi.mocked(spatialApi.downloadAssetOriginalFile).mockResolvedValue(file)
    const downloads: Array<{ href: string; filename: string }> = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push({ href: this.href, filename: this.download })
    })
    const wrapper = mountInventory()
    await flushPromises()

    const card = wrapper.get('[data-testid="scene-asset-card"][data-asset-id="EQ-MANUAL"]')
    const downloadButton = card.get('[data-testid="scene-asset-download-EQ-MANUAL"]')
    expect(downloadButton.element.tagName).toBe('BUTTON')
    expect(downloadButton.attributes('disabled')).toBeDefined()
    expect(downloadButton.attributes('title')).toContain('尚未关联模型')
    await downloadButton.trigger('click')
    await flushPromises()
    expect(spatialApi.downloadAssetOriginalFile).not.toHaveBeenCalled()

    await wrapper.get('table.asset-table button.download-link').trigger('click')
    await flushPromises()
    expect(spatialApi.downloadAssetOriginalFile).toHaveBeenCalledTimes(1)
    expect(spatialApi.downloadAssetOriginalFile).toHaveBeenCalledWith('EQ-MANUAL')
    expect(URL.createObjectURL).toHaveBeenCalledWith(file.blob)
    expect(downloads).toEqual([{ href: 'blob:scene-asset-original', filename: '设备说明书.pdf' }])
    expect(wrapper.text()).toContain('已下载资产 EQ-MANUAL 的原文件')
    expect(spatialApi.downloadAssetOriginalFilesBatch).not.toHaveBeenCalled()
  })

  it('表格原文件下载失败仍保留画廊卡片，并显示原有文件操作错误提示', async () => {
    vi.mocked(spatialApi.getRoomInventory).mockResolvedValue(inventory([asset('EQ-MISSING', '缺少原文件的资产')]))
    vi.mocked(spatialApi.downloadAssetOriginalFile).mockRejectedValue(new Error('该资产尚未上传原文件。'))
    const wrapper = mountInventory()
    await flushPromises()

    await wrapper.get('table.asset-table button.download-link').trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain('该资产尚未上传原文件。')
    expect(wrapper.get('[data-testid="scene-asset-gallery"]').text()).toContain('缺少原文件的资产')
    expect(URL.createObjectURL).not.toHaveBeenCalled()
    expect(wrapper.get('table.asset-table button.download-link').text()).toBe('下载原文件')
  })
})
