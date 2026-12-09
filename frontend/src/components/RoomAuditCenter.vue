<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { roomAuditApi } from '../services/roomAuditApi'
import type { CatalogAsset, RoomAudit, RoomAuditEntry, RoomAuditOutcome, RoomAuditSummary } from '../types/roomAudit'
import type { Room } from '../types/spatial'

const props = defineProps<{ live: boolean; rooms: Room[] }>()
const emit = defineEmits<{
  (event: 'locate-asset', assetId: string): void
  (event: 'print-labels', assets: CatalogAsset[]): void
}>()

const selectedRoomId = ref<number | null>(null)
const assignedAssets = ref<CatalogAsset[]>([])
const auditList = ref<RoomAuditSummary[]>([])
const audit = ref<RoomAudit | null>(null)
const view = ref<'list' | 'audit'>('list')
const listStatus = ref<'in_progress' | 'completed' | 'all'>('in_progress')
const searchText = ref('')
const exactAssetId = ref('')
const unexpectedObservation = ref('')
const searchResults = ref<CatalogAsset[]>([])
const selectedAsset = ref<CatalogAsset | null>(null)
const drafts = ref<Record<number, { status: 'found' | 'not_found' | null; observation: string }>>({})
const loading = ref(false)
const savingEntryId = ref<number | null>(null)
const addingUnexpected = ref(false)
const error = ref('')
const message = ref('')

const discrepancies = computed(() => audit.value?.entries.filter((entry) => entry.status === 'not_found' || entry.status === 'unexpected') ?? [])
const canComplete = computed(() => Boolean(audit.value && audit.value.status === 'in_progress' && audit.value.counts.pending === 0))
const listFilters = [['in_progress', '进行中'], ['completed', '已完成'], ['all', '全部']] as const

async function loadList() {
  if (!props.live) return
  error.value = ''
  try {
    auditList.value = await roomAuditApi.list(listStatus.value)
  } catch (err) {
    error.value = (err as Error).message || '无法加载房间盘点。'
  }
}

async function loadRoomAssignments(roomId: number | null) {
  assignedAssets.value = []
  if (!roomId || !props.live) return
  try {
    assignedAssets.value = await roomAuditApi.searchAssets('', false, roomId)
  } catch (err) {
    error.value = (err as Error).message || '无法加载此房间内的资产。'
  }
}

watch(() => [props.live, listStatus.value] as const, () => void loadList(), { immediate: true })
watch(selectedRoomId, (roomId) => void loadRoomAssignments(roomId))

function printCatalogAsset(asset: CatalogAsset) {
  emit('print-labels', [asset])
}

function clearSearch() {
  searchText.value = ''
  exactAssetId.value = ''
  unexpectedObservation.value = ''
  searchResults.value = []
  selectedAsset.value = null
}

function resetDrafts(item: RoomAudit) {
  drafts.value = Object.fromEntries(item.entries.map((entry) => [entry.id, persistedDraft(entry)]))
}

function persistedDraft(entry: RoomAuditEntry) {
  return {
    status: entry.status === 'found' || entry.status === 'not_found' ? entry.status : null,
    observation: entry.observation ?? '',
  }
}

function applyUpdatedAudit(updated: RoomAudit, savedEntryId?: number) {
  const currentDrafts = drafts.value
  audit.value = updated
  drafts.value = Object.fromEntries(updated.entries.map((entry) => [
    entry.id,
    entry.id === savedEntryId ? persistedDraft(entry) : currentDrafts[entry.id] ?? persistedDraft(entry),
  ]))
}

async function showAudit(id: number) {
  loading.value = true
  error.value = ''
  message.value = ''
  try {
    audit.value = await roomAuditApi.get(id)
    resetDrafts(audit.value)
    view.value = 'audit'
    clearSearch()
  } catch (err) {
    error.value = (err as Error).message || '无法打开此盘点。'
  } finally {
    loading.value = false
  }
}

async function createAudit() {
  if (!selectedRoomId.value) return
  loading.value = true
  error.value = ''
  try {
    const created = await roomAuditApi.create(selectedRoomId.value)
    await showAudit(created.id)
    await loadList()
  } catch (err) {
    error.value = (err as Error).message || '无法开始房间盘点。'
  } finally {
    loading.value = false
  }
}

