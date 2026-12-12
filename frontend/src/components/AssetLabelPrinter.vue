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
const labelWidthMm = ref(63.5)
const labelHeightMm = ref(29.7)
const sizePreset = ref<'paper' | '40x20' | '50x30' | '70x40' | 'custom'>('paper')
const showName = ref(true)
const showCode = ref(true)
const baseUrl = ref(defaultBaseUrl())
const preview = ref<AssetLabelPreview | null>(null)
const previewError = ref('')
const previewLoading = ref(false)
const downloadLoading = ref(false)
const currentPage = ref(0)
let previewTimer: ReturnType<typeof setTimeout> | undefined
let previewRequest = 0

const assetIds = computed(() => props.assets.map((asset) => asset.asset_id))
const sheetLabelCapacity = computed(() => {
  const pageWidthMm = paperSize.value === 'a4' ? 210 : 215.9
  const pageHeightMm = paperSize.value === 'a4' ? 297 : 279.4
  const columnGapMm = paperSize.value === 'a4' ? 2.5 : 3.175
  const rowGapMm = paperSize.value === 'a4' ? 3.1 : 2.54
  const columns = Math.max(1, Math.floor((pageWidthMm + columnGapMm) / (labelWidthMm.value + columnGapMm)))
  const rows = Math.max(1, Math.floor((pageHeightMm + rowGapMm) / (labelHeightMm.value + rowGapMm)))
  return columns * rows
})
const requestPayload = computed<AssetLabelRequest>(() => ({
  asset_ids: assetIds.value,
  base_url: baseUrl.value.trim(),
  layout: layout.value,
  paper_size: paperSize.value,
  start_position: startPosition.value,
  label_width_mm: labelWidthMm.value,
  label_height_mm: labelHeightMm.value,
  show_name: showName.value,
  show_code: showCode.value,
}))

const pageCount = computed(() => {
  if (!preview.value) return 1
  if (preview.value.pages) return preview.value.pages
  if (preview.value.layout === 'small') return Math.max(1, preview.value.labels.length)
  const slots = preview.value.labels_per_page || preview.value.columns * preview.value.rows
  return Math.max(1, Math.ceil((preview.value.start_position - 1 + preview.value.labels.length) / slots))
})

const visibleSlots = computed<Array<AssetLabelRecord | null>>(() => {
  return slotsForPage(currentPage.value)
})

const printPages = computed(() =>
  Array.from({ length: pageCount.value }, (_item, index) => slotsForPage(index)),
)

const pageStyle = computed(() => {
  const page = preview.value
  if (!page) return {}
  return {
    aspectRatio: `${page.page_width_mm} / ${page.page_height_mm}`,
    width: `min(100%, 700px, calc(65vh * ${page.page_width_mm / page.page_height_mm}))`,
  }
})

const gridStyle = computed(() => {
  const page = preview.value
  if (!page) return {}
  const gridWidthMm = page.columns * page.label_width_mm + (page.columns - 1) * page.column_gap_mm
  const gridHeightMm = page.rows * page.label_height_mm + (page.rows - 1) * page.row_gap_mm
  return {
    width: `${gridWidthMm / page.page_width_mm * 100}%`,
    height: `${gridHeightMm / page.page_height_mm * 100}%`,
    gridTemplateColumns: `repeat(${page.columns}, ${page.label_width_mm / gridWidthMm * 100}%)`,
    gridTemplateRows: `repeat(${page.rows}, ${page.label_height_mm / gridHeightMm * 100}%)`,
    columnGap: `${page.column_gap_mm / gridWidthMm * 100}%`,
    rowGap: `${page.row_gap_mm / gridHeightMm * 100}%`,
    left: `${page.margin_left_mm / page.page_width_mm * 100}%`,
    right: 'auto',
    top: `${page.margin_top_mm / page.page_height_mm * 100}%`,
    bottom: 'auto',
  }
})

