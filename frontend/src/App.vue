<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import FloorplanTwin from './components/FloorplanTwin.vue'
import QuotaDashboard from './components/QuotaDashboard.vue'
import RoomDrawer from './components/RoomDrawer.vue'
import WorkflowCenter from './components/WorkflowCenter.vue'
import OptimizerStudio from './components/OptimizerStudio.vue'
import AnalyticsBoard from './components/AnalyticsBoard.vue'
import MapShortlist from './components/MapShortlist.vue'
import CheckoutCenter from './components/CheckoutCenter.vue'
import RoomAuditCenter from './components/RoomAuditCenter.vue'
import RoomInventoryCenter from './components/RoomInventoryCenter.vue'
import RoomAssetInventoryPage from './components/RoomAssetInventoryPage.vue'
import AssetWarrantyPage from './components/AssetWarrantyPage.vue'
import DepreciationReportPage from './components/DepreciationReportPage.vue'
import RoomFloorplanMap from './components/RoomFloorplanMap.vue'
import RoomAssetLabelSelector from './components/RoomAssetLabelSelector.vue'
import AssetLabelPrinter from './components/AssetLabelPrinter.vue'
import MaintenanceOrderCenter from './components/MaintenanceOrderCenter.vue'
import MaintenanceCalendar from './components/MaintenanceCalendar.vue'
import RepairRequestCenter from './components/RepairRequestCenter.vue'
import EquipmentReservations from './components/EquipmentReservations.vue'
import { roomAuditApi } from './services/roomAuditApi'
import { validateOfflineTransition } from './utils/offlinePlanning'
import { compareDrawings } from './utils/dxfDiff'
import {
  computeDemoOverview,
  computeDemoQuotas,
  DEMO_AUDITS,
  DEMO_BUILDINGS,
  DEMO_DEPARTMENTS,
  DEMO_FLOORS,
  DEMO_ROOMS,
  DEMO_WORKFLOWS,
} from './data/demoFallback'
import { requestJson, spatialApi } from './services/api'
import type {
  AuditLog,
  Building,
  ColorMode,
  DashboardOverview,
  Department,
  DxfParseResult,
  EquipmentCheckoutAsset,
  Floor,
  QuotaSummary,
  Role,
  Room,
  WorkflowOrder,
  WorkflowType,
} from './types/spatial'
import type { CatalogAsset } from './types/roomAudit'
import { parseDxfClientFallback } from './utils/dxfClientFallback'

type TabKey = 'twin' | 'assets' | 'checkout' | 'reservations' | 'maintenance' | 'maintenance-calendar' | 'repair-requests' | 'room-audit' | 'room-inventory' | 'room-assets' | 'asset-warranty' | 'depreciation-report' | 'floorplans' | 'workflows' | 'quotas' | 'planning' | 'analytics'

const pageQuery = new URLSearchParams(window.location.search)
const deepLinkEquipmentAssetId = pageQuery.get('equipment_asset_id')?.trim() || null
const deepLinkReservationAssetId = pageQuery.get('reservation_asset_id')?.trim() || null
const deepLinkPrintAssetId = pageQuery.get('print_asset')?.trim() || null
const deepLinkMaintenanceAssetId = pageQuery.get('maintenance_asset_id')?.trim() || null
const deepLinkMaintenanceCalendarAssetId = pageQuery.get('maintenance_calendar_asset_id')?.trim() || null
const activeTab = ref<TabKey>(deepLinkMaintenanceCalendarAssetId ? 'maintenance-calendar' : deepLinkReservationAssetId ? 'reservations' : deepLinkMaintenanceAssetId ? 'maintenance' : deepLinkEquipmentAssetId || deepLinkPrintAssetId ? 'checkout' : 'twin')
const isLiveBackend = ref(false)
const reservationUser = ref<{ username: string; role: string } | null>(null)
const reservationAssets = ref<EquipmentCheckoutAsset[]>([])
const reservationAssetId = ref<string | null>(deepLinkReservationAssetId)
const toastMessage = ref<string | null>(null)
const toastTone = ref<'info' | 'error'>('info')

const currentRole = ref<Role>('admin')
const currentActor = ref('admin.nebula')

const buildings = ref<Building[]>([...DEMO_BUILDINGS])
const floors = ref<Floor[]>([...DEMO_FLOORS])
const departments = ref<Department[]>([...DEMO_DEPARTMENTS])
const rooms = ref<Room[]>(DEMO_ROOMS.map((r) => ({ ...r })))
const workflows = ref<WorkflowOrder[]>(DEMO_WORKFLOWS.map((w) => ({ ...w })))
const quotaSummary = ref<QuotaSummary>(computeDemoQuotas(rooms.value))
const overview = ref<DashboardOverview>(computeDemoOverview(rooms.value, workflows.value))

