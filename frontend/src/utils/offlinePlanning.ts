import { computeDemoQuotas } from '../data/demoFallback'
import type { Department, QuotaSummary, Room, Role, WorkflowOrder } from '../types/spatial'

export interface PlanningConstraints {
  protected_room_ids: number[]
  preserve_public_meetings: boolean
  cluster_by_floor: boolean
  allow_release: boolean
  max_moves: number | null
  floor_ids: number[]
}

export interface AllocationMove {
  room_id: number
  room_version: number
  room_code: string
  floor_id: number
  from_department_id: number | null
  to_department_id: number | null
  usable_area_sqm: number
}

export interface PlanResult {
  status: 'optimal' | 'infeasible'
  before: QuotaSummary
  after: QuotaSummary | null
  moves: AllocationMove[]
}

const quotaStatuses = new Set(['occupied', 'reserved', 'maintenance'])

export function parsePlanningPrompt(prompt: string, rooms: Room[], options: PlanningConstraints): PlanningConstraints {
  const result = { ...options, protected_room_ids: [...options.protected_room_ids], floor_ids: [...options.floor_ids] }
  if (/不(?:得|要|允许)?腾退|no releases?|do not release/i.test(prompt)) result.allow_release = false
  if (/不(?:必|用|要)聚拢|不限制楼层|no clustering|ignore floors/i.test(prompt)) result.cluster_by_floor = false
  if (/保留.{0,12}会议室|preserve.{0,20}meeting/i.test(prompt)) result.preserve_public_meetings = true
  const max = prompt.match(/(?:至多|最多搬迁|最多移动|最多|不超过|max(?:imum)?(?: of)?|at most)\s*(\d+)/i)
  if (max) result.max_moves = Number(max[1])
  for (const segment of prompt.split(/[，。;；\n]/)) {
    if (/保留|保护|锁定|keep|protect|preserve/i.test(segment)) {
      const words = new Set(segment.toLowerCase().match(/[a-z0-9_-]+/g))
      result.protected_room_ids.push(...rooms.filter((r) => words.has(r.room_code.toLowerCase())).map((r) => r.id))
    }
    const floors = segment.match(/(?:floor ids?|楼层编号)\s*[:：]?\s*(\d+(?:\s*[/ ]\s*\d+)*)/i)
    if (floors) result.floor_ids.push(...(floors[1].match(/\d+/g) ?? []).map(Number))
  }
  return result
}