const previewLabelStyle = computed(() => {
  const page = preview.value
  if (!page) return {}
  const qrSizeMm = Math.min(20, page.label_height_mm * 0.8, page.label_width_mm * 0.4)
  const fontSizePt = page.label_height_mm > 30 ? 8.5 : 6.5
  const fontSizeMm = fontSizePt * 25.4 / 72
  return {
    '--qr-left': `${3 / page.label_width_mm * 100}%`,
    '--qr-width': `${qrSizeMm / page.label_width_mm * 100}%`,
    '--qr-height': `${qrSizeMm / page.label_height_mm * 100}%`,
    '--copy-left': `${(3 + qrSizeMm + 2.5) / page.label_width_mm * 100}%`,
    '--copy-right': `${2.5 / page.label_width_mm * 100}%`,
    '--copy-top': `${5 / page.label_height_mm * 100}%`,
    '--copy-bottom': `${2 / page.label_height_mm * 100}%`,
    '--copy-font-size': `${fontSizeMm / page.page_width_mm * 100}cqw`,
  }
})

function slotsForPage(pageIndex: number): Array<AssetLabelRecord | null> {
  const page = preview.value
  if (!page) return []
  const capacity = page.labels_per_page || page.columns * page.rows
  if (page.layout === 'small') return [page.labels[pageIndex] ?? null]

  const firstPageOffset = page.start_position - 1
  const firstLabelIndex = pageIndex === 0
    ? 0
    : capacity - firstPageOffset + (pageIndex - 1) * capacity
  const cells: Array<AssetLabelRecord | null> = Array.from({ length: capacity }, () => null)
  const firstCell = pageIndex === 0 ? firstPageOffset : 0
  for (let cellIndex = firstCell; cellIndex < capacity; cellIndex += 1) {
    const label = page.labels[firstLabelIndex + cellIndex - firstCell]
    if (!label) break
    cells[cellIndex] = label
  }
  return cells
}

function printPageStyle() {
  const page = preview.value
  if (!page) return {}
  const qrSizeMm = Math.min(20, page.label_height_mm * 0.8, page.label_width_mm * 0.4)
  const fontSizePt = page.label_height_mm > 30 ? 8.5 : 6.5
  return {
    width: `${page.page_width_mm}mm`,
    height: `${page.page_height_mm}mm`,
    '--label-width': `${page.label_width_mm}mm`,
    '--label-height': `${page.label_height_mm}mm`,
    '--column-gap': `${page.column_gap_mm}mm`,
    '--row-gap': `${page.row_gap_mm}mm`,
    '--margin-left': `${page.margin_left_mm}mm`,
    '--margin-top': `${page.margin_top_mm}mm`,
    '--columns': page.columns,
    '--rows': page.rows,
    '--qr-size': `${qrSizeMm}mm`,
    '--copy-font-size': `${fontSizePt}pt`,
  }
}

function resetDimensions() {
  sizePreset.value = 'paper'
  if (layout.value === 'small') {
    labelWidthMm.value = 50
    labelHeightMm.value = 30
  } else if (paperSize.value === 'a4') {
    labelWidthMm.value = 63.5
    labelHeightMm.value = 29.7
  } else {
    labelWidthMm.value = 66.675
    labelHeightMm.value = 25.4
  }
}

function applySizePreset() {
  if (sizePreset.value === 'paper') {
    resetDimensions()
    return
  }
  if (sizePreset.value === 'custom') return
  const [width, height] = sizePreset.value.split('x').map(Number)
  labelWidthMm.value = width
  labelHeightMm.value = height
}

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
  resetDimensions()
})

watch([labelWidthMm, labelHeightMm], () => {
  if (layout.value === 'sheet') startPosition.value = 1
})

onBeforeUnmount(() => {
  if (previewTimer) clearTimeout(previewTimer)
  printCleanup?.()
})

let printCleanup: (() => void) | undefined

function defaultBaseUrl(): string {
  const configuredApi = import.meta.env.VITE_API_BASE_URL?.trim()
  if (configuredApi) {
    // Match equipmentAssetDetailUrl(), whose /assets/{id} route is rooted at
    // this API base when the UI and backend live on separate hosts.
    return new URL(configuredApi, `${window.location.origin}/`).toString().replace(/\/+$/, '')
  }
  const configured = import.meta.env.VITE_APP_BASE_URL?.trim()
  if (configured) return configured
  // The current page may be an /assets/{id} deep link. QR targets need the
  // application root so the API can append the stable /assets/{id} route.
  return new URL(import.meta.env.BASE_URL || '/', `${window.location.origin}/`).toString()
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
    previewError.value = (error as Error).message || '无法生成标签预览，请检查应用访问地址后重试。'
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
    link.download = '资产二维码标签.pdf'
    link.click()
    URL.revokeObjectURL(objectUrl)
  } catch (error) {
    previewError.value = (error as Error).message || '无法下载标签 PDF，请稍后重试。'
  } finally {
    downloadLoading.value = false
  }
}