const selectedBuildingId = ref<number>(1)
const selectedFloorId = ref<number>(2) // Default to A栋 2F 核心研发层
const selectedRoom = ref<Room | null>(null)
const maintenanceRoomId = ref<number | null>(null)
const inventoryStartRequest = ref<{ roomId?: number; floorId?: number; nonce: number } | null>(null)
const roomAssetsInitialRoomId = ref<number | null>(null)
let inventoryRequestNonce = 0
const labelPrinterOpen = ref(false)
const labelSelectorOpen = ref(false)
const labelSelectorRoomId = ref<number | undefined>()
const labelAssets = ref<CatalogAsset[]>([])
const deepLinkAssetId = Number(pageQuery.get('asset_id'))
let deepLinkHandled = false
let deepLinkPrintHandled = false
const floorplanTargetAssetId = ref<string | null>(null)
const floorplanTargetRoomId = ref<number | null>(null)
const colorMode = ref<ColorMode>('status')
const dxfPreview = ref<DxfParseResult | null>(null)
const dxfDiffPreview = ref<ReturnType<typeof compareDrawings> | null>(null)
const previousDxfText = ref<string | null>(null)

const activeAudits = ref<AuditLog[]>([...DEMO_AUDITS])
const selectedAuditOrderNo = ref<string | null>('WF-OWN-20260003')
const presetDraft = ref<{ room: Room; wfType: WorkflowType } | null>(null)

const quotaByDeptId = computed(() => {
  const map = new Map()
  for (const item of quotaSummary.value.items) {
    map.set(item.department_id, item)
  }
  return map
})

const canManageRepairRequests = computed(() =>
  reservationUser.value?.role === 'admin' || reservationUser.value?.role === 'manager',
)
const canSubmitRepair = computed(() =>
  ['admin', 'manager', 'requester'].includes(reservationUser.value?.role ?? ''),
)
const canManageMaintenanceCalendar = computed(() => canSubmitRepair.value)

function notify(msg: string, tone: 'info' | 'error' = 'info') {
  toastMessage.value = msg
  toastTone.value = tone
  setTimeout(() => {
    if (toastMessage.value === msg) toastMessage.value = null
  }, 4200)
}

function refreshOfflineDerived() {
  quotaSummary.value = computeDemoQuotas(rooms.value, departments.value)
  overview.value = computeDemoOverview(rooms.value, workflows.value)
}

async function syncFromBackend() {
  try {
    await spatialApi.checkHealth()
    const [bList, fList, dList, rList, qSum, ov, wfList] = await Promise.all([
      spatialApi.getBuildings(),
      spatialApi.getFloors(),
      spatialApi.getDepartments(),
      spatialApi.getRooms(),
      spatialApi.getQuotas(),
      spatialApi.getOverview(),
      spatialApi.getWorkflows(),
    ])
    buildings.value = bList
    floors.value = fList
    departments.value = dList
    rooms.value = rList
    quotaSummary.value = qSum
    overview.value = ov
    workflows.value = wfList
    isLiveBackend.value = true

    const [userResult, assetResult] = await Promise.allSettled([
      requestJson<{ username: string; role: string }>('/auth/me'),
      spatialApi.getEquipmentCheckoutAssets('all'),
    ])
    reservationUser.value = userResult.status === 'fulfilled' ? userResult.value : null
    reservationAssets.value = assetResult.status === 'fulfilled' ? assetResult.value : []

    activeAudits.value = []
    selectedAuditOrderNo.value = null
    if (wfList.length > 0) {
      selectedAuditOrderNo.value = wfList[0].workflow_no
      try {
        activeAudits.value = await spatialApi.getWorkflowAudits(wfList[0].id)
      } catch {
        notify('核心数据已加载，但工作流审计记录暂时不可用。', 'error')
      }
    }
    await openDeepLinkedAsset()
    await openDeepLinkedAssetLabel()
  } catch {
    isLiveBackend.value = false
    reservationUser.value = null
    reservationAssets.value = []
    refreshOfflineDerived()
    await openDeepLinkedAsset()
    await openDeepLinkedAssetLabel()
  }
}

