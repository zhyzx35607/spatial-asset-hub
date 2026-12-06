import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import FloorplanLocator from '../src/components/FloorplanLocator.vue'
import RoomAuditCenter from '../src/components/RoomAuditCenter.vue'
import { DEMO_FLOORS, DEMO_ROOMS } from '../src/data/demoFallback'
import type { CatalogAsset, RoomAudit, RoomAuditSummary } from '../src/types/roomAudit'
import type { FloorplanRecord } from '../src/types/spatial'

const { roomAuditApiMock, spatialApiMock } = vi.hoisted(() => ({
  roomAuditApiMock: {
    list: vi.fn(),
    get: vi.fn(),
    searchAssets: vi.fn(),
    getAsset: vi.fn(),
    assetUrl: vi.fn((assetId: string) => `/assets/${encodeURIComponent(assetId)}`),
  },
  spatialApiMock: {
    getFloorplan: vi.fn(),
    addFloorplanPin: vi.fn(),
  },
}))

vi.mock('../src/services/roomAuditApi', () => ({ roomAuditApi: roomAuditApiMock }))
vi.mock('../src/services/api', () => ({ spatialApi: spatialApiMock }))

const room = DEMO_ROOMS.find((item) => item.room_code === 'A105')!
const floor = DEMO_FLOORS.find((item) => item.id === room.floor_id)!

function makeAsset(assetId: string, name: string, serialNumber: string): CatalogAsset {
  return {
    asset_id: assetId,
    name,
    asset_type: 'Workstation',
    serial_number: serialNumber,
    assigned_room_id: room.id,
    assigned_room_code: room.room_code,
    assigned_room_name: room.room_name,
    floor_id: floor.id,
    floor_label: floor.floor_label,
    building_id: floor.building_id,
    building_code: floor.building_code,
    building_name: floor.building_name,
  }
}

const asset = makeAsset('EQ-A105-001', 'Edge AI Workstation', 'NEB-EQ-2501')
const secondAsset = makeAsset('EQ-A105-002', 'Thermal Inspection Workstation', 'NEB-EQ-2502')
const auditSummary: RoomAuditSummary = {
  id: 1,
  room_id: room.id,
  room_code: room.room_code,
  room_name: room.room_name,
  status: 'in_progress',
  created_at: '2026-12-04T00:00:00Z',
  updated_at: '2026-12-04T00:00:00Z',
  completed_at: null,
  counts: { expected: 0, found: 0, not_found: 0, pending: 0, unexpected: 0 },
}
const audit: RoomAudit = { ...auditSummary, entries: [] }
const persistedFloorplan: FloorplanRecord = {
  id: 12,
  floor_id: floor.id,
  image_url: '/api/floorplans/12/image',
  pins: [{
    id: 34,
    floorplan_id: 12,
    asset_id: asset.asset_id,
    x: 0.37,
    y: 0.62,
    asset,
  }],
}

function mockCatalogServices(floorplan = persistedFloorplan) {
  vi.clearAllMocks()
  roomAuditApiMock.list.mockResolvedValue([auditSummary])
  roomAuditApiMock.get.mockResolvedValue(audit)
  roomAuditApiMock.searchAssets.mockImplementation(async (query: string) =>
    [asset, secondAsset].filter((item) =>
      `${item.asset_id} ${item.name} ${item.asset_type} ${item.serial_number}`
        .toLocaleLowerCase()
        .includes(query.toLocaleLowerCase()),
    ),
  )
  roomAuditApiMock.getAsset.mockImplementation(async (assetId: string) =>
    [asset, secondAsset].find((item) => item.asset_id === assetId)!,
  )
  spatialApiMock.getFloorplan.mockResolvedValue(floorplan)
}

