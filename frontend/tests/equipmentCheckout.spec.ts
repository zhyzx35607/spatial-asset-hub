import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import CheckoutCenter from '../src/components/CheckoutCenter.vue'
import { spatialApi } from '../src/services/api'
import type { EquipmentCheckoutAsset, EquipmentCheckoutLoan } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getEquipmentCheckoutAssets: vi.fn(),
    getEquipmentCheckoutAsset: vi.fn(),
    getEquipmentCheckoutLoans: vi.fn(),
    checkoutEquipmentAsset: vi.fn(),
    equipmentCurrentLoansCsvUrl: () => '/api/equipment-checkout/loans.csv',
    equipmentLoansCsvUrl: () => '/api/equipment-checkout/loans.csv',
    equipmentAssetDetailUrl: (assetId: string) => `/assets/${assetId}`,
    equipmentCheckoutReceiptUrl: (loanId: number) => `/api/equipment-checkout/loans/${loanId}/receipt.html`,
  },
}))

it('显示并发借出时的当前借用人及资产和借用记录链接', async () => {
  const asset: EquipmentCheckoutAsset = {
    asset_id: 'EQ-A105-002',
    name: '热成像相机',
    asset_type: '测量设备',
    serial_number: 'SN-42',
    assigned_room_id: 5,
    assigned_room_code: 'A105',
    assigned_room_name: '维修间',
    availability: 'available',
    due_status: null,
    current_holder: null,
    checkout_due_date: null,
    current_loan_id: null,
  }
  const currentLoan: EquipmentCheckoutLoan = {
    id: 482,
    asset_id: asset.asset_id,
    borrower: '王明',
    due_date: '2099-12-31',
    handoff_note: '',
    checked_out_at: '2026-12-04T10:00:00Z',
    returned_at: null,
    return_note: null,
    handled_by: '李经办',
  }
  const checkedOutAsset: EquipmentCheckoutAsset = {
    ...asset,
    availability: 'checked_out',
    current_holder: currentLoan.borrower,
    checkout_due_date: currentLoan.due_date,
    current_loan_id: currentLoan.id,
  }
  const conflict = Object.assign(new Error('设备已借出。'), {
    status: 409,
    detail: { current_loan: currentLoan },
  })
  vi.mocked(spatialApi.getEquipmentCheckoutAssets)
    .mockResolvedValueOnce([asset])
    .mockResolvedValue([checkedOutAsset])
  vi.mocked(spatialApi.getEquipmentCheckoutLoans).mockResolvedValue([])
  vi.mocked(spatialApi.getEquipmentCheckoutAsset)
    .mockResolvedValueOnce({ asset, current_loan: null, history: [] })
    .mockResolvedValue({ asset, current_loan: currentLoan, history: [currentLoan] })
  vi.mocked(spatialApi.checkoutEquipmentAsset).mockRejectedValue(conflict)

  const wrapper = mount(CheckoutCenter, {
    props: { live: true, sessionRole: 'admin', rooms: [], selectedRoomId: null },
  })
  await flushPromises()
  await wrapper.get('.checkout-row-actions .btn-primary').trigger('click')
  await flushPromises()
  await wrapper.get('input[autocomplete="name"]').setValue('张借用人')
  await wrapper.get('.checkout-form').trigger('submit')
  await flushPromises()

  expect(wrapper.get('[role="alert"]').text()).toContain('该设备已被借出，请先归还当前借用。')
  expect(wrapper.get('.checkout-asset-link').attributes('href')).toBe('/assets/EQ-A105-002')
  expect(wrapper.get('.checkout-status').text()).toBe('借出中')
  expect(wrapper.text()).toContain('王明')
  expect(wrapper.get('.checkout-current-loan a').attributes('href'))
    .toBe('/api/equipment-checkout/loans/482/receipt.html')

  await wrapper.get('[aria-label="搜索设备"]').setValue('王明')
  expect(wrapper.findAll('.checkout-table tbody > tr:not(.checkout-detail-row) .checkout-asset-link'))
    .toHaveLength(1)
  expect(wrapper.text()).toContain('王明')
  wrapper.unmount()
})

