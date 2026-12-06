<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type { CatalogAsset } from '../types/roomAudit'
import type { AssetLabelPreview, AssetLabelRecord, AssetLabelRequest } from '../types/spatial'

const props = defineProps<{ assets: CatalogAsset[] }>()
const emit = defineEmits<{ (event: 'close'): void }>()

const layout = ref<'small' | 'sheet'>('sheet')
const paperSize = ref<'a4' | 'letter'>('a4')
const startPosition = ref(1)
const baseUrl = ref(defaultBaseUrl())
const preview = ref<AssetLabelPreview | null>(null)
const previewError = ref('')
const previewLoading = ref(false)
const downloadLoading = ref(false)
const currentPage = ref(0)
let previewTimer: ReturnType<typeof setTimeout> | undefined
let previewRequest = 0

const assetIds = computed(() => props.assets.map((asset) => asset.asset_id))
const requestPayload = computed<AssetLabelRequest>(() => ({
  asset_ids: assetIds.value,
  base_url: baseUrl.value.trim(),
  layout: layout.value,
  paper_size: paperSize.value,
  start_position: startPosition.value,
}))

const pageCount = computed(() => {
  if (!preview.value) return 1
  if (preview.value.pages) return preview.value.pages
  if (preview.value.layout === 'small') return Math.max(1, preview.value.labels.length)
  const slots = preview.value.labels_per_page || preview.value.columns * preview.value.rows
  return Math.max(1, Math.ceil((preview.value.start_position - 1 + preview.value.labels.length) / slots))
})

const visibleSlots = computed<Array<AssetLabelRecord | null>>(() => {
  const page = preview.value
  if (!page) return []
  const capacity = page.labels_per_page || page.columns * page.rows
  if (page.layout === 'small') return [page.labels[currentPage.value] ?? null]

  const firstPageOffset = page.start_position - 1
  const firstLabelIndex = currentPage.value === 0
    ? 0
    : capacity - firstPageOffset + (currentPage.value - 1) * capacity
  const cells: Array<AssetLabelRecord | null> = Array.from({ length: capacity }, () => null)
  const firstCell = currentPage.value === 0 ? firstPageOffset : 0
  for (let cellIndex = firstCell; cellIndex < capacity; cellIndex += 1) {
    const label = page.labels[firstLabelIndex + cellIndex - firstCell]
    if (!label) break
    cells[cellIndex] = label
  }
  return cells
})

const pageStyle = computed(() => {
  const page = preview.value
  if (!page) return {}
  return { aspectRatio: `${page.page_width_mm} / ${page.page_height_mm}` }
})

const gridStyle = computed(() => ({
  gridTemplateColumns: `repeat(${preview.value?.columns ?? 1}, minmax(0, 1fr))`,
  gridTemplateRows: `repeat(${preview.value?.rows ?? 1}, minmax(0, 1fr))`,
}))

watch(requestPayload, () => {
  preview.value = null
  previewError.value = ''
  if (previewTimer) clearTimeout(previewTimer)
  const requestNumber = ++previewRequest
  previewTimer = setTimeout(() => void loadPreview(requestNumber), 300)
}, { immediate: true })

watch([layout, paperSize], () => {
  const positionLimit = paperSize.value === 'a4' ? 27 : 30
  if (layout.value === 'sheet' && startPosition.value > positionLimit) startPosition.value = 1
})

onBeforeUnmount(() => {
  if (previewTimer) clearTimeout(previewTimer)
})

function defaultBaseUrl(): string {
  const configured = import.meta.env.VITE_APP_BASE_URL?.trim()
  if (configured) return configured
  const url = new URL(window.location.href)
  url.search = ''
  url.hash = ''
  return url.toString()
}

async function loadPreview(requestNumber: number) {
  if (!assetIds.value.length || !requestPayload.value.base_url) return
  previewLoading.value = true
  previewError.value = ''
  try {
    const result = await spatialApi.previewAssetLabels(requestPayload.value)
    if (requestNumber !== previewRequest) return
    preview.value = result
    currentPage.value = 0
  } catch (error) {
    if (requestNumber !== previewRequest) return
    preview.value = null
    previewError.value = (error as Error).message || 'Could not prepare the label preview.'
  } finally {
    if (requestNumber === previewRequest) previewLoading.value = false
  }
}