describe('catalog asset floor-plan navigation', () => {
  it('searches an equipment record and opens its saved pin and detail link', async () => {
    mockCatalogServices()
    const Flow = defineComponent({
      setup() {
        const targetAssetId = ref<string | null>(null)
        return () => h('main', [
          h(RoomAuditCenter, {
            live: true,
            rooms: [room],
            onLocateAsset: (assetId: string) => { targetAssetId.value = assetId },
          }),
          h(FloorplanLocator, {
            live: true,
            floors: [floor],
            rooms: [room],
            selectedFloorId: floor.id,
            initialAssetId: targetAssetId.value,
          }),
        ])
      },
    })

    const wrapper = mount(Flow)
    await flushPromises()
    await wrapper.get('[data-testid="open-audit-1"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="asset-search-input"]').setValue(asset.name)
    await wrapper.get('form.audit-search-row').trigger('submit')
    await flushPromises()

    expect(roomAuditApiMock.searchAssets).toHaveBeenCalledWith(asset.name, false)
    await wrapper.get(`[data-testid="locate-asset-${asset.asset_id}"]`).trigger('click')
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()

    expect(wrapper.findComponent(RoomAuditCenter).emitted('locate-asset')).toEqual([[asset.asset_id]])
    expect(spatialApiMock.getFloorplan).toHaveBeenCalledWith(floor.id)
    expect(wrapper.find(`[data-asset-id="${asset.asset_id}"].active`).exists()).toBe(true)
    expect(wrapper.get('[data-testid="locator-asset-details"]').attributes('href')).toBe(`/assets/${asset.asset_id}`)
    wrapper.unmount()
  })

  it('stores the same normalized pin position after zooming and panning the image', async () => {
    mockCatalogServices({ ...persistedFloorplan, pins: [] })
    spatialApiMock.addFloorplanPin.mockImplementation(async (floorplanId: number, position: { asset_id: string; x: number; y: number }) => ({
      id: 100 + spatialApiMock.addFloorplanPin.mock.calls.length,
      floorplan_id: floorplanId,
      ...position,
      asset: [asset, secondAsset].find((item) => item.asset_id === position.asset_id),
    }))

    const wrapper = mount(FloorplanLocator, {
      props: {
        live: true,
        floors: [floor],
        rooms: [room],
        selectedFloorId: floor.id,
        initialAssetId: null,
      },
    })
    await flushPromises()
    const stage = wrapper.get('[data-testid="floorplan-stage"]')
    const bounds = new DOMRect(20, 30, 800, 500)
    vi.spyOn(stage.element, 'getBoundingClientRect').mockReturnValue(bounds)

    const position = { x: 0.3, y: 0.7 }
    await wrapper.get('#locator-asset-search').setValue(asset.name)
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()
    await wrapper.get(`[data-testid="locator-asset-result-${asset.asset_id}"]`).trigger('click')
    await wrapper.get('.locator-place-button').trigger('click')
    await stage.trigger('click', {
      clientX: bounds.left + position.x * bounds.width,
      clientY: bounds.top + position.y * bounds.height,
    })
    await flushPromises()

    await wrapper.get('#locator-asset-search').setValue(secondAsset.name)
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()
    await wrapper.get(`[data-testid="locator-asset-result-${secondAsset.asset_id}"]`).trigger('click')
    await wrapper.get('.locator-place-button').trigger('click')
    await wrapper.get('[aria-label="Zoom in"]').trigger('click')

    expect(wrapper.get('.floorplan-content').attributes('style')).toContain('translate(-100px, -62.5px) scale(1.25)')
    const pan = { x: -100, y: -62.5 }
    const zoom = 1.25
    await stage.trigger('click', {
      clientX: bounds.left + pan.x + position.x * bounds.width * zoom,
      clientY: bounds.top + pan.y + position.y * bounds.height * zoom,
    })
    await flushPromises()

    const [firstPlacement, zoomedPlacement] = spatialApiMock.addFloorplanPin.mock.calls.map((call) => call[1])
    expect(firstPlacement.asset_id).toBe(asset.asset_id)
    expect(zoomedPlacement.asset_id).toBe(secondAsset.asset_id)
    expect(firstPlacement.x).toBeCloseTo(position.x)
    expect(firstPlacement.y).toBeCloseTo(position.y)
    expect(zoomedPlacement.x).toBeCloseTo(position.x)
    expect(zoomedPlacement.y).toBeCloseTo(position.y)
    wrapper.unmount()
  })
})