function printLabels() {
  const page = preview.value
  if (!page) return
  printCleanup?.()
  const printStyle = document.createElement('style')
  printStyle.dataset.assetLabelPrint = 'true'
  printStyle.textContent = `@page { size: ${page.page_width_mm}mm ${page.page_height_mm}mm; margin: 0; }`
  document.head.append(printStyle)
  document.documentElement.classList.add('asset-label-printing')
  document.body.classList.add('asset-label-printing')
  let cleanupTimer: number | undefined
  const cleanup = () => {
    printStyle.remove()
    if (cleanupTimer !== undefined) window.clearTimeout(cleanupTimer)
    document.documentElement.classList.remove('asset-label-printing')
    document.body.classList.remove('asset-label-printing')
    window.removeEventListener('afterprint', cleanup)
    if (printCleanup === cleanup) printCleanup = undefined
  }
  printCleanup = cleanup
  window.addEventListener('afterprint', cleanup, { once: true })
  cleanupTimer = window.setTimeout(cleanup, 60000)
  window.print()
}
</script>

<template>
  <div class="label-modal-backdrop" @click.self="emit('close')">
    <section class="label-modal" role="dialog" aria-modal="true" aria-labelledby="asset-label-title">
      <header class="label-modal-header">
        <div>
          <h2 id="asset-label-title">批量打印资产二维码标签</h2>
          <p>共 {{ assets.length }} 台设备 · 二维码打开现有资产详情，标签内容按所选顺序排列。</p>
        </div>
        <button class="btn-icon" type="button" aria-label="关闭标签打印" @click="emit('close')">✕</button>
      </header>

      <div class="label-modal-content">
        <section class="label-options" aria-label="标签设置">
          <label class="label-field label-field-wide">
            <span>应用访问地址</span>
            <input v-model="baseUrl" class="input-text" type="url" autocomplete="url" spellcheck="false">
            <small>二维码打开现有资产详情页；扫码时须登录，并受该账户现有访问权限控制。二维码不包含私人字段。</small>
          </label>

          <fieldset class="label-layout-options">
            <legend>打印版式</legend>
            <label><input v-model="layout" type="radio" value="sheet"> A4/Letter 网格</label>
            <label><input v-model="layout" type="radio" value="small"> 单张标签</label>
          </fieldset>

          <label v-if="layout === 'sheet'" class="label-field">
            <span>纸张</span>
            <select v-model="paperSize" class="input-select">
              <option value="a4">A4</option>
              <option value="letter">Letter</option>
            </select>
          </label>

          <label v-if="layout === 'sheet'" class="label-field">
            <span>首张标签位置</span>
            <select v-model.number="startPosition" class="input-select">
              <option v-for="position in (preview?.labels_per_page || sheetLabelCapacity)" :key="position" :value="position">{{ position }}</option>
            </select>
          </label>

          <label class="label-field">
            <span>标签尺寸</span>
            <select v-model="sizePreset" class="input-select" aria-label="标签尺寸预设" @change="applySizePreset">
              <option value="paper">当前版式默认尺寸</option>
              <option value="40x20">40 × 20 毫米</option>
              <option value="50x30">50 × 30 毫米</option>
              <option value="70x40">70 × 40 毫米</option>
              <option value="custom">自定义尺寸</option>
            </select>
          </label>

          <div class="label-size-fields" aria-label="标签尺寸，单位毫米">
            <label class="label-field">
              <span>宽度（毫米）</span>
              <input v-model.number="labelWidthMm" class="input-text" type="number" min="30" max="210" step="0.5" @input="sizePreset = 'custom'">
            </label>
            <label class="label-field">
              <span>高度（毫米）</span>
              <input v-model.number="labelHeightMm" class="input-text" type="number" min="20" max="297" step="0.5" @input="sizePreset = 'custom'">
            </label>
          </div>
          <fieldset class="label-content-options">
            <legend>标签文字</legend>
            <label><input v-model="showName" type="checkbox"> 显示资产名称</label>
            <label><input v-model="showCode" type="checkbox"> 显示资产编号</label>
          </fieldset>

          <div class="label-asset-list">
            <strong>已选设备</strong>
            <ol>
              <li v-for="asset in assets" :key="asset.asset_id">
                <span>{{ asset.name }}</span>
                <code>{{ asset.asset_id }} · {{ asset.asset_type }}</code>
              </li>
            </ol>
          </div>
          <p v-if="previewError" class="label-error" role="alert">{{ previewError }}</p>
        </section>

        <section class="label-preview-panel" aria-label="打印预览">
          <div class="label-preview-heading">
            <strong>打印预览</strong>
            <span v-if="preview">第 {{ currentPage + 1 }} / {{ pageCount }} 页 · {{ preview.page_width_mm }} × {{ preview.page_height_mm }} 毫米 · 标签 {{ preview.label_width_mm }} × {{ preview.label_height_mm }} 毫米</span>
            <span v-else-if="previewLoading">正在生成预览…</span>
          </div>
          <div v-if="preview" class="label-page-wrap">
            <div class="label-preview-page" :style="pageStyle">
              <div class="label-preview-grid" :style="gridStyle">
                <article v-for="(label, index) in visibleSlots" :key="label?.asset_id ?? `empty-${index}`" class="label-preview-item" :class="{ empty: !label }" :style="previewLabelStyle">
                  <template v-if="label">
                    <div class="label-preview-qr" v-html="label.qr_svg" />
                    <div class="label-preview-copy">
                      <strong v-if="showName">{{ label.name }}</strong>
                      <span v-if="showCode">资产编号 {{ label.asset_id }}</span>
                    </div>
                  </template>
                </article>
              </div>
            </div>
          </div>
          <div v-else class="label-preview-empty">
            <span v-if="previewLoading">正在生成二维码标签…</span>
            <span v-else>请输入可访问的应用地址以生成预览。</span>
          </div>
          <nav v-if="pageCount > 1" class="label-preview-pages" aria-label="预览分页">
            <button class="btn btn-outline btn-xs" type="button" :disabled="currentPage === 0" @click="currentPage -= 1">上一页</button>
            <button class="btn btn-outline btn-xs" type="button" :disabled="currentPage + 1 >= pageCount" @click="currentPage += 1">下一页</button>
          </nav>
        </section>
      </div>

      <Teleport to="body">
        <div class="label-print-document" aria-hidden="true">
          <div v-for="(slots, pageIndex) in printPages" :key="pageIndex" class="label-print-page" :style="printPageStyle()">
            <div class="label-print-grid" :class="{ single: layout === 'small' }">
              <article v-for="(label, index) in slots" :key="label?.asset_id ?? `print-empty-${pageIndex}-${index}`" class="label-print-item" :class="{ empty: !label }">
                <template v-if="label">
                  <div class="label-print-qr" v-html="label.qr_svg" />
                  <div class="label-print-copy">
                    <strong v-if="showName">{{ label.name }}</strong>
                    <span v-if="showCode">资产编号 {{ label.asset_id }}</span>
                  </div>
                </template>
              </article>
            </div>
          </div>
        </div>
      </Teleport>

      <footer class="label-modal-footer">
        <button class="btn btn-outline" type="button" @click="emit('close')">关闭</button>
        <button class="btn btn-outline" data-testid="print-asset-labels" type="button" :disabled="!preview" @click="printLabels">浏览器打印 / 另存为 PDF</button>
        <button class="btn btn-primary" data-testid="download-asset-label-pdf" type="button" :disabled="!preview || downloadLoading" @click="downloadPdf">
          {{ downloadLoading ? '正在生成 PDF…' : '下载 PDF' }}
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

