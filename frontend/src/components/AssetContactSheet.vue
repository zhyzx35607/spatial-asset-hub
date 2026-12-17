<script setup lang="ts">
import { ref, watch } from 'vue'
import type { RoomInventoryAsset } from '../types/roomAssets'

const props = defineProps<{
  assets: RoomInventoryAsset[]
  roomLabel?: string
}>()

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '')
const thumbnailVersion = ref(Date.now())
const failedThumbnailUrls = ref(new Set<string>())
const downloading = ref(false)
const downloadError = ref('')

watch(() => props.assets, () => {
  thumbnailVersion.value += 1
  failedThumbnailUrls.value = new Set()
})

function thumbnailUrl(asset: RoomInventoryAsset) {
  const thumbnailPath = asset.image_preview?.thumbnail_url || asset.model_preview?.thumbnail_url
  if (!thumbnailPath) return null
  const url = `${API_BASE}${thumbnailPath}`
  if (!asset.image_preview) return url
  return `${url}${url.includes('?') ? '&' : '?'}contact_sheet_version=${thumbnailVersion.value}`
}

function isThumbnailFailed(asset: RoomInventoryAsset) {
  return failedThumbnailUrls.value.has(thumbnailUrl(asset) || '')
}

function markThumbnailFailed(asset: RoomInventoryAsset) {
  const url = thumbnailUrl(asset)
  if (url) failedThumbnailUrls.value = new Set([...failedThumbnailUrls.value, url])
}

function assetDetailUrl(asset: RoomInventoryAsset) {
  return asset.asset_url || `/assets/${encodeURIComponent(asset.asset_id)}`
}

function absoluteAssetDetailUrl(asset: RoomInventoryAsset) {
  const link = document.createElement('a')
  link.href = assetDetailUrl(asset)
  return link.href
}

function escapeXml(value: string) {
  return value.replace(/[<>&'\"]/g, (character) => {
    const entities: Record<string, string> = {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '\"': '&quot;',
      "'": '&apos;',
    }
    return entities[character]
  })
}

function arrayBufferToBase64(buffer: ArrayBuffer) {
  const bytes = new Uint8Array(buffer)
  const chunks: string[] = []
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    chunks.push(String.fromCharCode(...bytes.subarray(offset, Math.min(offset + 0x8000, bytes.length))))
  }
  return btoa(chunks.join(''))
}

async function fetchThumbnailDataUri(asset: RoomInventoryAsset) {
  const url = thumbnailUrl(asset)
  if (!url) return null

  const response = await fetch(url, { cache: 'no-store' })
  if (!response.ok) throw new Error(`无法读取 ${asset.name} 的预览图。`)

  const blob = await response.blob()
  if (blob.type && !blob.type.startsWith('image/')) throw new Error(`设备「${asset.name}」的预览文件不是图像。`)
  const mimeType = blob.type || 'image/png'
  return `data:${mimeType};base64,${arrayBufferToBase64(await blob.arrayBuffer())}`
}

function nameLines(name: string) {
  const characters = Array.from(name)
  const lines: string[] = []
  for (let offset = 0; offset < characters.length; offset += 16) {
    lines.push(characters.slice(offset, offset + 16).join(''))
  }
  return lines
}

