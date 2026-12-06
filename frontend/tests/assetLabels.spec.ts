import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import AssetLabelPrinter from '../src/components/AssetLabelPrinter.vue'
import CheckoutCenter from '../src/components/CheckoutCenter.vue'
import { spatialApi } from '../src/services/api'
import type { AssetLabelPreview } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    previewAssetLabels: vi.fn(),
    downloadAssetLabelsPdf: vi.fn(),
    getEquipmentCheckoutAssets: vi.fn(),
    getEquipmentCheckoutAsset: vi.fn(),
    equipmentCurrentLoansCsvUrl: vi.fn(() => '/api/equipment-checkout/loans.csv'),
    equipmentAssetDetailUrl: vi.fn((assetId: string) => `/assets/${assetId}`),
  },
}))

describe('asset label printer', () => {
  it('requests and renders a preview when opened with selected assets', async () => {
    const assets = ['EQ-A105-001', 'EQ-A102-001', 'EQ-A201-001'].map((asset_id, index) => ({
      asset_id,
      name: `Equipment ${index + 1}`,
      asset_type: 'Monitor',
      serial_number: `SN-${index + 1}`,
      assigned_room_id: index + 1,
      assigned_room_code: `A10${index + 1}`,
      assigned_room_name: `Room ${index + 1}`,
    }))
    const preview: AssetLabelPreview = {
      layout: 'sheet',
      paper_size: 'a4',
      labels: assets.map((asset) => ({
        asset_id: asset.asset_id,
        name: asset.name,
        asset_type: asset.asset_type,
        serial_number: asset.serial_number,
        asset_url: `http://localhost/assets/${asset.asset_id}`,
        qr_svg: '<svg />',
      })),
      page_width_mm: 210,
      page_height_mm: 297,
      label_width_mm: 63.5,
      label_height_mm: 29.7,
      columns: 3,
      rows: 9,
      labels_per_page: 27,
      start_position: 1,
      column_gap_mm: 2.5,
      row_gap_mm: 3.1,
      margin_left_mm: 10,
      margin_top_mm: 10,
      pages: 1,
    }
    vi.mocked(spatialApi.previewAssetLabels).mockResolvedValue(preview)

    const wrapper = mount(AssetLabelPrinter, { props: { assets } })
    await new Promise((resolve) => setTimeout(resolve, 350))
    await flushPromises()

    expect(spatialApi.previewAssetLabels).toHaveBeenCalledWith(expect.objectContaining({
      asset_ids: assets.map((asset) => asset.asset_id),
      layout: 'sheet',
      paper_size: 'a4',
    }))
    expect(wrapper.get('label.label-field-wide').text()).toContain('Application base URL')
    expect((wrapper.get('input[type="url"]').element as HTMLInputElement).value).toBeTruthy()
    expect(wrapper.findAll('.label-preview-item:not(.empty)')).toHaveLength(3)
    for (const asset of assets) {
      expect(wrapper.text()).toContain(asset.name)
      expect(wrapper.text()).toContain(asset.asset_type)
      expect(wrapper.text()).toContain(asset.asset_id)
    }
    expect(wrapper.text()).toContain('First label position')
    expect(wrapper.get('[data-testid="download-asset-label-pdf"]').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('emits selected catalog assets from the equipment list and links to their detail pages', async () => {
    const assets = ['EQ-A105-001', 'EQ-A102-001'].map((asset_id, index) => ({
      asset_id,
      name: `Equipment ${index + 1}`,
      asset_type: 'Monitor',
      serial_number: `SN-${index + 1}`,
      assigned_room_id: index + 1,
      assigned_room_code: `A10${index + 1}`,
      assigned_room_name: `Room ${index + 1}`,
      availability: 'available' as const,
      due_status: null,
      current_holder: null,
      checkout_due_date: null,
      current_loan_id: null,
    }))
    vi.mocked(spatialApi.getEquipmentCheckoutAssets).mockResolvedValue(assets)

    const checkout = mount(CheckoutCenter, {
      props: { live: true, rooms: [], selectedRoomId: null },
    })
    await flushPromises()
    await checkout.get('[aria-label="Select EQ-A105-001 for label printing"]').setValue(true)
    await checkout.get('[data-testid="print-selected-asset-labels"]').trigger('click')
    expect(checkout.emitted('print-labels')).toEqual([[[assets[0]]]])
    expect(checkout.get('a.checkout-asset-link').attributes('href')).toBe('/assets/EQ-A105-001')
    checkout.unmount()
  })

})