.label-size-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.label-content-options {
  display: flex;
  gap: 12px;
  margin: 0;
  padding: 0;
  border: 0;
  color: #334155;
  font-size: 12px;
}

.label-content-options legend {
  margin-bottom: 7px;
  font-weight: 700;
}

.label-content-options label {
  display: flex;
  align-items: center;
  gap: 5px;
}

.label-content-options input {
  accent-color: var(--primary);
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
  position: relative;
  container-type: inline-size;
  flex: 0 0 auto;
  background: #fff;
  box-shadow: 0 3px 14px rgb(15 23 42 / 15%);
}

.label-preview-grid {
  position: absolute;
  inset: 0;
  display: grid;
  box-sizing: border-box;
}

.label-preview-item {
  position: relative;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  border: 1px dashed #bac4ce;
  padding: 0;
  box-sizing: border-box;
  background: #fff;
}

.label-preview-item.empty {
  border-color: #e4e8ec;
  background: #fafbfc;
}

.label-preview-qr {
  position: absolute;
  top: 50%;
  left: var(--qr-left);
  width: var(--qr-width);
  height: var(--qr-height);
  transform: translateY(-50%);
}

.label-preview-qr :deep(svg) {
  display: block;
  width: 100%;
  height: 100%;
}

.label-preview-copy {
  display: flex;
  position: absolute;
  inset: var(--copy-top) var(--copy-right) var(--copy-bottom) var(--copy-left);
  flex-direction: column;
  gap: 0.35em;
  overflow: hidden;
  color: #1e293b;
  font-size: var(--copy-font-size);
  line-height: 1.3;
  overflow-wrap: anywhere;
}

