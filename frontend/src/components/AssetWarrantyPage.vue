<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { assetWarrantyApi } from '../services/assetWarrantyApi'
import { assetQuickGuideApi } from '../services/assetQuickGuideApi'
import type { AssetQuickGuideManual } from '../services/assetQuickGuideApi'
import type { WarrantyAsset, WarrantyAssetPayload, WarrantyStatus } from '../types/assetWarranty'
import type { Room } from '../types/spatial'

const props = defineProps<{ live: boolean; rooms: Room[]; canManage: boolean }>()

const statusOptions: Array<{ value: WarrantyStatus | 'all'; label: string }> = [
  { value: 'all', label: '全部保修状态' },
  { value: 'upcoming', label: '即将到期' },
  { value: 'expired', label: '已过期' },
  { value: 'active', label: '保修有效' },
  { value: 'none', label: '未登记保修' },
]

const statusLabels: Record<WarrantyStatus, string> = {
  none: '未登记保修',
  active: '保修有效',
  upcoming: '即将到期',
  expired: '已过期',
}

const query = ref('')
const statusFilter = ref<WarrantyStatus | 'all'>('all')
const assets = ref<WarrantyAsset[]>([])
const selectedAsset = ref<WarrantyAsset | null>(null)
const loading = ref(false)
const error = ref('')
const editorOpen = ref(false)
const saving = ref(false)
const formError = ref('')
const editingId = ref<string | null>(null)
const guideInstructions = ref('')
const guideManuals = ref<AssetQuickGuideManual[]>([])
const guideTitleDraft = ref('')
const guideUrlDraft = ref('')
const guideLoading = ref(false)
const guideError = ref('')
const guideValidationError = ref('')
let guideLoadVersion = 0
let loadVersion = 0
let detailVersion = 0

const form = reactive({
  asset_id: '',
  name: '',
  asset_type: '',
  serial_number: '',
  assigned_room_id: '',
  condition_status: 'normal',
  warranty_vendor: '',
  warranty_start_date: '',
  warranty_expiry_date: '',
  purchase_date: '',
  asset_original_value: '',
  useful_life_years: '',
})

const pageTitle = computed(() => statusFilter.value === 'all'
  ? `资产保修台账（${assets.value.length}）`
  : `${statusOptions.find((item) => item.value === statusFilter.value)?.label ?? '资产'}（${assets.value.length}）`)

function dateLabel(value: string | null | undefined) {
  return value ? value.slice(0, 10) : '—'
}

function moneyLabel(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return new Intl.NumberFormat('zh-CN', {
    style: 'currency',
    currency: 'CNY',
    maximumFractionDigits: 2,
  }).format(value)
}

function statusClass(status: WarrantyStatus) {
  return `warranty-status-${status}`
}

function clearForm() {
  form.asset_id = ''
  form.name = ''
  form.asset_type = ''
  form.serial_number = ''
  form.assigned_room_id = ''
  form.condition_status = 'normal'
  form.warranty_vendor = ''
  form.warranty_start_date = ''
  form.warranty_expiry_date = ''
  form.purchase_date = ''
  form.asset_original_value = ''
  form.useful_life_years = ''
  guideInstructions.value = ''
  guideManuals.value = []
  guideTitleDraft.value = ''
  guideUrlDraft.value = ''
  guideLoading.value = false
  guideError.value = ''
  guideValidationError.value = ''
}

function openCreate() {
  editingId.value = null
  clearForm()
  formError.value = ''
  guideValidationError.value = ''
  editorOpen.value = true
}

function openEdit(asset: WarrantyAsset) {
  editingId.value = asset.asset_id
  form.asset_id = asset.asset_id
  form.name = asset.name
  form.asset_type = asset.asset_type
  form.serial_number = asset.serial_number ?? ''
  form.assigned_room_id = asset.assigned_room_id === null ? '' : String(asset.assigned_room_id)
  form.condition_status = asset.condition_status || 'normal'
  form.warranty_vendor = asset.warranty_vendor ?? ''
  form.warranty_start_date = dateLabel(asset.warranty_start_date) === '—' ? '' : dateLabel(asset.warranty_start_date)
  form.warranty_expiry_date = dateLabel(asset.warranty_expiry_date) === '—' ? '' : dateLabel(asset.warranty_expiry_date)
  form.purchase_date = dateLabel(asset.purchase_date) === '—' ? '' : dateLabel(asset.purchase_date)
  form.asset_original_value = asset.asset_original_value == null ? '' : String(asset.asset_original_value)
  form.useful_life_years = asset.useful_life_years == null ? '' : String(asset.useful_life_years)
  formError.value = ''
  guideValidationError.value = ''
  editorOpen.value = true
  void loadQuickGuide(asset.asset_id)
}

