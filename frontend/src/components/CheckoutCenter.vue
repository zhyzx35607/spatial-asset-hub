<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { spatialApi } from '../services/api'
import type { CheckoutAsset, CheckoutAvailability, CheckoutDueItem, Room } from '../types/spatial'

const props = defineProps<{
  live: boolean
  rooms: Room[]
  selectedRoomId: number | null
}>()

const emit = defineEmits<{
  (event: 'select-room', room: Room): void
  (event: 'locate-asset', assetId: number): void
  (event: 'print-labels', assetIds: number[]): void
}>()

type CatalogFilter = CheckoutAvailability | 'all'
type CheckoutCatalogRow = {
  id: number
  room_code: string
  room_name: string
  availability: CheckoutAvailability
  current_holder: string | null
  checkout_due_date: string | null
}

const filters: Array<{ value: CatalogFilter; label: string }> = [
  { value: 'all', label: 'All assets' },
  { value: 'available', label: 'Available' },
  { value: 'checked_out', label: 'Checked out' },
  { value: 'overdue', label: 'Overdue' },
  { value: 'upcoming', label: 'Due soon' },
]

const filter = ref<CatalogFilter>('all')
const search = ref('')
const assets = ref<CheckoutAsset[]>([])
const dueItems = ref<CheckoutDueItem[]>([])
const loading = ref(false)
const error = ref('')
const selectedAssetIds = ref<number[]>([])

const catalogRows = computed<CheckoutCatalogRow[]>(() => {
  if (filter.value === 'overdue' || filter.value === 'upcoming') {
    return dueItems.value.map((item) => ({
      id: item.room_id,
      room_code: item.room_code,
      room_name: item.room_name,
      availability: item.status,
      current_holder: item.borrower,
      checkout_due_date: item.due_date,
    }))
  }
  return assets.value.map((asset) => ({
    id: asset.id,
    room_code: asset.room_code,
    room_name: asset.room_name,
    availability: asset.due_status ?? asset.availability ?? 'available',
    current_holder: asset.current_holder ?? null,
    checkout_due_date: asset.checkout_due_date ?? null,
  }))
})

const visibleAssets = computed(() => {
  const query = search.value.trim().toLocaleLowerCase()
  if (!query) return catalogRows.value
  return catalogRows.value.filter((asset) =>
    [asset.room_code, asset.room_name, asset.current_holder ?? '']
      .some((value) => value.toLocaleLowerCase().includes(query)),
  )
})

async function loadAssets() {
  error.value = ''
  if (!props.live) {
    assets.value = props.rooms.map((room) => ({ ...room, availability: room.availability ?? 'available' }))
    dueItems.value = []
    return
  }
  loading.value = true
  try {
    if (filter.value === 'overdue' || filter.value === 'upcoming') {
      dueItems.value = await spatialApi.getDueCheckoutAssets(filter.value)
      assets.value = []
    } else {
      assets.value = await spatialApi.getCheckoutAssets(filter.value)
      dueItems.value = []
    }
  } catch (err) {
    error.value = (err as Error).message || 'Could not load checkout assets.'
  } finally {
    loading.value = false
  }
}

watch(() => [props.live, props.rooms, filter.value] as const, () => void loadAssets(), { immediate: true })

function availabilityLabel(asset: { availability: CheckoutAvailability }): string {
  switch (asset.availability) {
    case 'checked_out': return 'Checked out'
    case 'overdue': return 'Overdue'
    case 'upcoming': return 'Due soon'
    default: return 'Available'
  }
}

function dateLabel(value: string | null | undefined): string {
  return value ? value.slice(0, 10) : '—'
}

function selectAsset(asset: { id: number }) {
  const room = props.rooms.find((item) => item.id === asset.id)
  if (room) emit('select-room', room)
}

function toggleSelectedAsset(assetId: number) {
  selectedAssetIds.value = selectedAssetIds.value.includes(assetId)
    ? selectedAssetIds.value.filter((id) => id !== assetId)
    : [...selectedAssetIds.value, assetId]
}

function selectVisibleAssets() {
  const visibleIds = visibleAssets.value.map((asset) => asset.id)
  selectedAssetIds.value = [...new Set([...selectedAssetIds.value, ...visibleIds])]
}
</script>

