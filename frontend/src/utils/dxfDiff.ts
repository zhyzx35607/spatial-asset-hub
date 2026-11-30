import polygonClipping from 'polygon-clipping'
import type { DxfParseResult } from '../types/spatial'
import { parseDxfClientFallback, shoelaceArea2D } from './dxfClientFallback'

export interface DrawingDiff {
  view_box: string
  changes: { kind: string; old_rooms: string[]; new_rooms: string[]; delta_sqm: number }[]
  layers: { label: string; version: string; points: string; color: string }[]
}

export function compareDrawings(oldText: string, newText: string): DrawingDiff {
  function rooms(text: string): DxfParseResult['rooms'] {
    try {
      return parseDxfClientFallback(text).rooms
    } catch (error) {
      if ((error as Error).message.startsWith('未在 DXF')) return []
      throw error
    }
  }
  const versions = [rooms(oldText), rooms(newText)]
  const nodes = versions.flatMap((items, side) => items.map((room) => ({
    room, side, polygon: room.vertices.map(({ x, y }): [number, number] => [x, y]),
    neighbors: new Set<number>(),
  })))
  const points = nodes.flatMap((node) => node.polygon)
  const minX = points.length ? Math.min(...points.map(([x]) => x)) : 0
  const maxY = points.length ? Math.max(...points.map(([, y]) => y)) : 0
  const width = Math.max(0, ...points.map(([x]) => x - minX))
  const height = Math.max(0, ...points.map(([, y]) => maxY - y))
  const pad = Math.max(width, height, 1) * 0.04
  const result: DrawingDiff = { view_box: `0 0 ${width + 2 * pad} ${height + 2 * pad}`, changes: [], layers: [] }
  const areas = nodes.map(({ polygon }) => shoelaceArea2D(polygon))
  const ious = new Map<string, number>()
  for (let i = 0; i < versions[0].length; i++) {
    for (let j = versions[0].length; j < nodes.length; j++) {
      const overlap = polygonClipping.intersection([nodes[i].polygon], [nodes[j].polygon])
        .reduce((sum, [outer, ...holes]) =>
          sum + shoelaceArea2D(outer) - holes.reduce((total, hole) => total + shoelaceArea2D(hole), 0), 0)
      const iou = overlap / (areas[i] + areas[j] - overlap)
      if (iou >= 0.3 || overlap >= Math.min(areas[i], areas[j]) * 0.6) {
        ious.set(`${i}:${j}`, iou)
        nodes[i].neighbors.add(j)
        nodes[j].neighbors.add(i)
      }
    }
  }
  const visited = new Set<number>()
  for (let i = 0; i < nodes.length; i++) {
    if (visited.has(i)) continue
    const component = [i]
    visited.add(i)
    for (const index of component) {
      for (const neighbor of nodes[index].neighbors) {
        if (visited.has(neighbor)) continue
        visited.add(neighbor)
        component.push(neighbor)
      }
    }
    const previous = component.filter((index) => nodes[index].side === 0)
    const next = component.filter((index) => nodes[index].side === 1)
    const area = (indices: number[]) => indices.reduce((sum, index) => sum + areas[index], 0)
    const labels = (indices: number[]) => indices.map((index) => nodes[index].room.room_code)
    const delta = area(next) - area(previous)
    let kind = ''
    if (!previous.length) kind = 'added'
    else if (!next.length) kind = 'removed'
    else if (previous.length > 1 && next.length > 1) kind = 'redesigned'
    else if (previous.length > 1) kind = 'merged'
    else if (next.length > 1) kind = 'split'
    else if (Math.abs(delta) > 1e-4) kind = 'area_changed'
    else if ((ious.get(`${previous[0]}:${next[0]}`) ?? 0) < 0.99999) kind = 'geometry_changed'
    else if (labels(previous)[0] !== labels(next)[0] ||
      nodes[previous[0]].room.room_name !== nodes[next[0]].room.room_name) kind = 'label_changed'
    if (!kind) continue
    const color = { added: '#198754', removed: '#c73539', label_changed: '#6564ac' }[kind] ?? '#d89614'
    result.changes.push({ kind, old_rooms: labels(previous), new_rooms: labels(next), delta_sqm: Number(delta.toFixed(6)) })
    for (const index of component) {
      const { room, polygon, side } = nodes[index]
      result.layers.push({ label: room.room_code, version: side ? 'new' : 'old', color,
        points: polygon.map(([x, y]) => `${x - minX + pad},${maxY - y + pad}`).join(' ') })
    }
  }
  return result
}