function draftFor(entry: RoomAuditEntry) {
  return drafts.value[entry.id] ?? { status: null, observation: entry.observation ?? '' }
}

async function saveEntry(entry: RoomAuditEntry) {
  if (!audit.value) return
  const draft = draftFor(entry)
  const status = draft.status
  if (!status) return
  savingEntryId.value = entry.id
  error.value = ''
  message.value = ''
  try {
    const updated = await roomAuditApi.updateEntry(audit.value.id, entry.id, { status, observation: draft.observation })
    applyUpdatedAudit(updated, entry.id)
    message.value = `已保存 ${entry.asset_id}。`
  } catch (err) {
    error.value = (err as Error).message || '无法保存此盘点项。'
  } finally {
    savingEntryId.value = null
  }
}

async function runSearch(exact = false) {
  const query = (exact ? exactAssetId.value : searchText.value).trim()
  if (!query) return
  error.value = ''
  searchResults.value = []
  selectedAsset.value = null
  loading.value = true
  try {
    searchResults.value = await roomAuditApi.searchAssets(query, exact)
    if (exact && searchResults.value.length === 1) selectedAsset.value = searchResults.value[0]
    if (!searchResults.value.length) message.value = exact ? `未找到编号为 ${query} 的资产。` : '未找到匹配的资产。'
    else message.value = ''
  } catch (err) {
    error.value = (err as Error).message || '无法搜索资产目录。'
  } finally {
    loading.value = false
  }
}

async function addUnexpected(asset: CatalogAsset) {
  if (!audit.value) return
  addingUnexpected.value = true
  error.value = ''
  message.value = ''
  try {
    const updated = await roomAuditApi.addUnexpected(audit.value.id, {
      asset_id: asset.asset_id,
      observation: unexpectedObservation.value.trim(),
    })
    applyUpdatedAudit(updated)
    selectedAsset.value = null
    searchResults.value = []
    searchText.value = ''
    exactAssetId.value = ''
    unexpectedObservation.value = ''
    message.value = `已将 ${asset.asset_id} 记录为意外发现，资产目录中的分配信息未更改。`
  } catch (err) {
    error.value = (err as Error).message || '无法记录此意外发现的资产。'
  } finally {
    addingUnexpected.value = false
  }
}

async function completeAudit() {
  if (!audit.value || !canComplete.value) return
  loading.value = true
  error.value = ''
  try {
    const updated = await roomAuditApi.complete(audit.value.id)
    applyUpdatedAudit(updated)
    listStatus.value = 'all'
    await loadList()
  } catch (err) {
    error.value = (err as Error).message || '无法完成盘点。'
  } finally {
    loading.value = false
  }
}

function assetAlreadyRecorded(assetId: string) {
  return audit.value?.entries.some((entry) => entry.asset_id === assetId) ?? false
}

function statusLabel(status: RoomAuditOutcome) {
  if (status === 'found') return '已找到'
  if (status === 'not_found') return '未找到'
  if (status === 'unexpected') return '意外发现'
  return '待盘点'
}

function dateLabel(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString() : '—'
}

function goBack() {
  view.value = 'list'
  audit.value = null
  clearSearch()
  void loadList()
}
</script>

