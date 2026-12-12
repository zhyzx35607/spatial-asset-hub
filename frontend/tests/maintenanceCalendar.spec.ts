import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import MaintenanceCalendar from '../src/components/MaintenanceCalendar.vue'
import { spatialApi } from '../src/services/api'
import { maintenanceCalendarApi } from '../src/services/maintenanceCalendarApi'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getEquipmentCheckoutAssets: vi.fn(),
  },
}))

vi.mock('../src/services/maintenanceCalendarApi', () => ({
  maintenanceCalendarApi: {
    list: vi.fn(),
    exportUrl: vi.fn(() => '/api/maintenance-calendar/export.csv'),
    assetUrl: vi.fn((assetId: string) => `/assets/${assetId}`),
  },
}))

it('展示创建、筛选、完成和导出保养计划的网页帮助', async () => {
  vi.mocked(spatialApi.getEquipmentCheckoutAssets).mockResolvedValue([])
  vi.mocked(maintenanceCalendarApi.list).mockResolvedValue([])

  const wrapper = mount(MaintenanceCalendar, {
    props: { live: true, rooms: [], canManage: true },
  })
  await flushPromises()

  const help = wrapper.get('.maintenance-help').text()
  expect(help).toContain('新增保养计划')
  expect(help).toContain('到期状态')
  expect(help).toContain('按周期生成下一计划')
  expect(help).toContain('导出清单')
  expect(wrapper.get('[data-testid="maintenance-calendar-export"]').attributes('href'))
    .toBe('/api/maintenance-calendar/export.csv')
  wrapper.unmount()
})