async function loadQuickGuide(assetId: string) {
  const version = ++guideLoadVersion
  guideLoading.value = true
  guideError.value = ''
  guideInstructions.value = ''
  guideManuals.value = []
  try {
    const guide = await assetQuickGuideApi.get(assetId)
    if (version !== guideLoadVersion || editingId.value !== assetId) return
    guideInstructions.value = guide.instructions
    guideManuals.value = guide.manuals.map((manual) => ({ ...manual }))
  } catch (err) {
    if (version === guideLoadVersion && editingId.value === assetId) {
      guideError.value = (err as Error).message || '无法加载设备使用说明。'
    }
  } finally {
    if (version === guideLoadVersion) guideLoading.value = false
  }
}

function addGuideManual() {
  const title = guideTitleDraft.value.trim()
  const url = guideUrlDraft.value.trim()
  if (!title || !url) {
    guideValidationError.value = '请填写手册标题和链接后再添加。'
    return
  }
  guideManuals.value.push({ title, url })
  guideTitleDraft.value = ''
  guideUrlDraft.value = ''
  guideValidationError.value = ''
}

function moveGuideManual(index: number, offset: -1 | 1) {
  const destination = index + offset
  if (destination < 0 || destination >= guideManuals.value.length) return
  const manuals = [...guideManuals.value]
  ;[manuals[index], manuals[destination]] = [manuals[destination], manuals[index]]
  guideManuals.value = manuals
}

function removeGuideManual(index: number) {
  guideManuals.value = guideManuals.value.filter((_, current) => current !== index)
}

async function loadAssets() {
  const version = ++loadVersion
  error.value = ''
  if (!props.live) {
    assets.value = []
    selectedAsset.value = null
    loading.value = false
    return
  }
  loading.value = true
  try {
    const result = await assetWarrantyApi.list(query.value, statusFilter.value)
    if (version !== loadVersion) return
    assets.value = result
    if (selectedAsset.value) {
      selectedAsset.value = result.find((item) => item.asset_id === selectedAsset.value?.asset_id) ?? null
    }
    if (!selectedAsset.value && result.length) await selectAsset(result[0])
  } catch (err) {
    if (version === loadVersion) error.value = (err as Error).message || '无法加载资产保修台账。'
  } finally {
    if (version === loadVersion) loading.value = false
  }
}

async function selectAsset(asset: WarrantyAsset) {
  selectedAsset.value = asset
  const version = ++detailVersion
  try {
    const detail = await assetWarrantyApi.get(asset.asset_id)
    if (version === detailVersion) selectedAsset.value = detail
  } catch (err) {
    if (version === detailVersion) error.value = (err as Error).message || '无法加载资产详情。'
  }
}

watch(statusFilter, () => void loadAssets())
onMounted(() => void loadAssets())

