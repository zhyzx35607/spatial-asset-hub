<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { roomInventoryApi } from '../services/roomInventoryApi'
import type { RoomInventory, RoomInventoryEntry, RoomInventoryOutcome, RoomInventorySummary } from '../types/roomInventory'
import type { Floor, Room } from '../types/spatial'

type ScopeRequest = { roomId?: number; floorId?: number; inventoryId?: number; nonce: number }

const props = defineProps<{
  live: boolean
  rooms: Room[]
  floors: Floor[]
  initialScope?: ScopeRequest | null
}>()

const emit = defineEmits<{ (event: 'consume-scope', nonce: number): void }>()
const view = ref<'list' | 'inventory'>('list')
const scopeType = ref<'room' | 'floor'>('room')
const selectedRoomId = ref<number | null>(null)
const selectedFloorId = ref<number | null>(null)
const listStatus = ref<'in_progress' | 'completed' | 'all'>('in_progress')
const inventories = ref<RoomInventorySummary[]>([])
const inventory = ref<RoomInventory | null>(null)
const entryStatusFilter = ref<'all' | RoomInventoryOutcome>('all')
const searchQuery = ref('')
const drafts = ref<Record<number, { status: Exclude<RoomInventoryOutcome, 'pending'> | null; observed_room_id: number | null; observation: string }>>({})
const loading = ref(false)
const savingEntryId = ref<number | null>(null)
const error = ref('')
const message = ref('')
let handledScopeNonce: number | null = null

const listFilters = [
  ['in_progress', '进行中'], ['completed', '已完成'], ['all', '全部'],
] as const
const entryFilters: Array<{ value: 'all' | RoomInventoryOutcome; label: string }> = [
  { value: 'all', label: '全部资产' },
  { value: 'pending', label: '未核实' },
  { value: 'found', label: '已找到' },
  { value: 'not_found', label: '未找到' },
  { value: 'location_mismatch', label: '位置不符' },
]
const canComplete = computed(() => Boolean(inventory.value && inventory.value.status === 'in_progress'))
const discrepancies = computed(() => inventory.value?.entries.filter((entry) => entry.status === 'not_found' || entry.status === 'location_mismatch') ?? [])
const unverifiedEntries = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase()
  return (inventory.value?.entries ?? []).filter((entry) => entry.status === 'pending' && matchesQuery(entry, query))
})
const visibleEntries = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase()
  return (inventory.value?.entries ?? []).filter((entry) => {
    const matchesStatus = entryStatusFilter.value === 'all' || entry.status === entryStatusFilter.value
    return matchesStatus && matchesQuery(entry, query)
  })
})

function matchesQuery(entry: RoomInventoryEntry, query: string) {
  return !query || [entry.asset_id, entry.asset.name, entry.asset.asset_type, entry.asset.serial_number ?? '']
    .some((value) => value.toLocaleLowerCase().includes(query))
}

watch(() => [props.live, listStatus.value] as const, () => void loadList(), { immediate: true })
watch(() => [props.live, props.initialScope?.nonce] as const, ([live, nonce]) => {
  if (!live || !nonce || handledScopeNonce === nonce || !props.initialScope) return
  handledScopeNonce = nonce
  void handleInitialScope(props.initialScope)
}, { immediate: true })

async function loadList() {
  if (!props.live) return
  error.value = ''
  try {
    inventories.value = await roomInventoryApi.list(listStatus.value)
  } catch (err) {
    error.value = (err as Error).message || '盘点列表加载失败。'
  }
}

function resetDrafts(item: RoomInventory) {
  drafts.value = Object.fromEntries(item.entries.map((entry) => [entry.id, persistedDraft(entry)]))
}

function persistedDraft(entry: RoomInventoryEntry) {
  return {
    status: entry.status === 'pending' ? null : entry.status,
    observed_room_id: entry.observed_room_id,
    observation: entry.observation ?? '',
  }
}

function applyUpdatedInventory(updated: RoomInventory, savedEntryId?: number) {
  const currentDrafts = drafts.value
  inventory.value = updated
  drafts.value = Object.fromEntries(updated.entries.map((entry) => [
    entry.id,
    entry.id === savedEntryId ? persistedDraft(entry) : currentDrafts[entry.id] ?? persistedDraft(entry),
  ]))
}

