<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type { AssetMovementResult, RoomAssetStatus, RoomInventoryAsset, RoomInventoryView } from '../types/roomAssets'
import type { CatalogAsset } from '../types/roomAudit'
import type { DuplicateReview } from '../types/duplicateReview'
import type { SpatialModelDuplicateReview } from '../types/spatialModelDuplicateReview'
import {
  buildAssetTypeInventoryCsv,
  filterAssetTypeInventoryFiles,
  type AssetTypeInventoryFile,
} from '../utils/assetTypeInventory'
import type { Floor, Role, Room } from '../types/spatial'
import AssetContactSheet from './AssetContactSheet.vue'
import AssetModelPreview from './AssetModelPreview.vue'
import LinkedModelComparison from './LinkedModelComparison.vue'
import SceneAssetGallery from './SceneAssetGallery.vue'
import { isSupportedModelFilename } from '../utils/modelGeometry'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  floors: Floor[]
  initialRoomId?: number | null
  currentRole: Role
  currentActor: string
}>()

const emit = defineEmits<{
  (event: 'print-labels', assets: CatalogAsset[]): void
}>()

const statuses: Array<{ value: RoomAssetStatus; label: string }> = [
  { value: 'all', label: '全部设备' },
  { value: 'available', label: '未借出' },
  { value: 'checked_out', label: '借用中' },
  { value: 'maintenance', label: '待维护' },
  { value: 'overdue', label: '已逾期' },
  { value: 'upcoming', label: '即将到期' },
]

const conditionLabels: Record<string, string> = {
  normal: '正常使用',
  observing: '观察使用',
  unavailable: '暂不可用',
  assessment_required: '待评估',
}
const maintenanceLabels: Record<string, string> = {
  pending: '待处理',
  in_progress: '维修中',
  completed: '已完成',
}

const selectedRoomId = ref<number | null>(null)
const statusFilter = ref<RoomAssetStatus>('all')
const selectedTagFilters = ref<string[]>([])
const inventory = ref<RoomInventoryView | null>(null)
const selectedLabelAssets = ref<CatalogAsset[]>([])
const loading = ref(false)
const error = ref('')
const selectedAssetIds = ref<string[]>([])
const selectedContactSheetAssetIds = ref<string[]>([])
const selectedComparisonAssetIds = ref<string[]>([])
const comparisonDialogOpen = ref(false)
const moveDialogOpen = ref(false)
const targetRoomId = ref<number | null>(null)
const moving = ref(false)
const moveError = ref('')
const moveMessage = ref('')
const fileOperationError = ref('')
const fileOperationMessage = ref('')
const uploadingAssetIds = ref<string[]>([])
const downloadingAssetIds = ref<string[]>([])
const handoffPackExporting = ref(false)
const selectedAssetBundleExporting = ref(false)
const selectedAssetBundleError = ref('')
const selectedAssetBundleMessage = ref('')
const inventoryCsvExporting = ref(false)
const duplicateReviewOpen = ref(false)
const duplicateReviewLoading = ref(false)
const duplicateReviewError = ref('')
const duplicateReview = ref<DuplicateReview | null>(null)
const spatialModelDuplicateReviewOpen = ref(false)
const spatialModelDuplicateReviewLoading = ref(false)
const spatialModelDuplicateReviewError = ref('')
const spatialModelDuplicateReview = ref<SpatialModelDuplicateReview | null>(null)
const assetTypeInventoryOpen = ref(false)
const assetTypeInventoryLoading = ref(false)
const assetTypeInventoryError = ref('')
const assetTypeInventory = ref<AssetTypeInventoryFile[] | null>(null)
const selectedAssetFileType = ref('全部')
let requestVersion = 0

const selectedRoom = computed(() => props.rooms.find((room) => room.id === selectedRoomId.value) ?? null)
const selectedRoomFloor = computed(() => props.floors.find((floor) => floor.id === selectedRoom.value?.floor_id) ?? null)
const targetRooms = computed(() => props.rooms.filter((room) => room.id !== selectedRoomId.value))
const assetTags = (asset: RoomInventoryAsset) => asset.tags ?? []
const availableTags = computed(() =>
  [...new Set((inventory.value?.assets ?? []).flatMap(assetTags))].sort((left, right) => left.localeCompare(right, 'zh-CN')),
)
const visibleAssets = computed(() => {
  const assets = inventory.value?.assets ?? []
  if (!selectedTagFilters.value.length) return assets
  const selectedTags = new Set(selectedTagFilters.value)
  return assets.filter((asset) => assetTags(asset).some((tag) => selectedTags.has(tag)))
})
const canExportInventoryCsv = computed(() =>
  props.live && !loading.value && !inventoryCsvExporting.value && visibleAssets.value.length > 0,
)
const allVisibleContactSheetAssetsSelected = computed(() =>
  Boolean(visibleAssets.value.length && visibleAssets.value.every((asset) => selectedContactSheetAssetIds.value.includes(asset.asset_id))),
)
const visibleContactSheetAssetsIndeterminate = computed(() =>
  !allVisibleContactSheetAssetsSelected.value && visibleAssets.value.some((asset) => selectedContactSheetAssetIds.value.includes(asset.asset_id)),
)
const visibleImageAssets = computed(() => visibleAssets.value.filter((asset) => asset.image_preview))
const allVisibleImagesSelected = computed(() =>
  Boolean(visibleImageAssets.value.length && visibleImageAssets.value.every((asset) => selectedContactSheetAssetIds.value.includes(asset.asset_id))),
)
const visibleImagesIndeterminate = computed(() =>
  !allVisibleImagesSelected.value && visibleImageAssets.value.some((asset) => selectedContactSheetAssetIds.value.includes(asset.asset_id)),
)
const selectedAssets = computed(() =>
  (inventory.value?.assets ?? []).filter((asset) => selectedAssetIds.value.includes(asset.asset_id)),
)
const selectedContactSheetAssets = computed(() =>
  visibleAssets.value.filter((asset) => selectedContactSheetAssetIds.value.includes(asset.asset_id)),
)
const allComparableAssets = computed(() =>
  (inventory.value?.assets ?? []).filter((asset) =>
    Boolean(asset.model_preview && isSupportedModelFilename(asset.model_preview.filename)),
  ),
)
const comparableAssets = computed(() =>
  visibleAssets.value.filter((asset) =>
    Boolean(asset.model_preview && isSupportedModelFilename(asset.model_preview.filename)),
  ),
)
const selectedComparisonAssets = computed(() =>
  allComparableAssets.value.filter((asset) => selectedComparisonAssetIds.value.includes(asset.asset_id)),
)
const comparisonSelectionStatus = computed(() => {
  if (!allComparableAssets.value.length) return '当前房间没有可比较模型。请为至少两台设备上传 OBJ 或 STL 原文件后刷新清单。'
  if (selectedComparisonAssets.value.length === 2) return '已选 2 台设备，可以开始联动模型对比。'
  if (selectedComparisonAssets.value.length === 1) return '已选 1 台设备；请再选 1 台带 OBJ 或 STL 原文件的设备。'
  if (allComparableAssets.value.length < 2) return '当前仅有 1 台设备符合条件；还需至少 1 台带 OBJ 或 STL 原文件的设备。'
  return `当前有 ${allComparableAssets.value.length} 台设备符合条件；请勾选恰好 2 台开始比较。`
})
const selectedLabelAssetIds = computed(() => selectedLabelAssets.value.map((asset) => asset.asset_id))
const allVisibleSelected = computed(() =>
  Boolean(visibleAssets.value.length && visibleAssets.value.every((asset) => selectedAssetIds.value.includes(asset.asset_id))),
)
const allVisibleLabelsSelected = computed(() =>
  Boolean(visibleAssets.value.length && visibleAssets.value.every((asset) => selectedLabelAssetIds.value.includes(asset.asset_id))),
)
const targetRoom = computed(() => props.rooms.find((room) => room.id === targetRoomId.value) ?? null)
const canMoveAssets = computed(() => props.currentRole === 'admin' || props.currentRole === 'manager')
const canUploadOriginalFiles = canMoveAssets
const assetFileTypes = computed(() => [
  '全部',
  ...new Set([
    ...(assetTypeInventory.value ?? []).map((file) => file.file_type),
    '无扩展名',
  ].sort((left, right) => left.localeCompare(right, 'zh-CN'))),
])
const filteredAssetTypeInventory = computed(() =>
  filterAssetTypeInventoryFiles(assetTypeInventory.value ?? [], selectedAssetFileType.value),
)