async function openDeepLinkedAsset() {
  if (deepLinkHandled || !Number.isInteger(deepLinkAssetId) || deepLinkAssetId <= 0) return
  deepLinkHandled = true
  const loadedRoom = rooms.value.find((room) => room.id === deepLinkAssetId)
  if (loadedRoom) {
    selectedRoom.value = loadedRoom
    return
  }
  if (!isLiveBackend.value) return
  try {
    const room = await spatialApi.getRoom(deepLinkAssetId)
    rooms.value = [...rooms.value, room]
    selectedRoom.value = room
  } catch (error) {
    notify((error as Error).message || `Asset ${deepLinkAssetId} could not be opened.`, 'error')
  }
}

async function openDeepLinkedAssetLabel() {
  if (deepLinkPrintHandled || !deepLinkPrintAssetId) return
  deepLinkPrintHandled = true
  if (!isLiveBackend.value) return
  try {
    const asset = await roomAuditApi.getAsset(deepLinkPrintAssetId)
    handlePrintSelectedLabels([asset])
  } catch (error) {
    notify((error as Error).message || `Asset ${deepLinkPrintAssetId} could not be opened for label printing.`, 'error')
  }
}

function handlePrintSelectedLabels(assets: CatalogAsset[]) {
  labelAssets.value = assets
  if (labelAssets.value.length) labelPrinterOpen.value = true
}

function handlePrintRoomLabels(room: Room) {
  labelSelectorRoomId.value = room.id
  labelSelectorOpen.value = true
}

function handlePrintSelectedRoomLabels(assets: CatalogAsset[]) {
  labelSelectorOpen.value = false
  handlePrintSelectedLabels(assets)
}

async function refreshRoomsAfterCheckout() {
  if (!isLiveBackend.value) return
  try {
    rooms.value = await spatialApi.getRooms()
    if (selectedRoom.value) {
      selectedRoom.value = rooms.value.find((room) => room.id === selectedRoom.value?.id) ?? null
    }
  } catch (err) {
    notify((err as Error).message || 'Could not refresh the asset catalog.', 'error')
  }
}

onMounted(() => {
  if (__STATIC_SANDBOX__) {
    refreshOfflineDerived()
    void openDeepLinkedAsset()
  }
  else void syncFromBackend()
})

function handleSelectBuilding(buildingId: number) {
  selectedBuildingId.value = buildingId
  const firstFloor = floors.value.find((f) => f.building_id === buildingId)
  if (firstFloor) selectedFloorId.value = firstFloor.id
  selectedRoom.value = null
}

function handleSelectFloor(floorId: number) {
  selectedFloorId.value = floorId
  const floor = floors.value.find((item) => item.id === floorId)
  if (floor) selectedBuildingId.value = floor.building_id
  selectedRoom.value = null
}

function handleStartRoomInventory(room: Room) {
  selectedRoom.value = null
  inventoryStartRequest.value = { roomId: room.id, nonce: ++inventoryRequestNonce }
  activeTab.value = 'room-inventory'
}

function handleOpenRoomAssets(room: Room) {
  roomAssetsInitialRoomId.value = room.id
  selectedRoom.value = null
  activeTab.value = 'room-assets'
}

function handleOpenRoomMaintenance(roomId: number) {
  maintenanceRoomId.value = roomId
  selectedRoom.value = null
  activeTab.value = 'maintenance'
}

function handleOpenReservation(assetId?: string | null) {
  if (assetId) reservationAssetId.value = assetId
  activeTab.value = 'reservations'
}

function handleLocateOnFloorplan(roomId: number) {
  floorplanTargetRoomId.value = roomId
  floorplanTargetAssetId.value = null
  selectedRoom.value = null
  activeTab.value = 'floorplans'
}

async function handleLocateCatalogAsset(assetId: string) {
  floorplanTargetAssetId.value = assetId
  floorplanTargetRoomId.value = null
  selectedRoom.value = null
  activeTab.value = 'floorplans'
  if (!isLiveBackend.value) return
  try {
    const asset = await roomAuditApi.getAsset(assetId)
    if (floorplanTargetAssetId.value === assetId && asset.assigned_room_id !== null) {
      floorplanTargetRoomId.value = asset.assigned_room_id
    }
  } catch (error) {
    notify((error as Error).message || `无法读取设备 ${assetId} 所属空间。`, 'error')
  }
}

function handleSelectFloorplanRoom(roomId: number) {
  floorplanTargetRoomId.value = roomId
}

function handleQuickWorkflow(room: Room, wfType: WorkflowType) {
  selectedRoom.value = null
  presetDraft.value = { room, wfType }
  activeTab.value = 'workflows'
}

