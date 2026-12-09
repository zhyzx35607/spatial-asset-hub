<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type { CatalogAsset } from '../types/roomAudit'
import type { EquipmentCheckoutAsset, Room } from '../types/spatial'

const props = defineProps<{
  rooms: Room[]
  initialRoomId?: number
}>()

const emit = defineEmits<{
  (event: 'print-selected', assets: CatalogAsset[]): void
  (event: 'close'): void
}>()

const assets = ref<EquipmentCheckoutAsset[]>([])
const selectedRoomId = ref<number | null>(null)
const selectedAssetIds = ref<string[]>([])
const loading = ref(false)
const error = ref('')

const currentRoom = computed(() => props.rooms.find((room) => room.id === selectedRoomId.value) ?? null)
const roomAssets = computed(() => assets.value.filter((asset) => asset.assigned_room_id === selectedRoomId.value))
const allRoomAssetsSelected = computed(() =>
  roomAssets.value.length > 0 && roomAssets.value.every((asset) => selectedAssetIds.value.includes(asset.asset_id)),
)
const selectedAssets = computed(() => selectedAssetIds.value
  .map((assetId) => assets.value.find((asset) => asset.asset_id === assetId))
  .filter((asset): asset is EquipmentCheckoutAsset => asset !== undefined)
  .map(toCatalogAsset))

watch(() => [props.rooms, props.initialRoomId] as const, ([rooms, initialRoomId]) => {
  const preferredId = initialRoomId && rooms.some((room) => room.id === initialRoomId)
    ? initialRoomId
    : selectedRoomId.value && rooms.some((room) => room.id === selectedRoomId.value)
      ? selectedRoomId.value
      : rooms[0]?.id ?? null
  selectedRoomId.value = preferredId
}, { immediate: true })

void loadAssets()

async function loadAssets() {
  loading.value = true
  error.value = ''
  try {
    assets.value = await spatialApi.getEquipmentCheckoutAssets('all')
    selectedAssetIds.value = selectedAssetIds.value.filter((id) => assets.value.some((asset) => asset.asset_id === id))
  } catch (err) {
    error.value = (err as Error).message || '设备列表加载失败，请稍后重试。'
  } finally {
    loading.value = false
  }
}

function toggleAsset(assetId: string) {
  selectedAssetIds.value = selectedAssetIds.value.includes(assetId)
    ? selectedAssetIds.value.filter((id) => id !== assetId)
    : [...selectedAssetIds.value, assetId]
}

function toggleAllRoomAssets() {
  const roomIds = roomAssets.value.map((asset) => asset.asset_id)
  selectedAssetIds.value = allRoomAssetsSelected.value
    ? selectedAssetIds.value.filter((id) => !roomIds.includes(id))
    : [...new Set([...selectedAssetIds.value, ...roomIds])]
}

function printSelected() {
  if (selectedAssets.value.length) emit('print-selected', selectedAssets.value)
}

function toCatalogAsset(asset: EquipmentCheckoutAsset): CatalogAsset {
  return {
    asset_id: asset.asset_id,
    name: asset.name,
    asset_type: asset.asset_type,
    serial_number: asset.serial_number,
    assigned_room_id: asset.assigned_room_id,
    assigned_room_code: asset.assigned_room_code,
    assigned_room_name: asset.assigned_room_name,
    availability: asset.availability,
    current_holder: asset.current_holder,
    checkout_due_date: asset.checkout_due_date,
    due_status: asset.due_status,
    current_loan_id: asset.current_loan_id,
  }
}
</script>

