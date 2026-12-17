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

it('从未筛选资产目录提供类型和标签选项，并将筛选传给借还资产接口', async () => {
  const asset: EquipmentCheckoutAsset = {
    asset_id: 'EQ-B206-003',
    name: '数字万用表',
    asset_type: '测量设备',
    tags: ['电气', '校准'],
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
  const getAssets = vi.mocked(spatialApi.getEquipmentCheckoutAssets)
  getAssets.mockImplementation(async (_availability, filters) => {
    if (filters?.asset_type && filters?.tag) return [asset]
    if (filters?.asset_type || filters?.tag) return [asset]
    return [asset]
  })
  vi.mocked(spatialApi.getEquipmentCheckoutLoans).mockResolvedValue([])

  const wrapper = mount(CheckoutCenter, {
    props: { live: true, sessionRole: 'admin', rooms: [], selectedRoomId: null },
  })
  await flushPromises()

  expect(getAssets).toHaveBeenCalledWith('all')
  expect(wrapper.get('[data-testid="asset-type-filter"]').text()).toContain('测量设备')
  expect(wrapper.get('[data-testid="asset-tag-filter"]').text()).toContain('校准')

  await wrapper.get('[data-testid="asset-type-filter"]').setValue('测量设备')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', { asset_type: '测量设备', tag: '' })

  await wrapper.get('[data-testid="asset-tag-filter"]').setValue('校准')
  await flushPromises()
  expect(getAssets).toHaveBeenLastCalledWith('all', { asset_type: '测量设备', tag: '校准' })
  wrapper.unmount()
})
