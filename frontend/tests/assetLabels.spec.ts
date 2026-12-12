import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssetLabelPrinter from '../src/components/AssetLabelPrinter.vue'
import CheckoutCenter from '../src/components/CheckoutCenter.vue'
import { spatialApi } from '../src/services/api'
import type { CatalogAsset } from '../src/types/roomAudit'
import type { AssetLabelPreview, Room } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    previewAssetLabels: vi.fn(),
    downloadAssetLabelsPdf: vi.fn(),
    getEquipmentCheckoutAssets: vi.fn(),
    getEquipmentCheckoutAsset: vi.fn(),
    getEquipmentCheckoutLoans: vi.fn(),
    equipmentLoansCsvUrl: vi.fn(() => '/api/equipment-checkout/loans.csv'),
    equipmentAssetDetailUrl: vi.fn((assetId: string) => `/assets/${assetId}`),
  },
}))

afterEach(() => vi.unstubAllEnvs())

function a4Preview(assets: CatalogAsset[]): AssetLabelPreview {
  return {
    layout: 'sheet',
    paper_size: 'a4',
    labels: assets.map(({ asset_id, name }) => ({
      asset_id, name, asset_url: `http://localhost/assets/${asset_id}`, qr_svg: '<svg />',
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
}

describe('asset label printer', () => {
  it('requests and renders a preview when opened with selected assets', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    const longAssetName = 'Long-named equipment whose text must stay inside the label copy area'
    const assets = ['EQ-A105-001', 'EQ-A102-001', 'EQ-A201-001'].map((asset_id, index) => ({
      asset_id,
      name: index === 0 ? longAssetName : `Equipment ${index + 1}`,
      asset_type: 'Monitor',
      serial_number: `SN-${index + 1}`,
      assigned_room_id: index + 1,
      assigned_room_code: `A10${index + 1}`,
      assigned_room_name: `Room ${index + 1}`,
    }))
    vi.mocked(spatialApi.previewAssetLabels).mockResolvedValue(a4Preview(assets))

    const wrapper = mount(AssetLabelPrinter, { props: { assets } })
    await new Promise((resolve) => setTimeout(resolve, 350))
    await flushPromises()

    expect(spatialApi.previewAssetLabels).toHaveBeenCalledWith(expect.objectContaining({
      asset_ids: assets.map((asset) => asset.asset_id),
      base_url: 'https://api.example.test/spatial',
      layout: 'sheet',
      paper_size: 'a4',
      label_width_mm: 63.5,
      label_height_mm: 29.7,
      show_name: true,
      show_code: true,
    }))
    expect(wrapper.get('label.label-field-wide').text()).toContain('应用访问地址')
    expect((wrapper.get('input[type="url"]').element as HTMLInputElement).value).toBeTruthy()
    expect(wrapper.findAll('.label-preview-item:not(.empty)')).toHaveLength(3)
    const label = wrapper.get('.label-preview-item:not(.empty)')
    expect(label.get('.label-preview-copy strong').text()).toBe(longAssetName)
    const labelElement = label.element as HTMLElement
    const qrLeft = Number.parseFloat(labelElement.style.getPropertyValue('--qr-left'))
    const qrWidth = Number.parseFloat(labelElement.style.getPropertyValue('--qr-width'))
    const copyLeft = Number.parseFloat(labelElement.style.getPropertyValue('--copy-left'))
    expect(qrLeft + qrWidth).toBeLessThanOrEqual(copyLeft)
    expect(wrapper.get('[data-testid="print-asset-labels"]').text()).toContain('浏览器打印')
    wrapper.unmount()
  })

  it('moves overflow labels to a second page after selecting a larger size preset', async () => {
    const assets = Array.from({ length: 13 }, (_, index) => ({
      asset_id: `EQ-${index + 1}`, name: `Equipment ${index + 1}`, asset_type: 'Monitor',
      serial_number: null, assigned_room_id: null, assigned_room_code: null, assigned_room_name: null,
    }))
    const preview = a4Preview(assets)
    const previewApi = vi.mocked(spatialApi.previewAssetLabels)
    previewApi.mockResolvedValueOnce(preview).mockResolvedValueOnce({
      ...preview,
      label_width_mm: 70, label_height_mm: 40, columns: 2, rows: 6, labels_per_page: 12, pages: 2,
      margin_left_mm: 33.75, margin_top_mm: 20.75,
    })
    const wrapper = mount(AssetLabelPrinter, { props: { assets } })
    const heading = wrapper.get('.label-preview-heading')
    await vi.waitFor(() => expect(heading.text()).toContain('第 1 / 1 页'))

    await wrapper.get('[aria-label="标签尺寸预设"]').setValue('70x40')
    await vi.waitFor(() => expect(heading.text()).toContain('第 1 / 2 页'))
    expect(previewApi).toHaveBeenLastCalledWith(expect.objectContaining({ label_width_mm: 70, label_height_mm: 40 }))
    expect(wrapper.findAll('.label-preview-item:not(.empty)')).toHaveLength(12)

    await wrapper.get('[aria-label="预览分页"] button:last-child').trigger('click')
    expect(wrapper.findAll('.label-preview-copy span').map((code) => code.text())).toEqual(['资产编号 EQ-13'])
    wrapper.unmount()
  })

  it('preserves selection order across room filters when printing selected labels', async () => {
    const assets = ['EQ-A101-001', 'EQ-A102-001', 'EQ-A101-002', 'EQ-A102-002'].map((asset_id, index) => ({
      asset_id,
      name: `Equipment ${index + 1}`,
      asset_type: 'Monitor',
      serial_number: `SN-${index + 1}`,
      assigned_room_id: index % 2 + 1,
      assigned_room_code: `A10${index % 2 + 1}`,
      assigned_room_name: `Room ${index % 2 + 1}`,
      availability: 'available' as const,
      due_status: null,
      current_holder: null,
      checkout_due_date: null,
      current_loan_id: null,
    }))
    vi.mocked(spatialApi.getEquipmentCheckoutAssets).mockResolvedValue(assets)
    vi.mocked(spatialApi.getEquipmentCheckoutLoans).mockResolvedValue([])

    const checkout = mount(CheckoutCenter, {
      props: {
        live: true,
        rooms: [
          { id: 1, room_code: 'A101', room_name: 'Room 1' } as Room,
          { id: 2, room_code: 'A102', room_name: 'Room 2' } as Room,
        ],
        selectedRoomId: null,
      },
    })
    await flushPromises()
    await checkout.get('[aria-label="按房间筛选"]').setValue('2')
    expect(checkout.findAll('a.checkout-asset-link')).toHaveLength(2)
    await checkout.get('[aria-label="勾选 EQ-A102-001 打印标签"]').setValue(true)
    expect(checkout.findAll('a.checkout-asset-link')[0].attributes('href')).toBe('/assets/EQ-A102-001')
    await checkout.get('[aria-label="按房间筛选"]').setValue('1')
    await checkout.get('[aria-label="勾选 EQ-A101-001 打印标签"]').setValue(true)
    expect(checkout.text()).toContain('已勾选 2 台')
    await checkout.get('[data-testid="print-selected-asset-labels"]').trigger('click')
    expect(checkout.emitted('print-labels')).toEqual([[[assets[1], assets[0]]]])
    checkout.unmount()
  })

})