<template>
  <section class="panel room-audit">
    <div class="section-header">
      <div>
        <h3>房间盘点</h3>
        <p class="muted-text">核对房间内分配的资产并记录差异，不会更改资产目录。</p>
      </div>
      <button v-if="view === 'audit'" class="btn btn-outline" type="button" data-testid="room-audit-back" @click="goBack">全部盘点</button>
    </div>

    <p v-if="!live" class="audit-notice">房间盘点需要连接后端。请连接资产目录以开始或继续盘点。</p>
    <p v-if="error" class="audit-error" role="alert">{{ error }}</p>
    <p v-if="message" class="audit-message" role="status">{{ message }}</p>

    <template v-if="view === 'list' && live">
      <div class="audit-start">
        <label class="audit-room-label" for="audit-room">开始或继续房间盘点</label>
        <div class="audit-start-controls">
          <select id="audit-room" v-model.number="selectedRoomId" class="input-select" data-testid="room-audit-room">
            <option :value="null">选择房间</option>
            <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
          </select>
          <button class="btn btn-primary" type="button" data-testid="create-room-audit" :disabled="!selectedRoomId || loading" @click="createAudit">
            {{ loading ? '正在打开…' : '开始盘点' }}
          </button>
        </div>
        <p v-if="selectedRoomId" class="muted-text audit-assignment-count">当前房间已分配 {{ assignedAssets.length }} 项资产。打开未完成的盘点会继续已保存的清单。</p>
      </div>

      <div class="audit-list-toolbar" role="group" aria-label="筛选房间盘点">
        <button v-for="filter in listFilters" :key="filter[0]" class="btn btn-outline" :class="{ active: listStatus === filter[0] }" type="button" :aria-pressed="listStatus === filter[0]" @click="listStatus = filter[0]">{{ filter[1] }}</button>
      </div>
      <p v-if="loading && !auditList.length" class="empty-tip">正在加载盘点记录…</p>
      <p v-else-if="!auditList.length" class="empty-tip">暂无盘点记录，请选择房间开始。</p>
      <div v-else class="audit-list">
        <article v-for="item in auditList" :key="item.id" class="audit-list-item" :data-testid="`audit-row-${item.id}`">
          <div>
            <strong>{{ item.room_code }} · {{ item.room_name }}</strong>
            <p class="muted-text">应盘点 {{ item.counts.expected }} 项 · 已找到 {{ item.counts.found }} 项 · 缺失 {{ item.counts.not_found }} 项 · 意外发现 {{ item.counts.unexpected }} 项</p>
            <p class="muted-text">{{ item.status === 'completed' ? '完成时间' : '更新时间' }} {{ dateLabel(item.completed_at ?? item.updated_at) }}</p>
          </div>
          <button class="btn btn-primary" type="button" :data-testid="`open-audit-${item.id}`" @click="showAudit(item.id)">{{ item.status === 'completed' ? '查看摘要' : '继续盘点' }}</button>
        </article>
      </div>
    </template>

    <template v-else-if="view === 'audit' && audit">
      <div class="audit-heading">
        <div>
          <div class="audit-kicker">{{ audit.status === 'completed' ? '已完成的房间盘点' : '房间盘点清单' }}</div>
          <h4>{{ audit.room_code }} · {{ audit.room_name }}</h4>
          <p class="muted-text">{{ audit.status === 'completed' ? `完成时间 ${dateLabel(audit.completed_at)}` : `进度已保存 · 更新时间 ${dateLabel(audit.updated_at)}` }}</p>
        </div>
        <a v-if="audit.status === 'completed'" class="btn btn-primary" :href="roomAuditApi.exportUrl(audit.id)" :download="`room-audit-${audit.room_code}.csv`" data-testid="export-room-audit">下载差异 CSV</a>
      </div>

      <div class="audit-counts" aria-label="盘点进度">
        <div><strong>{{ audit.counts.found }}</strong><span>已找到</span></div>
        <div><strong>{{ audit.counts.not_found }}</strong><span>缺失</span></div>
        <div><strong>{{ audit.counts.pending }}</strong><span>待盘点</span></div>
        <div><strong>{{ audit.counts.unexpected }}</strong><span>意外发现</span></div>
      </div>

      <template v-if="audit.status === 'in_progress'">
        <div class="audit-section-heading">
          <div><h5>应盘点资产</h5><p class="muted-text">将每项已分配资产标记为已找到或未找到，填写备注后保存。</p></div>
        </div>
        <div v-if="!audit.entries.some((entry) => entry.expected_room_id === audit?.room_id)" class="empty-tip">当前房间未分配资产。</div>
        <div class="audit-entry-list">
          <article v-for="entry in audit.entries.filter((item) => item.expected_room_id === audit?.room_id)" :key="entry.id" class="audit-entry" :data-testid="`audit-entry-${entry.asset_id}`">
            <div class="audit-entry-title">
              <div><strong>{{ entry.asset.name }}</strong><span class="audit-id">{{ entry.asset_id }} · {{ entry.asset.asset_type }}<template v-if="entry.asset.serial_number"> · SN {{ entry.asset.serial_number }}</template></span></div>
              <span class="audit-status" :class="`status-${entry.status}`">{{ statusLabel(entry.status) }}</span>
            </div>
            <div class="audit-entry-actions" role="group" :aria-label="`记录 ${entry.asset_id} 的盘点结果`">
              <button class="btn btn-outline" :class="{ active: draftFor(entry).status === 'found' }" type="button" :aria-pressed="draftFor(entry).status === 'found'" :data-testid="`mark-found-${entry.asset_id}`" @click="drafts[entry.id] = { ...draftFor(entry), status: 'found' }">已找到</button>
              <button class="btn btn-outline" :class="{ active: draftFor(entry).status === 'not_found' }" type="button" :aria-pressed="draftFor(entry).status === 'not_found'" :data-testid="`mark-not-found-${entry.asset_id}`" @click="drafts[entry.id] = { ...draftFor(entry), status: 'not_found' }">未找到</button>
            </div>
            <label class="audit-observation-label" :for="`observation-${entry.id}`">备注 <span>（选填）</span></label>
            <textarea :id="`observation-${entry.id}`" v-model="drafts[entry.id].observation" class="audit-observation" rows="2" maxlength="500" :data-testid="`observation-${entry.asset_id}`" placeholder="简要记录资产状况或发现位置"></textarea>
            <div class="audit-entry-footer">
              <a :href="roomAuditApi.assetUrl(entry.asset_id)" target="_blank" rel="noreferrer">查看资产详情</a>
              <button class="btn btn-outline" type="button" @click="printCatalogAsset(entry.asset)">打印标签</button>
              <button class="btn btn-primary" type="button" :disabled="savingEntryId === entry.id || !draftFor(entry).status" :data-testid="`save-entry-${entry.asset_id}`" @click="saveEntry(entry)">{{ savingEntryId === entry.id ? '正在保存…' : '保存盘点项' }}</button>
            </div>
          </article>
        </div>

        <section class="audit-unexpected">
          <div><h5>记录意外发现的资产</h5><p class="muted-text">搜索资产目录或输入准确的资产编号。记录发现情况不会更改资产分配信息。</p></div>
          <form class="audit-search-row" @submit.prevent="runSearch(false)">
            <input v-model="searchText" class="input-text" type="search" placeholder="搜索名称、资产编号或序列号" aria-label="搜索资产目录" data-testid="asset-search-input">
            <button class="btn btn-outline" type="submit" data-testid="search-assets">搜索</button>
          </form>
          <form class="audit-search-row audit-id-search" @submit.prevent="runSearch(true)">
            <input v-model="exactAssetId" class="input-text" type="text" placeholder="准确的资产编号" aria-label="准确的资产编号" data-testid="asset-id-input">
            <button class="btn btn-outline" type="submit" data-testid="lookup-asset-id">查询编号</button>
          </form>
          <label class="audit-observation-label audit-unexpected-observation-label" for="unexpected-observation">备注 <span>（选填）</span></label>
          <textarea id="unexpected-observation" v-model="unexpectedObservation" class="audit-observation" rows="2" maxlength="500" data-testid="unexpected-observation" placeholder="记录发现位置或简要说明"></textarea>
          <div v-if="searchResults.length" class="asset-search-results" data-testid="asset-search-results">
            <article v-for="asset in searchResults" :key="asset.asset_id" class="asset-search-result" :class="{ selected: selectedAsset?.asset_id === asset.asset_id }">
              <button class="asset-result-select" type="button" :data-testid="`select-asset-${asset.asset_id}`" @click="selectedAsset = asset">
                <strong>{{ asset.asset_id }} · {{ asset.name }}</strong>
                <span>{{ asset.asset_type }}<template v-if="asset.serial_number"> · SN {{ asset.serial_number }}</template></span>
                <span>{{ asset.assigned_room_code ? `已分配至 ${asset.assigned_room_code} · ${asset.assigned_room_name}` : '未分配' }}</span>
                <span class="asset-loan-status" :class="`loan-${asset.due_status || asset.availability || 'available'}`">
                  {{ asset.due_status === 'overdue' ? '已逾期' : asset.availability === 'checked_out' ? '已借出' : '可用' }}
                  <template v-if="asset.current_holder"> · {{ asset.current_holder }} · 应归还日期 {{ asset.checkout_due_date }}</template>
                </span>
              </button>
              <div class="asset-result-actions">
                <button class="btn btn-outline" type="button" :data-testid="`print-label-${asset.asset_id}`" @click="printCatalogAsset(asset)">打印标签</button>
                <button class="btn btn-outline" type="button" :disabled="assetAlreadyRecorded(asset.asset_id) || addingUnexpected" :data-testid="`add-unexpected-${asset.asset_id}`" @click="addUnexpected(asset)">{{ assetAlreadyRecorded(asset.asset_id) ? '已在盘点清单中' : '记录意外发现' }}</button>
                <button class="btn btn-outline" type="button" :data-testid="`locate-asset-${asset.asset_id}`" @click="emit('locate-asset', asset.asset_id)">在平面图中定位</button>
              </div>
            </article>
          </div>
          <p v-if="selectedAsset && assetAlreadyRecorded(selectedAsset.asset_id)" class="muted-text">{{ selectedAsset.asset_id }} 已在此盘点清单中。</p>
        </section>

        <div class="audit-complete-bar">
          <p v-if="audit.counts.pending" class="muted-text">完成盘点前，请先保存剩余 {{ audit.counts.pending }} 项应盘点资产。</p>
          <button class="btn btn-primary" type="button" data-testid="complete-room-audit" :disabled="!canComplete || loading" @click="completeAudit">完成盘点</button>
        </div>
      </template>

      <template v-else>
        <div class="audit-summary-heading"><h5>盘点差异</h5><p class="muted-text">资产目录未更改。点击资产链接可查看目录记录。</p></div>
        <p v-if="!discrepancies.length" class="empty-tip">此房间没有记录盘点差异。</p>
        <div v-else class="audit-discrepancies">
          <article v-for="entry in discrepancies" :key="entry.id" class="audit-discrepancy" :data-testid="`discrepancy-${entry.asset_id}`">
            <span class="audit-status" :class="`status-${entry.status}`">{{ statusLabel(entry.status) }}</span>
            <div><strong>{{ entry.asset.name }}</strong><span class="audit-id">{{ entry.asset_id }} · {{ entry.asset.asset_type }}</span><p v-if="entry.observation" class="audit-observation-text">{{ entry.observation }}</p></div>
            <a :href="roomAuditApi.assetUrl(entry.asset_id)" target="_blank" rel="noreferrer" :data-testid="`asset-details-${entry.asset_id}`">资产详情</a>
            <button class="btn btn-outline btn-xs" type="button" @click="printCatalogAsset(entry.asset)">打印标签</button>
          </article>
        </div>
        <div class="audit-summary-totals"><strong>{{ audit.counts.not_found }} 项缺失</strong><strong>{{ audit.counts.unexpected }} 项意外发现</strong><span>{{ audit.counts.found }} 项已找到</span></div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.audit-notice, .audit-error, .audit-message { margin: 12px 0 0; padding: 10px 12px; border-radius: 8px; font-size: 13px; }