async function showInventory(id: number) {
  loading.value = true
  error.value = ''
  message.value = ''
  try {
    inventory.value = await roomInventoryApi.get(id)
    resetDrafts(inventory.value)
    view.value = 'inventory'
    entryStatusFilter.value = 'all'
    searchQuery.value = ''
  } catch (err) {
    error.value = (err as Error).message || '无法打开这次盘点。'
  } finally {
    loading.value = false
  }
}

async function createInventory(scope?: { room_id: number } | { floor_id: number }) {
  const selectedScope = scope ?? (scopeType.value === 'room'
    ? (selectedRoomId.value ? { room_id: selectedRoomId.value } : null)
    : (selectedFloorId.value ? { floor_id: selectedFloorId.value } : null))
  if (!selectedScope) return
  loading.value = true
  error.value = ''
  try {
    const created = await roomInventoryApi.create(selectedScope)
    await showInventory(created.id)
    await loadList()
  } catch (err) {
    error.value = (err as Error).message || '无法创建盘点。'
  } finally {
    loading.value = false
  }
}

async function handleInitialScope(scope: ScopeRequest) {
  if (scope.roomId) {
    scopeType.value = 'room'
    selectedRoomId.value = scope.roomId
  } else if (scope.floorId) {
    scopeType.value = 'floor'
    selectedFloorId.value = scope.floorId
  }
  if (scope.inventoryId) await showInventory(scope.inventoryId)
  else if (scope.roomId || scope.floorId) await createInventory(scope.roomId ? { room_id: scope.roomId } : { floor_id: scope.floorId! })
  emit('consume-scope', scope.nonce)
}

function draftFor(entry: RoomInventoryEntry) {
  return drafts.value[entry.id] ?? persistedDraft(entry)
}

async function saveEntry(entry: RoomInventoryEntry) {
  if (!inventory.value || savingEntryId.value !== null) return
  const draft = draftFor(entry)
  if (!draft.status || (draft.status === 'location_mismatch' && !draft.observed_room_id)) return
  savingEntryId.value = entry.id
  error.value = ''
  message.value = ''
  try {
    const updated = await roomInventoryApi.updateEntry(inventory.value.id, entry.id, {
      status: draft.status,
      observation: draft.observation.trim(),
      observed_room_id: draft.status === 'not_found' ? null : draft.observed_room_id,
    })
    applyUpdatedInventory(updated, entry.id)
    message.value = `已保存资产 ${entry.asset_id} 的盘点结果。`
    await loadList()
  } catch (err) {
    error.value = (err as Error).message || '盘点结果保存失败。'
  } finally {
    savingEntryId.value = null
  }
}

async function completeInventory() {
  if (!inventory.value || !canComplete.value || savingEntryId.value !== null) return
  loading.value = true
  error.value = ''
  try {
    applyUpdatedInventory(await roomInventoryApi.complete(inventory.value.id))
    listStatus.value = 'all'
    await loadList()
    message.value = inventory.value.counts.pending
      ? `盘点已结束，仍有 ${inventory.value.counts.pending} 项未核实，可查看并导出完整清单。`
      : '盘点已完成，可查看并导出完整清单。'
  } catch (err) {
    error.value = (err as Error).message || '无法完成盘点。'
  } finally {
    loading.value = false
  }
}

function goBack() {
  view.value = 'list'
  inventory.value = null
  message.value = ''
  void loadList()
}

function statusLabel(status: RoomInventoryOutcome) {
  return ({ pending: '未核实', found: '已找到', not_found: '未找到', location_mismatch: '位置不符' })[status]
}

function dateLabel(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString('zh-CN') : '—'
}

function roomLabel(roomId: number | null) {
  if (roomId === null) return '未分配'
  const room = props.rooms.find((item) => item.id === roomId)
  return room ? `${room.room_code} · ${room.room_name}` : '空间信息不可用'
}

