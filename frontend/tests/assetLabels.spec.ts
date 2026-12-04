import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import AssetLabelPrinter from '../src/components/AssetLabelPrinter.vue'
import CheckoutCenter from '../src/components/CheckoutCenter.vue'
import RoomDrawer from '../src/components/RoomDrawer.vue'
import { spatialApi } from '../src/services/api'
import { DEMO_ROOMS } from '../src/data/demoFallback'
import type { AssetLabelPreview } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    previewAssetLabels: vi.fn(),
    downloadAssetLabelsPdf: vi.fn(),
    getEquipmentCheckoutAssets: vi.fn(),
    equipmentCurrentLoansCsvUrl: vi.fn(() => '/api/equipment-checkout/loans.csv'),
    equipmentAssetDetailUrl: vi.fn((assetId: string) => `/assets/${assetId}`),
    getCheckoutAsset: vi.fn(),
  },
}))

describe('asset label printer', () => {
  it('requests and renders a preview when opened with selected assets', async () => {
    const assets = ['A105', 'A102', 'A201'].map(
      (code) => DEMO_ROOMS.find((room) => room.room_code === code)!,
    )
    const preview: AssetLabelPreview = {
      layout: 'sheet',
      paper_size: 'a4',
      labels: assets.map((asset) => ({
        id: asset.id,
        room_code: asset.room_code,
        room_name: asset.room_name,
        asset_url: `http://localhost/?asset_id=${asset.id}`,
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
      asset_ids: assets.map((asset) => asset.id),
      layout: 'sheet',
      paper_size: 'a4',
    }))
    expect(wrapper.get('label.label-field-wide').text()).toContain('Application base URL')
    expect((wrapper.get('input[type="url"]').element as HTMLInputElement).value).toBeTruthy()
    expect(wrapper.findAll('.label-preview-item:not(.empty)')).toHaveLength(3)
    for (const asset of assets) {
      expect(wrapper.text()).toContain(asset.room_name)
      expect(wrapper.text()).toContain(asset.room_code)
      expect(wrapper.text()).toContain(`ID ${asset.id}`)
    }
    expect(wrapper.text()).toContain('First label position')
    expect(wrapper.get('[data-testid="download-asset-label-pdf"]').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('opens the printer from selected assets and an individual asset drawer', async () => {
    const assets = ['A105', 'A102'].map(
      (code) => DEMO_ROOMS.find((room) => room.room_code === code)!,
    )
    vi.mocked(spatialApi.getEquipmentCheckoutAssets).mockResolvedValue(assets.map((room) => ({
      asset_id: `EQ-${room.room_code}`,
      name: room.room_name,
      asset_type: 'Room equipment',
      serial_number: '',
      assigned_room_id: room.id,
      assigned_room_code: room.room_code,
      assigned_room_name: room.room_name,
      availability: 'available' as const,
      due_status: null,
      current_holder: null,
      checkout_due_date: null,
      current_loan_id: null,
    })))
    vi.mocked(spatialApi.getCheckoutAsset).mockResolvedValue({
      asset: assets[0],
      current_loan: null,
      history: [],
    })

    const checkout = mount(CheckoutCenter, {
      props: { live: true, rooms: assets, selectedRoomId: null },
    })
    await flushPromises()
    await checkout.get('[aria-label="Select A105 for label printing"]').setValue(true)
    await checkout.get('[data-testid="print-selected-asset-labels"]').trigger('click')
    expect(checkout.emitted('print-labels')).toEqual([[[assets[0].id]]])
    checkout.unmount()

    const drawer = mount(RoomDrawer, {
      props: { room: assets[0], workflows: [], live: true },
    })
    await flushPromises()
    await drawer.get('.asset-label-action button').trigger('click')
    expect(drawer.emitted('print-label')).toEqual([[assets[0]]])
    drawer.unmount()
  })

})
