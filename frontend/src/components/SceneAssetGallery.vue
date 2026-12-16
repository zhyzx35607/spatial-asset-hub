<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { RoomInventoryAsset } from '../types/roomAssets'

const props = defineProps<{
  assets: RoomInventoryAsset[]
  roomLabel: string
  roomId: number
  emptyMessage: string
}>()

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '')
const failedThumbnailIds = ref(new Set<string>())
const selectedModelAssetIds = ref(new Set<string>())
const downloadingRoomModels = ref(false)
const batchDownloadError = ref('')
const batchDownloadMessage = ref('')
const modelAssets = computed(() => props.assets.filter((asset) => asset.model_preview?.download_url))
let activeDownloadToken = 0

function downloadScope() {
  return JSON.stringify([props.roomId, modelAssets.value.map((asset) => asset.asset_id)])
}

watch(() => [props.roomId, props.assets] as const, () => {
  failedThumbnailIds.value = new Set()
  const visibleModelAssetIds = new Set(modelAssets.value.map((asset) => asset.asset_id))
  selectedModelAssetIds.value = new Set([...selectedModelAssetIds.value].filter((assetId) => visibleModelAssetIds.has(assetId)))
  batchDownloadError.value = ''
  batchDownloadMessage.value = ''
  activeDownloadToken += 1
  downloadingRoomModels.value = false
})