.audit-notice { color: #475569; background: #f8fafc; }
.audit-error { color: #b91c1c; background: #fef2f2; }
.audit-message { color: #166534; background: #f0fdf4; }
.audit-start { margin-top: 16px; padding: 14px; border: 1px solid var(--border); border-radius: 10px; background: #f8fafc; }
.audit-room-label { display: block; margin-bottom: 7px; font-weight: 700; }
.audit-start-controls { display: flex; gap: 8px; }
.audit-start-controls select { flex: 1; min-width: 0; }
.audit-assignment-count { margin-top: 8px; }
.audit-list-toolbar { display: flex; gap: 7px; margin-top: 16px; }
.audit-list-toolbar .active, .audit-entry-actions .active { color: #fff; border-color: var(--primary); background: var(--primary); }
.audit-list { display: grid; gap: 8px; margin-top: 10px; }
.audit-list-item { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 13px; border: 1px solid var(--border); border-radius: 9px; }
.audit-list-item .muted-text { margin-top: 4px; }
.audit-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-top: 18px; }
.audit-heading h4 { margin: 2px 0 0; font-size: 20px; }
.audit-kicker { color: var(--primary); font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; }
.audit-counts { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: 16px 0 22px; }
.audit-counts > div { display: flex; flex-direction: column; gap: 2px; padding: 11px 13px; border: 1px solid var(--border); border-radius: 9px; background: #f8fafc; }
.audit-counts strong { font-size: 20px; }
.audit-counts span, .audit-id, .audit-observation-label span { color: var(--muted); font-size: 12px; }
.audit-section-heading, .audit-summary-heading { margin: 0 0 10px; }
.audit-section-heading h5, .audit-unexpected h5, .audit-summary-heading h5 { margin: 0; font-size: 15px; }
.audit-entry-list { display: grid; gap: 10px; }
.audit-entry { padding: 14px; border: 1px solid var(--border); border-radius: 10px; }
.audit-entry-title { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.audit-entry-title > div, .audit-discrepancy > div { display: grid; gap: 4px; }
.audit-id { display: block; margin-top: 3px; }
.audit-status { flex: 0 0 auto; padding: 3px 9px; border-radius: 999px; color: #475569; background: #e2e8f0; font-size: 11px; font-weight: 700; }
.status-found { color: #166534; background: #dcfce7; }
.status-not_found { color: #991b1b; background: #fee2e2; }
.status-unexpected { color: #92400e; background: #fef3c7; }
.audit-entry-actions { display: flex; gap: 7px; margin: 13px 0 10px; }
.audit-observation-label { display: block; margin-bottom: 5px; font-size: 12px; font-weight: 700; }
.audit-observation { display: block; width: 100%; min-height: 58px; resize: vertical; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; font-size: 13px; }
.audit-entry-footer { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-top: 10px; }
.audit-entry-footer a, .audit-discrepancy a { color: var(--primary); font-size: 13px; font-weight: 600; }
.audit-unexpected { margin-top: 20px; padding: 14px; border: 1px solid var(--border); border-radius: 10px; background: #fbfdff; }
.audit-search-row { display: flex; gap: 7px; margin-top: 10px; }
.audit-search-row input { min-width: 0; flex: 1; }
.asset-search-results { display: grid; gap: 7px; margin-top: 10px; }
.asset-search-result { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 10px; border: 1px solid var(--border); border-radius: 8px; background: white; }
.asset-result-select { display: grid; flex: 1; min-width: 0; gap: 3px; padding: 0; border: 0; background: transparent; text-align: left; cursor: pointer; }
.asset-result-select span { color: var(--muted); font-size: 12px; }
.asset-result-actions { display: flex; flex: 0 0 auto; gap: 6px; }
.asset-search-result.selected { border-color: var(--primary); }
.asset-loan-status { font-weight: 700; color: #166534; }
.asset-loan-status.loan-checked_out, .asset-loan-status.loan-upcoming { color: #92400e; }
.asset-loan-status.loan-overdue { color: #b91c1c; }
.audit-complete-bar { display: flex; justify-content: flex-end; align-items: center; gap: 12px; margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--border); }
.audit-complete-bar p { margin-right: auto; }
.audit-discrepancies { display: grid; gap: 8px; }
.audit-discrepancy { display: grid; grid-template-columns: auto 1fr auto; align-items: start; gap: 12px; padding: 13px; border: 1px solid var(--border); border-radius: 9px; }
.audit-observation-text { margin: 1px 0 0; color: #475569; font-size: 13px; }
.audit-summary-totals { display: flex; gap: 18px; margin-top: 14px; color: #475569; font-size: 13px; }

@media (max-width: 640px) {
  .audit-start-controls, .audit-heading, .audit-list-item, .asset-search-result { align-items: stretch; flex-direction: column; }
  .audit-start-controls .btn, .audit-heading > .btn, .audit-list-item .btn, .asset-result-actions .btn { width: 100%; min-height: 42px; }
  .asset-result-actions { width: 100%; }
  .audit-counts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .audit-discrepancy { grid-template-columns: 1fr; }
  .audit-discrepancy a { min-height: 38px; display: inline-flex; align-items: center; }
  .audit-complete-bar { align-items: stretch; flex-direction: column; }
  .audit-complete-bar .btn { min-height: 44px; }
  .audit-search-row .btn { min-height: 42px; }
}
</style>
