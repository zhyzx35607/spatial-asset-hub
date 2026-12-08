import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import AssetLabelPrinter from '../src/components/AssetLabelPrinter.vue'
import { spatialApi } from '../src/services/api'
import { DEMO_ROOMS } from '../src/data/demoFallback'
import type { AssetLabelPreview } from '../src/types/spatial'

vi.mock('../src/services/api', () => ({
  spatialApi: {
    previewAssetLabels: vi.fn(),
    downloadAssetLabelsPdf: vi.fn(),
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
      label_width_mm: 63.5,
      label_height_mm: 29.7,
      show_name: true,
      show_code: true,
    }))
    expect(wrapper.findAll('.label-preview-item:not(.empty)')).toHaveLength(3)
    expect(wrapper.get('[data-testid="print-asset-labels"]').text()).toContain('浏览器打印')
    wrapper.unmount()
  })
})
