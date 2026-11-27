import type {
  ColorMode,
  DepartmentQuotaItem,
  OwnershipType,
  Room,
  RoomStatus,
  WorkflowStatus,
  WorkflowType,
} from '../types/spatial'

export const STATUS_META: Record<RoomStatus, { label: string; fill: string; stroke: string }> = {
  occupied: { label: '在用办公/实验', fill: '#3b82f6', stroke: '#1d4ed8' },
  vacant: { label: '空闲待配', fill: '#10b981', stroke: '#047857' },
  reserved: { label: '预留核定', fill: '#8b5cf6', stroke: '#6d28d9' },
  maintenance: { label: '维保检修中', fill: '#f59e0b', stroke: '#b45309' },
  leased_out: { label: '对外招租运营', fill: '#06b6d4', stroke: '#0e7490' },
  retired: { label: '封存待报废', fill: '#94a3b8', stroke: '#475569' },
}

export const OWNERSHIP_META: Record<OwnershipType, { label: string; fill: string; stroke: string }> = {
  self_owned: { label: '园区自持产权', fill: '#2563eb', stroke: '#1e40af' },
  leased_in: { label: '外部承租空间', fill: '#0d9488', stroke: '#115e59' },
  shared_equity: { label: '联合共有产权', fill: '#7c3aed', stroke: '#5b21b6' },
}

export const DEPT_PALETTE = [
  '#2563eb',
  '#0891b2',
  '#7c3aed',
  '#db2777',
  '#ea580c',
  '#059669',
  '#4f46e5',
]

export const QUOTA_ALERT_COLORS: Record<
  DepartmentQuotaItem['alert_level'] | 'unassigned',
  { label: string; fill: string; stroke: string }
> = {
  critical: { label: '严重超标 (>115%)', fill: '#ef4444', stroke: '#b91c1c' },
  over_quota: { label: '定额超标 (100-115%)', fill: '#f97316', stroke: '#c2410c' },
  warning: { label: '临界预警 (90-100%)', fill: '#eab308', stroke: '#a16207' },
  compliant: { label: '定额合规 (≤90%)', fill: '#22c55e', stroke: '#15803d' },
  unassigned: { label: '公共/未归属部门', fill: '#cbd5e1', stroke: '#64748b' },
}

export const WORKFLOW_TYPE_LABELS: Record<WorkflowType, string> = {
  ownership_registration: '权属登记变更',
  space_configuration: '空间配置核定',
  usage_allocation: '部门调配使用',
  maintenance_order: '设施维修工单',
  asset_disposal: '资产处置利用',
}

export const WORKFLOW_STATUS_LABELS: Record<
  WorkflowStatus,
  { label: string; badgeClass: string }
> = {
  draft: { label: '草稿待提', badgeClass: 'badge-draft' },
  submitted: { label: '待审批', badgeClass: 'badge-submitted' },
  approved: { label: '已批准待执行', badgeClass: 'badge-approved' },
  rejected: { label: '已驳回', badgeClass: 'badge-rejected' },
  executed: { label: '已归档生效', badgeClass: 'badge-executed' },
}

export function resolveRoomColors(
  room: Room,
  mode: ColorMode,
  quotaByDeptId: Map<number, DepartmentQuotaItem>,
): { fill: string; stroke: string; badgeText: string } {
  if (mode === 'status') {
    const meta = STATUS_META[room.status] ?? STATUS_META.vacant
    return { fill: meta.fill, stroke: meta.stroke, badgeText: meta.label }
  }

  if (mode === 'ownership') {
    const meta = OWNERSHIP_META[room.ownership_type] ?? OWNERSHIP_META.self_owned
    return { fill: meta.fill, stroke: meta.stroke, badgeText: meta.label }
  }

  if (mode === 'department') {
    if (!room.department_id) {
      return { fill: '#cbd5e1', stroke: '#64748b', badgeText: '公共/未分配' }
    }
    const color = DEPT_PALETTE[(room.department_id - 1) % DEPT_PALETTE.length]
    return {
      fill: color,
      stroke: '#1e293b',
      badgeText: room.department_name ?? `部门#${room.department_id}`,
    }
  }

  // mode === 'quota_heat'
  if (!room.department_id) {
    const un = QUOTA_ALERT_COLORS.unassigned
    return { fill: un.fill, stroke: un.stroke, badgeText: un.label }
  }
  const q = quotaByDeptId.get(room.department_id)
  const level = q?.alert_level ?? 'compliant'
  const meta = QUOTA_ALERT_COLORS[level]
  return {
    fill: meta.fill,
    stroke: meta.stroke,
    badgeText: q ? `${q.department_name} (${q.utilization_pct}%)` : meta.label,
  }
}

export interface ColorLegendEntry {
  key: string
  label: string
  color: string
}

export function getLegendForMode(
  mode: ColorMode,
  departments: Array<{ id: number; name: string }>,
): ColorLegendEntry[] {
  if (mode === 'status') {
    return Object.entries(STATUS_META).map(([key, v]) => ({
      key,
      label: v.label,
      color: v.fill,
    }))
  }
  if (mode === 'ownership') {
    return Object.entries(OWNERSHIP_META).map(([key, v]) => ({
      key,
      label: v.label,
      color: v.fill,
    }))
  }
  if (mode === 'department') {
    return [
      ...departments.map((d) => ({
        key: `dept-${d.id}`,
        label: d.name,
        color: DEPT_PALETTE[(d.id - 1) % DEPT_PALETTE.length],
      })),
      { key: 'dept-none', label: '公共/未分配', color: '#cbd5e1' },
    ]
  }
  return Object.entries(QUOTA_ALERT_COLORS).map(([key, v]) => ({
    key,
    label: v.label,
    color: v.fill,
  }))
}
