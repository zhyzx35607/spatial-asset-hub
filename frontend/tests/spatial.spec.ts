import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import FloorplanTwin from '../src/components/FloorplanTwin.vue'
import QuotaDashboard from '../src/components/QuotaDashboard.vue'
import RoomDrawer from '../src/components/RoomDrawer.vue'
import {
  computeDemoOverview,
  computeDemoQuotas,
  DEMO_BUILDINGS,
  DEMO_DEPARTMENTS,
  DEMO_FLOORS,
  DEMO_ROOMS,
  DEMO_SAMPLE_DXF,
  DEMO_WORKFLOWS,
} from '../src/data/demoFallback'
import {
  generateCsvContent,
  parseDxfClientFallback,
  pointInPolygon2D,
  shoelaceArea2D,
} from '../src/utils/dxfClientFallback'
import { getLegendForMode, resolveRoomColors } from '../src/utils/spatialColors'

describe('Spatial Geometry & DXF Client Fallback Engine', () => {
  it('computes exact Shoelace polygon area for rectangular and L-shaped rooms', () => {
    expect(
      shoelaceArea2D([
        [0, 0],
        [15, 0],
        [15, 8],
        [0, 8],
      ]),
    ).toBe(120)

    expect(
      shoelaceArea2D([
        [0, 0],
        [10, 0],
        [10, 4],
        [4, 4],
        [4, 10],
        [0, 10],
      ]),
    ).toBe(64)
  })

  it('determines point-in-polygon inclusion accurately', () => {
    const poly: Array<[number, number]> = [
      [0, 0],
      [20, 0],
      [20, 10],
      [0, 10],
    ]
    expect(pointInPolygon2D([10, 5], poly)).toBe(true)
    expect(pointInPolygon2D([25, 5], poly)).toBe(false)
  })

  it('parses standard ASCII DXF into matched rooms and normalized SVG paths', () => {
    const res = parseDxfClientFallback(DEMO_SAMPLE_DXF, 1.0, 0.82)
    expect(res.rooms.length).toBe(6)
    expect(res.rooms[0].room_code).toBe('N401')
    expect(res.rooms[0].room_name).toBe('具身视觉标定舱')
    expect(res.rooms[0].gross_area_sqm).toBe(180)
    expect(res.rooms[0].svg_path.startsWith('M ')).toBe(true)
  })

  it('throws descriptive error on empty or malformed DXF content', () => {
    expect(() => parseDxfClientFallback('')).toThrow()
    expect(() => parseDxfClientFallback('BAD_CODE\nSECTION\n0\nEOF')).toThrow()
  })

  it('generates UTF-8 BOM CSV with RFC-4180 escaping', () => {
    const csv = generateCsvContent(
      ['房间号', '备注'],
      [
        ['A101', '含逗号,测试'],
        ['A102', '含"引号"测试'],
      ],
    )
    expect(csv.startsWith('\ufeff房间号,备注')).toBe(true)
    expect(csv).toContain('"含逗号,测试"')
    expect(csv).toContain('"含""引号""测试"')
  })
})