function buildSvg(items: Array<{ asset: RoomInventoryAsset; imageDataUri: string | null }>) {
  const columns = 3
  const margin = 28
  const cardWidth = 252
  const gap = 16
  const headerHeight = 86
  const width = margin * 2 + columns * cardWidth + (columns - 1) * gap
  const rows = Math.ceil(items.length / columns)
  const rowHeights = Array.from({ length: rows }, (_, rowIndex) => Math.max(
    232,
    ...items.slice(rowIndex * columns, (rowIndex + 1) * columns).map(({ asset }) => 196 + nameLines(asset.name).length * 18),
  ))
  const height = margin + headerHeight + rowHeights.reduce((total, rowHeight) => total + rowHeight, 0) + (rows - 1) * gap + margin
  const roomLabel = escapeXml(props.roomLabel || '当前房间')

  const cards = items.map(({ asset, imageDataUri }, index) => {
    const column = index % columns
    const row = Math.floor(index / columns)
    const cardHeight = rowHeights[row]
    const x = margin + column * (cardWidth + gap)
    const y = margin + headerHeight + rowHeights.slice(0, row).reduce((total, rowHeight) => total + rowHeight + gap, 0)
    const imageX = x + 12
    const imageY = y + 12
    const imageWidth = cardWidth - 24
    const imageHeight = 132
    const lines = nameLines(asset.name)
    const nameText = lines.map((line, lineIndex) =>
      `<tspan x="${x + 12}" dy="${lineIndex === 0 ? 0 : 18}">${escapeXml(line)}</tspan>`,
    ).join('')
    const imageMarkup = imageDataUri
      ? `<image href="${imageDataUri}" x="${imageX}" y="${imageY}" width="${imageWidth}" height="${imageHeight}" preserveAspectRatio="xMidYMid meet"/>`
      : `<text x="${x + cardWidth / 2}" y="${imageY + imageHeight / 2 + 5}" text-anchor="middle" fill="#829088" font-size="13">暂无预览图</text>`

    return `<a href="${escapeXml(absoluteAssetDetailUrl(asset))}" target="_blank" rel="noopener"><g><title>${escapeXml(asset.name)} · ${escapeXml(asset.asset_id)}</title><rect x="${x}" y="${y}" width="${cardWidth}" height="${cardHeight}" rx="12" fill="#ffffff" stroke="#dce7e0"/><rect x="${imageX}" y="${imageY}" width="${imageWidth}" height="${imageHeight}" rx="8" fill="#f4f7f5"/>${imageMarkup}<text x="${x + 12}" y="${y + 169}" fill="#263d33" font-family="Arial, sans-serif" font-size="14" font-weight="600">${nameText}</text><text x="${x + 12}" y="${y + cardHeight - 19}" fill="#60736b" font-family="Arial, sans-serif" font-size="11">${escapeXml(asset.asset_id)}</text></g></a>`
  }).join('')

  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><rect width="100%" height="100%" fill="#f7faf8"/><text x="${margin}" y="${margin + 25}" fill="#243a32" font-family="Arial, sans-serif" font-size="21" font-weight="700">设备联系表</text><text x="${margin}" y="${margin + 51}" fill="#60736b" font-family="Arial, sans-serif" font-size="12">${roomLabel} · ${items.length} 台设备</text>${cards}</svg>`
}

async function downloadContactSheet() {
  if (!props.assets.length || downloading.value) return
  downloading.value = true
  downloadError.value = ''
  try {
    const items = await Promise.all(props.assets.map(async (asset) => ({
      asset,
      imageDataUri: await fetchThumbnailDataUri(asset),
    })))
    const svg = buildSvg(items)
    const objectUrl = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = '设备联系表.svg'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
  } catch (error) {
    downloadError.value = error instanceof Error ? error.message : '联系表生成失败，请稍后重试。'
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <section class="contact-sheet" data-testid="asset-contact-sheet" aria-labelledby="contact-sheet-title">
    <header class="contact-sheet-heading">
      <div>
        <h3 id="contact-sheet-title">设备联系表</h3>
        <p>{{ assets.length ? `已选择 ${assets.length} 台设备，预览图将随 SVG 一起下载。` : '在清单中勾选设备，预览并生成可分享的联系表。' }}</p>
        <p>支持图片原文件和模型预览；点击缩略图或名称可打开资产详情。</p>
      </div>
      <button
        data-testid="download-asset-contact-sheet"
        type="button"
        class="download-button"
        :disabled="!assets.length || downloading"
        @click="downloadContactSheet"
      >
        {{ downloading ? '正在生成…' : '下载 SVG 联系表' }}
      </button>
    </header>

    <p v-if="downloadError" class="download-error" role="alert">{{ downloadError }}</p>

    <div v-if="assets.length" class="contact-sheet-grid">
      <article v-for="asset in assets" :key="asset.asset_id" class="contact-sheet-card">
        <a
          class="contact-sheet-link"
          :href="assetDetailUrl(asset)"
          :aria-label="`打开 ${asset.name}（${asset.asset_id}）的资产详情`"
          target="_blank"
          rel="noopener"
        >
          <div class="thumbnail-frame">
            <img
              v-if="thumbnailUrl(asset) && !isThumbnailFailed(asset)"
              :src="thumbnailUrl(asset) || undefined"
              :alt="`${asset.name} 预览图`"
              loading="lazy"
              @error="markThumbnailFailed(asset)"
            >
            <span v-else class="thumbnail-placeholder">暂无预览图</span>
          </div>
          <strong>{{ asset.name }}</strong>
        </a>
        <span class="asset-id">{{ asset.asset_id }}</span>
      </article>
    </div>
    <p v-else class="contact-sheet-empty">尚未选择设备。使用清单中的“联系表”勾选框添加设备。</p>
  </section>
</template>

<style scoped>
.contact-sheet { display: grid; gap: 14px; padding: 16px; border: 1px solid #dce7e0; border-radius: 12px; background: #fbfdfc; }
.contact-sheet-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.contact-sheet-heading h3 { margin: 0; color: #2b4639; font-size: 16px; }
.contact-sheet-heading p { margin: 5px 0 0; color: #75857e; font-size: 12px; }
.download-button { min-height: 36px; padding: 0 13px; border: 1px solid #317257; border-radius: 8px; background: #34785a; color: white; font: inherit; font-size: 12px; font-weight: 650; cursor: pointer; white-space: nowrap; }
.download-button:disabled { opacity: .55; cursor: wait; }
.contact-sheet-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 10px; }
.contact-sheet-card { display: grid; gap: 5px; min-width: 0; padding: 9px; border: 1px solid #e1e9e4; border-radius: 9px; background: #fff; }
.contact-sheet-link { display: grid; gap: 5px; min-width: 0; color: inherit; text-decoration: none; }
.contact-sheet-link:hover strong { text-decoration: underline; }
.contact-sheet-link:focus-visible { outline: 2px solid #34785a; outline-offset: 3px; border-radius: 6px; }
.thumbnail-frame { display: grid; place-items: center; height: 116px; overflow: hidden; border-radius: 6px; background: #f4f7f5; }
.thumbnail-frame img { width: 100%; height: 100%; object-fit: contain; }
.thumbnail-placeholder { color: #829088; font-size: 11px; }
.contact-sheet-card strong { overflow-wrap: anywhere; color: #30483b; font-size: 12px; }
.asset-id { overflow: hidden; color: #71827a; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.contact-sheet-empty { margin: 0; padding: 14px; border: 1px dashed #dce6e0; border-radius: 8px; color: #74847d; text-align: center; font-size: 12px; }
.download-error { margin: 0; color: #a84238; font-size: 12px; }
@media (max-width: 600px) { .contact-sheet-heading { align-items: stretch; flex-direction: column; } .download-button { width: 100%; } }
</style>