<template>
  <section class="panel checkout-center">
    <div class="section-header">
      <div>
        <h3>Asset checkout</h3>
        <p class="muted-text">Find an asset to see its checkout history, check it out, or record a return.</p>
      </div>
      <a v-if="live" class="btn btn-outline" :href="spatialApi.currentLoansCsvUrl()">Export current loans CSV</a>
    </div>

    <div class="filter-bar checkout-filter-bar">
      <div class="checkout-filters" role="group" aria-label="Filter assets by checkout availability">
        <button
          v-for="option in filters"
          :key="option.value"
          type="button"
          class="btn btn-outline"
          :class="{ active: filter === option.value }"
          :aria-pressed="filter === option.value"
          @click="filter = option.value"
        >{{ option.label }}</button>
      </div>
      <input v-model="search" class="input-text checkout-search" type="search" aria-label="Search assets" placeholder="Search name, code, or holder">
    </div>

    <div class="checkout-label-actions">
      <span>{{ selectedAssetIds.length }} selected</span>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!visibleAssets.length" @click="selectVisibleAssets">Select visible</button>
      <button class="btn btn-outline btn-xs" type="button" :disabled="!selectedAssetIds.length" @click="selectedAssetIds = []">Clear selection</button>
      <button class="btn btn-primary btn-xs" data-testid="print-selected-asset-labels" type="button" :disabled="!live || !selectedAssetIds.length" @click="emit('print-labels', [...selectedAssetIds])">Print labels</button>
    </div>

    <p v-if="!live" class="checkout-offline">Checkout records are available when the live backend is connected. Demo assets are read-only.</p>
    <p v-if="error" class="checkout-error" role="alert">{{ error }}</p>
    <div v-if="loading" class="empty-tip">Loading assets…</div>
    <div v-else-if="!visibleAssets.length" class="empty-tip">No assets match this view.</div>
    <div v-else class="table-wrap">
      <table class="data-table checkout-table">
        <thead>
          <tr>
            <th><span class="sr-only">Select for label printing</span></th>
            <th>Asset</th>
            <th>Availability</th>
            <th>Current holder</th>
            <th>Due back</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="asset in visibleAssets" :key="asset.id" :class="{ 'checkout-selected': selectedRoomId === asset.id }">
            <td>
              <input
                type="checkbox"
                :checked="selectedAssetIds.includes(asset.id)"
                :aria-label="`Select ${asset.room_code} for label printing`"
                @change="toggleSelectedAsset(asset.id)"
              >
            </td>
            <td>
              <strong>{{ asset.room_code }} · {{ asset.room_name }}</strong>
              <div class="muted-text">Asset ID {{ asset.id }}</div>
            </td>
            <td><span class="checkout-status" :class="`is-${asset.availability ?? 'available'}`">{{ availabilityLabel(asset) }}</span></td>
            <td>{{ asset.current_holder || '—' }}</td>
            <td>{{ dateLabel(asset.checkout_due_date) }}</td>
            <td>
              <div class="checkout-row-actions">
                <button class="btn btn-primary btn-xs" type="button" @click="selectAsset(asset)">View details</button>
                <button class="btn btn-outline btn-xs" type="button" :disabled="!live" @click="emit('locate-asset', asset.id)">Find location</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.checkout-filter-bar {
  justify-content: space-between;
  align-items: flex-start;
}

.checkout-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.checkout-filters .active {
  border-color: var(--primary);
  background: var(--primary);
  color: #fff;
}

.checkout-search {
  min-width: min(280px, 100%);
}

.checkout-label-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 0;
  color: var(--muted);
  font-size: 12px;
}

.checkout-label-actions span {
  margin-right: auto;
}

.checkout-table input[type='checkbox'] {
  width: 16px;
  height: 16px;
  accent-color: var(--primary);
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
}

.checkout-offline,
.checkout-error {
  margin: 12px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
}

.checkout-offline {
  background: #f8fafc;
  color: #475569;
}

.checkout-error {
  background: #fef2f2;
  color: #b91c1c;
}

.checkout-table tbody tr {
  cursor: pointer;
}

.checkout-table tbody tr:hover,
.checkout-table tbody tr.checkout-selected {
  background: #eff6ff;
}

.checkout-row-actions {
  display: flex;
  gap: 6px;
  white-space: nowrap;
}

.checkout-status {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 999px;
  background: #dcfce7;
  color: #166534;
  font-size: 11.5px;
  font-weight: 700;
  white-space: nowrap;
}

.checkout-status.is-checked_out,
.checkout-status.is-upcoming {
  background: #fef3c7;
  color: #92400e;
}

.checkout-status.is-overdue {
  background: #fee2e2;
  color: #991b1b;
}

@media (max-width: 760px) {
  .checkout-filter-bar {
    align-items: stretch;
  }

  .checkout-search {
    width: 100%;
  }
  .checkout-label-actions {
    flex-wrap: wrap;
  }
  .checkout-row-actions {
    flex-wrap: wrap;
  }
}
</style>