it('从完整目录提供筛选选项，传递文件格式和预览状态并支持清除', async () => {
  const asset: EquipmentCheckoutAsset = {
    asset_id: 'EQ-B206-003',
    name: '数字万用表',
    asset_type: '测量设备',
    tags: ['电气', '校准'],
    model_preview: {
      filename: 'multimeter.obj',
      format: 'OBJ',
      thumbnail_url: '/api/models/1/thumbnail',
      preview_url: '/api/models/1/preview',
      download_url: '/api/models/1/download',
      triangle_count: 320,
    },
    serial_number: 'SN-88',
    assigned_room_id: 6,
    assigned_room_code: 'B206',
    assigned_room_name: '实验室',
    availability: 'available',
    due_status: null,
    current_holder: null,
    checkout_due_date: null,
    current_loan_id: null,
  }
  const missingPreviewAsset: EquipmentCheckoutAsset = {
    ...asset,
    asset_id: 'EQ-B206-004',
    name: '激光测距仪',
    model_preview: {
      filename: 'rangefinder.stl',
      format: 'STL',
      thumbnail_url: null,
      preview_url: null,
      download_url: '/api/models/2/download',
      triangle_count: null,
    },
  }
  const allAssets = [asset, missingPreviewAsset]
  const getAssets = vi.mocked(spatialApi.getEquipmentCheckoutAssets)
  getAssets.mockImplementation(async (_availability, filters) => {
    if (filters?.file_format === 'OBJ' || filters?.preview_status === 'available') return [asset]
    if (filters?.file_format === 'STL' || filters?.preview_status === 'missing') return [missingPreviewAsset]
    if (filters?.asset_type || filters?.tag) return allAssets.filter((item) => item.asset_type === '测量设备')
    return allAssets
  })
  vi.mocked(spatialApi.getEquipmentCheckoutLoans).mockResolvedValue([])

  const wrapper = mount(CheckoutCenter, {
    props: { live: true, sessionRole: 'admin', rooms: [], selectedRoomId: null },
  })
  await flushPromises()

  expect(getAssets).toHaveBeenCalledWith('all')
  expect(wrapper.get('[data-testid="asset-filter-result-count"]').text()).toBe('当前筛选结果 2 台')
  expect(wrapper.get('[data-testid="asset-type-filter"]').text()).toContain('测量设备')
  expect(wrapper.get('[data-testid="asset-tag-filter"]').text()).toContain('校准')
  expect(wrapper.get('[data-testid="asset-file-format-filter"]').text()).toContain('OBJ')
  expect(wrapper.get('[data-testid="asset-file-format-filter"]').text()).toContain('STL')
  expect(wrapper.get('[data-testid="asset-preview-status-filter"]').text()).toContain('可预览')
  expect(wrapper.get('[data-testid="asset-preview-status-filter"]').text()).toContain('无预览')

  await wrapper.get('[data-testid="asset-type-filter"]').setValue('测量设备')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', {
    asset_type: '测量设备',
    tag: '',
    file_format: '',
    preview_status: undefined,
  })

  await wrapper.get('[data-testid="asset-tag-filter"]').setValue('校准')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', {
    asset_type: '测量设备',
    tag: '校准',
    file_format: '',
    preview_status: undefined,
  })

  await wrapper.get('[data-testid="asset-file-format-filter"]').setValue('OBJ')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', {
    asset_type: '测量设备',
    tag: '校准',
    file_format: 'OBJ',
    preview_status: undefined,
  })
  expect(wrapper.get('[data-testid="asset-filter-result-count"]').text()).toBe('当前筛选结果 1 台')
  expect(wrapper.get('[data-testid="asset-file-format-filter"]').text()).toContain('STL')

  await wrapper.get('[data-testid="asset-file-format-filter"]').setValue('STL')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', {
    asset_type: '测量设备',
    tag: '校准',
    file_format: 'STL',
    preview_status: undefined,
  })
  expect(wrapper.get('[data-testid="asset-filter-result-count"]').text()).toBe('当前筛选结果 1 台')

  await wrapper.get('[data-testid="asset-preview-status-filter"]').setValue('available')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', {
    asset_type: '测量设备',
    tag: '校准',
    file_format: 'STL',
    preview_status: 'available',
  })

  await wrapper.get('[data-testid="asset-file-format-filter"]').setValue('')
  await wrapper.get('[data-testid="asset-preview-status-filter"]').setValue('missing')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', {
    asset_type: '测量设备',
    tag: '校准',
    file_format: '',
    preview_status: 'missing',
  })
  expect(wrapper.get('[data-testid="asset-filter-result-count"]').text()).toBe('当前筛选结果 1 台')

  await wrapper.get('[aria-label="清除设备筛选"]').trigger('click')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', {
    asset_type: '',
    tag: '',
    file_format: '',
    preview_status: undefined,
  })
  expect(wrapper.get('[data-testid="asset-filter-result-count"]').text()).toBe('当前筛选结果 2 台')
  wrapper.unmount()
})