async function saveAsset() {
  if (saving.value || guideLoading.value || guideError.value) return
  if (guideTitleDraft.value.trim() || guideUrlDraft.value.trim()) {
    guideValidationError.value = '请先添加当前填写的手册链接，或清空未完成的标题和链接。'
    return
  }
  const start = form.warranty_start_date.trim() || null
  const expiry = form.warranty_expiry_date.trim() || null
  if (start && expiry && expiry < start) {
    formError.value = '保修到期日期不能早于开始日期。'
    return
  }
  const depreciationFields = [form.purchase_date, form.asset_original_value.trim(), form.useful_life_years.trim()]
  const depreciationFieldCount = depreciationFields.filter(Boolean).length
  if (depreciationFieldCount > 0 && depreciationFieldCount < depreciationFields.length) {
    formError.value = '请同时填写购置日期、资产原值和使用年限，或将三项全部留空。'
    return
  }
  const originalValue = form.asset_original_value.trim() ? Number(form.asset_original_value) : null
  const usefulLifeYears = form.useful_life_years.trim() ? Number(form.useful_life_years) : null
  if (originalValue !== null && (!Number.isFinite(originalValue) || originalValue <= 0)) {
    formError.value = '资产原值必须是大于 0 的有效金额。'
    return
  }
  if (usefulLifeYears !== null && (!Number.isInteger(usefulLifeYears) || usefulLifeYears < 1 || usefulLifeYears > 100)) {
    formError.value = '使用年限须为 1 至 100 之间的整数。'
    return
  }
  if (!editingId.value && (!form.asset_id.trim() || !form.name.trim() || !form.asset_type.trim())) {
    formError.value = '请填写资产编号、名称和类型。'
    return
  }
  const payload: WarrantyAssetPayload = {
    name: form.name.trim(),
    asset_type: form.asset_type.trim(),
    serial_number: form.serial_number.trim() || null,
    assigned_room_id: form.assigned_room_id ? Number(form.assigned_room_id) : null,
    condition_status: form.condition_status,
    warranty_vendor: form.warranty_vendor.trim() || null,
    warranty_start_date: start,
    warranty_expiry_date: expiry,
    purchase_date: form.purchase_date || null,
    asset_original_value: originalValue,
    useful_life_years: usefulLifeYears,
  }
  if (!editingId.value) payload.asset_id = form.asset_id.trim()

  saving.value = true
  formError.value = ''
  let assetSaved = false
  try {
    const saved = editingId.value
      ? await assetWarrantyApi.update(editingId.value, payload)
      : await assetWarrantyApi.create(payload)
    assetSaved = true
    // Keep a newly created asset in edit mode if its guide write fails, so a
    // retry updates the asset instead of trying to create it a second time.
    editingId.value = saved.asset_id
    await assetQuickGuideApi.save(saved.asset_id, {
      instructions: guideInstructions.value.trim(),
      manuals: guideManuals.value.map((manual) => ({ title: manual.title.trim(), url: manual.url.trim() })),
    })
    editorOpen.value = false
    await loadAssets()
    await selectAsset(saved)
  } catch (err) {
    const detail = (err as Error).message || '未知错误。'
    formError.value = assetSaved
      ? `资产已保存，但设备使用说明未能保存：${detail}`
      : `保存资产失败：${detail}`
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="warranty-page" aria-labelledby="warranty-title">
    <header class="warranty-heading">
      <div>
        <h2 id="warranty-title">资产保修管理</h2>
        <p>记录厂商与保修日期，按状态筛选需要续保或更换的设备。</p>
      </div>
      <button v-if="canManage" type="button" class="btn btn-primary" data-testid="new-asset-button" :disabled="!live" @click="openCreate">新增资产</button>
    </header>

    <div v-if="!live" class="warranty-notice" role="status">当前未连接真实资产服务。连接后可创建资产并查看保修台账。</div>
    <template v-else>
      <div class="warranty-toolbar">
        <form class="warranty-search" role="search" data-testid="warranty-search-form" @submit.prevent="loadAssets">
          <label for="warranty-query">搜索资产</label>
          <input id="warranty-query" v-model="query" type="search" placeholder="编号、名称或序列号">
          <button type="submit" class="btn btn-outline">搜索</button>
        </form>
        <label class="warranty-filter">
          <span>保修状态</span>
          <select v-model="statusFilter" aria-label="按保修状态筛选" data-testid="warranty-status-filter">
            <option v-for="option in statusOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
      </div>

      <p v-if="error" class="warranty-error" role="alert">{{ error }}</p>
      <div class="warranty-layout">
        <section class="warranty-list panel" aria-label="资产列表">
          <div class="warranty-list-heading">
            <h3>{{ pageTitle }}</h3>
            <span v-if="loading" class="warranty-muted">加载中…</span>
          </div>
          <div v-if="!assets.length && !loading" class="warranty-empty">
            {{ error ? '请检查服务连接后重试。' : '没有符合条件的资产。' }}
          </div>
          <div v-else class="table-wrap">
            <table class="data-table">
              <thead>
                <tr><th>资产</th><th>所在空间</th><th>保修厂商</th><th>到期日期</th><th>状态</th><th>操作</th></tr>
              </thead>
              <tbody>
                <tr v-for="asset in assets" :key="asset.asset_id" :class="{ 'warranty-row-selected': selectedAsset?.asset_id === asset.asset_id }">
                  <td><button type="button" class="warranty-asset-link" @click="selectAsset(asset)">{{ asset.name }}</button><small>{{ asset.asset_id }} · {{ asset.asset_type }}</small></td>
                  <td>{{ asset.assigned_room_code || asset.assigned_room_name || '未分配' }}</td>
                  <td>{{ asset.warranty_vendor || '—' }}</td>
                  <td>{{ dateLabel(asset.warranty_expiry_date) }}</td>
                  <td><span class="warranty-status" :class="statusClass(asset.warranty_status)">{{ statusLabels[asset.warranty_status] }}</span></td>
                  <td><button v-if="canManage" type="button" class="btn btn-outline btn-small" @click="openEdit(asset)">编辑</button></td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <aside v-if="selectedAsset" class="warranty-detail panel" aria-label="资产详情" data-testid="warranty-asset-detail">
          <div class="warranty-detail-heading">
            <div><span class="warranty-eyebrow">资产详情</span><h3>{{ selectedAsset.name }}</h3><p>{{ selectedAsset.asset_id }}</p></div>
            <button v-if="canManage" type="button" class="btn btn-outline btn-small" @click="openEdit(selectedAsset)">编辑</button>
          </div>
          <dl class="warranty-details">
            <div><dt>资产类型</dt><dd>{{ selectedAsset.asset_type || '—' }}</dd></div>
            <div><dt>序列号</dt><dd>{{ selectedAsset.serial_number || '—' }}</dd></div>
            <div><dt>所在空间</dt><dd>{{ selectedAsset.assigned_room_code ? `${selectedAsset.assigned_room_code} · ${selectedAsset.assigned_room_name || ''}` : selectedAsset.assigned_room_name || '未分配' }}</dd></div>
            <div><dt>保修厂商</dt><dd>{{ selectedAsset.warranty_vendor || '—' }}</dd></div>
            <div><dt>保修开始</dt><dd>{{ dateLabel(selectedAsset.warranty_start_date) }}</dd></div>
            <div><dt>保修到期</dt><dd>{{ dateLabel(selectedAsset.warranty_expiry_date) }}</dd></div>
            <div><dt>保修状态</dt><dd><span class="warranty-status" :class="statusClass(selectedAsset.warranty_status)">{{ statusLabels[selectedAsset.warranty_status] }}</span></dd></div>
            <div><dt>购置日期</dt><dd>{{ dateLabel(selectedAsset.purchase_date) }}</dd></div>
            <div><dt>资产原值</dt><dd>{{ moneyLabel(selectedAsset.asset_original_value) }}</dd></div>
            <div><dt>使用年限</dt><dd>{{ selectedAsset.useful_life_years == null ? '—' : `${selectedAsset.useful_life_years} 年` }}</dd></div>
            <div><dt>当前估值</dt><dd>{{ moneyLabel(selectedAsset.current_value) }}</dd></div>
            <div><dt>累计折旧</dt><dd>{{ moneyLabel(selectedAsset.accumulated_depreciation) }}</dd></div>
          </dl>
        </aside>
      </div>
    </template>

    <div v-if="editorOpen" class="modal-backdrop" @click.self="editorOpen = false">
      <form class="modal-card warranty-editor" data-testid="asset-editor-form" @submit.prevent="saveAsset">
        <h3>{{ editingId ? '编辑资产与保修信息' : '新增资产' }}</h3>
        <p class="warranty-muted">登记厂商和日期后，系统会根据保修到期日更新状态。</p>
        <div class="form-grid">
          <label>资产编号<input v-model="form.asset_id" required :disabled="Boolean(editingId)" maxlength="100"></label>
          <label>资产名称<input v-model="form.name" required maxlength="200"></label>
          <label>资产类型<input v-model="form.asset_type" required maxlength="100"></label>
          <label>序列号<input v-model="form.serial_number" maxlength="200"></label>
          <label>所在空间<select v-model="form.assigned_room_id"><option value="">未分配</option><option v-for="room in rooms" :key="room.id" :value="String(room.id)">{{ room.room_code }} · {{ room.room_name }}</option></select></label>
          <label>使用状态<select v-model="form.condition_status"><option value="normal">正常使用</option><option value="observing">观察使用</option><option value="unavailable">暂不可用</option><option value="assessment_required">待评估</option></select></label>
          <label>保修厂商<input v-model="form.warranty_vendor" data-testid="warranty-vendor-input" maxlength="200" placeholder="例如：设备原厂"></label>
          <label>保修开始日期<input v-model="form.warranty_start_date" data-testid="warranty-start-date-input" type="date"></label>
          <label class="full-span">保修到期日期<input v-model="form.warranty_expiry_date" data-testid="warranty-expiry-date-input" type="date"></label>
          <label>购置日期<input v-model="form.purchase_date" data-testid="asset-purchase-date-input" type="date"></label>
          <label>资产原值（元）<input v-model="form.asset_original_value" data-testid="asset-original-value-input" type="text" inputmode="decimal" placeholder="例如：12000"></label>
          <label>使用年限（年）<input v-model="form.useful_life_years" data-testid="asset-useful-life-input" type="text" inputmode="numeric" placeholder="例如：5"></label>
        </div>
        <section class="quick-guide-editor" aria-labelledby="quick-guide-editor-title" data-testid="quick-guide-editor">
          <div class="quick-guide-heading">
            <div>
              <h4 id="quick-guide-editor-title">设备使用说明</h4>
              <p class="warranty-muted">保存简要操作说明，并按展示顺序维护设备手册链接。</p>
            </div>
            <button v-if="guideError && editingId" type="button" class="btn btn-outline btn-small" data-testid="quick-guide-reload" :disabled="guideLoading" @click="loadQuickGuide(editingId)">重新加载</button>
          </div>
          <p v-if="guideLoading" class="warranty-muted" role="status">正在加载设备使用说明…</p>
          <p v-if="guideError" class="warranty-error" role="alert">{{ guideError }}</p>
          <p v-if="guideValidationError" class="warranty-error" role="alert">{{ guideValidationError }}</p>
          <label class="quick-guide-instructions-label">简要说明
            <textarea v-model="guideInstructions" data-testid="quick-guide-instructions" :disabled="guideLoading" maxlength="12000" rows="4" placeholder="设备启动、日常使用和停机时的简要步骤"></textarea>
          </label>
          <div class="quick-guide-manual-entry">
            <label>手册标题<input v-model="guideTitleDraft" data-testid="manual-title-input" :disabled="guideLoading" maxlength="120" placeholder="例如：快速操作手册"></label>
            <label>手册链接<input v-model="guideUrlDraft" data-testid="manual-url-input" :disabled="guideLoading" maxlength="2048" placeholder="https://… 或 /sample-data/manual.pdf"></label>
            <button type="button" class="btn btn-outline" data-testid="quick-guide-add-manual" :disabled="guideLoading" @click="addGuideManual">添加手册链接</button>
          </div>
          <p v-if="!guideManuals.length" class="warranty-muted quick-guide-empty">尚未添加手册链接。</p>
          <ol v-else class="quick-guide-manuals" data-testid="quick-guide-manual-list">
            <li v-for="(manual, index) in guideManuals" :key="`${index}-${manual.title}-${manual.url}`" :data-manual-index="index">
              <div><strong>{{ manual.title }}</strong><code>{{ manual.url }}</code></div>
              <div class="quick-guide-manual-actions">
                <button type="button" class="btn btn-outline btn-small" :data-testid="`manual-move-up-${index}`" :disabled="guideLoading || index === 0" @click="moveGuideManual(index, -1)">上移</button>
                <button type="button" class="btn btn-outline btn-small" :data-testid="`manual-move-down-${index}`" :disabled="guideLoading || index === guideManuals.length - 1" @click="moveGuideManual(index, 1)">下移</button>
                <button type="button" class="btn btn-outline btn-small" :data-testid="`manual-remove-${index}`" :disabled="guideLoading" @click="removeGuideManual(index)">移除</button>
              </div>
            </li>
          </ol>
        </section>
        <p v-if="formError" class="warranty-error" role="alert">{{ formError }}</p>
        <div class="modal-footer">
          <button type="button" class="btn btn-outline" :disabled="saving" @click="editorOpen = false">取消</button>
          <button type="submit" class="btn btn-primary" data-testid="asset-save-button" :disabled="saving || guideLoading || Boolean(guideError)">{{ saving ? '保存中…' : '保存' }}</button>
        </div>
      </form>
    </div>
  </section>
</template>

<style scoped>
.warranty-page { display: flex; flex-direction: column; gap: 14px; }
.warranty-heading, .warranty-list-heading, .warranty-detail-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.warranty-heading h2, .warranty-list-heading h3, .warranty-detail-heading h3 { margin: 0; }
.warranty-heading p, .warranty-detail-heading p { margin: 5px 0 0; color: var(--muted); font-size: 13px; }
.warranty-toolbar { display: flex; align-items: end; justify-content: space-between; gap: 14px; flex-wrap: wrap; padding: 12px 14px; background: #fff; border: 1px solid var(--border); border-radius: 12px; }
.warranty-search { display: flex; align-items: end; gap: 8px; }
.warranty-search label, .warranty-filter { display: flex; flex-direction: column; gap: 5px; color: var(--muted); font-size: 12px; font-weight: 600; }
.warranty-search input, .warranty-filter select { min-height: 36px; padding: 6px 9px; border: 1px solid var(--border); border-radius: 7px; background: #fff; color: var(--text); font: inherit; }
.warranty-search input { width: min(300px, 48vw); }
.warranty-layout { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(280px, .8fr); gap: 14px; align-items: start; }
.warranty-list.panel, .warranty-detail.panel { margin-top: 0; min-width: 0; }
.warranty-list-heading { margin-bottom: 6px; }
.warranty-list-heading h3 { font-size: 15px; }
.warranty-asset-link { display: block; padding: 0; border: 0; background: none; color: var(--primary); font: inherit; font-weight: 700; text-align: left; cursor: pointer; }
.warranty-asset-link:hover { text-decoration: underline; }
.data-table td small { display: block; margin-top: 3px; color: var(--muted); font-size: 11px; }
.warranty-row-selected td { background: #f8fbff; }
.warranty-status { display: inline-flex; align-items: center; padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; white-space: nowrap; }
.warranty-status-none { color: #475569; background: #f1f5f9; }
.warranty-status-active { color: #047857; background: #d1fae5; }
.warranty-status-upcoming { color: #b45309; background: #fef3c7; }
.warranty-status-expired { color: #b91c1c; background: #fee2e2; }
.warranty-detail-heading { align-items: flex-start; }
.warranty-eyebrow { color: var(--muted); font-size: 11px; }
.warranty-details { display: grid; grid-template-columns: 1fr 1fr; gap: 13px; margin: 18px 0 0; }
.warranty-details div { min-width: 0; }
.warranty-details dt { margin-bottom: 4px; color: var(--muted); font-size: 11px; }
.warranty-details dd { margin: 0; font-size: 13px; font-weight: 600; overflow-wrap: anywhere; }
.warranty-empty, .warranty-notice { padding: 18px; color: var(--muted); text-align: center; background: #f8fafc; border-radius: 9px; }
.warranty-notice { text-align: left; }
.warranty-error { margin: 0; color: #b91c1c; font-size: 13px; }
.warranty-muted { color: var(--muted); font-size: 12px; }
.warranty-editor { width: min(680px, 94vw); max-height: 90vh; overflow: auto; }
.warranty-editor h3 { margin: 0; }
.quick-guide-editor { display: flex; flex-direction: column; gap: 10px; margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--border); }
.quick-guide-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.quick-guide-heading h4 { margin: 0; font-size: 14px; }
.quick-guide-heading p { margin: 4px 0 0; }
.quick-guide-instructions-label, .quick-guide-manual-entry label { display: flex; flex-direction: column; gap: 5px; font-size: 12px; font-weight: 600; }
.quick-guide-instructions-label textarea, .quick-guide-manual-entry input { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 7px; color: var(--text); font: inherit; font-weight: 400; }
.quick-guide-instructions-label textarea { resize: vertical; }
.quick-guide-manual-entry { display: grid; grid-template-columns: minmax(130px, .75fr) minmax(200px, 1.25fr) auto; gap: 8px; align-items: end; }
.quick-guide-empty { margin: 0; }
.quick-guide-manuals { display: flex; flex-direction: column; gap: 7px; margin: 0; padding-left: 27px; }
.quick-guide-manuals li { padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px; }
.quick-guide-manuals li > div:first-child { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.quick-guide-manuals code { color: var(--muted); font-size: 11px; overflow-wrap: anywhere; }
.quick-guide-manual-actions { display: flex; gap: 5px; margin-top: 7px; }
@media (max-width: 920px) { .warranty-layout { grid-template-columns: 1fr; } }
@media (max-width: 620px) { .warranty-heading { align-items: flex-start; } .warranty-search { width: 100%; align-items: stretch; flex-wrap: wrap; } .warranty-search label { flex: 1 1 100%; } .warranty-search input { width: 100%; } .warranty-toolbar { align-items: stretch; } .warranty-details { grid-template-columns: 1fr 1fr; } .warranty-editor .form-grid { grid-template-columns: 1fr; } .warranty-editor .form-grid .full-span { grid-column: auto; } .quick-guide-manual-entry { grid-template-columns: 1fr; } .quick-guide-manual-entry button { justify-self: start; } }
</style>