async function handleParseDxf(dxfText: string, fileName: string) {
  try {
    if (isLiveBackend.value) {
      dxfPreview.value = await spatialApi.parseDxfJson(dxfText)
    } else {
      dxfPreview.value = parseDxfClientFallback(dxfText)
      if (previousDxfText.value) dxfDiffPreview.value = compareDrawings(previousDxfText.value, dxfText)
      previousDxfText.value = dxfText
    }
    notify(`成功解析图纸 ${fileName}：识别闭合房间 ${dxfPreview.value.rooms.length} 间`)
  } catch (err) {
    notify((err as Error).message || 'DXF 解析失败', 'error')
  }
}

async function handleImportDxfToFloor(dxfText: string, fileName: string) {
  if (currentRole.value !== 'admin' && currentRole.value !== 'manager') {
    notify(`当前角色 ${currentRole.value} 无权导入楼层台账（需 admin 或 manager）`, 'error')
    return
  }
  try {
    if (isLiveBackend.value) {
      await spatialApi.importDxfToFloor(
        selectedFloorId.value,
        dxfText,
        fileName,
        true,
        currentActor.value,
        currentRole.value,
      )
      dxfPreview.value = null
      await syncFromBackend()
      notify(`已将 ${fileName} 导入当前楼层并同步空间几何台账`)
    } else {
      const parsed = parseDxfClientFallback(dxfText)
      const fl = floors.value.find((f) => f.id === selectedFloorId.value)
      if (fl) {
        fl.dxf_source_name = fileName
        fl.svg_view_box = parsed.view_box
      }
      rooms.value = rooms.value.filter((r) => r.floor_id !== selectedFloorId.value)
      let nextId = Math.max(0, ...rooms.value.map((r) => r.id)) + 1
      for (const pr of parsed.rooms) {
        rooms.value.push({
          id: nextId++,
          floor_id: selectedFloorId.value,
          building_id: selectedBuildingId.value,
          campus_id: 1,
          room_code: pr.room_code,
          room_name: pr.room_name,
          room_type: 'office',
          layer_name: pr.layer,
          gross_area_sqm: pr.gross_area_sqm,
          usable_area_sqm: pr.usable_area_sqm,
          ownership_type: 'self_owned',
          certificate_no: `CERT-DXF-${pr.room_code}`,
          status: 'vacant',
          department_id: null,
          department_name: null,
          workstation_capacity: Math.max(2, Math.floor(pr.usable_area_sqm / 7.5)),
          asset_original_value: pr.gross_area_sqm * 6500,
          accumulated_depreciation: 0,
          net_book_value: pr.gross_area_sqm * 6500,
          polygon_json: pr.vertices,
          svg_path: pr.svg_path,
          centroid_x: pr.centroid.x,
          centroid_y: pr.centroid.y,
          version: 1,
        })
      }
      dxfPreview.value = null
      refreshOfflineDerived()
      notify(`离线演示模式：已将 ${parsed.rooms.length} 间 DXF 空间写入当前楼层`)
    }
  } catch (err) {
    notify((err as Error).message || '导入楼层失败', 'error')
  }
}

async function stageMapAllocation(ids: number[], to_department_id: number | null) {
  try {
    if (currentRole.value === 'auditor') throw new Error('当前角色无权创建调配草稿')
    const selected = rooms.value.filter((room) => ids.includes(room.id))
    if (!selected.length) return
    const reason = '数字孪生框选批量调配'
    let orders: WorkflowOrder[]
    if (isLiveBackend.value) {
      orders = await requestJson('/api/planning/drafts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Actor': currentActor.value, 'X-Role': currentRole.value },
        body: JSON.stringify({ reason, moves: selected.map((room) => ({
          room_id: room.id, room_version: room.version, to_department_id,
        })) }),
      })
    } else {
      if (workflows.value.some((order) => ids.includes(order.room_id) &&
          order.workflow_type === 'usage_allocation' && ['draft', 'submitted', 'approved'].includes(order.status))) {
        throw new Error('框选房间已有进行中的调配工单')
      }
      const now = new Date().toISOString()
      const firstId = Math.max(0, ...workflows.value.map((order) => order.id)) + 1
      orders = selected.map((room, i) => ({
        id: firstId + i, workflow_no: `WF-SIM-${firstId + i}`, workflow_type: 'usage_allocation',
        title: `空间调配 · ${room.room_code}`, room_id: room.id, room_code: room.room_code,
        room_name: room.room_name, target_department_id: to_department_id,
        target_department_name: departments.value.find((item) => item.id === to_department_id)?.name ?? null,
        status: 'draft', applicant: currentActor.value, approver: null, reason,
        payload: { expected_room_version: room.version, allocation_mode: to_department_id === null ? 'release' : 'assign' },
        version: 1, created_at: now, updated_at: now,
      }))
    }
    workflows.value.unshift(...orders)
    if (isLiveBackend.value) await syncFromBackend()
    else refreshOfflineDerived()
    activeTab.value = 'workflows'
    notify(`已生成 ${orders.length} 张调配草稿`)
  } catch (error) { notify((error as Error).message, 'error') }
}