async function downloadPdf() {
  downloadLoading.value = true
  previewError.value = ''
  try {
    const pdf = await spatialApi.downloadAssetLabelsPdf(requestPayload.value)
    const objectUrl = URL.createObjectURL(pdf)
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = 'asset-labels.pdf'
    link.click()
    URL.revokeObjectURL(objectUrl)
  } catch (error) {
    previewError.value = (error as Error).message || 'Could not download the label PDF.'
  } finally {
    downloadLoading.value = false
  }
}
</script>

<template>
  <div class="label-modal-backdrop" @click.self="emit('close')">
    <section class="label-modal" role="dialog" aria-modal="true" aria-labelledby="asset-label-title">
      <header class="label-modal-header">
        <div>
          <h2 id="asset-label-title">Print asset labels</h2>
          <p>{{ assets.length }} asset{{ assets.length === 1 ? '' : 's' }} · IDs and QR links use the selected record order.</p>
        </div>
        <button class="btn-icon" type="button" aria-label="Close label printer" @click="emit('close')">✕</button>
      </header>

      <div class="label-modal-content">
        <section class="label-options" aria-label="Label options">
          <label class="label-field label-field-wide">
            <span>Application base URL</span>
            <input v-model="baseUrl" class="input-text" type="url" autocomplete="url" spellcheck="false">
            <small>Scanned codes open the existing asset record in this app.</small>
          </label>

          <fieldset class="label-layout-options">
            <legend>Label layout</legend>
            <label><input v-model="layout" type="radio" value="small"> Small 50 × 30 mm</label>
            <label><input v-model="layout" type="radio" value="sheet"> Label sheet</label>
          </fieldset>

          <label v-if="layout === 'sheet'" class="label-field">
            <span>Paper</span>
            <select v-model="paperSize" class="input-select">
              <option value="a4">A4</option>
              <option value="letter">Letter</option>
            </select>
          </label>

          <label v-if="layout === 'sheet'" class="label-field">
            <span>First label position</span>
            <select v-model.number="startPosition" class="input-select">
              <option v-for="position in (preview?.labels_per_page || (paperSize === 'a4' ? 27 : 30))" :key="position" :value="position">{{ position }}</option>
            </select>
          </label>

          <div class="label-asset-list">
            <strong>Selected assets</strong>
            <ol>
              <li v-for="asset in assets" :key="asset.asset_id">
                <span>{{ asset.name }}</span>
                <code>{{ asset.asset_id }} · {{ asset.asset_type }}</code>
              </li>
            </ol>
          </div>
          <p v-if="previewError" class="label-error" role="alert">{{ previewError }}</p>
        </section>

        <section class="label-preview-panel" aria-label="Print preview">
          <div class="label-preview-heading">
            <strong>Print preview</strong>
            <span v-if="preview">Page {{ currentPage + 1 }} of {{ pageCount }}</span>
            <span v-else-if="previewLoading">Preparing…</span>
          </div>
          <div v-if="preview" class="label-page-wrap">
            <div class="label-preview-page" :style="pageStyle">
              <div class="label-preview-grid" :style="gridStyle">
                <article v-for="(label, index) in visibleSlots" :key="label?.asset_id ?? `empty-${index}`" class="label-preview-item" :class="{ empty: !label }">
                  <template v-if="label">
                    <div class="label-preview-qr" v-html="label.qr_svg" />
                    <div class="label-preview-copy">
                      <strong>{{ label.name }}</strong>
                      <span>{{ label.asset_type }}</span>
                      <code>{{ label.asset_id }}</code>
                    </div>
                  </template>
                </article>
              </div>
            </div>
          </div>
          <div v-else class="label-preview-empty">
            <span v-if="previewLoading">Generating QR labels…</span>
            <span v-else>Enter an application URL to preview the labels.</span>
          </div>
          <nav v-if="pageCount > 1" class="label-preview-pages" aria-label="Preview pages">
            <button class="btn btn-outline btn-xs" type="button" :disabled="currentPage === 0" @click="currentPage -= 1">Previous</button>
            <button class="btn btn-outline btn-xs" type="button" :disabled="currentPage + 1 >= pageCount" @click="currentPage += 1">Next</button>
          </nav>
        </section>
      </div>

      <footer class="label-modal-footer">
        <button class="btn btn-outline" type="button" @click="emit('close')">Close</button>
        <button class="btn btn-primary" data-testid="download-asset-label-pdf" type="button" :disabled="!preview || downloadLoading" @click="downloadPdf">
          {{ downloadLoading ? 'Creating PDF…' : 'Download PDF' }}
        </button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.label-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: grid;
  place-items: center;
  padding: 18px;
  background: rgb(15 23 42 / 55%);
}