function observedRoomLabel(entry: RoomInventoryEntry) {
  if (entry.observed_room_code || entry.observed_room_name) {
    return [entry.observed_room_code, entry.observed_room_name].filter(Boolean).join(' · ')
  }
  return roomLabel(entry.observed_room_id)
}

function expectedRoomLabel(entry: RoomInventoryEntry) {
  const { assigned_room_code: code, assigned_room_name: name } = entry.asset
  if (code || name) return [code, name].filter(Boolean).join(' · ')
  return roomLabel(entry.expected_room_id)
}

function floorLabel(floor: Floor) {
  return `${floor.building_name} · ${floor.floor_label}`
}
</script>

<template>
  <section class="panel room-inventory">
    <div class="section-header">
      <div>
        <h3>房间盘点</h3>
        <p class="muted-text">按楼层或房间建立盘点，逐项记录实物状态；盘点差异不会改写资产归属。</p>
      </div>
      <button v-if="view === 'inventory'" class="btn btn-outline" type="button" data-testid="room-inventory-back" @click="goBack">返回盘点列表</button>
    </div>

    <p v-if="!live" class="inventory-notice">连接资产服务后即可创建、继续和导出盘点。</p>
    <p v-if="error" class="inventory-error" role="alert">{{ error }}</p>
    <p v-if="message" class="inventory-message" role="status">{{ message }}</p>

    <template v-if="view === 'list' && live">
      <div class="inventory-start">
        <label class="inventory-scope-label" for="inventory-scope">新建盘点范围</label>
        <div class="inventory-scope-controls">
          <select id="inventory-scope" v-model="scopeType" class="input-select" aria-label="盘点范围类型">
            <option value="room">按房间盘点</option>
            <option value="floor">按楼层盘点</option>
          </select>
          <select v-if="scopeType === 'room'" v-model.number="selectedRoomId" class="input-select" data-testid="inventory-room">
            <option :value="null">选择房间</option>
            <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.room_code }} · {{ room.room_name }}</option>
          </select>
          <select v-else v-model.number="selectedFloorId" class="input-select" data-testid="inventory-floor">
            <option :value="null">选择楼层</option>
            <option v-for="floor in floors" :key="floor.id" :value="floor.id">{{ floorLabel(floor) }}</option>
          </select>
          <button class="btn btn-primary" type="button" data-testid="create-room-inventory" :disabled="loading || (scopeType === 'room' ? !selectedRoomId : !selectedFloorId)" @click="createInventory()">
            {{ loading ? '正在打开…' : '开始盘点' }}
          </button>
        </div>
        <p class="muted-text inventory-hint">创建时会保存该范围内应有资产的快照；未完成盘点会保留进度，重新打开即可继续。</p>
      </div>

      <div class="inventory-list-toolbar" role="group" aria-label="筛选盘点记录">
        <button v-for="filter in listFilters" :key="filter[0]" class="btn btn-outline" :class="{ active: listStatus === filter[0] }" type="button" :aria-pressed="listStatus === filter[0]" @click="listStatus = filter[0]">{{ filter[1] }}</button>
      </div>
      <p v-if="loading && !inventories.length" class="empty-tip">正在加载盘点记录…</p>
        <p v-else-if="!inventories.length" class="empty-tip">暂无盘点记录，选择楼层或房间即可开始。</p>
      <div v-else class="inventory-list">
        <article v-for="item in inventories" :key="item.id" class="inventory-list-item" :data-testid="`inventory-row-${item.id}`">
          <div>
            <strong>{{ item.scope_label }}</strong>
            <p class="muted-text">应盘 {{ item.counts.expected }} 项 · 已登记 {{ item.counts.expected - item.counts.pending }} · 未核实 {{ item.counts.pending }}</p>
            <p class="muted-text">已找到 {{ item.counts.found }} · 未找到 {{ item.counts.not_found }} · 位置不符 {{ item.counts.location_mismatch }}</p>
            <p class="muted-text">{{ item.status === 'completed' ? '完成于' : '最近更新' }} {{ dateLabel(item.completed_at ?? item.updated_at) }}</p>
          </div>
          <button class="btn btn-primary" type="button" :data-testid="`open-inventory-${item.id}`" @click="showInventory(item.id)">{{ item.status === 'completed' ? '查看差异' : '继续盘点' }}</button>
        </article>
      </div>
    </template>

    <template v-else-if="view === 'inventory' && inventory">
      <div class="inventory-heading">
        <div>
          <div class="inventory-kicker">{{ inventory.status === 'completed' ? '已完成盘点' : '进行中盘点' }}</div>
          <h4>{{ inventory.scope_label }}</h4>
          <p class="muted-text">{{ inventory.status === 'completed' ? `完成于 ${dateLabel(inventory.completed_at)}` : `进度已保存 · 更新于 ${dateLabel(inventory.updated_at)}` }}</p>
        </div>
        <a class="btn btn-primary" :href="roomInventoryApi.exportUrl(inventory.id)" :download="`房间盘点-${inventory.id}.csv`" data-testid="export-room-inventory">导出盘点 CSV</a>
      </div>

      <div class="inventory-counts" aria-label="盘点统计">
        <div class="inventory-count-unverified"><strong>{{ inventory.counts.expected - inventory.counts.pending }}</strong><span>已完成登记</span></div>
        <div class="inventory-count-unverified"><strong>{{ inventory.counts.pending }}</strong><span>未核实</span></div>
        <div><strong>{{ inventory.counts.found }}</strong><span>已找到</span></div>
        <div><strong>{{ inventory.counts.not_found }}</strong><span>未找到</span></div>
        <div><strong>{{ inventory.counts.location_mismatch }}</strong><span>位置不符</span></div>
      </div>

      <div class="inventory-list-controls">
        <div class="inventory-entry-filters" role="group" aria-label="筛选资产状态">
          <button v-for="filter in entryFilters" :key="filter.value" class="btn btn-outline btn-xs" :class="{ active: entryStatusFilter === filter.value }" type="button" :aria-pressed="entryStatusFilter === filter.value" @click="entryStatusFilter = filter.value">{{ filter.label }}<template v-if="filter.value !== 'all'">（{{ inventory.counts[filter.value] }}）</template></button>
        </div>
        <input v-model="searchQuery" class="input-text inventory-search" type="search" placeholder="搜索资产编号、名称或类型" aria-label="搜索盘点资产">
      </div>

      <template v-if="inventory.status === 'in_progress'">
        <div v-if="!visibleEntries.length" class="empty-tip">没有符合条件的资产。</div>
        <div class="inventory-entry-list">
          <article v-for="entry in visibleEntries" :key="entry.id" class="inventory-entry" :data-testid="`inventory-entry-${entry.asset_id}`">
            <div class="inventory-entry-title">
              <div><strong>{{ entry.asset_id }} · {{ entry.asset.name }}</strong><span class="inventory-asset-meta">{{ entry.asset.asset_type }}<template v-if="entry.asset.serial_number"> · 序列号 {{ entry.asset.serial_number }}</template></span></div>
              <span class="inventory-status" :class="`status-${entry.status}`">{{ statusLabel(entry.status) }}</span>
            </div>
            <p class="inventory-expected-location">应在：{{ expectedRoomLabel(entry) }}</p>
            <div class="inventory-entry-actions" role="group" :aria-label="`记录资产 ${entry.asset_id} 状态`">
              <button class="btn btn-outline" :class="{ active: draftFor(entry).status === 'found' }" type="button" :disabled="savingEntryId !== null" :aria-pressed="draftFor(entry).status === 'found'" :data-testid="`mark-found-${entry.asset_id}`" @click="drafts[entry.id] = { ...draftFor(entry), status: 'found', observed_room_id: draftFor(entry).observed_room_id ?? entry.expected_room_id }">已找到</button>
              <button class="btn btn-outline" :class="{ active: draftFor(entry).status === 'not_found' }" type="button" :disabled="savingEntryId !== null" :aria-pressed="draftFor(entry).status === 'not_found'" :data-testid="`mark-not-found-${entry.asset_id}`" @click="drafts[entry.id] = { ...draftFor(entry), status: 'not_found', observed_room_id: null }">未找到</button>
              <button class="btn btn-outline" :class="{ active: draftFor(entry).status === 'location_mismatch' }" type="button" :disabled="savingEntryId !== null" :aria-pressed="draftFor(entry).status === 'location_mismatch'" :data-testid="`mark-location-mismatch-${entry.asset_id}`" @click="drafts[entry.id] = { ...draftFor(entry), status: 'location_mismatch', observed_room_id: draftFor(entry).status === 'location_mismatch' ? draftFor(entry).observed_room_id : null }">位置不符</button>
            </div>
            <label v-if="draftFor(entry).status === 'found' || draftFor(entry).status === 'location_mismatch'" class="inventory-observation-label" :for="`observed-room-${entry.id}`">发现位置</label>
            <select v-if="draftFor(entry).status === 'found' || draftFor(entry).status === 'location_mismatch'" :id="`observed-room-${entry.id}`" v-model.number="drafts[entry.id].observed_room_id" class="input-select observed-room-select" :disabled="savingEntryId !== null" :data-testid="`observed-room-${entry.asset_id}`">
              <option :value="null">选择实物所在房间</option>
              <option v-for="room in rooms" :key="room.id" :value="room.id" :disabled="draftFor(entry).status === 'location_mismatch' && room.id === entry.expected_room_id">{{ room.room_code }} · {{ room.room_name }}</option>
            </select>
            <label class="inventory-observation-label" :for="`observation-${entry.id}`">备注（选填）</label>
            <textarea :id="`observation-${entry.id}`" v-model="drafts[entry.id].observation" class="inventory-observation" :disabled="savingEntryId !== null" rows="2" maxlength="500" :data-testid="`observation-${entry.asset_id}`" placeholder="可记录现场情况或盘点说明"></textarea>
            <div class="inventory-entry-footer">
              <a :href="roomInventoryApi.assetUrl(entry.asset_id)" target="_blank" rel="noreferrer">查看资产详情</a>
              <button class="btn btn-primary" type="button" :disabled="savingEntryId !== null || !draftFor(entry).status || (draftFor(entry).status === 'location_mismatch' && !draftFor(entry).observed_room_id)" :data-testid="`save-inventory-entry-${entry.asset_id}`" @click="saveEntry(entry)">{{ savingEntryId === entry.id ? '保存中…' : '保存结果' }}</button>
            </div>
          </article>
        </div>
        <div class="inventory-complete-bar">
          <p v-if="inventory.counts.pending" class="muted-text">还有 {{ inventory.counts.pending }} 项未核实；可以继续盘点，也可以先结束并稍后查看清单。</p>
          <button class="btn btn-primary" type="button" data-testid="complete-room-inventory" :disabled="!canComplete || loading || savingEntryId !== null" @click="completeInventory">完成盘点</button>
        </div>
      </template>

      <template v-else>
        <div v-if="inventory.counts.pending" class="inventory-unverified" data-testid="completed-inventory-unverified">
          <div class="inventory-summary-heading"><h5>尚未核实的设备（{{ inventory.counts.pending }}）</h5><p class="muted-text">这些设备尚未登记现场结果；盘点记录保留为未核实，可导出完整清单继续核查。</p></div>
          <p v-if="!unverifiedEntries.length" class="empty-tip">没有符合当前搜索条件的未核实设备。</p>
          <div v-else class="inventory-entry-list">
            <article v-for="entry in unverifiedEntries" :key="entry.id" class="inventory-entry" :data-testid="`unverified-entry-${entry.asset_id}`">
              <div class="inventory-entry-title">
                <div><strong>{{ entry.asset_id }} · {{ entry.asset.name }}</strong><span class="inventory-asset-meta">{{ entry.asset.asset_type }}<template v-if="entry.asset.serial_number"> · 序列号 {{ entry.asset.serial_number }}</template></span></div>
                <span class="inventory-status status-pending">未核实</span>
              </div>
              <p class="inventory-expected-location">应在：{{ expectedRoomLabel(entry) }}</p>
            </article>
          </div>
        </div>

        <div class="inventory-summary-heading"><h5>盘点结果</h5><p class="muted-text">盘点结果不会自动修改资产位置。可筛选和搜索全部状态，并导出完整 CSV 留档。</p></div>
        <p v-if="!discrepancies.length" class="empty-tip">本次盘点没有发现差异。</p>
        <div v-else class="inventory-discrepancies">
          <article v-for="entry in discrepancies" :key="entry.id" class="inventory-discrepancy" :data-testid="`inventory-discrepancy-${entry.asset_id}`">
            <span class="inventory-status" :class="`status-${entry.status}`">{{ statusLabel(entry.status) }}</span>
            <div><strong>{{ entry.asset.asset_id }} · {{ entry.asset.name }}</strong><span class="inventory-asset-meta">{{ entry.asset.asset_type }} · 账面位置：{{ expectedRoomLabel(entry) }}</span><p v-if="entry.observed_room_id" class="inventory-observation-text">发现位置：{{ observedRoomLabel(entry) }}</p><p v-if="entry.observation" class="inventory-observation-text">{{ entry.observation }}</p></div>
            <a :href="roomInventoryApi.assetUrl(entry.asset_id)" target="_blank" rel="noreferrer">查看资产详情</a>
          </article>
        </div>
        <div class="inventory-summary-totals"><strong>{{ inventory.counts.not_found }} 项未找到</strong><strong>{{ inventory.counts.location_mismatch }} 项位置不符</strong><span>{{ inventory.counts.found }} 项已找到</span></div>

        <div class="inventory-summary-heading inventory-all-entries-heading"><h5>全部盘点明细</h5><p class="muted-text">上方筛选和搜索适用于全部状态。</p></div>
        <p v-if="!visibleEntries.length" class="empty-tip">没有符合条件的资产。</p>
        <div v-else class="inventory-entry-list" data-testid="completed-inventory-entries">
          <article v-for="entry in visibleEntries" :key="entry.id" class="inventory-entry" :data-testid="`inventory-entry-${entry.asset_id}`">
            <div class="inventory-entry-title">
              <div><strong>{{ entry.asset_id }} · {{ entry.asset.name }}</strong><span class="inventory-asset-meta">{{ entry.asset.asset_type }}<template v-if="entry.asset.serial_number"> · 序列号 {{ entry.asset.serial_number }}</template></span></div>
              <span class="inventory-status" :class="`status-${entry.status}`">{{ statusLabel(entry.status) }}</span>
            </div>
            <p class="inventory-expected-location">应在：{{ expectedRoomLabel(entry) }}</p>
            <p v-if="entry.observed_room_id" class="inventory-observation-text">发现位置：{{ observedRoomLabel(entry) }}</p>
            <p v-if="entry.observation" class="inventory-observation-text">{{ entry.observation }}</p>
            <div class="inventory-entry-footer"><a :href="roomInventoryApi.assetUrl(entry.asset_id)" target="_blank" rel="noreferrer">查看资产详情</a></div>
          </article>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.inventory-notice, .inventory-error, .inventory-message { margin: 12px 0 0; padding: 10px 12px; border-radius: 8px; font-size: 13px; }