watch(() => [props.rooms, props.initialRoomId] as const, ([rooms, initialRoomId]) => {
  if (initialRoomId && rooms.some((room) => room.id === initialRoomId)) {
    selectedRoomId.value = initialRoomId
  } else if (!rooms.some((room) => room.id === selectedRoomId.value)) {
    selectedRoomId.value = rooms[0]?.id ?? null
  }
}, { immediate: true })

watch(() => [props.live, selectedRoomId.value, statusFilter.value] as const, () => {
  selectedTagFilters.value = []
  selectedAssetIds.value = []
  selectedContactSheetAssetIds.value = []
  selectedComparisonAssetIds.value = []
  comparisonDialogOpen.value = false
  moveDialogOpen.value = false
  moveError.value = ''
  moveMessage.value = ''
  void loadInventory()
}, { immediate: true })

watch(canMoveAssets, (allowed) => {
  if (!allowed) {
    moveDialogOpen.value = false
  }
})

async function loadInventory() {
  const version = ++requestVersion
  error.value = ''
  inventory.value = null
  selectedComparisonAssetIds.value = []
  comparisonDialogOpen.value = false
  if (!props.live || selectedRoomId.value === null) {
    loading.value = false
    return
  }
  loading.value = true
  try {
    const result = await spatialApi.getRoomInventory(selectedRoomId.value, statusFilter.value)
    if (version === requestVersion) inventory.value = result
  } catch (err) {
    if (version === requestVersion) error.value = (err as Error).message || '无法加载房间设备清单。'
  } finally {
    if (version === requestVersion) loading.value = false
  }
}

function conditionLabel(value: string) {
  return conditionLabels[value] ?? value
}

function maintenanceLabel(asset: RoomInventoryAsset) {
  if (asset.maintenance_status) return maintenanceLabels[asset.maintenance_status] ?? asset.maintenance_status
  if (asset.condition_status !== 'normal') return conditionLabel(asset.condition_status)
  return '无待维护事项'
}

function checkoutLabel(asset: RoomInventoryAsset) {
  if (asset.due_status === 'overdue') return '已逾期'
  if (asset.due_status === 'upcoming') return '即将到期'
  return asset.availability === 'checked_out' ? '借用中' : '未借出'
}

function dateLabel(value: string | null) {
  return value ? value.slice(0, 10) : '—'
}

function assetDetailUrl(asset: RoomInventoryAsset) {
  return asset.asset_url || `/assets/${encodeURIComponent(asset.asset_id)}`
}

function toCatalogAsset(asset: RoomInventoryAsset): CatalogAsset {
  return {
    asset_id: asset.asset_id,
    name: asset.name,
    asset_type: asset.asset_type,
    serial_number: asset.serial_number,
    assigned_room_id: asset.assigned_room_id,
    assigned_room_code: asset.assigned_room_code,
    assigned_room_name: asset.assigned_room_name,
    availability: asset.due_status === 'overdue' || asset.due_status === 'upcoming'
      ? asset.due_status
      : asset.availability,
    current_holder: asset.borrower || asset.current_holder,
    checkout_due_date: asset.checkout_due_date,
    due_status: asset.due_status === 'none' ? null : asset.due_status,
  }
}

function toggleSelectedAsset(asset: RoomInventoryAsset) {
  const selected = selectedLabelAssets.value.slice()
  const index = selected.findIndex((item) => item.asset_id === asset.asset_id)
  if (index >= 0) selected.splice(index, 1)
  else selected.push(toCatalogAsset(asset))
  selectedLabelAssets.value = selected
}

function toggleVisibleLabels() {
  if (!inventory.value) return
  const visibleIds = new Set(visibleAssets.value.map((asset) => asset.asset_id))
  if (allVisibleLabelsSelected.value) {
    selectedLabelAssets.value = selectedLabelAssets.value.filter((asset) => !visibleIds.has(asset.asset_id))
    return
  }
  const selectedIds = new Set(selectedLabelAssets.value.map((asset) => asset.asset_id))
  selectedLabelAssets.value = [
    ...selectedLabelAssets.value,
    ...visibleAssets.value.filter((asset) => !selectedIds.has(asset.asset_id)).map(toCatalogAsset),
  ]
}

function toggleAsset(assetId: string, checked: boolean) {
  selectedAssetIds.value = checked
    ? [...new Set([...selectedAssetIds.value, assetId])]
    : selectedAssetIds.value.filter((id) => id !== assetId)
}

function toggleTagFilter(tag: string, checked: boolean) {
  selectedTagFilters.value = checked
    ? [...new Set([...selectedTagFilters.value, tag])]
    : selectedTagFilters.value.filter((selectedTag) => selectedTag !== tag)
}

function toggleContactSheetAsset(assetId: string, checked: boolean) {
  selectedContactSheetAssetIds.value = checked
    ? [...new Set([...selectedContactSheetAssetIds.value, assetId])]
    : selectedContactSheetAssetIds.value.filter((id) => id !== assetId)
}

function toggleVisibleContactSheetAssets(checked: boolean) {
  const visibleAssetIds = new Set(visibleAssets.value.map((asset) => asset.asset_id))
  selectedContactSheetAssetIds.value = checked
    ? [...new Set([...selectedContactSheetAssetIds.value, ...visibleAssetIds])]
    : selectedContactSheetAssetIds.value.filter((id) => !visibleAssetIds.has(id))
}

function toggleVisibleContactSheetImages(checked: boolean) {
  const visibleImageIds = new Set(visibleImageAssets.value.map((asset) => asset.asset_id))
  selectedContactSheetAssetIds.value = checked
    ? [...new Set([...selectedContactSheetAssetIds.value, ...visibleImageIds])]
    : selectedContactSheetAssetIds.value.filter((id) => !visibleImageIds.has(id))
}

function toggleComparisonAsset(assetId: string, checked: boolean) {
  if (checked) {
    if (selectedComparisonAssetIds.value.length >= 2 || !comparableAssets.value.some((asset) => asset.asset_id === assetId)) return
    selectedComparisonAssetIds.value = [...selectedComparisonAssetIds.value, assetId]
    return
  }
  selectedComparisonAssetIds.value = selectedComparisonAssetIds.value.filter((id) => id !== assetId)
}

function openComparisonDialog() {
  if (selectedComparisonAssets.value.length !== 2) return
  comparisonDialogOpen.value = true
}

function toggleVisibleAssets(checked: boolean) {
  const visibleIds = visibleAssets.value.map((asset) => asset.asset_id)
  selectedAssetIds.value = checked
    ? [...new Set([...selectedAssetIds.value, ...visibleIds])]
    : selectedAssetIds.value.filter((id) => !visibleIds.includes(id))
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

async function uploadOriginalFile(assetId: string, event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!canUploadOriginalFiles.value) {
    fileOperationError.value = '仅 admin 或 manager 可上传或替换原文件。'
    return
  }
  if (uploadingAssetIds.value.includes(assetId)) return
  fileOperationError.value = ''
  fileOperationMessage.value = ''
  uploadingAssetIds.value = [...uploadingAssetIds.value, assetId]
  try {
    const result = await spatialApi.uploadAssetOriginalFile(assetId, file)
    fileOperationMessage.value = `资产 ${result.asset_id} 的原文件已上传：${result.file_name}（${result.size} 字节）。`
    await loadInventory()
  } catch (err) {
    fileOperationError.value = (err as Error).message || `无法上传资产 ${assetId} 的原文件。`
  } finally {
    uploadingAssetIds.value = uploadingAssetIds.value.filter((id) => id !== assetId)
  }
}

async function downloadOriginalFile(assetId: string) {
  if (downloadingAssetIds.value.includes(assetId) || handoffPackExporting.value) return
  fileOperationError.value = ''
  fileOperationMessage.value = ''
  downloadingAssetIds.value = [...downloadingAssetIds.value, assetId]
  try {
    const { blob, filename } = await spatialApi.downloadAssetOriginalFile(assetId)
    saveBlob(blob, filename)
    fileOperationMessage.value = `已下载资产 ${assetId} 的原文件：${filename}。`
  } catch (err) {
    fileOperationError.value = (err as Error).message || `无法下载资产 ${assetId} 的原文件。`
  } finally {
    downloadingAssetIds.value = downloadingAssetIds.value.filter((id) => id !== assetId)
  }
}

async function exportAssetInventoryCsv() {
  if (!canExportInventoryCsv.value) return
  const assetIds = visibleAssets.value.map((asset) => asset.asset_id)
  inventoryCsvExporting.value = true
  fileOperationError.value = ''
  fileOperationMessage.value = ''
  try {
    const { blob, filename } = await spatialApi.downloadAssetInventoryCsv(assetIds)
    saveBlob(blob, filename)
    fileOperationMessage.value = `已导出 ${assetIds.length} 台设备的资产清单：${filename}。`
  } catch (err) {
    fileOperationError.value = (err as Error).message || '无法导出资产清单 CSV。'
  } finally {
    inventoryCsvExporting.value = false
  }
}

