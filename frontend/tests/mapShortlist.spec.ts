import { flushPromises, mount } from '@vue/test-utils'
import type { VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import MapShortlist from '../src/components/MapShortlist.vue'

const insideFeature = {
  type: 'Feature',
  id: 'inside',
  properties: { name: '范围内水表', category: '巡检', source: '原始水表记录' },
  geometry: { type: 'Point', coordinates: [1, 1] },
}

const unknownFeature = {
  type: 'Feature',
  id: 'unknown-null',
  properties: { name: '待定位水表', category: '巡检', tags: ['未定位', '待核实'] },
  geometry: null,
  metadata: { dimensions: { width: 12, height: 6 }, source_record: '保留原始字段' },
}

// GeoJSON without a declared CRS uses the RFC 7946 longitude/latitude convention.
const collection = {
  type: 'FeatureCollection',
  features: [
    insideFeature,
    {
      type: 'Feature',
      id: 'boundary',
      properties: { name: '边界传感器', category: '监测' },
      geometry: { type: 'Point', coordinates: [2, 1] },
    },
    {
      type: 'Feature',
      id: 'outside',
      properties: { name: '范围外水表', category: '巡检' },
      geometry: { type: 'Point', coordinates: [8, 8] },
    },
    unknownFeature,
    {
      type: 'Feature',
      id: 'unknown-invalid',
      properties: { name: '坐标无效设备', category: '监测' },
      geometry: { type: 'Point', coordinates: ['无效经度', 1] },
    },
    {
      type: 'Feature',
      id: 'unknown-geometry',
      properties: { name: '不支持几何设备', category: '监测' },
      geometry: { type: 'GeometryCollection', geometries: [] },
    },
    {
      type: 'Feature',
      id: 'unknown-crs',
      properties: { name: '坐标轴序未确认设备', category: '监测' },
      crs: { type: 'name', properties: { name: 'EPSG:4326' } },
      geometry: { type: 'Point', coordinates: [1, 1] },
    },
  ],
}

const mountedWrappers: { wrapper: VueWrapper; container: HTMLElement }[] = []

function mountShortlist() {
  const container = document.createElement('div')
  document.body.append(container)
  const wrapper = mount(MapShortlist, { attachTo: container })
  mountedWrappers.push({ wrapper, container })
  return wrapper
}

async function importText(wrapper: VueWrapper, contents: string) {
  const file = new File([contents], 'assets.geojson', { type: 'application/geo+json' })
  // jsdom's File does not consistently provide the browser File.text() API.
  Object.defineProperty(file, 'text', { configurable: true, value: async () => contents })
  const input = wrapper.get('[data-testid="asset-file-input"]')
  Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
  await input.trigger('change')
  await flushPromises()
}

async function importCollection(wrapper: VueWrapper) {
  await importText(wrapper, JSON.stringify(collection))
}

async function applyBounds(wrapper: VueWrapper) {
  for (const [edge, value] of Object.entries({ west: '0', south: '0', east: '2', north: '2' })) {
    await wrapper.get(`[data-testid="asset-bounds-${edge}"]`).setValue(value)
  }
  await wrapper.get('[data-testid="asset-bounds-apply"]').trigger('click')
  await flushPromises()
}

function resultIds(wrapper: VueWrapper, group: 'intersecting' | 'unknown') {
  return wrapper.get(`[data-testid="asset-results-${group}"]`)
    .findAll('[data-testid^="asset-card-"]')
    .map((card) => {
      const testId = card.attributes('data-testid')
      if (!testId) throw new Error('资产卡片缺少 data-testid')
      return testId.replace('asset-card-', '')
    })
}

function expectCounts(wrapper: VueWrapper, matches: number, outside: number, unknown: number) {
  for (const [kind, expected] of Object.entries({ match: matches, outside, unknown })) {
    expect(wrapper.get(`[data-testid="asset-results-${kind}-count"]`).text().match(/\d+/g))
      .toEqual([String(expected)])
  }
}

afterEach(() => {
  for (const { wrapper, container } of mountedWrappers.splice(0)) {
    wrapper.unmount()
    container.remove()
  }
})

describe('地图资产范围检索入口', () => {
  it('导入混合几何后分开显示未知记录，查询边界命中并打开原始记录', async () => {
    const wrapper = mountShortlist()
    await importCollection(wrapper)

    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(resultIds(wrapper, 'intersecting')).toEqual(['inside', 'boundary', 'outside'])
    expect(resultIds(wrapper, 'unknown')).toEqual([
      'unknown-null', 'unknown-invalid', 'unknown-geometry', 'unknown-crs',
    ])
    expect(wrapper.get('[data-testid="asset-map"]').findAll('[data-asset-id]')
      .map((feature) => feature.attributes('data-asset-id'))).toEqual(['inside', 'boundary', 'outside'])

    await applyBounds(wrapper)

    expectCounts(wrapper, 2, 1, 4)
    expect(resultIds(wrapper, 'intersecting')).toEqual(['inside', 'boundary'])
    expect(resultIds(wrapper, 'unknown')).toHaveLength(4)
    expect(wrapper.find('[data-testid="asset-card-outside"]').exists()).toBe(false)

    await wrapper.get('[data-testid="asset-card-inside"] .asset-card-main').trigger('click')
    expect(JSON.parse(wrapper.get('[data-testid="source-record"] pre').text())).toEqual(insideFeature)

    await wrapper.get('[data-testid="asset-card-unknown-null"] .asset-card-main').trigger('click')
    const details = wrapper.get('[data-testid="source-record"]')
    expect(details.text()).toContain('待定位水表')
    expect(JSON.parse(details.get('pre').text())).toEqual(unknownFeature)
    await wrapper.get('[data-testid="asset-select-unknown-null"]').trigger('click')
    expect(wrapper.get('[data-testid="asset-selected-list"]').text()).toContain('待定位水表')
  })

  it('范围查询结合属性筛选，清空范围后保留筛选条件和手动清单', async () => {
    const wrapper = mountShortlist()
    await importCollection(wrapper)
    await applyBounds(wrapper)
    expectCounts(wrapper, 2, 1, 4)

    await wrapper.get('[data-testid="asset-property-key"]').setValue('category')
    await wrapper.get('[data-testid="asset-property-value"]').setValue('巡检')
    await wrapper.get('[data-testid="asset-select-unknown-null"]').trigger('click')

    expectCounts(wrapper, 1, 1, 1)
    expect(resultIds(wrapper, 'intersecting')).toEqual(['inside'])
    expect(resultIds(wrapper, 'unknown')).toEqual(['unknown-null'])

    await wrapper.get('[data-testid="asset-bounds-clear"]').trigger('click')

    expect(resultIds(wrapper, 'intersecting')).toEqual(['inside', 'outside'])
    expect(resultIds(wrapper, 'unknown')).toEqual(['unknown-null'])
    expect((wrapper.get('[data-testid="asset-property-key"]').element as HTMLSelectElement).value).toBe('category')
    expect((wrapper.get('[data-testid="asset-property-value"]').element as HTMLInputElement).value).toBe('巡检')
    expect(wrapper.get('[data-testid="asset-selected-list"]').text()).toContain('待定位水表')
    for (const edge of ['west', 'south', 'east', 'north']) {
      expect((wrapper.get(`[data-testid="asset-bounds-${edge}"]`).element as HTMLInputElement).value).toBe('')
    }
  })

  it('编辑范围即撤销旧查询，无效范围显示中文错误并允许修正重试', async () => {
    const wrapper = mountShortlist()
    await importCollection(wrapper)
    await applyBounds(wrapper)
    expectCounts(wrapper, 2, 1, 4)

    await wrapper.get('[data-testid="asset-bounds-west"]').setValue('3')

    expect(resultIds(wrapper, 'intersecting')).toEqual(['inside', 'boundary', 'outside'])
    await wrapper.get('[data-testid="asset-bounds-apply"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('[data-testid="asset-bounds-error"]').text()).toMatch(/范围|西|经度|小于/)
    expect(resultIds(wrapper, 'intersecting')).toEqual(['inside', 'boundary', 'outside'])
    expect(resultIds(wrapper, 'unknown')).toHaveLength(4)

    await wrapper.get('[data-testid="asset-bounds-west"]').setValue('0')
    await wrapper.get('[data-testid="asset-bounds-apply"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="asset-bounds-error"]').exists()).toBe(false)
    expectCounts(wrapper, 2, 1, 4)
    expect(resultIds(wrapper, 'intersecting')).toEqual(['inside', 'boundary'])
  })

  it('导入错误保留已加载记录、有效查询、详情和手动清单', async () => {
    const wrapper = mountShortlist()
    await importCollection(wrapper)
    await applyBounds(wrapper)
    await wrapper.get('[data-testid="asset-select-unknown-null"]').trigger('click')
    await wrapper.get('[data-testid="asset-card-unknown-null"] .asset-card-main').trigger('click')

    for (const invalidContents of ['{"type":"FeatureCollection","features":null}', '{']) {
      await importText(wrapper, invalidContents)

      expect(wrapper.get('[role="alert"]').text()).toMatch(/GeoJSON|集合|文件|读取|解析|格式/)
      expectCounts(wrapper, 2, 1, 4)
      expect(resultIds(wrapper, 'intersecting')).toEqual(['inside', 'boundary'])
      expect(resultIds(wrapper, 'unknown')).toHaveLength(4)
      expect(wrapper.get('[data-testid="asset-selected-list"]').text()).toContain('待定位水表')
      expect(JSON.parse(wrapper.get('[data-testid="source-record"] pre').text())).toEqual(unknownFeature)
      expect((wrapper.get('[data-testid="asset-file-input"]').element as HTMLInputElement).value).toBe('')
    }
  })
})