async function handleCreateOrder(payload: {
  workflow_type: WorkflowType
  title: string
  room_id: number
  target_department_id: number | null
  applicant: string
  reason: string
  payload: Record<string, unknown>
  auto_submit: boolean
}) {
  try {
    if (isLiveBackend.value) {
      const created = await spatialApi.createWorkflow(
        payload,
        currentActor.value,
        currentRole.value,
      )
      await syncFromBackend()
      activeAudits.value = await spatialApi.getWorkflowAudits(created.id)
      selectedAuditOrderNo.value = created.workflow_no
      notify(`工单 ${created.workflow_no} 创建成功`)
    } else {
      if (currentRole.value === 'auditor') {
        throw new Error('角色 auditor 为只读审计权限，不可发起工单')
      }
      const rm = rooms.value.find((r) => r.id === payload.room_id)
      const dept = departments.value.find((d) => d.id === payload.target_department_id)
      const nextId = Math.max(0, ...workflows.value.map((w) => w.id)) + 1
      const wfNo = `WF-SIM-202600${nextId}`
      const status = payload.auto_submit ? 'submitted' : 'draft'
      const newOrder: WorkflowOrder = {
        id: nextId,
        workflow_no: wfNo,
        workflow_type: payload.workflow_type,
        title: payload.title,
        room_id: payload.room_id,
        room_code: rm?.room_code ?? 'RM',
        room_name: rm?.room_name ?? '',
        target_department_id: payload.target_department_id,
        target_department_name: dept?.name ?? null,
        status,
        applicant: currentActor.value,
        approver: null,
        reason: payload.reason,
        payload: payload.payload,
        version: 1,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      }
      workflows.value.unshift(newOrder)
      refreshOfflineDerived()
      notify(`离线演示：工单 ${wfNo} 已创建`)
    }
  } catch (err) {
    notify((err as Error).message, 'error')
  }
}

async function handleTransitionOrder(
  order: WorkflowOrder,
  action: 'submit' | 'approve' | 'reject' | 'execute',
) {
  try {
    if (isLiveBackend.value) {
      const updated = await spatialApi.transitionWorkflow(
        order.id,
        action,
        order.version,
        `控制台执行 ${action}`,
        currentActor.value,
        currentRole.value,
      )
      await syncFromBackend()
      activeAudits.value = await spatialApi.getWorkflowAudits(updated.id)
      selectedAuditOrderNo.value = updated.workflow_no
      notify(`工单 ${updated.workflow_no} 已流转至 ${updated.status} (v${updated.version})`)
    } else {
      validateOfflineTransition(order, action, currentRole.value, order.version)
      const targetMap = {
        submit: 'submitted',
        approve: 'approved',
        reject: 'rejected',
        execute: 'executed',
      } as const
      const targetRoom = rooms.value.find((room) => room.id === order.room_id)
      if (action === 'execute' && order.payload.expected_room_version !== undefined &&
          targetRoom?.version !== order.payload.expected_room_version) throw new Error('房间台账版本已变更')
      order.status = targetMap[action]
      order.version += 1
      order.updated_at = new Date().toISOString()
      if (action === 'execute') {
        const rm = rooms.value.find((r) => r.id === order.room_id)
        if (rm) {
          if (order.workflow_type === 'usage_allocation') {
            rm.status = order.payload.allocation_mode === 'release' ? 'vacant' : 'occupied'
            rm.department_id = order.target_department_id
            rm.department_name = order.target_department_name
          } else if (order.workflow_type === 'maintenance_order') {
            rm.status = 'maintenance'
          } else if (order.workflow_type === 'space_configuration') {
            rm.status = 'reserved'
          } else if (order.workflow_type === 'asset_disposal') {
            rm.status = 'leased_out'
            rm.department_id = null
            rm.department_name = null
          }
          rm.version += 1
        }
      }
      refreshOfflineDerived()
      notify(`离线演示：工单 ${order.workflow_no} 已更新为 ${order.status}`)
    }
  } catch (err) {
    notify((err as Error).message, 'error')
  }
}