async function exportSelectedHandoffPack() {
  if (handoffPackExporting.value) return
  fileOperationError.value = ''
  fileOperationMessage.value = ''
  if (!selectedAssetIds.value.length) {
    fileOperationError.value = '请先勾选至少一台设备，再导出交接资产包。'
    return
  }
  const assetIds = [...selectedAssetIds.value]
  handoffPackExporting.value = true
  try {
    const result = await spatialApi.downloadAssetHandoffPack(assetIds)
    saveBlob(result.blob, result.filename)
    const missingFileCount = result.missingFileCount ?? 0
    const exportStatus = result.exportedCount === 0
      ? '没有文件可归档'
      : missingFileCount === 0
        ? '全部文件均已归档'
        : '部分文件缺失'
    const missingAssetsMessage = result.missingAssetIds.length
      ? `缺失文件涉及资产编号：${result.missingAssetIds.join('、')}。`
      : missingFileCount > 0
        ? '缺失文件涉及资产编号：接口未返回。'
        : ''
    fileOperationMessage.value = `交接资产包已下载（${exportStatus}）：已归档文件 ${result.exportedCount} 个，缺失文件 ${missingFileCount} 个。${missingAssetsMessage}详情见 ZIP 内“清单.csv”。`
  } catch (err) {
    fileOperationError.value = (err as Error).message || '无法导出所选交接资产包。'
  } finally {
    handoffPackExporting.value = false
  }
}

async function exportSelectedAssetBundle() {
  if (selectedAssetBundleExporting.value) return
  selectedAssetBundleError.value = ''
  selectedAssetBundleMessage.value = ''
  if (!selectedAssetIds.value.length) {
    selectedAssetBundleError.value = '请先勾选至少一台设备，再下载所选资产包。'
    return
  }
  const assetIds = [...selectedAssetIds.value]
  selectedAssetBundleExporting.value = true
  try {
    const result = await spatialApi.downloadSelectedAssetBundle(assetIds)
    saveBlob(result.blob, result.filename)
    const missingPreviewMessage = result.missingPreviewAssetIds.length
      ? result.missingPreviewAssetIds.join('、')
      : '无'
    const missingAssetMessage = result.missingAssetIds.length
      ? result.missingAssetIds.join('、')
      : '无'
    selectedAssetBundleMessage.value = `所选资产包已下载：已打包 ${result.exportedCount} 台设备。原文件缺失资产：${missingAssetMessage}。缺少预览图资产：${missingPreviewMessage}。文件：${result.filename}。`
  } catch (err) {
    selectedAssetBundleError.value = (err as Error).message || '无法下载所选资产包。'
  } finally {
    selectedAssetBundleExporting.value = false
  }
}

function toggleDuplicateReview() {
  duplicateReviewOpen.value = !duplicateReviewOpen.value
  if (duplicateReviewOpen.value && duplicateReview.value === null && !duplicateReviewLoading.value) {
    void loadDuplicateReview()
  }
}

function toggleAssetTypeInventory() {
  assetTypeInventoryOpen.value = !assetTypeInventoryOpen.value
  if (assetTypeInventoryOpen.value && assetTypeInventory.value === null && !assetTypeInventoryLoading.value) {
    void loadAssetTypeInventory()
  }
}

async function loadAssetTypeInventory() {
  if (assetTypeInventoryLoading.value) return
  assetTypeInventoryLoading.value = true
  assetTypeInventoryError.value = ''
  try {
    const result = await spatialApi.getAssetTypeInventory()
    assetTypeInventory.value = result.files
    if (!assetFileTypes.value.includes(selectedAssetFileType.value)) selectedAssetFileType.value = '全部'
  } catch (err) {
    assetTypeInventoryError.value = (err as Error).message || '无法加载按文件类型汇总的资源清单。'
  } finally {
    assetTypeInventoryLoading.value = false
  }
}

function exportAssetTypeInventory() {
  if (!filteredAssetTypeInventory.value.length) return
  const csv = buildAssetTypeInventoryCsv(filteredAssetTypeInventory.value)
  saveBlob(
    new Blob([csv], { type: 'text/csv;charset=utf-8' }),
    '资产文件类型汇总.csv',
  )
}

async function loadDuplicateReview() {
  if (duplicateReviewLoading.value) return
  duplicateReviewLoading.value = true
  duplicateReviewError.value = ''
  try {
    duplicateReview.value = await spatialApi.getAssetDuplicateReview()
  } catch (err) {
    duplicateReviewError.value = (err as Error).message || '无法加载重复原文件审查结果。'
  } finally {
    duplicateReviewLoading.value = false
  }
}

function toggleSpatialModelDuplicateReview() {
  spatialModelDuplicateReviewOpen.value = !spatialModelDuplicateReviewOpen.value
  if (
    spatialModelDuplicateReviewOpen.value
    && spatialModelDuplicateReview.value === null
    && !spatialModelDuplicateReviewLoading.value
  ) {
    void loadSpatialModelDuplicateReview()
  }
}

async function loadSpatialModelDuplicateReview() {
  if (spatialModelDuplicateReviewLoading.value) return
  spatialModelDuplicateReviewLoading.value = true
  spatialModelDuplicateReviewError.value = ''
  try {
    spatialModelDuplicateReview.value = await spatialApi.getSpatialModelDuplicateReview()
  } catch (err) {
    spatialModelDuplicateReviewError.value = (err as Error).message || '无法加载已存储三维模型重复审查结果。'
  } finally {
    spatialModelDuplicateReviewLoading.value = false
  }
}

function csvCell(value: string | number) {
  const text = String(value)
  const safeText = /^[\s]*[=+\-@]/.test(text) ? `'${text}` : text
  return `"${safeText.replace(/"/g, '""')}"`
}

function duplicateMatchBasisLabel(matchBasis: DuplicateReview['groups'][number]['match_basis']) {
  return matchBasis === 'sha256+size' ? 'SHA-256 + 文件大小' : matchBasis
}

function exportDuplicateReview() {
  if (!duplicateReview.value?.groups.length) return
  const rows: Array<Array<string | number>> = [[
    '重复组', '匹配依据', 'SHA-256', '文件大小（字节）', '资产编号', '文件名', '原文件路径',
  ]]
  duplicateReview.value.groups.forEach((group, index) => {
    for (const file of group.files) {
      rows.push([
        `重复组 ${index + 1}`,
        duplicateMatchBasisLabel(group.match_basis),
        group.sha256,
        group.size_bytes,
        file.asset_id,
        file.file_name,
        file.path,
      ])
    }
  })
  const csv = `\uFEFF${rows.map((row) => row.map(csvCell).join(',')).join('\r\n')}\r\n`
  saveBlob(new Blob([csv], { type: 'text/csv;charset=utf-8' }), '资产重复原文件审查.csv')
}

function spatialModelRecommendationLabel(recommendation: string) {
  return recommendation === 'keep' ? '建议保留' : recommendation === 'cleanup_candidate' ? '清理候选' : recommendation
}

function exportSpatialModelDuplicateReview() {
  if (!spatialModelDuplicateReview.value?.groups.length) return
  const rows: Array<Array<string | number>> = [[
    '重复组', 'SHA-256', '重复数量', '模型名称', '格式', '文件大小（字节）', '处理建议', '路径',
  ]]
  spatialModelDuplicateReview.value.groups.forEach((group, index) => {
    for (const file of group.files) {
      rows.push([
        `重复组 ${index + 1}`,
        group.sha256,
        group.duplicate_count,
        file.file_name,
        file.format,
        file.size_bytes,
        spatialModelRecommendationLabel(file.recommendation),
        file.path,
      ])
    }
  })
  const csv = `\uFEFF${rows.map((row) => row.map(csvCell).join(',')).join('\r\n')}\r\n`
  saveBlob(new Blob([csv], { type: 'text/csv;charset=utf-8' }), '已存储三维模型重复审查.csv')
}

function openMoveDialog() {
  if (!canMoveAssets.value || !selectedAssets.value.length || !targetRooms.value.length) return
  targetRoomId.value = targetRooms.value[0].id
  moveError.value = ''
  moveMessage.value = ''
  moveDialogOpen.value = true
}

function closeMoveDialog() {
  if (moving.value) return
  moveDialogOpen.value = false
}

