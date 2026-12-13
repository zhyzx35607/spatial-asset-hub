import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import AssetModelPreview from '../src/components/AssetModelPreview.vue'
import type { AssetModelPreview as AssetModelPreviewData } from '../src/types/roomAssets'

const preview: AssetModelPreviewData = {
  filename: '设备外壳.obj',
  format: 'OBJ',
  thumbnail_url: '/api/asset-models/42/thumbnail',
  preview_url: '/api/asset-models/42/preview',
  download_url: '/api/asset-models/42/download',
  triangle_count: 12,
}

describe('资产模型列表预览', () => {
  it('不为没有模型的资产渲染预览', () => {
    const wrapper = mount(AssetModelPreview, { props: { preview: null, detailUrl: '/assets/EQ-42' } })

    expect(wrapper.find('.asset-model-preview').exists()).toBe(false)
  })

  it('使用 API 基础路径加载懒加载缩略图并链接到资产详情', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.test/spatial/')
    const wrapper = mount(AssetModelPreview, { props: { preview, detailUrl: '/assets/EQ-42' } })

    expect(wrapper.get('a').attributes('href')).toBe('/assets/EQ-42')
    expect(wrapper.get('img').attributes('src')).toBe('https://api.example.test/spatial/api/asset-models/42/thumbnail')
    expect(wrapper.get('img').attributes('loading')).toBe('lazy')
    expect(wrapper.text()).toContain('设备外壳.obj')
    expect(wrapper.text()).toContain('OBJ')
    wrapper.unmount()
    vi.unstubAllEnvs()
  })

  it('没有缩略图或缩略图加载失败时显示不支持预览提示', async () => {
    const noThumbnail = mount(AssetModelPreview, {
      props: { preview: { ...preview, thumbnail_url: null, preview_url: null, triangle_count: null }, detailUrl: '/assets/EQ-42' },
    })
    expect(noThumbnail.text()).toContain('暂不支持预览')
    noThumbnail.unmount()

    const wrapper = mount(AssetModelPreview, { props: { preview, detailUrl: '/assets/EQ-42' } })
    await wrapper.get('img').trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.text()).toContain('设备外壳.obj')
    expect(wrapper.text()).toContain('暂不支持预览')
  })
})
