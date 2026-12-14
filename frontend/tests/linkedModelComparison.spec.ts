import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LinkedModelComparison from '../src/components/LinkedModelComparison.vue'
import type { RoomInventoryAsset } from '../src/types/roomAssets'

const assets: RoomInventoryAsset[] = [
  {
    asset_id: 'EQ-STK-101-001',
    name: '研发工作站',
    asset_type: '计算设备',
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
    assigned_room_name: '研发室',
    asset_url: '/assets/EQ-STK-101-001',
    model_preview: {
      filename: 'comparison-workstation.obj',
      format: 'OBJ',
      thumbnail_url: null,
      preview_url: null,
      download_url: '/sample-data/models/comparison-workstation.obj',
      triangle_count: 132,
    },
  },
  {
    asset_id: 'EQ-STK-101-002',
    name: '热成像巡检仪',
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
    assigned_room_name: '研发室',
    asset_url: '/assets/EQ-STK-101-002',
    model_preview: {
      filename: 'comparison-inspection-camera.obj',
      format: 'OBJ',
      thumbnail_url: null,
      preview_url: null,
      download_url: '/sample-data/models/comparison-inspection-camera.obj',
      triangle_count: 104,
    },
  },
]

function fixtureBuffer(filename: string): ArrayBuffer {
  const bytes = readFileSync(resolve('public/sample-data/models', filename))
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer
}

function mockObjDownloads() {
  const fixturePaths = new Map([
    ['/sample-data/models/comparison-workstation.obj', 'comparison-workstation.obj'],
    ['/sample-data/models/comparison-inspection-camera.obj', 'comparison-inspection-camera.obj'],
  ])
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input)
    const filename = fixturePaths.get(path)
    if (!filename) throw new Error(`Unexpected model URL: ${path}`)
    return {
      ok: true,
      arrayBuffer: async () => fixtureBuffer(filename),
    } as Response
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function polygonPoints(wrapper: ReturnType<typeof mount>, modelName: string): string[] {
  return wrapper.findAll(`svg[aria-label="${modelName} 三维模型"] polygon`)
    .map((polygon) => polygon.attributes('points') ?? '')
}

describe('联动模型对比', () => {
  beforeEach(() => {
    mockObjDownloads()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('下载并显示两个 OBJ 样例的尺寸、单位标签和共同比例范围', async () => {
    const wrapper = mount(LinkedModelComparison, { props: { assets } })
    await flushPromises()

    expect(fetch).toHaveBeenCalledTimes(2)
    expect(fetch).toHaveBeenNthCalledWith(1, '/sample-data/models/comparison-workstation.obj')
    expect(fetch).toHaveBeenNthCalledWith(2, '/sample-data/models/comparison-inspection-camera.obj')
    expect(wrapper.text()).toContain('研发工作站')
    expect(wrapper.text()).toContain('热成像巡检仪')
    expect(wrapper.text()).toContain('尺寸（单位未知）：1.600 × 1.350 × 0.800')
    expect(wrapper.text()).toContain('尺寸（单位未知）：0.320 × 0.300 × 0.400')
    expect(wrapper.text()).toContain('同一比例尺：1.600 世界单位范围')
    expect(wrapper.text()).toContain('模型尺寸单位：未知')
    expect(wrapper.findAll('svg[role="img"]')).toHaveLength(2)
    expect(wrapper.findAll('svg polygon')).toHaveLength(236)

    wrapper.unmount()
  })

  it('联动缩放同时改变两个模型，独立缩放和重置只影响相应视角', async () => {
    const wrapper = mount(LinkedModelComparison, { props: { assets } })
    await flushPromises()

    const initialWorkstation = polygonPoints(wrapper, '研发工作站')
    const initialCamera = polygonPoints(wrapper, '热成像巡检仪')

    await wrapper.get('[data-testid="model-zoom-in"]').trigger('click')
    expect(polygonPoints(wrapper, '研发工作站')).not.toEqual(initialWorkstation)
    expect(polygonPoints(wrapper, '热成像巡检仪')).not.toEqual(initialCamera)

    const linkedWorkstation = polygonPoints(wrapper, '研发工作站')
    const linkedCamera = polygonPoints(wrapper, '热成像巡检仪')
    const linkToggle = wrapper.get('[data-testid="toggle-model-link"]')
    expect(linkToggle.attributes('aria-pressed')).toBe('true')

    await linkToggle.trigger('click')
    expect(linkToggle.attributes('aria-pressed')).toBe('false')
    expect(linkToggle.text()).toContain('独立视角')
    expect(wrapper.findAll('.independent-controls')).toHaveLength(2)

    await wrapper.get('[data-testid="model-0-zoom-in"]').trigger('click')
    expect(polygonPoints(wrapper, '研发工作站')).not.toEqual(linkedWorkstation)
    expect(polygonPoints(wrapper, '热成像巡检仪')).toEqual(linkedCamera)

    await wrapper.get('[data-testid="model-0-reset"]').trigger('click')
    expect(polygonPoints(wrapper, '研发工作站')).toEqual(initialWorkstation)
    expect(polygonPoints(wrapper, '热成像巡检仪')).toEqual(linkedCamera)

    await wrapper.get('[data-testid="model-reset-camera"]').trigger('click')
    expect(polygonPoints(wrapper, '研发工作站')).toEqual(initialWorkstation)
    expect(polygonPoints(wrapper, '热成像巡检仪')).toEqual(initialCamera)

    wrapper.unmount()
  })

  it('默认联动旋转，解除后独立旋转，重新联动采用左侧视角', async () => {
    const wrapper = mount(LinkedModelComparison, { props: { assets } })
    await flushPromises()

    const initialWorkstation = polygonPoints(wrapper, '研发工作站')
    const initialCamera = polygonPoints(wrapper, '热成像巡检仪')
    const linkToggle = wrapper.get('[data-testid="toggle-model-link"]')
    expect(linkToggle.attributes('aria-pressed')).toBe('true')

    await wrapper.get('[data-testid="model-rotate-right"]').trigger('click')
    expect(polygonPoints(wrapper, '研发工作站')).not.toEqual(initialWorkstation)
    expect(polygonPoints(wrapper, '热成像巡检仪')).not.toEqual(initialCamera)
    const linkedCamera = polygonPoints(wrapper, '热成像巡检仪')

    await linkToggle.trigger('click')
    await wrapper.get('[data-testid="model-0-rotate-left"]').trigger('click')
    expect(polygonPoints(wrapper, '研发工作站')).toEqual(initialWorkstation)
    expect(polygonPoints(wrapper, '热成像巡检仪')).toEqual(linkedCamera)

    await linkToggle.trigger('click')
    expect(linkToggle.attributes('aria-pressed')).toBe('true')
    expect(polygonPoints(wrapper, '研发工作站')).toEqual(initialWorkstation)
    expect(polygonPoints(wrapper, '热成像巡检仪')).toEqual(initialCamera)

    wrapper.unmount()
  })
})