function movementTimeLabel(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

async function confirmMove() {
  if (!canMoveAssets.value || !selectedRoom.value || !targetRoom.value || !selectedAssets.value.length || moving.value) return
  const destinationRoomId = targetRoom.value.id
  moving.value = true
  moveError.value = ''
  try {
    const result: AssetMovementResult = await spatialApi.moveAssets({
      source_room_id: selectedRoom.value.id,
      target_room_id: targetRoom.value.id,
      asset_ids: selectedAssets.value.map((asset) => asset.asset_id),
    }, props.currentActor, props.currentRole)
    const successMessage = `已将 ${result.assets.length} 台设备移动到 ${result.target_room.room_code} · ${result.target_room.room_name}，时间：${movementTimeLabel(result.moved_at)}。`
    moveDialogOpen.value = false
    selectedAssetIds.value = []
    selectedRoomId.value = destinationRoomId
    await nextTick()
    moveMessage.value = successMessage
  } catch (err) {
    moveError.value = (err as Error).message || '无法移动所选设备。'
  } finally {
    moving.value = false
  }
}
</script>

<template>
  <section class="room-assets-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">空间资产 · 实时清单</p>
        <h2>房间设备清单</h2>
        <p class="page-description">选择房间，查看其中设备的借用与维护情况，并可直接打开设备详情。</p>
      </div>
      <label class="room-picker">
        <span>当前房间</span>
        <select v-model.number="selectedRoomId" aria-label="选择房间">
          <option v-for="room in rooms" :key="room.id" :value="room.id">
            {{ room.room_code }} · {{ room.room_name }}
          </option>
        </select>
      </label>
    </header>

    <div v-if="selectedRoom" class="selected-room-line">
      <strong>{{ selectedRoom.room_code }} · {{ selectedRoom.room_name }}</strong>
      <span>{{ selectedRoomFloor?.building_name ?? '—' }} · {{ selectedRoomFloor?.floor_label ?? '—' }}</span>
    </div>

    <div v-if="inventory" class="summary-grid" aria-label="房间设备状态汇总">
      <article class="summary-card total"><span>设备总数</span><strong>{{ inventory.counts.total }}</strong></article>
      <article class="summary-card"><span>未借出</span><strong>{{ inventory.counts.available }}</strong></article>
      <article class="summary-card"><span>借用中</span><strong>{{ inventory.counts.checked_out }}</strong></article>
      <article class="summary-card warning"><span>待维护</span><strong>{{ inventory.counts.maintenance }}</strong></article>
      <article class="summary-card warning"><span>已逾期</span><strong>{{ inventory.counts.overdue }}</strong></article>
      <article class="summary-card"><span>即将到期</span><strong>{{ inventory.counts.upcoming }}</strong></article>
    </div>

    <div class="inventory-toolbar">
      <div class="status-filters" role="group" aria-label="按设备状态筛选">
        <button
          v-for="status in statuses"
          :key="status.value"
          type="button"
          class="filter-button"
          :class="{ active: statusFilter === status.value }"
          :aria-pressed="statusFilter === status.value"
          @click="statusFilter = status.value"
        >
          {{ status.label }}
        </button>
      </div>
      <fieldset v-if="availableTags.length" class="tag-filters">
        <legend>按标签筛选</legend>
        <label v-for="tag in availableTags" :key="tag" class="tag-filter-option">
          <input
            type="checkbox"
            :checked="selectedTagFilters.includes(tag)"
            @change="toggleTagFilter(tag, ($event.target as HTMLInputElement).checked)"
          >
          <span>{{ tag }}</span>
        </label>
      </fieldset>
      <div class="toolbar-actions">
        <span class="selection-count">已勾选 {{ selectedLabelAssets.length }} 台标签</span>
        <button type="button" class="refresh-button" :disabled="!inventory?.assets.length" @click="toggleVisibleLabels">
          {{ allVisibleLabelsSelected ? '取消标签全选' : '全选标签' }}
        </button>
        <button type="button" class="refresh-button" :disabled="!selectedLabelAssets.length" @click="selectedLabelAssets = []">清空标签</button>
        <button data-testid="print-room-asset-labels" type="button" class="print-button" :disabled="!live || !selectedLabelAssets.length" @click="emit('print-labels', selectedLabelAssets)">打印所选标签</button>
        <span v-if="selectedAssetIds.length" class="selection-count">已选择 {{ selectedAssetIds.length }} 台</span>
        <button
          v-if="live"
          data-testid="download-selected-asset-bundle"
          type="button"
          class="download-button"
          aria-describedby="selected-asset-bundle-state"
          :disabled="selectedAssetBundleExporting"
          @click="exportSelectedAssetBundle"
        >
          {{ selectedAssetBundleExporting ? '正在下载所选资产包…' : '下载所选资产包' }}
        </button>
        <button v-if="live" data-testid="export-selected-handoff-pack" type="button" class="download-button" :disabled="handoffPackExporting" @click="exportSelectedHandoffPack">
          {{ handoffPackExporting ? '正在生成交接包…' : '导出所选交接资产包' }}
        </button>
        <button v-if="live" data-testid="export-asset-inventory-csv" type="button" class="download-button" :disabled="!canExportInventoryCsv" @click="exportAssetInventoryCsv">
          {{ inventoryCsvExporting ? '正在导出清单…' : '导出资产清单 CSV' }}
        </button>
        <button
          v-if="live"
          data-testid="toggle-duplicate-review"
          type="button"
          class="download-button"
          :aria-expanded="duplicateReviewOpen"
          aria-controls="duplicate-review-panel"
          @click="toggleDuplicateReview"
        >
          {{ duplicateReviewOpen ? '收起重复原文件审查' : '审查重复原文件' }}
        </button>
        <button
          v-if="live"
          data-testid="toggle-spatial-model-duplicate-review"
          type="button"
          class="download-button"
          :aria-expanded="spatialModelDuplicateReviewOpen"
          aria-controls="spatial-model-duplicate-review-panel"
          @click="toggleSpatialModelDuplicateReview"
        >
          {{ spatialModelDuplicateReviewOpen ? '收起三维模型重复审查' : '审查已存储三维模型重复项' }}
        </button>
        <button
          v-if="live"
          data-testid="toggle-asset-type-inventory"
          type="button"
          class="download-button"
          :aria-expanded="assetTypeInventoryOpen"
          aria-controls="asset-type-inventory-panel"
          @click="toggleAssetTypeInventory"
        >
          {{ assetTypeInventoryOpen ? '收起文件类型清单' : '按文件类型汇总' }}
        </button>
        <button v-if="live && canMoveAssets" type="button" class="move-button" :disabled="!selectedAssets.length || !targetRooms.length" @click="openMoveDialog">
          移动到其他房间
        </button>
        <button v-if="live" type="button" class="refresh-button" :disabled="loading" @click="loadInventory">
          {{ loading ? '正在刷新…' : '刷新清单' }}
        </button>
      </div>
    </div>
    <p v-if="availableTags.length" class="tag-filter-help">标签筛选只影响画廊、清单和对比候选项的显示，不会清除选择；批量操作仍包含被隐藏但仍选中的设备。</p>
    <p v-if="live" class="tag-filter-help">资产清单 CSV 只导出当前房间按状态和标签筛选后显示的设备，无需勾选。清单包含文件名、格式、文件大小（字节）和预览状态。</p>
    <p v-if="live" class="tag-filter-help">交接包只读取所选资产，不会替换或修改源文件；同名文件按资产目录分别保存，不会覆盖源文件，详情见 ZIP 内“清单.csv”。</p>

    <section v-if="live && duplicateReviewOpen" id="duplicate-review-panel" data-testid="duplicate-review-panel" class="duplicate-review-panel" aria-labelledby="duplicate-review-title">
      <header class="duplicate-review-heading">
        <div>
          <p class="eyebrow">只读核对 · 不修改资源</p>
          <h3 id="duplicate-review-title">重复原文件审查</h3>
          <p class="duplicate-review-help">仅当 SHA-256 校验值和文件大小都匹配时才归入同组，供人工核对；此处不会逐字节比较。路径仅供核对，可导出 CSV 留存。</p>
        </div>
        <div class="duplicate-review-actions">
          <span v-if="duplicateReview" class="selection-count">发现 {{ duplicateReview.groups.length }} 组重复文件</span>
          <button
            type="button"
            class="download-button"
            data-testid="export-duplicate-review-csv"
            :disabled="!duplicateReview?.groups.length"
            @click="exportDuplicateReview"
          >下载 CSV</button>
          <button type="button" class="refresh-button" :disabled="duplicateReviewLoading" @click="loadDuplicateReview">
            {{ duplicateReviewLoading ? '正在审查…' : '重新扫描' }}
          </button>
        </div>
      </header>
      <p v-if="duplicateReviewLoading" class="duplicate-review-state" role="status">正在扫描资产原文件并计算 SHA-256…</p>
      <p v-else-if="duplicateReviewError" class="duplicate-review-state error-message" role="alert">{{ duplicateReviewError }}</p>
      <p v-else-if="duplicateReview && !duplicateReview.groups.length" class="duplicate-review-state">未发现 SHA-256 与文件大小均匹配的原文件。</p>
      <div v-else-if="duplicateReview" class="duplicate-review-groups">
        <article v-for="(group, index) in duplicateReview.groups" :key="group.sha256" class="duplicate-review-group">
          <header class="duplicate-group-heading">
            <h4>重复组 {{ index + 1 }}</h4>
            <span>{{ group.size_bytes.toLocaleString('zh-CN') }} 字节</span>
            <span>{{ group.files.length }} 个文件</span>
          </header>
          <dl class="duplicate-match-basis">
            <dt>匹配依据</dt>
            <dd>{{ duplicateMatchBasisLabel(group.match_basis) }}</dd>
            <dt>SHA-256</dt>
            <dd><code>{{ group.sha256 }}</code></dd>
          </dl>
          <ul class="duplicate-file-list">
            <li v-for="(file, fileIndex) in group.files" :key="`${file.asset_id}-${file.path}-${fileIndex}`">
              <span class="duplicate-file-name"><strong>{{ file.file_name }}</strong><small>资产编号：{{ file.asset_id }}</small></span>
              <code class="duplicate-file-path">{{ file.path }}</code>
            </li>
          </ul>
        </article>
      </div>
    </section>

    <section
      v-if="live && spatialModelDuplicateReviewOpen"
      id="spatial-model-duplicate-review-panel"
      data-testid="spatial-model-duplicate-review-panel"
      class="spatial-model-duplicate-review-panel"
      aria-labelledby="spatial-model-duplicate-review-title"
    >
      <header class="spatial-model-duplicate-review-heading">
        <div>
          <p class="eyebrow">只读扫描 · 不会移除或移动文件</p>
          <h3 id="spatial-model-duplicate-review-title">已存储三维模型重复项</h3>
          <p class="duplicate-review-help">扫描已上传并存储的 OBJ、STL、PLY 模型，按 SHA-256 完全相同的内容分组。建议保留和清理候选项仅供人工核对。</p>
        </div>
        <div class="spatial-model-duplicate-review-actions">
          <span v-if="spatialModelDuplicateReview" class="selection-count">发现 {{ spatialModelDuplicateReview.groups.length }} 组重复模型</span>
          <button
            type="button"
            class="download-button"
            data-testid="export-spatial-model-duplicate-review-csv"
            :disabled="!spatialModelDuplicateReview?.groups.length"
            @click="exportSpatialModelDuplicateReview"
          >导出 CSV</button>
          <button
            type="button"
            class="refresh-button"
            :disabled="spatialModelDuplicateReviewLoading"
            @click="loadSpatialModelDuplicateReview"
          >
            {{ spatialModelDuplicateReviewLoading ? '正在扫描…' : '重新扫描' }}
          </button>
        </div>
      </header>
      <p v-if="spatialModelDuplicateReviewLoading" class="duplicate-review-state" role="status">正在扫描已存储的 OBJ、STL、PLY 模型并计算 SHA-256…</p>
      <p v-else-if="spatialModelDuplicateReviewError" class="duplicate-review-state error-message" role="alert">{{ spatialModelDuplicateReviewError }}</p>
      <p v-else-if="spatialModelDuplicateReview && !spatialModelDuplicateReview.groups.length" class="duplicate-review-state">未发现内容相同的已存储三维模型。</p>
      <div v-else-if="spatialModelDuplicateReview" class="spatial-model-duplicate-review-groups">
        <article v-for="(group, index) in spatialModelDuplicateReview.groups" :key="group.sha256" class="spatial-model-duplicate-review-group">
          <header class="duplicate-group-heading">
            <h4>重复组 {{ index + 1 }}</h4>
            <span>{{ group.duplicate_count }} 个模型</span>
            <span>{{ group.size_bytes.toLocaleString('zh-CN') }} 字节</span>
          </header>
          <dl class="duplicate-match-basis">
            <dt>SHA-256</dt>
            <dd><code>{{ group.sha256 }}</code></dd>
          </dl>
          <ul class="spatial-model-duplicate-review-files">
            <li v-for="file in group.files" :key="file.model_id">
              <span class="spatial-model-duplicate-file-name">
                <strong>{{ file.file_name }}</strong>
                <small>资产编号：{{ file.asset_id }} · 模型编号：{{ file.model_id }}</small>
              </span>
              <span class="spatial-model-duplicate-file-format">格式：{{ file.format }}</span>
              <span class="spatial-model-duplicate-file-size">{{ file.size_bytes.toLocaleString('zh-CN') }} 字节</span>
              <strong class="spatial-model-duplicate-recommendation" :class="file.recommendation">
                {{ spatialModelRecommendationLabel(file.recommendation) }}
              </strong>
              <code class="spatial-model-duplicate-file-path">{{ file.path }}</code>
            </li>
          </ul>
        </article>
      </div>
    </section>

    <section v-if="live && assetTypeInventoryOpen" id="asset-type-inventory-panel" data-testid="asset-type-inventory-panel" class="duplicate-review-panel" aria-labelledby="asset-type-inventory-title">
      <header class="duplicate-review-heading">
        <div>
          <p class="eyebrow">只读清单 · 不修改源文件</p>
          <h3 id="asset-type-inventory-title">按文件类型汇总</h3>
          <p class="duplicate-review-help">汇总资产原文件和三维模型的元数据；路径为应用内相对路径，不包含服务器磁盘位置。</p>
        </div>
        <div class="duplicate-review-actions">
          <label class="asset-type-filter-label" for="asset-type-filter">文件类型</label>
          <select id="asset-type-filter" data-testid="asset-type-filter" v-model="selectedAssetFileType" class="asset-type-filter">
            <option v-for="fileType in assetFileTypes" :key="fileType" :value="fileType">
              {{ fileType === '全部' || fileType === '无扩展名' ? fileType : `.${fileType}` }}
            </option>
          </select>
          <span v-if="assetTypeInventory" class="selection-count">匹配 {{ filteredAssetTypeInventory.length }} 项</span>
          <button
            type="button"
            class="download-button"
            data-testid="export-asset-type-csv"
            :disabled="!filteredAssetTypeInventory.length"
            @click="exportAssetTypeInventory"
          >导出当前筛选 CSV</button>
          <button type="button" class="refresh-button" :disabled="assetTypeInventoryLoading" @click="loadAssetTypeInventory">
            {{ assetTypeInventoryLoading ? '正在扫描…' : '重新扫描' }}
          </button>
        </div>
      </header>
      <p v-if="assetTypeInventoryLoading" class="duplicate-review-state" role="status">正在读取文件类型元数据…</p>
      <p v-else-if="assetTypeInventoryError" class="duplicate-review-state error-message" role="alert">{{ assetTypeInventoryError }}</p>
      <p v-else-if="assetTypeInventory && !filteredAssetTypeInventory.length" class="duplicate-review-state" role="status">当前筛选没有符合条件的文件。</p>
      <div v-else-if="assetTypeInventory" class="duplicate-review-groups">
        <ul class="duplicate-file-list">
          <li v-for="file in filteredAssetTypeInventory" :key="`${file.asset_id}-${file.category}-${file.path}`">
            <span class="duplicate-file-name">
              <strong>{{ file.asset_name }}</strong>
              <small>{{ file.asset_id }} · {{ file.file_name }} · {{ file.category }}</small>
            </span>
            <span class="duplicate-file-path" :aria-label="`相对路径：${file.path}`">{{ file.path }}</span>
          </li>
        </ul>
      </div>
    </section>

    <SceneAssetGallery
      v-if="live && selectedRoom && inventory && !loading && !error"
      :assets="visibleAssets"
      :room-id="selectedRoom.id"
      :room-label="`${selectedRoom.room_code} · ${selectedRoom.room_name}`"
      :empty-message="inventory.counts.total ? '当前筛选下暂无关联资产，请调整设备状态或标签筛选。' : '当前房间场景暂无关联资产。'"
    />

    <section v-if="live && inventory" class="comparison-selection" aria-labelledby="comparison-selection-title">
      <div class="comparison-selection-heading">
        <div>
          <p class="eyebrow">独立选择 · 不影响批量操作</p>
          <h3 id="comparison-selection-title">联动模型对比</h3>
          <p class="comparison-selection-help">仅可选择带有原始 OBJ 或 STL 模型的设备；此选择与批量下载、移动设备的勾选相互独立。</p>
        </div>
        <div class="comparison-selection-actions">
          <span class="selection-count">已选 {{ selectedComparisonAssets.length }} / 2 台</span>
          <button data-testid="start-model-comparison" type="button" class="comparison-start-button" :disabled="selectedComparisonAssets.length !== 2" @click="openComparisonDialog">开始联动对比</button>
          <button type="button" class="refresh-button" :disabled="!selectedComparisonAssetIds.length" @click="selectedComparisonAssetIds = []">清空对比选择</button>
        </div>
      </div>
      <p data-testid="model-comparison-selection-status" class="comparison-selection-status" aria-live="polite">{{ comparisonSelectionStatus }}</p>
      <div v-if="comparableAssets.length" class="comparison-asset-options" role="group" aria-label="选择两台设备进行模型对比">
        <label v-for="asset in comparableAssets" :key="asset.asset_id" class="comparison-asset-option">
          <input
            :data-testid="`model-comparison-select-${asset.asset_id}`"
            type="checkbox"
            :checked="selectedComparisonAssetIds.includes(asset.asset_id)"
            :disabled="!selectedComparisonAssetIds.includes(asset.asset_id) && selectedComparisonAssetIds.length >= 2"
            @change="toggleComparisonAsset(asset.asset_id, ($event.target as HTMLInputElement).checked)"
          >
          <span><strong>{{ asset.name }}</strong><small>{{ asset.asset_id }} · {{ asset.model_preview?.filename }}</small></span>
        </label>
      </div>
      <p v-else class="comparison-selection-empty">支持格式：OBJ、STL。请上传至少两台设备的原始模型后刷新清单。</p>
    </section>

    <p v-if="moveMessage" class="move-message" role="status">{{ moveMessage }}</p>
    <p v-if="moveError && !moveDialogOpen" class="state-message error-message" role="alert">{{ moveError }}</p>
    <p v-if="fileOperationMessage" class="move-message" role="status">{{ fileOperationMessage }}</p>
    <p v-if="fileOperationError" class="state-message error-message" role="alert">{{ fileOperationError }}</p>
    <p
      id="selected-asset-bundle-state"
      data-testid="selected-asset-bundle-state"
      class="move-message"
      :hidden="!selectedAssetBundleMessage && !selectedAssetBundleError"
      :class="{ 'error-message': selectedAssetBundleError }"
      :role="selectedAssetBundleError ? 'alert' : 'status'"
      :aria-live="selectedAssetBundleError ? 'assertive' : 'polite'"
      aria-atomic="true"
    >{{ selectedAssetBundleError || selectedAssetBundleMessage }}</p>

    <p v-if="error" class="state-message error-message" role="alert">{{ error }}</p>
    <p v-else-if="!live" class="state-message">连接空间资产服务后，可查看实时借用与维护状态。</p>
    <p v-else-if="loading" class="state-message">正在加载房间设备…</p>
    <p v-else-if="!rooms.length" class="state-message">当前没有可选房间。</p>
    <p v-else-if="!visibleAssets.length" class="state-message">此房间暂无符合条件的设备。</p>

    <div v-else-if="inventory" class="asset-table-wrap">
      <table class="asset-table">
        <thead>
          <tr>
            <th><span class="sr-only">勾选打印标签</span></th>
            <th class="selection-cell">
              <input
                type="checkbox"
                aria-label="选择当前可见设备"
                :checked="allVisibleSelected"
                @change="toggleVisibleAssets(($event.target as HTMLInputElement).checked)"
              >
            </th>
            <th class="selection-cell">
              <span>联系表</span>
              <label class="contact-sheet-select-all">
                <input
                  data-testid="asset-contact-sheet-select-visible-assets"
                  type="checkbox"
                  aria-label="选择当前筛选的全部设备加入联系表"
                  :checked="allVisibleContactSheetAssetsSelected"
                  :indeterminate.prop="visibleContactSheetAssetsIndeterminate"
                  :disabled="!visibleAssets.length"
                  @change="toggleVisibleContactSheetAssets(($event.target as HTMLInputElement).checked)"
                >
                <span>全选当前结果</span>
              </label>
              <label class="contact-sheet-select-all">
                <input
                  data-testid="asset-contact-sheet-select-visible-images"
                  type="checkbox"
                  aria-label="选择当前可见图片加入联系表"
                  :checked="allVisibleImagesSelected"
                  :indeterminate.prop="visibleImagesIndeterminate"
                  :disabled="!visibleImageAssets.length"
                  @change="toggleVisibleContactSheetImages(($event.target as HTMLInputElement).checked)"
                >
                <span>全选图片</span>
              </label>
            </th>
            <th>设备</th>
            <th>借用情况</th>
            <th>维护状态</th>
            <th>设备状况</th>
            <th>原文件</th>
            <th>详情</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="asset in visibleAssets" :key="asset.asset_id">
            <td>
              <input
                type="checkbox"
                :checked="selectedLabelAssetIds.includes(asset.asset_id)"
                :aria-label="`勾选 ${asset.asset_id} 打印标签`"
                @change="toggleSelectedAsset(asset)"
              >
            </td>
            <td class="selection-cell">
              <input
                type="checkbox"
                :aria-label="`选择设备 ${asset.name}（${asset.asset_id}）`"
                :checked="selectedAssetIds.includes(asset.asset_id)"
                @change="toggleAsset(asset.asset_id, ($event.target as HTMLInputElement).checked)"
              >
            </td>
            <td class="selection-cell">
              <input
                :data-testid="`asset-contact-sheet-select-${asset.asset_id}`"
                type="checkbox"
                :aria-label="`选择 ${asset.name} 加入联系表`"
                :checked="selectedContactSheetAssetIds.includes(asset.asset_id)"
                @change="toggleContactSheetAsset(asset.asset_id, ($event.target as HTMLInputElement).checked)"
              >
            </td>
            <td>
              <strong class="asset-name">{{ asset.name }}</strong>
              <span class="asset-number">{{ asset.asset_id }}</span>
              <span class="asset-type">{{ asset.asset_type }}<template v-if="asset.serial_number"> · {{ asset.serial_number }}</template></span>
              <span v-if="assetTags(asset).length" class="asset-tag-list">{{ assetTags(asset).join(' · ') }}</span>
              <AssetModelPreview :preview="asset.model_preview" :detail-url="assetDetailUrl(asset)" />
            </td>
            <td>
              <span class="status-pill" :class="asset.due_status === 'overdue' ? 'danger' : asset.availability === 'checked_out' ? 'borrowed' : 'available'">{{ checkoutLabel(asset) }}</span>
              <span v-if="asset.borrower || asset.current_holder" class="detail-line">借用人：{{ asset.borrower || asset.current_holder }}</span>
              <span v-if="asset.checkout_due_date" class="detail-line">应还：{{ dateLabel(asset.checkout_due_date) }}</span>
            </td>
            <td>
              <span class="maintenance-label" :class="{ pending: asset.maintenance_status === 'pending' || asset.maintenance_status === 'in_progress' || asset.condition_status !== 'normal' }">
                {{ maintenanceLabel(asset) }}
              </span>
              <span v-if="asset.maintenance_due_date" class="detail-line">计划：{{ dateLabel(asset.maintenance_due_date) }}</span>
              <span class="repair-history-line" :class="{ recorded: asset.repair_record_count > 0 }">
                {{ asset.repair_record_count > 0 ? `维修历史 ${asset.repair_record_count} 条` : '暂无维修历史' }}
              </span>
              <span v-if="asset.latest_repair_date" class="detail-line">最近维修：{{ dateLabel(asset.latest_repair_date) }}</span>
            </td>
            <td>{{ conditionLabel(asset.condition_status) }}</td>
            <td class="original-file-actions">
              <button
                type="button"
                class="download-link"
                :disabled="downloadingAssetIds.includes(asset.asset_id) || handoffPackExporting"
                @click="downloadOriginalFile(asset.asset_id)"
              >
                {{ downloadingAssetIds.includes(asset.asset_id) ? '正在下载…' : '下载原文件' }}
              </button>
              <label v-if="canUploadOriginalFiles" class="upload-button" :class="{ busy: uploadingAssetIds.includes(asset.asset_id) }">
                <span>{{ uploadingAssetIds.includes(asset.asset_id) ? '正在上传…' : '上传/替换' }}</span>
                <input
                  type="file"
                  class="visually-hidden"
                  :aria-label="`上传或替换资产 ${asset.asset_id} 的原文件`"
                  :disabled="uploadingAssetIds.includes(asset.asset_id)"
                  @change="uploadOriginalFile(asset.asset_id, $event)"
                >
              </label>
            </td>
            <td><a class="detail-link" :href="assetDetailUrl(asset)" target="_blank" rel="noopener">打开详情 ↗</a></td>
          </tr>
        </tbody>
      </table>
    </div>

    <AssetContactSheet
      v-if="inventory?.assets.length"
      :assets="selectedContactSheetAssets"
      :room-label="selectedRoom ? `${selectedRoom.room_code} · ${selectedRoom.room_name}` : ''"
    />

    <LinkedModelComparison
      v-if="comparisonDialogOpen"
      :assets="selectedComparisonAssets"
      @close="comparisonDialogOpen = false"
    />

    <div v-if="moveDialogOpen" class="move-dialog-backdrop" @click.self="closeMoveDialog" @keydown.esc="closeMoveDialog">
      <section class="move-dialog" role="dialog" aria-modal="true" aria-labelledby="move-dialog-title" tabindex="-1">
        <header class="move-dialog-heading">
          <div>
            <p class="eyebrow">设备位置变更</p>
            <h3 id="move-dialog-title">确认批量移动</h3>
          </div>
          <button type="button" class="dialog-close" aria-label="关闭确认窗口" :disabled="moving" @click="closeMoveDialog">×</button>
        </header>
        <p class="move-route">
          <span>{{ selectedRoom?.room_code }} · {{ selectedRoom?.room_name }}</span>
          <span aria-hidden="true">→</span>
          <label>
            <span class="visually-hidden">目标房间</span>
            <select v-model.number="targetRoomId" aria-label="目标房间">
              <option v-for="room in targetRooms" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
            </select>
          </label>
        </p>
        <p class="dialog-summary">将移动以下 {{ selectedAssets.length }} 台设备</p>
        <ul class="move-asset-list">
          <li v-for="asset in selectedAssets" :key="asset.asset_id">
            <span><strong>{{ asset.name }}</strong><small>{{ asset.asset_id }}</small></span>
            <span class="status-pill" :class="asset.availability === 'checked_out' ? 'borrowed' : 'available'">{{ checkoutLabel(asset) }}</span>
          </li>
        </ul>
        <p v-if="moveError" class="dialog-error" role="alert">{{ moveError }}</p>
        <footer class="move-dialog-actions">
          <button type="button" class="cancel-button" :disabled="moving" @click="closeMoveDialog">取消</button>
          <button type="button" class="move-button" :disabled="!targetRoom || moving" @click="confirmMove">
            {{ moving ? '正在移动…' : `确认移动 ${selectedAssets.length} 台设备` }}
          </button>
        </footer>
      </section>
    </div>
  </section>
</template>

<style scoped>
.room-assets-page { display: grid; gap: 18px; padding: 8px 0 24px; color: #243a32; }
.page-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 20px; }
.eyebrow { margin: 0 0 5px; color: #71847b; font-size: 11px; letter-spacing: .08em; }
h2 { margin: 0; font-size: 22px; }
.page-description { margin: 7px 0 0; color: #75857e; font-size: 13px; }
.room-picker { display: grid; gap: 6px; min-width: min(360px, 100%); color: #60736b; font-size: 12px; }
.room-picker select { min-height: 40px; padding: 0 12px; border: 1px solid #d9e4de; border-radius: 8px; background: white; color: #2b4037; font: inherit; }
.selected-room-line { display: flex; align-items: center; gap: 10px; color: #62746c; font-size: 12px; }
.selected-room-line strong { color: #344f43; font-size: 14px; }
.summary-grid { display: grid; grid-template-columns: repeat(6, minmax(100px, 1fr)); gap: 10px; }
.summary-card { display: grid; gap: 5px; min-height: 68px; padding: 12px 14px; border: 1px solid #e0e9e4; border-radius: 10px; background: #fff; }
.summary-card span { color: #75857e; font-size: 11px; }
.summary-card strong { color: #28463a; font-size: 22px; line-height: 1; }
.summary-card.total { background: #f3f8f5; }
.summary-card.warning strong { color: #a45c25; }
.inventory-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.comparison-selection { display: grid; gap: 11px; padding: 15px; border: 1px solid #dce8e1; border-radius: 10px; background: #f8fbf9; }
.comparison-selection-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; }
.comparison-selection-heading h3 { margin: 0; color: #2d493b; font-size: 15px; }
.comparison-selection-help, .comparison-selection-status, .comparison-selection-empty { margin: 5px 0 0; color: #71827a; font-size: 11px; }
.comparison-selection-status { margin: 0; }
.comparison-selection-empty { padding: 10px; border: 1px dashed #dce6e0; border-radius: 7px; }
.comparison-selection-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 7px; }
.comparison-asset-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 7px; }
.comparison-asset-option { display: flex; align-items: flex-start; gap: 8px; min-width: 0; padding: 9px 10px; border: 1px solid #e0e9e4; border-radius: 7px; background: white; cursor: pointer; }
.comparison-asset-option input { flex: none; margin: 2px 0 0; accent-color: #34785a; }
.comparison-asset-option span { display: grid; gap: 3px; min-width: 0; color: #30483b; font-size: 11px; }
.comparison-asset-option small { overflow: hidden; color: #829088; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.comparison-asset-option input:disabled { cursor: not-allowed; }
.inventory-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 7px; }
.duplicate-review-panel { display: grid; gap: 13px; padding: 16px; border: 1px solid #dce8e1; border-radius: 10px; background: #f8fbf9; }
.spatial-model-duplicate-review-panel { display: grid; gap: 13px; padding: 16px; border: 1px solid #d7e3f1; border-radius: 10px; background: #f7faff; }
.spatial-model-duplicate-review-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.spatial-model-duplicate-review-heading h3 { margin: 0; color: #2f4965; font-size: 16px; }
.spatial-model-duplicate-review-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 7px; }
.spatial-model-duplicate-review-groups { display: grid; gap: 10px; }
.spatial-model-duplicate-review-group { display: grid; gap: 10px; padding: 13px; border: 1px solid #e0e8f0; border-radius: 8px; background: white; }
.spatial-model-duplicate-review-files { display: grid; gap: 0; margin: 0; padding: 0; border: 1px solid #e3eaf1; border-radius: 7px; list-style: none; }
.spatial-model-duplicate-review-files li { display: grid; grid-template-columns: minmax(130px, 1.2fr) auto auto auto minmax(120px, 1fr); align-items: start; gap: 10px; padding: 10px; border-bottom: 1px solid #edf1f5; }
.spatial-model-duplicate-review-files li:last-child { border-bottom: 0; }
.spatial-model-duplicate-file-name { display: grid; gap: 3px; min-width: 0; color: #344d68; font-size: 11px; overflow-wrap: anywhere; }
.spatial-model-duplicate-file-name small { color: #8290a0; font-size: 10px; }
.spatial-model-duplicate-file-format, .spatial-model-duplicate-file-size { color: #687d91; font-size: 11px; white-space: nowrap; }
.spatial-model-duplicate-recommendation { font-size: 11px; white-space: nowrap; }
.spatial-model-duplicate-recommendation.keep { color: #267451; }
.spatial-model-duplicate-recommendation.cleanup_candidate { color: #9a5c22; }
.spatial-model-duplicate-file-path { min-width: 0; color: #526a82; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 10px; overflow-wrap: anywhere; }
.duplicate-review-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.duplicate-review-heading h3 { margin: 0; color: #2d493b; font-size: 16px; }
.duplicate-review-help { margin: 6px 0 0; color: #71827a; font-size: 11px; }
.duplicate-review-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 7px; }
.duplicate-review-state { margin: 0; padding: 12px; border: 1px dashed #dce6e0; border-radius: 7px; color: #71827a; font-size: 12px; }
.duplicate-review-state.error-message { border-color: #efc8c4; background: #fff8f7; color: #a84238; }
.asset-type-filter-label { color: #71827a; font-size: 11px; }
.asset-type-filter { min-height: 34px; padding: 0 9px; border: 1px solid #dce6e0; border-radius: 7px; background: white; color: #40564b; font: inherit; font-size: 11px; }
.duplicate-review-groups { display: grid; gap: 10px; }
.duplicate-review-group { display: grid; gap: 10px; padding: 13px; border: 1px solid #e0e9e4; border-radius: 8px; background: white; }
.duplicate-group-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.duplicate-group-heading h4 { margin: 0 auto 0 0; color: #30483b; font-size: 13px; }
.duplicate-group-heading span { color: #71827a; font-size: 11px; }
.duplicate-match-basis { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 5px 10px; margin: 0; font-size: 11px; }
.duplicate-match-basis dt { color: #71827a; }
.duplicate-match-basis dd { min-width: 0; margin: 0; color: #40564b; overflow-wrap: anywhere; }
.duplicate-match-basis code, .duplicate-file-path { color: #4c6758; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 10px; }
.duplicate-file-list { display: grid; gap: 0; margin: 0; padding: 0; border: 1px solid #e6ede9; border-radius: 7px; list-style: none; }
.duplicate-file-list li { display: grid; grid-template-columns: minmax(150px, .7fr) minmax(0, 1.3fr); align-items: start; gap: 12px; padding: 9px 10px; border-bottom: 1px solid #edf1ee; }
.duplicate-file-list li:last-child { border-bottom: 0; }
.duplicate-file-name { display: grid; gap: 3px; min-width: 0; color: #30483b; font-size: 11px; overflow-wrap: anywhere; }
.duplicate-file-name small { color: #829088; font-size: 10px; }
.duplicate-file-path { min-width: 0; overflow-wrap: anywhere; }
.selection-count { color: #71827a; font-size: 12px; white-space: nowrap; }
.status-filters { display: flex; flex-wrap: wrap; gap: 7px; }
.tag-filters { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; min-width: 0; margin: 0; padding: 0; border: 0; }
.tag-filter-help { flex-basis: 100%; margin: -5px 0 0; color: #71827a; font-size: 11px; }
.tag-filters legend { float: left; margin-right: 4px; color: #71827a; font-size: 12px; }
.tag-filter-option { display: inline-flex; align-items: center; gap: 5px; min-height: 30px; padding: 0 9px; border: 1px solid #dce6e0; border-radius: 16px; background: #fff; color: #5c7067; font-size: 11px; cursor: pointer; }
.tag-filter-option input { margin: 0; accent-color: #34785a; }
.filter-button, .refresh-button { min-height: 34px; padding: 0 12px; border: 1px solid #dce6e0; border-radius: 18px; background: #fff; color: #5c7067; font: inherit; font-size: 12px; cursor: pointer; }
.filter-button.active { border-color: #3b7960; background: #eaf4ee; color: #2c644b; font-weight: 700; }
.refresh-button { border-radius: 7px; white-space: nowrap; }
.refresh-button:disabled { opacity: .55; cursor: wait; }
.toolbar-actions { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 10px; }
.selection-count { color: #61776c; font-size: 12px; white-space: nowrap; }
.move-button, .comparison-start-button, .cancel-button { min-height: 38px; padding: 0 14px; border: 1px solid #317257; border-radius: 8px; background: #34785a; color: white; font: inherit; font-size: 12px; font-weight: 650; cursor: pointer; white-space: nowrap; }
.download-button, .upload-button { display: inline-flex; align-items: center; justify-content: center; min-height: 34px; padding: 0 10px; border: 1px solid #d4e3da; border-radius: 7px; background: #f5faf7; color: #347257; font: inherit; font-size: 11px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.download-button:disabled, .move-button:disabled, .comparison-start-button:disabled, .cancel-button:disabled, .dialog-close:disabled { opacity: .55; cursor: wait; }
.original-file-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; white-space: nowrap; }
.download-link { padding: 0; border: 0; background: transparent; color: #34775a; font: inherit; font-size: 11px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.download-link:hover:not(:disabled) { text-decoration: underline; }
.download-link:disabled, .upload-button.busy { opacity: .55; cursor: wait; }
.move-message { margin: 0; padding: 11px 14px; border: 1px solid #cde4d4; border-radius: 8px; background: #f1f8f3; color: #316847; font-size: 12px; }
.selection-cell { width: 42px; text-align: center !important; }
.selection-cell input { width: 16px; height: 16px; accent-color: #34785a; cursor: pointer; }
.contact-sheet-select-all { display: flex; align-items: center; justify-content: center; gap: 4px; margin-top: 5px; cursor: pointer; }
.contact-sheet-select-all input:disabled { cursor: not-allowed; }
.move-dialog-backdrop { position: fixed; z-index: 1000; inset: 0; display: grid; place-items: center; padding: 20px; background: rgb(23 38 31 / 42%); }
.move-dialog { display: grid; gap: 16px; width: min(560px, 100%); max-height: min(80vh, 760px); overflow: auto; padding: 22px; border: 1px solid #dce7e0; border-radius: 14px; background: #fff; box-shadow: 0 20px 60px rgb(22 40 30 / 22%); }
.move-dialog-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.move-dialog-heading h3 { margin: 0; color: #253e32; font-size: 19px; }
.dialog-close { width: 34px; height: 34px; border: 1px solid #e0e8e3; border-radius: 8px; background: white; color: #687b71; font-size: 22px; cursor: pointer; }
.move-route { display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 12px; margin: 0; color: #41594d; font-size: 13px; }
.move-route select { width: 100%; min-height: 40px; padding: 0 10px; border: 1px solid #d9e4de; border-radius: 8px; background: white; color: #2b4037; font: inherit; }
.dialog-summary { margin: 0; color: #64786d; font-size: 12px; }
.move-asset-list { display: grid; gap: 0; max-height: 280px; overflow: auto; margin: 0; padding: 0; border: 1px solid #e2eae5; border-radius: 9px; list-style: none; }
.move-asset-list li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 12px; border-bottom: 1px solid #edf1ee; }
.move-asset-list li:last-child { border-bottom: 0; }
.move-asset-list li > span:first-child { display: grid; gap: 3px; color: #30483b; font-size: 12px; }
.move-asset-list small { color: #829088; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 10px; }
.move-dialog-actions { display: flex; justify-content: flex-end; gap: 9px; }
.cancel-button { border-color: #dce6e0; background: white; color: #5c7067; }
.dialog-error { margin: 0; color: #a84238; font-size: 12px; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; }
.state-message { margin: 0; padding: 30px 16px; border: 1px dashed #dce6e0; border-radius: 10px; color: #74847d; text-align: center; font-size: 13px; }
.error-message { border-color: #efc8c4; background: #fff8f7; color: #a84238; }
.asset-table-wrap { overflow-x: auto; border: 1px solid #e1e9e4; border-radius: 10px; background: #fff; }
.asset-table { width: 100%; border-collapse: collapse; text-align: left; }
.asset-table th { padding: 11px 14px; border-bottom: 1px solid #e6ede9; background: #f7faf8; color: #71827a; font-size: 11px; font-weight: 600; white-space: nowrap; }
.asset-table td { padding: 13px 14px; border-bottom: 1px solid #edf1ee; color: #40564b; font-size: 12px; vertical-align: middle; }
.asset-table tbody tr:last-child td { border-bottom: 0; }
.asset-table tbody tr:hover { background: #fbfdfc; }
.asset-name, .asset-number, .asset-type, .detail-line { display: block; }
.asset-name { color: #263d33; font-size: 13px; }
.asset-number { margin-top: 3px; color: #3d7861; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; }
.asset-type, .detail-line { margin-top: 4px; color: #829088; font-size: 11px; }
.asset-tag-list { display: block; margin-top: 5px; color: #47795f; font-size: 10px; }
.status-pill { display: inline-flex; border-radius: 12px; padding: 4px 8px; background: #edf5ef; color: #397050; font-size: 11px; white-space: nowrap; }
.status-pill.borrowed { background: #fff4e7; color: #98601e; }
.status-pill.danger { background: #fff0ee; color: #ab483e; }
.maintenance-label { color: #557164; }
.maintenance-label.pending { color: #a25a24; font-weight: 600; }
.repair-history-line { display: block; margin-top: 5px; color: #829088; font-size: 11px; }
.repair-history-line.recorded { color: #426f5c; }
.detail-link { color: #34775a; font-weight: 600; text-decoration: none; white-space: nowrap; }
.detail-link:hover { text-decoration: underline; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
@media (max-width: 900px) { .summary-grid { grid-template-columns: repeat(3, minmax(100px, 1fr)); } }
@media (max-width: 650px) { .page-heading, .inventory-toolbar, .comparison-selection-heading, .duplicate-review-heading, .spatial-model-duplicate-review-heading { align-items: stretch; flex-direction: column; } .room-picker { min-width: 0; } .summary-grid { grid-template-columns: repeat(2, minmax(100px, 1fr)); } .toolbar-actions, .comparison-selection-actions, .duplicate-review-actions, .spatial-model-duplicate-review-actions { justify-content: space-between; flex-wrap: wrap; } .duplicate-file-list li, .spatial-model-duplicate-review-files li { grid-template-columns: 1fr; gap: 5px; } .move-route { grid-template-columns: 1fr; } .move-route > span[aria-hidden] { transform: rotate(90deg); justify-self: center; } .move-dialog { padding: 17px; } }
</style>