function mediaUrl(path: string) {
  if (/^https?:\/\//i.test(path) || path.startsWith('//')) return path
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`
}

function detailUrl(asset: RoomInventoryAsset) {
  return asset.asset_url || `/assets/${encodeURIComponent(asset.asset_id)}`
}

function markThumbnailFailed(assetId: string) {
  failedThumbnailIds.value = new Set([...failedThumbnailIds.value, assetId])
}

function placeholderReason(asset: RoomInventoryAsset) {
  if (!asset.model_preview) return '尚未关联模型原文件。'
  if (failedThumbnailIds.value.has(asset.asset_id)) return '预览图加载失败，可打开详情或下载原文件查看。'
  return '该文件暂不支持预览，可下载原文件查看。'
}

function availabilityLabel(asset: RoomInventoryAsset) {
  if (asset.due_status === 'overdue') return '已逾期'
  if (asset.due_status === 'upcoming') return '即将到期'
  return asset.availability === 'checked_out' ? '借用中' : '未借出'
}

function dimensionLabel(asset: RoomInventoryAsset) {
  const dimensions = asset.model_preview?.dimensions
  if (!Array.isArray(dimensions) || dimensions.length !== 3 || !dimensions.every((dimension) => Number.isFinite(dimension) && dimension >= 0)) return null
  const unitLabel = asset.model_preview?.unit_label?.trim()
  return `${dimensions.join(' × ')}${unitLabel ? ` ${unitLabel}` : ''}`
}

function updateModelSelection(assetId: string, event: Event) {
  const selected = new Set(selectedModelAssetIds.value)
  if ((event.target as HTMLInputElement).checked) selected.add(assetId)
  else selected.delete(assetId)
  selectedModelAssetIds.value = selected
  batchDownloadError.value = ''
  batchDownloadMessage.value = ''
}

function selectAllModels() {
  selectedModelAssetIds.value = new Set(modelAssets.value.map((asset) => asset.asset_id))
  batchDownloadError.value = ''
  batchDownloadMessage.value = ''
}

function clearModelSelection() {
  selectedModelAssetIds.value = new Set()
  batchDownloadError.value = ''
  batchDownloadMessage.value = ''
}

function responseFilename(headers: Headers, fallback: string) {
  const disposition = headers.get('Content-Disposition')
  if (!disposition) return fallback
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  const quotedName = disposition.match(/filename="([^"]+)"/i)?.[1]
  const plainName = disposition.match(/filename=([^;]+)/i)?.[1]?.trim()
  let filename = fallback
  try {
    filename = encodedName ? decodeURIComponent(encodedName.replace(/^"|"$/g, '')) : quotedName || plainName || fallback
  } catch {
    filename = quotedName || plainName || fallback
  }
  return filename.replace(/\\/g, '/').split('/').pop() || fallback
}

async function responseError(response: Response) {
  let message = `HTTP ${response.status}`
  try {
    const error = await response.json()
    const detail = error?.detail
    if (typeof detail === 'string') message = detail
    else if (detail && typeof detail === 'object' && 'message' in detail) message = String(detail.message)
  } catch {
  }
  return new Error(message)
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}

async function downloadRoomModels() {
  if (downloadingRoomModels.value) return
  const visibleModelAssetIds = new Set(modelAssets.value.map((asset) => asset.asset_id))
  const assetIds = [...selectedModelAssetIds.value].filter((assetId) => visibleModelAssetIds.has(assetId))
  if (!assetIds.length) {
    selectedModelAssetIds.value = new Set()
    batchDownloadError.value = modelAssets.value.length ? '请先选择当前筛选下可下载的模型。' : ''
    batchDownloadMessage.value = ''
    return
  }

  selectedModelAssetIds.value = new Set(assetIds)
  downloadingRoomModels.value = true
  batchDownloadError.value = ''
  batchDownloadMessage.value = ''
  const requestToken = ++activeDownloadToken
  const requestScope = downloadScope()
  const roomId = props.roomId
  try {
    const response = await fetch(`${API_BASE}/api/rooms/${roomId}/model-files/batch-download`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_ids: assetIds }),
    })
    if (!response.ok) throw await responseError(response)
    const blob = await response.blob()
    const filename = responseFilename(response.headers, `房间${roomId}-模型文件.zip`)
    if (requestToken !== activeDownloadToken || requestScope !== downloadScope()) return
    saveBlob(blob, filename)
    if (requestToken === activeDownloadToken && requestScope === downloadScope()) {
      batchDownloadMessage.value = `已下载所选 ${assetIds.length} 个可见关联模型：${filename}。`
    }
  } catch (error) {
    if (requestToken === activeDownloadToken && requestScope === downloadScope()) {
      batchDownloadError.value = (error as Error).message || '无法下载当前房间的模型文件。'
    }
  } finally {
    if (requestToken === activeDownloadToken && requestScope === downloadScope()) {
      downloadingRoomModels.value = false
    }
  }
}
</script>

<template>
  <section class="scene-asset-gallery" data-testid="scene-asset-gallery" aria-labelledby="scene-asset-gallery-title">
    <header class="gallery-heading">
      <div>
        <p class="gallery-eyebrow">房间场景 · 关联资产</p>
        <h3 id="scene-asset-gallery-title">场景资产预览画廊</h3>
        <p class="gallery-description">{{ roomLabel }} · 与下方清单同步，跟随房间、设备状态和标签筛选。</p>
      </div>
      <span class="gallery-count" aria-live="polite">{{ assets.length }} 项资产</span>
    </header>

    <div class="gallery-batch-download">
      <span v-if="modelAssets.length" class="gallery-batch-download-hint">{{ selectedModelAssetIds.size ? `已选 ${selectedModelAssetIds.size} / ${modelAssets.length} 个可见关联模型` : `请选择要下载的模型 · 已选 0 / ${modelAssets.length} 个可见关联模型` }}</span>
      <span v-else class="gallery-batch-download-hint" data-testid="scene-asset-no-downloadable-models">当前筛选下没有可下载的关联模型</span>
      <button v-if="modelAssets.length" type="button" class="gallery-selection-action" :disabled="selectedModelAssetIds.size === modelAssets.length" @click="selectAllModels">全选模型</button>
      <button v-if="selectedModelAssetIds.size" type="button" class="gallery-selection-action" @click="clearModelSelection">清空选择</button>
      <button
        type="button"
        class="gallery-download-all"
        data-testid="scene-asset-download-selected-models"
        :disabled="!selectedModelAssetIds.size || downloadingRoomModels"
        :title="selectedModelAssetIds.size ? `打包下载所选 ${selectedModelAssetIds.size} 个可见关联模型` : modelAssets.length ? '请先选择要下载的模型' : '当前筛选下没有可下载的关联模型'"
        @click="downloadRoomModels"
      >
        {{ downloadingRoomModels ? '正在打包下载…' : '下载所选模型 ZIP' }}
      </button>
    </div>
    <p v-if="batchDownloadError" class="gallery-download-feedback error" data-testid="scene-asset-batch-download-error" role="alert">{{ batchDownloadError }}</p>
    <p v-if="batchDownloadMessage" class="gallery-download-feedback" role="status">{{ batchDownloadMessage }}</p>

    <p v-if="!assets.length" class="gallery-empty" data-testid="scene-asset-gallery-empty" role="status">{{ emptyMessage }}</p>
    <div v-else class="gallery-grid">
      <article
        v-for="asset in assets"
        :key="asset.asset_id"
        class="scene-asset-card"
        data-testid="scene-asset-card"
        :data-asset-id="asset.asset_id"
      >
        <a class="gallery-preview" :href="detailUrl(asset)" target="_blank" rel="noopener" :title="`打开 ${asset.name} 的资产详情`">
          <img
            v-if="asset.model_preview?.thumbnail_url && !failedThumbnailIds.has(asset.asset_id)"
            :src="mediaUrl(asset.model_preview.thumbnail_url)"
            :alt="`${asset.name}（${asset.asset_id}）模型预览`"
            loading="lazy"
            @error="markThumbnailFailed(asset.asset_id)"
          >
          <span v-else class="gallery-placeholder" data-testid="scene-asset-thumbnail-placeholder">
            <svg viewBox="0 0 64 64" width="44" height="44" fill="none" aria-hidden="true">
              <path d="m32 7 22 12v26L32 57 10 45V19L32 7Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
              <path d="m10 19 22 13 22-13M32 32v25M21 13l22 13" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
            </svg>
            <strong>暂无预览图</strong>
            <span>{{ placeholderReason(asset) }}</span>
          </span>
          <span v-if="asset.model_preview" class="gallery-format">{{ asset.model_preview.format }}</span>
        </a>

        <div class="gallery-card-body">
          <div class="gallery-card-heading">
            <div class="gallery-asset-identity">
              <h4><a :href="detailUrl(asset)" target="_blank" rel="noopener">{{ asset.name }}</a></h4>
              <span class="gallery-asset-id">{{ asset.asset_id }}</span>
            </div>
            <span class="gallery-status" :class="{ borrowed: asset.availability === 'checked_out', overdue: asset.due_status === 'overdue' }">{{ availabilityLabel(asset) }}</span>
          </div>
          <label v-if="asset.model_preview?.download_url" class="gallery-model-select">
            <input
              type="checkbox"
              :data-testid="`scene-asset-select-model-${asset.asset_id}`"
              :aria-label="`选择 ${asset.name} 的模型`"
              :checked="selectedModelAssetIds.has(asset.asset_id)"
              @change="updateModelSelection(asset.asset_id, $event)"
            >
            <span>加入模型 ZIP</span>
          </label>
          <dl class="gallery-asset-details">
            <dt>资产类型</dt><dd>{{ asset.asset_type || '未填写' }}</dd>
            <template v-if="asset.serial_number"><dt>序列号</dt><dd>{{ asset.serial_number }}</dd></template>
            <dt>模型文件</dt><dd>{{ asset.model_preview?.filename || '未关联模型' }}</dd>
            <template v-if="dimensionLabel(asset)"><dt>模型尺寸</dt><dd>{{ dimensionLabel(asset) }}</dd></template>
          </dl>
          <div v-if="asset.tags?.length" class="gallery-tags" aria-label="资产标签">
            <span v-for="tag in asset.tags" :key="tag">{{ tag }}</span>
          </div>
          <footer class="gallery-card-actions">
            <a :href="detailUrl(asset)" target="_blank" rel="noopener">打开详情 ↗</a>
            <a
              v-if="asset.model_preview?.download_url"
              :data-testid="`scene-asset-download-${asset.asset_id}`"
              class="gallery-download"
              :href="mediaUrl(asset.model_preview.download_url)"
              :download="asset.model_preview.filename"
            >
              下载原文件
            </a>
            <button
              v-else
              :data-testid="`scene-asset-download-${asset.asset_id}`"
              class="gallery-download"
              type="button"
              disabled
              title="尚未关联模型原文件"
            >
              下载原文件
            </button>
          </footer>
        </div>
      </article>
    </div>
  </section>
</template>

<style scoped>
.scene-asset-gallery { display: grid; gap: 16px; padding: 18px; border: 1px solid #dce7e0; border-radius: 12px; background: #f7faf8; }
.gallery-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; }
.gallery-eyebrow { margin: 0 0 5px; color: #71847b; font-size: 11px; letter-spacing: .08em; }
.gallery-heading h3 { margin: 0; color: #2d493b; font-size: 17px; }
.gallery-description { margin: 7px 0 0; color: #71827a; font-size: 12px; line-height: 1.6; }
.gallery-count { flex-shrink: 0; padding: 6px 10px; border: 1px solid #d8e6dd; border-radius: 16px; background: #fff; color: #47745c; font-size: 12px; }
.gallery-batch-download { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.gallery-download-all { min-height: 36px; padding: 0 13px; border: 1px solid #bed6c7; border-radius: 7px; background: #eaf4ed; color: #2e6849; font: inherit; font-size: 12px; font-weight: 650; cursor: pointer; }
.gallery-download-all:hover:not(:disabled) { border-color: #8fb59c; background: #e0efe4; }
.gallery-download-all:disabled { opacity: .55; cursor: not-allowed; }
.gallery-selection-action { padding: 0; border: 0; background: transparent; color: #47745c; font: inherit; font-size: 11px; cursor: pointer; }
.gallery-selection-action:disabled { opacity: .5; cursor: default; }
.gallery-batch-download-hint { color: #71827a; font-size: 11px; }
.gallery-download-feedback { margin: 0; color: #47745c; font-size: 12px; }
.gallery-download-feedback.error { color: #ab483e; }
.gallery-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(240px, 100%), 1fr)); gap: 16px; }
.scene-asset-card { display: flex; flex-direction: column; min-width: 0; overflow: hidden; border: 1px solid #dce6df; border-radius: 10px; background: #fff; }
.gallery-preview { position: relative; display: grid; place-items: center; aspect-ratio: 16 / 10; border-bottom: 1px solid #e4ece7; background: #f0f5f2; color: #748f80; text-decoration: none; }
.gallery-preview img { display: block; width: 100%; height: 100%; min-height: 0; object-fit: contain; }
.gallery-preview:hover { background: #eaf2ed; }
.gallery-placeholder { display: grid; justify-items: center; gap: 8px; padding: 20px 16px; text-align: center; }
.gallery-placeholder strong { color: #657e70; font-size: 13px; font-weight: 500; }
.gallery-placeholder > span { max-width: 24em; color: #819388; font-size: 11px; line-height: 1.5; }
.gallery-format { position: absolute; top: 10px; left: 10px; padding: 4px 7px; border: 1px solid #dce7e0; border-radius: 5px; background: #fffffff0; color: #567761; font-size: 10px; font-weight: 650; }
.gallery-card-body { display: flex; flex: 1; flex-direction: column; gap: 13px; padding: 14px; }
.gallery-card-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.gallery-asset-identity { min-width: 0; }
.gallery-asset-identity h4 { margin: 0; font-size: 14px; line-height: 1.5; overflow-wrap: anywhere; }
.gallery-asset-identity h4 a { color: #2a4436; text-decoration: none; }
.gallery-asset-identity h4 a:hover, .gallery-card-actions a:hover { text-decoration: underline; }
.gallery-asset-id { display: block; margin-top: 3px; color: #6f8578; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; overflow-wrap: anywhere; }
.gallery-model-select { display: inline-flex; align-items: center; align-self: flex-start; gap: 6px; color: #557461; font-size: 11px; cursor: pointer; }
.gallery-model-select input { accent-color: #34785a; }
.gallery-status { flex-shrink: 0; margin-top: 2px; padding: 4px 7px; border-radius: 12px; background: #edf5ef; color: #397050; font-size: 10px; }
.gallery-status.borrowed { background: #fff4e7; color: #98601e; }
.gallery-status.overdue { background: #fff0ee; color: #ab483e; }
.gallery-asset-details { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 7px 10px; margin: 0; font-size: 11px; line-height: 1.5; }
.gallery-asset-details dt { color: #819087; }
.gallery-asset-details dd { margin: 0; color: #50685a; overflow-wrap: anywhere; }
.gallery-tags { display: flex; flex-wrap: wrap; gap: 5px; }
.gallery-tags span { max-width: 100%; padding: 3px 6px; border-radius: 4px; background: #f0f6f2; color: #5b7c66; font-size: 10px; overflow-wrap: anywhere; }
.gallery-card-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; margin-top: auto; padding-top: 12px; border-top: 1px solid #edf1ee; }
.gallery-card-actions a { color: #47745c; font-size: 11px; text-decoration: none; }
.gallery-card-actions .gallery-download { display: inline-flex; align-items: center; min-height: 34px; padding: 0 11px; border: 1px solid #d2e2d7; border-radius: 7px; background: #f5faf7; color: #347257; font: inherit; font-size: 11px; font-weight: 600; cursor: pointer; }
.gallery-card-actions .gallery-download:hover:not(:disabled) { border-color: #9dbda9; background: #edf6f0; text-decoration: none; }
.gallery-card-actions button:disabled { opacity: .55; cursor: not-allowed; }
.gallery-preview:focus-visible, .gallery-card-actions button:focus-visible, .gallery-card-actions a:focus-visible, .gallery-asset-identity a:focus-visible, .gallery-download-all:focus-visible { outline: 2px solid #34785a; outline-offset: 3px; }
.gallery-empty { margin: 0; padding: 32px 16px; border: 1px dashed #d6e3da; border-radius: 9px; background: #fff; color: #74847d; text-align: center; font-size: 13px; line-height: 1.7; }
@media (max-width: 650px) { .scene-asset-gallery { padding: 14px; } .gallery-heading { flex-direction: column; gap: 10px; } .gallery-count { align-self: flex-start; } }
</style>