export function solveOffline(rooms: Room[], departments: Department[], options: PlanningConstraints): PlanResult {
  const before = computeDemoQuotas(rooms, departments)
  if (!before.over_quota_department_count) return { status: 'optimal', before, after: before, moves: [] }
  const ordered = rooms.slice().sort((a, b) => a.id - b.id)
  const capacity = new Map(before.items.map((d) => [d.department_id, Math.round(d.standard_quota_sqm * 100)]))
  const targets = [...capacity.keys()].sort((a, b) => a - b)
  const area = (room: Room) => Math.round(room.usable_area_sqm * 100)
  const active = ordered.filter((r) => r.department_id !== null && capacity.has(r.department_id) && quotaStatuses.has(r.status))
  const movable = ordered.filter((room) => {
    const eligibleFloor = !options.floor_ids.length || options.floor_ids.includes(room.floor_id)
    return eligibleFloor && !options.protected_room_ids.includes(room.id) &&
      room.department_id !== null && capacity.has(room.department_id) && quotaStatuses.has(room.status) && room.status !== 'maintenance'
  })
  const candidates = [
    ...movable.filter((room) => {
      const department = before.items.find((item) => item.department_id === room.department_id)
      return Boolean(department && department.occupied_usable_area_sqm > department.standard_quota_sqm)
    }),
    ...movable.filter((room) => {
      const department = before.items.find((item) => item.department_id === room.department_id)
      return Boolean(department && department.occupied_usable_area_sqm <= department.standard_quota_sqm)
    }),
  ]
  const fixed = active.filter((r) => !candidates.includes(r))
  const floorKey = (dept: number, room: Room) => `${dept}:${room.floor_id}`
  const floorCounts = new Map<string, number>()
  for (const room of active) {
    const dept = room.department_id!
    capacity.set(dept, capacity.get(dept)! - area(room))
    const key = floorKey(dept, room)
    floorCounts.set(key, (floorCounts.get(key) ?? 0) + 1)
  }
  const infeasible: PlanResult = { status: 'infeasible', before, after: null, moves: [] }
  const fixedArea = new Map<number, number>()
  for (const room of fixed) fixedArea.set(room.department_id!, (fixedArea.get(room.department_id!) ?? 0) + area(room))
  if (before.items.some((d) => (fixedArea.get(d.department_id) ?? 0) > Math.round(d.standard_quota_sqm * 100))) return infeasible

  let best: AllocationMove[] | null = null
  let bestFloors = Infinity
  let visited = 0
  const moves: AllocationMove[] = []
  const choices = options.allow_release ? [...targets, null] : targets
  const overages = before.items.map((d) => Math.max(0, Math.round(
    (d.occupied_usable_area_sqm - d.standard_quota_sqm) * 100)))
  const minimumMoves = Math.max(0, ...overages.map((overage) =>
    Math.ceil(overage / Math.max(1, ...candidates.map(area)))))
  const remainingArea = Array.from({ length: candidates.length + 1 }, () => new Map<number, number>())
  for (let index = candidates.length - 1; index >= 0; index--) {
    remainingArea[index] = new Map(remainingArea[index + 1])
    const room = candidates[index]
    if (room.department_id !== null) {
      remainingArea[index].set(room.department_id,
        (remainingArea[index].get(room.department_id) ?? 0) + area(room))
    }
  }
  const moveLimit = options.max_moves ?? candidates.length

  function search(first: number) {
    if (++visited > 500_000) throw new Error('图纸规模超出浏览器求解上限，请缩小规划楼层范围。')
    if (moves.length > (best?.length ?? moveLimit)) return
    if ([...capacity.values()].every((value) => value >= 0)) {
      const floors = options.cluster_by_floor ? [...floorCounts.values()].filter((count) => count > 0).length : 0
      if (!best || moves.length < best.length || (moves.length === best.length && floors < bestFloors)) {
        best = [...moves]
        bestFloors = floors
      }
      return
    }
    if (moves.length === (best?.length ?? moveLimit) || first === candidates.length) return

    const room = candidates[first]
    const from = room.department_id
    if (from !== null && capacity.get(from)! >= 0) { search(first + 1); return }
    const fromFloor = from === null ? '' : floorKey(from, room)
    for (const to of choices) {
      if (from === to) continue
      const toFloor = to === null ? '' : floorKey(to, room)
      if (from !== null) {
        capacity.set(from, capacity.get(from)! + area(room))
        floorCounts.set(fromFloor, floorCounts.get(fromFloor)! - 1)
      }
      if (to !== null) {
        capacity.set(to, capacity.get(to)! - area(room))
        floorCounts.set(toFloor, (floorCounts.get(toFloor) ?? 0) + 1)
      }
      const moved = room.department_id !== to
      if (moved) moves.push({ room_id: room.id, room_version: room.version, room_code: room.room_code,
        floor_id: room.floor_id, from_department_id: room.department_id, to_department_id: to,
        usable_area_sqm: room.usable_area_sqm })
      const remaining = new Map<number, number>()
      for (const dept of targets) remaining.set(dept, 0)
      for (let i = first + 1; i < candidates.length; i++) {
        const candidate = candidates[i]
        if (candidate.department_id !== null) remaining.set(candidate.department_id,
          (remaining.get(candidate.department_id) ?? 0) + area(candidate))
      }
      const feasible = targets.every((dept) => capacity.get(dept)! >= 0 ||
        capacity.get(dept)! + (remaining.get(dept) ?? 0) >= 0)
      if (feasible && (best === null || moves.length + minimumMoves <= best.length)) search(first + 1)
      if (moved) moves.pop()
      if (from !== null) {
        capacity.set(from, capacity.get(from)! - area(room))
        floorCounts.set(fromFloor, floorCounts.get(fromFloor)! + 1)
      }
      if (to !== null) {
        capacity.set(to, capacity.get(to)! + area(room))
        floorCounts.set(toFloor, floorCounts.get(toFloor)! - 1)
      }
    }
  }
  search(0)
  const chosen = best as AllocationMove[] | null
  if (chosen === null) return infeasible
  const next = rooms.map((room): Room => {
    const move = chosen.find((m) => m.room_id === room.id)
    return move ? { ...room, department_id: move.to_department_id, status: move.to_department_id === null ? 'vacant' : 'occupied' } : room
  })
  return { status: 'optimal', before, after: computeDemoQuotas(next, departments), moves: chosen }
}

export function validateOfflineTransition(order: WorkflowOrder, action: string, role: Role, expected: number) {
  if (role === 'auditor' || (role === 'requester' && action !== 'submit')) throw new Error('当前角色无权执行此操作')
  if (order.version !== expected) throw new Error('工单版本已变更')
  const required: Record<string, WorkflowOrder['status']> = {
    submit: 'draft', approve: 'submitted', reject: 'submitted', execute: 'approved',
  }
  if (order.status !== required[action]) throw new Error('当前工单状态不支持此操作')
}
