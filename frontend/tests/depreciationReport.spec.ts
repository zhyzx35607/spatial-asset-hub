import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import DepreciationReportPage from '../src/components/DepreciationReportPage.vue'
import { requestJson } from '../src/services/api'

vi.mock('../src/services/api', () => ({ requestJson: vi.fn() }))

it('修改待查询条件时，标题和 CSV 继续对应已展示的报告', async () => {
  const year = new Date().getFullYear()
  const report = {
    as_of_date: `${year}-12-11`,
    filters: {
      spaces: [{ room_id: 1, room_code: 'A101', room_name: '设备间' }],
      asset_types: ['投影设备'],
      years: [year - 1, year],
    },
    items: [],
    totals: { asset_count: 0, original_value: 0, annual_depreciation: 0, accumulated_depreciation: 0, net_book_value: 0 },
  }
  vi.mocked(requestJson).mockResolvedValueOnce(report)
  const wrapper = mount(DepreciationReportPage, { props: { live: true } })
  const exportLink = wrapper.get('a.export-button')
  expect(exportLink.attributes('aria-disabled')).toBe('true')
  await flushPromises()
  const originalExport = exportLink.attributes('href')

  const filters = wrapper.findAll('select')
  await filters[0].setValue('1')
  await filters[1].setValue('投影设备')
  await filters[2].setValue(String(year - 1))
  expect(exportLink.attributes('href')).toBe(originalExport)
  expect(wrapper.get('.report-header p').text()).toContain(`报告年度 ${year}`)

  let finishQuery: ((value: typeof report) => void) | undefined
  vi.mocked(requestJson).mockImplementationOnce(() => new Promise((resolve) => {
    finishQuery = resolve
  }))
  await wrapper.get('form').trigger('submit')
  expect(exportLink.attributes('aria-disabled')).toBe('true')
  finishQuery?.(report)
  await flushPromises()
  const query = new URLSearchParams({ room_id: '1', asset_type: '投影设备', year: String(year - 1) })
  expect(requestJson).toHaveBeenLastCalledWith(`/api/reports/asset-depreciation.json?${query}`)
  expect(exportLink.attributes('href')).toBe(`/api/reports/asset-depreciation.csv?${query}`)
  expect(wrapper.get('.report-header p').text()).toContain(`报告年度 ${year - 1}`)
  expect(exportLink.attributes('aria-disabled')).toBe('false')
  wrapper.unmount()
})