.inventory-notice { color: #475569; background: #f8fafc; }
.inventory-error { color: #b91c1c; background: #fef2f2; }
.inventory-message { color: #166534; background: #f0fdf4; }
.inventory-start { margin-top: 16px; padding: 14px; border: 1px solid var(--border); border-radius: 10px; background: #f8fafc; }
.inventory-scope-label { display: block; margin-bottom: 7px; font-weight: 700; }
.inventory-scope-controls { display: flex; gap: 8px; }
.inventory-scope-controls select { flex: 1; min-width: 0; }
.inventory-hint { margin-top: 8px; }
.inventory-list-toolbar { display: flex; gap: 7px; margin-top: 16px; }
.inventory-list-toolbar .active, .inventory-entry-actions .active, .inventory-entry-filters .active { color: #fff; border-color: var(--primary); background: var(--primary); }
.inventory-list { display: grid; gap: 8px; margin-top: 10px; }
.inventory-list-item { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 13px; border: 1px solid var(--border); border-radius: 9px; }
.inventory-list-item .muted-text { margin-top: 4px; }
.inventory-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-top: 18px; }
.inventory-heading h4 { margin: 2px 0 0; font-size: 20px; }
.inventory-kicker { color: var(--primary); font-size: 12px; font-weight: 700; letter-spacing: .04em; }
.inventory-counts { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: 16px 0 18px; }
.inventory-counts > div { display: flex; flex-direction: column; gap: 2px; padding: 11px 13px; border: 1px solid var(--border); border-radius: 9px; background: #f8fafc; }
.inventory-counts strong { font-size: 20px; }
.inventory-counts span, .inventory-asset-meta { color: var(--muted); font-size: 12px; }
.inventory-list-controls { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
.inventory-entry-filters { display: flex; flex-wrap: wrap; gap: 5px; }
.inventory-search { max-width: 280px; }
.inventory-entry-list { display: grid; gap: 10px; }
.inventory-entry { min-width: 0; padding: 14px; border: 1px solid var(--border); border-radius: 10px; }
.inventory-entry-title { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.inventory-entry-title > div { display: grid; min-width: 0; gap: 4px; overflow-wrap: anywhere; }
.inventory-status { flex: 0 0 auto; padding: 3px 9px; border-radius: 999px; color: #475569; background: #e2e8f0; font-size: 11px; font-weight: 700; }
.status-found { color: #166534; background: #dcfce7; }
.status-pending { color: #854d0e; background: #fef3c7; }
.status-not_found { color: #991b1b; background: #fee2e2; }
.status-location_mismatch { color: #92400e; background: #fef3c7; }
.inventory-expected-location { margin: 7px 0 0; color: #475569; font-size: 12px; }
.inventory-entry-actions { display: flex; gap: 7px; margin: 12px 0 10px; }
.inventory-observation-label { display: block; margin: 7px 0 5px; font-size: 12px; font-weight: 700; }
.inventory-observation { display: block; width: 100%; min-height: 58px; resize: vertical; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; font-size: 13px; }
.observed-room-select { width: 100%; }
.inventory-entry-footer { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-top: 10px; }
.inventory-entry-footer a, .inventory-discrepancy a { color: var(--primary); font-size: 13px; font-weight: 600; }
.inventory-complete-bar { display: flex; justify-content: flex-end; align-items: center; gap: 12px; margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--border); }
.inventory-complete-bar p { margin-right: auto; }
.inventory-summary-heading { margin: 0 0 10px; }
.inventory-all-entries-heading { margin-top: 22px; }
.inventory-summary-heading h5 { margin: 0; font-size: 15px; }
.inventory-discrepancies { display: grid; gap: 8px; }
.inventory-discrepancy { display: grid; grid-template-columns: auto 1fr auto; align-items: start; gap: 12px; padding: 13px; border: 1px solid var(--border); border-radius: 9px; }
.inventory-discrepancy > div { display: grid; min-width: 0; gap: 4px; overflow-wrap: anywhere; }
.inventory-observation-text { margin: 1px 0 0; color: #475569; font-size: 13px; }
.inventory-summary-totals { display: flex; gap: 18px; margin-top: 14px; color: #475569; font-size: 13px; }
.inventory-count-unverified { border-color: #fcd34d !important; background: #fffbeb !important; }
.inventory-unverified { margin: 0 0 18px; padding: 14px; border: 1px solid #fcd34d; border-radius: 10px; background: #fffbeb; }
.inventory-unverified .inventory-summary-heading { margin-bottom: 10px; }
.inventory-entry-actions { flex-wrap: wrap; }
@media (max-width: 720px) {
  .inventory-scope-controls, .inventory-heading, .inventory-list-item { align-items: stretch; flex-direction: column; }
  .inventory-scope-controls .btn, .inventory-heading > .btn, .inventory-list-item .btn { width: 100%; min-height: 42px; }
  .inventory-counts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .inventory-entry-actions > button { flex: 1 1 30%; min-height: 42px; }
  .inventory-list-controls { align-items: stretch; flex-direction: column; }
  .inventory-search { max-width: none; }
  .inventory-discrepancy { grid-template-columns: 1fr; }
  .inventory-discrepancy a { min-height: 38px; display: inline-flex; align-items: center; }
  .inventory-complete-bar { align-items: stretch; flex-direction: column; }
  .inventory-complete-bar .btn { min-height: 44px; }
}
</style>
