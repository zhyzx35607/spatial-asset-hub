import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import CheckoutCenter from '../src/components/CheckoutCenter.vue'
import { spatialApi } from '../src/services/api'
import type { EquipmentCheckoutAsset, EquipmentCheckoutLoan } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    getEquipmentCheckoutAssets: vi.fn(),
    getEquipmentCheckoutAsset: vi.fn(),
    checkoutEquipmentAsset: vi.fn(),
    equipmentCurrentLoansCsvUrl: () => '/api/equipment-checkout/loans.csv',
    equipmentAssetDetailUrl: (assetId: string) => `/assets/${assetId}`,
    equipmentCheckoutReceiptUrl: (loanId: number) => `/api/equipment-checkout/loans/${loanId}/receipt.html`,
  },
}))

it('shows a conflicting borrower and links the asset record and current loan from search', async () => {
  const asset: EquipmentCheckoutAsset = {
    asset_id: 'EQ-A105-002',
    name: 'Calibration kit',
    asset_type: 'Measuring equipment',
    serial_number: 'SN-42',
    assigned_room_id: 5,
    assigned_room_code: 'A105',
    assigned_room_name: 'Workshop',
    availability: 'available',
    due_status: null,
    current_holder: null,
    checkout_due_date: null,
    current_loan_id: null,
  }
  const currentLoan: EquipmentCheckoutLoan = {
    id: 482,
    asset_id: asset.asset_id,
    borrower: 'Morgan Lee',
    due_date: '2099-12-31',
    handoff_note: '',
    checked_out_at: '2026-12-04T10:00:00Z',
    returned_at: null,
    return_note: null,
  }
  const conflict = Object.assign(new Error('Equipment is already checked out.'), {
    status: 409,
    detail: { current_loan: currentLoan },
  })
  vi.mocked(spatialApi.getEquipmentCheckoutAssets).mockResolvedValue([asset])
  vi.mocked(spatialApi.getEquipmentCheckoutAsset).mockResolvedValue({
    asset,
    current_loan: null,
    history: [],
  })
  vi.mocked(spatialApi.checkoutEquipmentAsset).mockRejectedValue(conflict)

  const wrapper = mount(CheckoutCenter, {
    props: { live: true, rooms: [], selectedRoomId: null },
  })
  await flushPromises()
  await wrapper.get('.checkout-row-actions .btn-primary').trigger('click')
  await flushPromises()
  await wrapper.get('input[autocomplete="name"]').setValue('Taylor Staff')
  await wrapper.get('.checkout-form').trigger('submit')
  await flushPromises()

  expect(wrapper.get('[role="alert"]').text()).toContain('checked out in another session')
  expect(wrapper.get('.checkout-asset-link').attributes('href')).toBe('/assets/EQ-A105-002')
  expect(wrapper.get('.checkout-status').text()).toBe('Checked out')
  expect(wrapper.text()).toContain('Morgan Lee')
  expect(wrapper.get('.checkout-current-loan a').attributes('href'))
    .toBe('/api/equipment-checkout/loans/482/receipt.html')

  await wrapper.get('[aria-label="Search equipment"]').setValue('Morgan Lee')
  expect(wrapper.findAll('.checkout-asset-link')).toHaveLength(1)
  expect(wrapper.text()).toContain('Morgan Lee')
  wrapper.unmount()
})