.label-preview-copy strong,
.label-preview-copy span {
  min-width: 0;
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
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

<style>
.label-print-document {
  display: none;
}

@media print {
  @page {
    margin: 0;
  }

  html.asset-label-printing,
  body.asset-label-printing {
    width: auto !important;
    height: auto !important;
    margin: 0 !important;
    padding: 0 !important;
    background: #fff !important;
  }

  body.asset-label-printing > *:not(.label-print-document) {
    display: none !important;
  }

  body.asset-label-printing > .label-print-document,
  body.asset-label-printing > .label-print-document * {
    visibility: visible !important;
  }

  body.asset-label-printing > .label-print-document {
    position: static !important;
    inset: auto !important;
    display: block !important;
    overflow: visible !important;
    background: #fff !important;
  }

  .label-print-page {
    position: relative !important;
    display: block !important;
    box-sizing: border-box !important;
    margin: 0 !important;
    overflow: hidden !important;
    break-after: page !important;
    page-break-after: always !important;
    background: #fff !important;
  }

  .label-print-page:last-child {
    break-after: auto !important;
    page-break-after: auto !important;
  }

  .label-print-grid {
    display: grid !important;
    box-sizing: border-box !important;
    width: 100% !important;
    height: 100% !important;
    grid-template-columns: repeat(var(--columns), var(--label-width)) !important;
    grid-template-rows: repeat(var(--rows), var(--label-height)) !important;
    column-gap: var(--column-gap) !important;
    row-gap: var(--row-gap) !important;
    padding-top: var(--margin-top) !important;
    padding-left: var(--margin-left) !important;
    align-content: start !important;
  }

  .label-print-grid.single {
    grid-template-columns: var(--label-width) !important;
    grid-template-rows: var(--label-height) !important;
    padding: 0 !important;
  }

  .label-print-item {
    position: relative !important;
    display: block !important;
    box-sizing: border-box !important;
    min-width: 0 !important;
    min-height: 0 !important;
    overflow: hidden !important;
    border: 0.2mm solid #cbd5e1 !important;
    padding: 0 !important;
    background: #fff !important;
    color: #111827 !important;
    font-family: Arial, sans-serif !important;
  }

  .label-print-item.empty {
    visibility: hidden !important;
    border: 0 !important;
  }

  .label-print-qr {
    position: absolute !important;
    top: 50% !important;
    left: 3mm !important;
    width: var(--qr-size) !important;
    height: var(--qr-size) !important;
    transform: translateY(-50%) !important;
  }

  .label-print-qr svg {
    display: block !important;
    width: 100% !important;
    height: 100% !important;
  }

  .label-print-copy {
    display: flex !important;
    position: absolute !important;
    inset: 5mm 2.5mm 2mm calc(3mm + var(--qr-size) + 2.5mm) !important;
    min-width: 0 !important;
    flex-direction: column !important;
    gap: 0.5mm !important;
    overflow: hidden !important;
    font-size: var(--copy-font-size) !important;
    line-height: 1.3 !important;
    overflow-wrap: anywhere !important;
  }

  .label-print-copy strong,
  .label-print-copy span {
    min-width: 0 !important;
    display: -webkit-box !important;
    overflow: hidden !important;
    -webkit-box-orient: vertical !important;
    -webkit-line-clamp: 2 !important;
    line-clamp: 2 !important;
  }
}
</style>
