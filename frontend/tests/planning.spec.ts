import { describe, expect, it } from 'vitest'
import { DEMO_DEPARTMENTS, DEMO_ROOMS } from '../src/data/demoFallback'
import { parsePlanningPrompt, solveOffline, validateOfflineTransition } from '../src/utils/offlinePlanning'
import { compareDrawings } from '../src/utils/dxfDiff'

describe('offline planning and drawing comparison', () => {
  const constraints = {
    protected_room_ids: [], preserve_public_meetings: true, cluster_by_floor: true,
    allow_release: true, max_moves: null, floor_ids: [],
  }

  it('parses protection, move limits, and floor scope', () => {
    const options = parsePlanningPrompt('保留 A101，最多搬迁 2 间，只选 floor ids: 3', DEMO_ROOMS, constraints)
    expect(options.max_moves).toBe(2)
    expect(options.protected_room_ids).toContain(DEMO_ROOMS.find((room) => room.room_code === 'A101')?.id)
    expect(options.floor_ids).toEqual([3])
  })

  it('finds a reproducible feasible quota plan', () => {
    const first = solveOffline(DEMO_ROOMS, DEMO_DEPARTMENTS, constraints)
    const second = solveOffline(DEMO_ROOMS, DEMO_DEPARTMENTS, constraints)
    expect(first).toEqual(second)
    if (first.status === 'optimal') expect(first.after?.over_quota_department_count).toBe(0)
  })

  it('rejects stale and unauthorized offline transitions', () => {
    const order = { status: 'draft', version: 3 } as const
    expect(() => validateOfflineTransition(order as never, 'submit', 'admin', 2)).toThrow()
    expect(() => validateOfflineTransition(order as never, 'submit', 'auditor', 3)).toThrow()
    expect(() => validateOfflineTransition(order as never, 'approve', 'manager', 3)).toThrow()
  })

  it('shows renamed rooms in the revision overlay', () => {
    const drawing = (code: string) => `0\nSECTION\n2\nENTITIES\n0\nLWPOLYLINE\n8\nROOM\n70\n1\n10\n0\n20\n0\n10\n10\n20\n0\n10\n10\n20\n10\n10\n0\n20\n10\n0\nTEXT\n8\nLABEL\n10\n2\n20\n2\n1\n${code}\n0\nENDSEC\n0\nEOF`
    const diff = compareDrawings(drawing('OLD'), drawing('NEW'))
    expect(diff.changes[0].kind).toBe('label_changed')
    expect(diff.layers).toHaveLength(2)
  })
})

const defaults = {
  protected_room_ids: [], preserve_public_meetings: true, cluster_by_floor: true,
  allow_release: true, max_moves: null, floor_ids: [],
}
it.each([
  ['do not release', 'allow_release', false],
  ['不允许腾退', 'allow_release', false],
  ['no clustering', 'cluster_by_floor', false],
  ['最多移动 0 间', 'max_moves', 0],
  ['at most 4', 'max_moves', 4],
  ['楼层编号 3/5', 'floor_ids', [3, 5]],
  ['preserve public meeting rooms', 'preserve_public_meetings', true],
] as const)('compiles %s', (prompt, key, expected) => {
  expect(parsePlanningPrompt(prompt, [], { ...defaults, preserve_public_meetings: false })[key]).toEqual(expected)
})

it.each([
  ['draft', 'submit', 'requester', 3, true],
  ['draft', 'submit', 'admin', 2, false],
  ['draft', 'submit', 'auditor', 3, false],
  ['draft', 'approve', 'manager', 3, false],
  ['submitted', 'approve', 'manager', 3, true],
  ['submitted', 'reject', 'admin', 3, true],
  ['submitted', 'approve', 'requester', 3, false],
  ['approved', 'execute', 'manager', 3, true],
  ['approved', 'execute', 'auditor', 3, false],
  ['executed', 'execute', 'admin', 3, false],
] as const)('checks %s → %s for %s (version %d)', (status, action, role, version, allowed) => {
  const transition = () => validateOfflineTransition({ status, version: 3 } as never, action, role, version)
  if (allowed) expect(transition).not.toThrow()
  else expect(transition).toThrow()
})

it('finds a deterministic plan within a strict move limit', () => {
  const result = solveOffline(DEMO_ROOMS, DEMO_DEPARTMENTS, { ...defaults, max_moves: 4 })
  expect(result.status).toBe('optimal')
  expect(result.moves.length).toBeLessThanOrEqual(4)
  expect(result.after?.over_quota_department_count).toBe(0)
})