describe('Four-Dimension Floorplan Coloring & Quota Calculations', () => {
  const quotaSummary = computeDemoQuotas(DEMO_ROOMS)
  const quotaMap = new Map(quotaSummary.items.map((i) => [i.department_id, i]))

  it('identifies AI Lab over-quota alert in demo dataset', () => {
    const aiQuota = quotaSummary.items.find((i) => i.department_code === 'DEPT-AI')
    expect(aiQuota).toBeDefined()
    expect(aiQuota!.over_quota_rate_pct).toBeGreaterThan(20)
    expect(aiQuota!.alert_level).toBe('critical')
  })

  it('computes overview KPIs consistently across all 35 rooms', () => {
    const ov = computeDemoOverview(DEMO_ROOMS, DEMO_WORKFLOWS)
    expect(ov.room_count).toBe(35)
    expect(ov.building_count).toBe(2)
    expect(ov.floor_count).toBe(5)
    expect(ov.overall_occupancy_rate_pct).toBeGreaterThan(75)
  })

  it('resolves distinct room colors across status, department, quota_heat, and ownership modes', () => {
    const aiRoom = DEMO_ROOMS.find((r) => r.room_code === 'A301')!
    const statusCol = resolveRoomColors(aiRoom, 'status', quotaMap)
    const deptCol = resolveRoomColors(aiRoom, 'department', quotaMap)
    const heatCol = resolveRoomColors(aiRoom, 'quota_heat', quotaMap)
    const ownCol = resolveRoomColors(aiRoom, 'ownership', quotaMap)

    expect(statusCol.badgeText).toContain('在用')
    expect(deptCol.badgeText).toBe('AI实验室')
    expect(heatCol.fill).toBe('#ef4444') // critical red heat
    expect(ownCol.badgeText).toContain('自持产权')
  })

  it('returns non-empty legends for all four coloring modes', () => {
    expect(getLegendForMode('status', DEMO_DEPARTMENTS).length).toBe(6)
    expect(getLegendForMode('ownership', DEMO_DEPARTMENTS).length).toBe(3)
    expect(getLegendForMode('department', DEMO_DEPARTMENTS).length).toBe(7)
    expect(getLegendForMode('quota_heat', DEMO_DEPARTMENTS).length).toBe(5)
  })
})

describe('Vue 3 Interactive Twin, Drawer & Quota Components', () => {
  const quotaSummary = computeDemoQuotas(DEMO_ROOMS)
  const quotaMap = new Map(quotaSummary.items.map((i) => [i.department_id, i]))

  it('renders SVG room polygons for selected floor and emits select-room on click', async () => {
    const wrapper = mount(FloorplanTwin, {
      props: {
        buildings: DEMO_BUILDINGS,
        floors: DEMO_FLOORS,
        rooms: DEMO_ROOMS,
        departments: DEMO_DEPARTMENTS,
        quotaByDeptId: quotaMap,
        selectedBuildingId: 1,
        selectedFloorId: 2,
        selectedRoomId: null,
        colorMode: 'status',
        dxfPreview: null,
      },
    })

    const roomNodes = wrapper.findAll('.room-node')
    expect(roomNodes.length).toBe(7)

    await roomNodes[0].trigger('click')
    const emitted = wrapper.emitted('select-room')
    expect(emitted).toBeTruthy()
    expect((emitted![0][0] as { room_code: string }).room_code).toBe('A201')
  })

  it('emits color mode switch when user clicks 4D layer buttons', async () => {
    const wrapper = mount(FloorplanTwin, {
      props: {
        buildings: DEMO_BUILDINGS,
        floors: DEMO_FLOORS,
        rooms: DEMO_ROOMS,
        departments: DEMO_DEPARTMENTS,
        quotaByDeptId: quotaMap,
        selectedBuildingId: 1,
        selectedFloorId: 2,
        selectedRoomId: null,
        colorMode: 'status',
        dxfPreview: null,
      },
    })

    await wrapper.find('[data-mode="quota_heat"]').trigger('click')
    expect(wrapper.emitted('change-color-mode')?.[0]).toEqual(['quota_heat'])
  })

  it('renders RoomDrawer ledger details and emits quick-workflow action', async () => {
    const room = DEMO_ROOMS.find((r) => r.room_code === 'A306')!
    const wrapper = mount(RoomDrawer, {
      props: {
        room,
        workflows: DEMO_WORKFLOWS,
      },
    })

    expect(wrapper.text()).toContain('A306')
    expect(wrapper.text()).toContain('预留弹性扩编空间')
    expect(wrapper.text()).toContain('WF-ALC-20260001')

    const allocBtn = wrapper.findAll('button').find((b) => b.text().includes('调配使用部门'))!
    await allocBtn.trigger('click')
    expect(wrapper.emitted('quick-workflow')?.[0]).toEqual([room, 'usage_allocation'])
  })

  it('renders QuotaDashboard bars and over-quota department badges', () => {
    const wrapper = mount(QuotaDashboard, {
      props: {
        quotaSummary,
        rooms: DEMO_ROOMS,
        isLiveBackend: false,
      },
    })

    expect(wrapper.findAll('.quota-card').length).toBe(6)
    expect(wrapper.find('[data-dept="DEPT-AI"]').text()).toContain('严重超标')
  })
})