<template>
  <div class="selector-backdrop" @click.self="emit('close')">
    <section class="selector-dialog" role="dialog" aria-modal="true" aria-labelledby="selector-title">
      <header class="selector-header">
        <div>
          <h2 id="selector-title">按房间选择打印设备</h2>
          <p>切换房间时会保留已勾选的设备。</p>
        </div>
        <button class="close-button" type="button" aria-label="关闭房间资产选择" @click="emit('close')">×</button>
      </header>

      <div class="selector-controls">
        <label class="room-field">
          <span>选择房间</span>
          <select v-model.number="selectedRoomId" aria-label="选择打印标签房间">
            <option v-for="room in rooms" :key="room.id" :value="room.id">
              {{ room.room_code }} · {{ room.room_name }}
            </option>
          </select>
        </label>
        <button class="select-all" type="button" :disabled="loading || !roomAssets.length" @click="toggleAllRoomAssets">
          {{ allRoomAssetsSelected ? '取消全选当前房间' : '全选当前房间' }}
        </button>
      </div>

      <p v-if="currentRoom" class="room-summary">
        {{ currentRoom.room_code }} · {{ currentRoom.room_name }}，共 {{ roomAssets.length }} 台设备
      </p>
      <p v-if="loading" class="state-message" role="status">正在加载设备列表…</p>
      <div v-else-if="error" class="state-message error-message" role="alert">
        <span>{{ error }}</span>
        <button type="button" @click="loadAssets">重试</button>
      </div>
      <ul v-else-if="roomAssets.length" class="asset-list" aria-label="当前房间设备列表">
        <li v-for="asset in roomAssets" :key="asset.asset_id">
          <label class="asset-row">
            <input
              type="checkbox"
              :checked="selectedAssetIds.includes(asset.asset_id)"
              :aria-label="`勾选 ${asset.asset_id} ${asset.name} 打印标签`"
              @change="toggleAsset(asset.asset_id)"
            >
            <span class="asset-copy">
              <strong>{{ asset.name }}</strong>
              <small>{{ asset.asset_id }} · {{ asset.asset_type }}</small>
            </span>
          </label>
        </li>
      </ul>
      <p v-else class="state-message">{{ currentRoom ? '该房间暂无设备。' : '暂无可选房间。' }}</p>

      <footer class="selector-footer">
        <span>已勾选 {{ selectedAssetIds.length }} 台</span>
        <div>
          <button class="secondary-button" type="button" @click="emit('close')">取消</button>
          <button class="primary-button" type="button" :disabled="!selectedAssets.length" @click="printSelected">
            打印所选标签
          </button>
        </div>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.selector-backdrop {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: grid;
  place-items: center;
  padding: 20px;
  background: rgb(15 23 42 / 55%);
}

.selector-dialog {
  display: flex;
  flex-direction: column;
  width: min(620px, 100%);
  max-height: min(760px, 90vh);
  overflow: hidden;
  border-radius: 16px;
  background: #fff;
  color: #172033;
  box-shadow: 0 24px 70px rgb(15 23 42 / 24%);
}

.selector-header,
.selector-footer,
.selector-controls {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 22px;
}

.selector-header {
  border-bottom: 1px solid #e8edf3;
}

.selector-header h2 {
  margin: 0;
  font-size: 19px;
}

.selector-header p,
.room-summary {
  margin: 5px 0 0;
  color: #64748b;
  font-size: 13px;
}

.close-button {
  border: 0;
  background: transparent;
  color: #64748b;
  cursor: pointer;
  font-size: 25px;
}

.selector-controls {
  align-items: end;
  padding-bottom: 8px;
}

.room-field {
  display: grid;
  flex: 1;
  gap: 6px;
  color: #475569;
  font-size: 13px;
}

.room-field select {
  min-height: 40px;
  padding: 0 11px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #172033;
  font: inherit;
}

.select-all,
.secondary-button,
.primary-button,
.error-message button {
  min-height: 38px;
  padding: 0 13px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #334155;
  cursor: pointer;
  font: inherit;
  font-size: 13px;
}

.select-all:disabled,
.primary-button:disabled {
  cursor: not-allowed;
  opacity: .5;
}

.room-summary {
  margin: 0;
  padding: 0 22px 10px;
}

.asset-list {
  min-height: 140px;
  margin: 0;
  padding: 0 22px;
  overflow: auto;
  list-style: none;
}

.asset-list li + li {
  border-top: 1px solid #edf1f5;
}

.asset-row {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 58px;
  cursor: pointer;
}

.asset-row input {
  width: 17px;
  height: 17px;
  accent-color: #2563eb;
}

.asset-copy {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.asset-copy strong {
  overflow: hidden;
  color: #1e293b;
  font-size: 14px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.asset-copy small {
  color: #64748b;
  font-size: 12px;
}

.state-message {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 140px;
  margin: 0;
  padding: 20px;
  color: #64748b;
  text-align: center;
}

.error-message {
  color: #b42318;
}

.selector-footer {
  border-top: 1px solid #e8edf3;
  color: #475569;
  font-size: 13px;
}

.selector-footer > div {
  display: flex;
  gap: 8px;
}

.primary-button {
  border-color: #2563eb;
  background: #2563eb;
  color: #fff;
}

@media (max-width: 520px) {
  .selector-backdrop { padding: 10px; }
  .selector-header,
  .selector-controls,
  .selector-footer { padding-right: 15px; padding-left: 15px; }
  .selector-controls { align-items: stretch; flex-direction: column; }
  .room-summary { padding-right: 15px; padding-left: 15px; }
  .asset-list { padding: 0 15px; }
}
</style>