.label-modal {
  display: flex;
  flex-direction: column;
  width: min(1120px, 98vw);
  max-height: 94vh;
  overflow: hidden;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 20px 70px rgb(15 23 42 / 28%);
}

.label-modal-header,
.label-modal-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px;
}

.label-modal-header {
  border-bottom: 1px solid #e5e9ec;
}

.label-modal-header h2 {
  margin: 0 0 4px;
  font-size: 19px;
}

.label-modal-header p {
  margin: 0;
  color: #64748b;
  font-size: 12px;
}

.label-modal-content {
  display: grid;
  grid-template-columns: minmax(260px, 340px) minmax(0, 1fr);
  min-height: 0;
  overflow: auto;
}

.label-options {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px;
  border-right: 1px solid #e5e9ec;
}

.label-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  color: #334155;
  font-size: 12px;
  font-weight: 650;
}

.label-field-wide {
  width: 100%;
}

.label-field small {
  color: #64748b;
  font-weight: 400;
  line-height: 1.45;
}

.label-layout-options {
  display: flex;
  gap: 14px;
  margin: 0;
  padding: 0;
  border: 0;
  color: #334155;
  font-size: 12px;
}

.label-layout-options legend {
  margin-bottom: 7px;
  font-weight: 700;
}

.label-layout-options label {
  display: flex;
  align-items: center;
  gap: 6px;
}

.label-layout-options input {
  accent-color: var(--primary);
}

.label-asset-list {
  padding-top: 2px;
  color: #334155;
  font-size: 12px;
}

.label-asset-list ol {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 230px;
  overflow: auto;
  margin: 8px 0 0;
  padding-left: 22px;
}

.label-asset-list li {
  padding-left: 3px;
}

.label-asset-list li span,
.label-asset-list li code {
  display: block;
}

.label-asset-list li code {
  margin-top: 2px;
  color: #64748b;
  font-size: 10px;
}

.label-preview-panel {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 420px;
  padding: 16px 20px 12px;
  background: #f3f5f7;
}

.label-preview-heading,
.label-preview-pages {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  color: #475569;
  font-size: 12px;
}

.label-page-wrap {
  display: grid;
  flex: 1;
  min-height: 0;
  place-items: center;
  overflow: auto;
  padding: 14px 0;
}

.label-preview-page {
  display: flex;
  width: min(100%, 700px);
  max-height: 65vh;
  padding: 6.5%;
  background: #fff;
  box-shadow: 0 3px 14px rgb(15 23 42 / 15%);
}

.label-preview-grid {
  display: grid;
  width: 100%;
  height: 100%;
  gap: 5px 6px;
}

.label-preview-item {
  display: flex;
  min-width: 0;
  min-height: 0;
  align-items: center;
  gap: 6px;
  overflow: hidden;
  border: 1px dashed #bac4ce;
  padding: 4px;
  background: #fff;
}

.label-preview-item.empty {
  border-color: #e4e8ec;
  background: #fafbfc;
}

.label-preview-qr {
  display: grid;
  flex: 0 0 42%;
  max-width: 72px;
  aspect-ratio: 1;
  place-items: center;
}

.label-preview-qr :deep(svg) {
  display: block;
  width: 100%;
  height: 100%;
}

.label-preview-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
  overflow: hidden;
  color: #1e293b;
  font-size: 9px;
  line-height: 1.2;
}

.label-preview-copy strong,
.label-preview-copy span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.label-preview-copy code {
  color: #475569;
  font-size: 8px;
}

.label-preview-empty {
  display: grid;
  flex: 1;
  place-items: center;
  color: #64748b;
  font-size: 13px;
}

.label-preview-pages {
  justify-content: flex-end;
}

.label-error {
  margin: 0;
  color: #b42318;
  font-size: 12px;
}

.label-modal-footer {
  justify-content: flex-end;
  border-top: 1px solid #e5e9ec;
}

@media (max-width: 760px) {
  .label-modal-backdrop {
    padding: 0;
  }

  .label-modal {
    width: 100%;
    height: 100%;
    max-height: 100%;
    border-radius: 0;
  }

  .label-modal-content {
    grid-template-columns: 1fr;
  }

  .label-options {
    border-right: 0;
    border-bottom: 1px solid #e5e9ec;
  }

  .label-preview-panel {
    min-height: 330px;
  }
}
</style>