async function handleInspectAudits(order: WorkflowOrder) {
  selectedAuditOrderNo.value = order.workflow_no
  if (isLiveBackend.value) {
    activeAudits.value = await spatialApi.getWorkflowAudits(order.id)
  } else {
    activeAudits.value = [
      {
        id: 1,
        entity_type: 'workflow_order',
        entity_id: order.id,
        workflow_no: order.workflow_no,
        action: 'snapshot',
        from_status: 'draft',
        to_status: order.status,
        actor: order.applicant,
        actor_role: currentRole.value,
        version_snapshot: order.version,
        comment: order.reason || order.title,
        diff_json: order.payload,
        created_at: order.updated_at,
      },
    ]
  }
}
</script>

<template>
  <div class="app-shell">
    <!-- Top Header -->
    <header class="topbar">
      <div class="brand">
        <div class="brand-logo">SAH</div>
        <div>
          <h1>SpatialAssetHub · 空间资产全生命周期管理平台</h1>
          <p>星云科创园 Nebula Tech Park · CAD/DXF 数字孪生 · 面积定额核算 · 乐观锁工作流</p>
        </div>
      </div>

      <div class="topbar-controls">
        <span class="conn-badge" :class="isLiveBackend ? 'conn-live' : 'conn-demo'">
          {{ isLiveBackend ? '● FastAPI 实时引擎在线' : '● 离线演示沙盒模式' }}
        </span>

        <label class="role-switcher">
          <span>RBAC 角色视角：</span>
          <select v-model="currentRole" class="input-select compact">
            <option value="admin">admin (平台管理员)</option>
            <option value="manager">manager (资产审批主管)</option>
            <option value="requester">requester (部门经办人)</option>
            <option value="auditor">auditor (只读合规审计)</option>
          </select>
          <span>当前成员：</span>
          <select v-model="currentActor" class="input-select compact" aria-label="当前成员">
            <option value="admin.nebula">管理员 · admin.nebula</option>
            <option value="maintainer.li">李工 · maintainer.li</option>
            <option value="maintainer.wang">王工 · maintainer.wang</option>
            <option value="support.zhou">周工 · support.zhou</option>
          </select>
        </label>
      </div>
    </header>

    <!-- Toast Banner -->
    <div v-if="toastMessage" class="toast-banner" :class="{ error: toastTone === 'error' }">
      {{ toastMessage }}
    </div>

    <!-- Top KPI Strip -->
    <section class="kpi-strip">
      <div class="kpi-card">
        <span class="kpi-label">园区总建筑 / 使用面积</span>
        <strong class="kpi-value">{{ overview.total_gross_area_sqm }} / {{ overview.total_usable_area_sqm }} ㎡</strong>
        <span class="kpi-sub">{{ overview.building_count }} 栋楼宇 · {{ overview.floor_count }} 个标准层 · {{ overview.room_count }} 间空间</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">整体空间使用率</span>
        <strong class="kpi-value">{{ overview.overall_occupancy_rate_pct }}%</strong>
        <span class="kpi-sub">空闲可调配面积 {{ overview.vacant_usable_area_sqm }} ㎡ · 核定 {{ overview.total_workstations }} 工位</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">空间资产账面净值</span>
        <strong class="kpi-value">¥{{ (overview.total_net_book_value / 10000).toFixed(1) }} 万</strong>
        <span class="kpi-sub">资产原值 ¥{{ (overview.total_original_value / 10000).toFixed(1) }} 万</span>
      </div>

      <div class="kpi-card">
        <span class="kpi-label">待办审批 / 定额超标部门</span>
        <strong class="kpi-value">
          {{ overview.pending_approval_count }} 单 /
          <span class="text-danger">{{ overview.over_quota_dept_count }} 部门</span>
        </strong>
        <span class="kpi-sub">五态全生命周期闭环监管</span>
      </div>
    </section>

    <!-- Primary Navigation Tabs -->
    <nav class="main-tabs" aria-label="主功能导航">
      <button
        type="button"
        class="tab-btn"
        :class="{ active: activeTab === 'twin' }"
        @click="activeTab = 'twin'"
      >
        CAD / SVG 楼层数字孪生工作台
      </button>
      <button
        type="button"
        class="tab-btn"
        :class="{ active: activeTab === 'workflows' }"
        @click="activeTab = 'workflows'"
      >
        全生命周期审批工单中心 ({{ workflows.length }})
      </button>
      <button type="button" class="tab-btn" data-testid="map-shortlist-tab" :class="{ active: activeTab === 'assets' }" @click="activeTab = 'assets'">空间资产地图与清单</button>
      <button type="button" class="tab-btn" :class="{ active: activeTab === 'checkout' }" @click="activeTab = 'checkout'">资产借还与到期</button>
      <button type="button" class="tab-btn" data-testid="equipment-reservations-tab" :class="{ active: activeTab === 'reservations' }" @click="activeTab = 'reservations'">设备预约</button>
      <button type="button" class="tab-btn" data-testid="maintenance-orders-tab" :class="{ active: activeTab === 'maintenance' }" @click="activeTab = 'maintenance'">设备报修与维修记录</button>
      <button type="button" class="tab-btn" data-testid="maintenance-calendar-tab" :class="{ active: activeTab === 'maintenance-calendar' }" @click="activeTab = 'maintenance-calendar'">保养计划与到期清单</button>
      <button v-if="canManageRepairRequests" type="button" class="tab-btn" data-testid="repair-requests-tab" :class="{ active: activeTab === 'repair-requests' }" @click="activeTab = 'repair-requests'">报修处理</button>
      <button type="button" class="tab-btn" data-testid="room-audit-tab" :class="{ active: activeTab === 'room-audit' }" @click="activeTab = 'room-audit'">现场资产核查</button>
      <button type="button" class="tab-btn" data-testid="room-inventory-tab" :class="{ active: activeTab === 'room-inventory' }" @click="selectedRoom = null; activeTab = 'room-inventory'">房间盘点</button>
      <button type="button" class="tab-btn" data-testid="room-assets-tab" :class="{ active: activeTab === 'room-assets' }" @click="roomAssetsInitialRoomId = null; activeTab = 'room-assets'">房间设备清单</button>
      <button type="button" class="tab-btn" data-testid="asset-warranty-tab" :class="{ active: activeTab === 'asset-warranty' }" @click="activeTab = 'asset-warranty'">资产保修管理</button>
      <button type="button" class="tab-btn" data-testid="depreciation-report-tab" :class="{ active: activeTab === 'depreciation-report' }" @click="activeTab = 'depreciation-report'">设备折旧年度汇总</button>
      <button type="button" class="tab-btn" :class="{ active: activeTab === 'floorplans' }" @click="activeTab = 'floorplans'">楼层资产定位</button>
      <button type="button" class="tab-btn" :class="{ active: activeTab === 'quotas' }" @click="activeTab = 'quotas'">部门面积定额核算与报表导出</button>
      <button type="button" class="tab-btn" :class="{ active: activeTab === 'planning' }" @click="activeTab = 'planning'">智能空间规划</button>
      <button type="button" class="tab-btn" :class="{ active: activeTab === 'analytics' }" @click="activeTab = 'analytics'">折旧与维修 SLA</button>
    </nav>

    <!-- Main Content Views -->
    <main class="main-content">
      <FloorplanTwin
        v-if="activeTab === 'twin'"
        :live="isLiveBackend"
        :buildings="buildings"
        :floors="floors"
        :rooms="rooms"
        :departments="departments"
        :quota-by-dept-id="quotaByDeptId"
        :selected-building-id="selectedBuildingId"
        :selected-floor-id="selectedFloorId"
        :selected-room-id="selectedRoom?.id ?? null"
        :color-mode="colorMode"
        :dxf-preview="dxfPreview"
        @select-building="handleSelectBuilding"
        @select-floor="handleSelectFloor"
        @select-room="(rm) => (selectedRoom = rm)"
        @change-color-mode="(m) => (colorMode = m)"
        @parse-dxf-text="handleParseDxf"
        @import-dxf-floor="handleImportDxfToFloor"
        @allocate="stageMapAllocation"
        @clear-dxf-preview="dxfPreview = null"
      />

      <WorkflowCenter
        v-else-if="activeTab === 'workflows'"
        :workflows="workflows"
        :rooms="rooms"
        :departments="departments"
        :current-role="currentRole"
        :current-actor="currentActor"
        :active-audits="activeAudits"
        :selected-audit-order-no="selectedAuditOrderNo"
        :preset-draft="presetDraft"
        @create-order="handleCreateOrder"
        @transition-order="handleTransitionOrder"
        @inspect-audits="handleInspectAudits"
        @consume-preset="presetDraft = null"
      />

      <MapShortlist v-else-if="activeTab === 'assets'" />

      <CheckoutCenter
        v-else-if="activeTab === 'checkout'"
        :live="isLiveBackend"
        :can-submit-repair="canSubmitRepair"
        :session-user="reservationUser?.username ?? null"
        :session-role="reservationUser?.role ?? null"
        :rooms="rooms"
        :selected-room-id="selectedRoom?.id ?? null"
        :initial-asset-id="deepLinkEquipmentAssetId"
        @select-room="(room) => (selectedRoom = room)"
        @locate-asset="handleLocateOnFloorplan"
        @print-labels="handlePrintSelectedLabels"
        @reserve-asset="handleOpenReservation"
      />

      <EquipmentReservations
        v-else-if="activeTab === 'reservations'"
        :live="isLiveBackend"
        :assets="reservationAssets"
        :session-user="reservationUser?.username ?? null"
        :session-role="reservationUser?.role ?? null"
        :initial-asset-id="reservationAssetId"
        @notify="(message, error) => notify(message, error ? 'error' : 'info')"
      />

      <MaintenanceOrderCenter
        v-else-if="activeTab === 'maintenance'"
        :live="isLiveBackend"
        :rooms="rooms"
        :actor="currentActor"
        :role="currentRole"
        :initial-asset-id="deepLinkMaintenanceAssetId"
        :initial-room-id="maintenanceRoomId"
      />

      <MaintenanceCalendar
        v-else-if="activeTab === 'maintenance-calendar'"
        :live="isLiveBackend"
        :rooms="rooms"
        :initial-asset-id="deepLinkMaintenanceCalendarAssetId"
        :initial-room-id="maintenanceRoomId"
        :can-manage="canManageMaintenanceCalendar"
      />

      <RepairRequestCenter
        v-else-if="activeTab === 'repair-requests' && canManageRepairRequests"
        :live="isLiveBackend"
        :rooms="rooms"
      />

      <RoomAuditCenter
        v-else-if="activeTab === 'room-audit'"
        :live="isLiveBackend"
        :rooms="rooms"
        @locate-asset="handleLocateCatalogAsset"
        @print-labels="handlePrintSelectedLabels"
      />

      <RoomInventoryCenter
        v-else-if="activeTab === 'room-inventory'"
        :live="isLiveBackend"
        :rooms="rooms"
        :floors="floors"
        :initial-scope="inventoryStartRequest"
        @consume-scope="(nonce) => { if (inventoryStartRequest?.nonce === nonce) inventoryStartRequest = null }"
      />

      <RoomAssetInventoryPage
        v-else-if="activeTab === 'room-assets'"
        :live="isLiveBackend"
        :rooms="rooms"
        :floors="floors"
        :initial-room-id="roomAssetsInitialRoomId"
        :current-role="currentRole"
        :current-actor="currentActor"
        @print-labels="handlePrintSelectedLabels"
      />

      <AssetWarrantyPage
        v-else-if="activeTab === 'asset-warranty'"
        :live="isLiveBackend"
        :can-manage="canManageRepairRequests"
        :rooms="rooms"
      />

      <DepreciationReportPage
        v-else-if="activeTab === 'depreciation-report'"
        :live="isLiveBackend"
      />

      <RoomFloorplanMap
        v-else-if="activeTab === 'floorplans'"
        :live="isLiveBackend"
        :rooms="rooms"
        :initial-room-id="floorplanTargetRoomId ?? selectedRoom?.id ?? rooms[0]?.id ?? null"
        :initial-asset-id="floorplanTargetAssetId"
        :can-manage="canManageRepairRequests"
        @select-room="handleSelectFloorplanRoom"
      />

      <OptimizerStudio v-else-if="activeTab === 'planning'" :rooms="rooms" :departments="departments" :live="isLiveBackend" :actor="currentActor" :role="currentRole" @created="(orders) => { workflows.unshift(...orders); refreshOfflineDerived(); activeTab = 'workflows' }" @notify="(message, error) => notify(message, error ? 'error' : 'info')" />
      <AnalyticsBoard v-else-if="activeTab === 'analytics'" :rooms="rooms" :live="isLiveBackend" />
      <QuotaDashboard
        v-else
        :quota-summary="quotaSummary"
        :rooms="rooms"
        :is-live-backend="isLiveBackend"
      />
    </main>

    <!-- Slide-over Room Detail & Action Drawer -->
    <RoomDrawer
      :room="selectedRoom"
      :workflows="workflows"
      :live="isLiveBackend"
      @close="selectedRoom = null"
      @quick-workflow="handleQuickWorkflow"
      @checkout-updated="refreshRoomsAfterCheckout"
      @locate-floorplan="handleLocateOnFloorplan"
      @start-room-inventory="handleStartRoomInventory"
      @open-room-assets="handleOpenRoomAssets"
      @maintenance-room="handleOpenRoomMaintenance"
      @print-label="handlePrintRoomLabels"
    />

    <RoomAssetLabelSelector
      v-if="labelSelectorOpen"
      :rooms="rooms"
      :initial-room-id="labelSelectorRoomId"
      @close="labelSelectorOpen = false"
      @print-selected="handlePrintSelectedRoomLabels"
    />

    <AssetLabelPrinter
      v-if="labelPrinterOpen"
      :assets="labelAssets"
      @close="labelPrinterOpen = false"
    />
  </div>
</template>
