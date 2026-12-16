export type Position = [number, number, ...number[]]

export type AssetGeometry =
  | { type: 'Point'; coordinates: Position }
  | { type: 'MultiPoint'; coordinates: Position[] }
  | { type: 'Polygon'; coordinates: Position[][] }
  | { type: 'MultiPolygon'; coordinates: Position[][][] }

export interface AssetFeature {
  type: 'Feature'
  id?: string | number
  properties?: Record<string, unknown> | null
  geometry?: unknown
  [key: string]: unknown
}

export interface AssetFeatureCollection {
  type: 'FeatureCollection'
  features: AssetFeature[]
  [key: string]: unknown
}

export interface Bounds {
  west: number
  south: number
  east: number
  north: number
}

const EMPTY_BOUNDS: Bounds = { west: -1, south: -1, east: 1, north: 1 }
const CRS84_NAMES = new Set([
  'OGC:CRS84',
  'urn:ogc:def:crs:OGC:1.3:CRS84',
  'urn:ogc:def:crs:OGC::CRS84',
  'http://www.opengis.net/def/crs/OGC/1.3/CRS84',
  'https://www.opengis.net/def/crs/OGC/1.3/CRS84',
])

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function parseAssetCollection(value: unknown): AssetFeatureCollection {
  if (!isRecord(value) || value.type !== 'FeatureCollection' || !Array.isArray(value.features)) {
    throw new Error('请导入包含 features 数组的 GeoJSON FeatureCollection。')
  }
  value.features.forEach((feature: unknown, index: number) => {
    if (!isRecord(feature) || feature.type !== 'Feature') {
      throw new Error(`第 ${index + 1} 条记录不是 GeoJSON Feature。`)
    }
    if (feature.properties !== undefined && feature.properties !== null && !isRecord(feature.properties)) {
      throw new Error(`第 ${index + 1} 条记录的 properties 必须是对象或 null。`)
    }
    if (feature.id !== undefined && typeof feature.id !== 'string' &&
        !(typeof feature.id === 'number' && Number.isFinite(feature.id))) {
      throw new Error(`第 ${index + 1} 条记录的 id 必须是字符串或有限数值。`)
    }
  })
  // 几何与坐标系问题由空间元数据报告；保留原对象及所有自定义字段。
  return value as unknown as AssetFeatureCollection
}

function crsReason(value: Record<string, unknown>): string | null {
  if (value.crs === undefined) return null
  const crs = value.crs
  if (isRecord(crs) && crs.type === 'name' && isRecord(crs.properties) &&
      typeof crs.properties.name === 'string' && CRS84_NAMES.has(crs.properties.name)) return null
  return '坐标系无法确认：仅支持 RFC 7946 默认坐标或明确声明的 OGC CRS84（经度、纬度）。'
}

function positionReason(value: unknown): string | null {
  if (!Array.isArray(value) || value.length < 2 ||
      !value.every((coordinate) => typeof coordinate === 'number' && Number.isFinite(coordinate))) {
    return '坐标必须包含至少两个有限数值，附加维度也必须是有限数值。'
  }
  if (value[0] < -180 || value[0] > 180 || value[1] < -90 || value[1] > 90) {
    return '坐标超出 CRS84 经度 [-180, 180]、纬度 [-90, 90] 范围。'
  }
  return null
}

function ringReason(value: unknown): string | null {
  if (!Array.isArray(value) || value.length < 4) return '多边形环至少需要四个坐标，且首尾闭合。'
  for (const point of value) {
    const reason = positionReason(point)
    if (reason) return reason
  }
  const ring = value as Position[]
  const first = ring[0]
  const last = ring[ring.length - 1]
  if (first.length !== last.length || first.some((coordinate, index) => coordinate !== last[index])) {
    return '多边形环未闭合。'
  }
  const edgeCount = ring.length - 1
  for (let index = 0; index < edgeCount; index += 1) {
    const start = ring[index]
    const end = ring[index + 1]
    if (Math.abs(start[0] - end[0]) > 180) {
      return '多边形跨反子午线且未切割；请先按 RFC 7946 在反子午线切割几何。'
    }
    if (start[0] === end[0] && start[1] === end[1]) return '多边形环包含零长度边，无法确定有效面积。'
    const next = ring[(index + 2) % edgeCount]
    if (orientation(start, end, next) === 0 &&
        (end[0] - start[0]) * (next[0] - end[0]) +
        (end[1] - start[1]) * (next[1] - end[1]) < 0) {
      return '多边形环存在折返重叠，无法可靠判断空间范围。'
    }
    for (let other = index + 2; other < edgeCount; other += 1) {
      if (index === 0 && other === edgeCount - 1) continue
      if (segmentsIntersect(start, end, ring[other], ring[other + 1])) {
        return '多边形环存在自相交，无法可靠判断空间范围。'
      }
    }
  }
  const area = ring.slice(1, -1).reduce((sum, point, index) => sum + cross(first, point, ring[index + 2]), 0)
  return area === 0 ? '多边形环退化，无法确定有效面积。' : null
}

function ringsIntersect(first: Position[], second: Position[]): boolean {
  return first.slice(0, -1).some((start, index) =>
    second.slice(0, -1).some((other, otherIndex) =>
      segmentsIntersect(start, first[index + 1], other, second[otherIndex + 1])))
}

function polygonReason(value: unknown): string | null {
  if (!Array.isArray(value) || value.length === 0) return '多边形没有外环，无法确定空间范围。'
  for (const ring of value) {
    const reason = ringReason(ring)
    if (reason) return reason
  }
  const rings = value as Position[][]
  const outer = rings[0]
  for (let index = 1; index < rings.length; index += 1) {
    const hole = rings[index]
    if (pointInRing(hole[0], outer) !== 1 || ringsIntersect(outer, hole)) {
      return '多边形洞未严格位于外环内部，无法可靠判断空间范围。'
    }
    for (let other = 1; other < index; other += 1) {
      if (ringsIntersect(hole, rings[other]) || pointInRing(hole[0], rings[other]) !== -1 ||
          pointInRing(rings[other][0], hole) !== -1) {
        return '多边形洞相交或嵌套，无法可靠判断空间范围。'
      }
    }
  }
  return null
}

function geometryReason(value: unknown): string | null {
  if (value === undefined) return '缺少几何信息，无法确定空间范围。'
  if (value === null) return '几何为空，无法确定空间范围。'
  if (!isRecord(value)) return '几何必须是 GeoJSON 几何对象。'
  const reason = crsReason(value)
  if (reason) return reason
  switch (value.type) {
    case 'Point':
      return positionReason(value.coordinates)
    case 'MultiPoint':
      if (!Array.isArray(value.coordinates) || value.coordinates.length === 0) {
        return '多点几何没有有效坐标，无法确定空间范围。'
      }
      return value.coordinates.map(positionReason).find((issue) => issue !== null) ?? null
    case 'Polygon':
      return polygonReason(value.coordinates)
    case 'MultiPolygon':
      if (!Array.isArray(value.coordinates) || value.coordinates.length === 0) {
        return '多面几何没有有效多边形，无法确定空间范围。'
      }
      return value.coordinates.map(polygonReason).find((issue) => issue !== null) ?? null
    default:
      return typeof value.type === 'string'
        ? `暂不支持此几何类型：${value.type}。`
        : '几何缺少有效的类型。'
  }
}

function coordinatesFor(geometry: AssetGeometry): Position[] {
  switch (geometry.type) {
    case 'Point':
      return [geometry.coordinates]
    case 'MultiPoint':
      return geometry.coordinates
    case 'Polygon':
      return geometry.coordinates.flat()
    case 'MultiPolygon':
      return geometry.coordinates.flat(2)
  }
}

function coordinateBounds(coordinates: Position[]): Bounds {
  return coordinates.reduce<Bounds>(
    (bounds, [longitude, latitude]) => ({
      west: Math.min(bounds.west, longitude),
      south: Math.min(bounds.south, latitude),
      east: Math.max(bounds.east, longitude),
      north: Math.max(bounds.north, latitude),
    }),
    {
      west: Number.POSITIVE_INFINITY,
      south: Number.POSITIVE_INFINITY,
      east: Number.NEGATIVE_INFINITY,
      north: Number.NEGATIVE_INFINITY,
    },
  )
}

export function getFeatureSpatialMetadata(
  feature: AssetFeature,
  collection?: AssetFeatureCollection,
): { bounds: Bounds | null; reason: string | null } {
  const reason = (collection ? crsReason(collection) : null) ?? crsReason(feature) ?? geometryReason(feature.geometry)
  if (reason) return { bounds: null, reason }
  return { bounds: coordinateBounds(coordinatesFor(feature.geometry as AssetGeometry)), reason: null }
}

export function getFeatureBounds(feature: AssetFeature, collection?: AssetFeatureCollection): Bounds | null {
  return getFeatureSpatialMetadata(feature, collection).bounds
}

export function getCollectionBounds(collection: AssetFeatureCollection): Bounds {
  const knownBounds = collection.features
    .map((feature) => getFeatureBounds(feature, collection))
    .filter((bounds): bounds is Bounds => bounds !== null)
  return knownBounds.reduce<Bounds | null>((bounds, featureBounds) => bounds ? ({
    west: Math.min(bounds.west, featureBounds.west),
    south: Math.min(bounds.south, featureBounds.south),
    east: Math.max(bounds.east, featureBounds.east),
    north: Math.max(bounds.north, featureBounds.north),
  }) : featureBounds, null) ?? { ...EMPTY_BOUNDS }
}

export function featureGeometryType(feature: AssetFeature): string {
  return isRecord(feature.geometry) && typeof feature.geometry.type === 'string' ? feature.geometry.type : '未知'
}

function pointInBounds([x, y]: Position, bounds: Bounds): boolean {
  return x >= bounds.west && x <= bounds.east && y >= bounds.south && y <= bounds.north
}

function cross(a: Position, b: Position, c: Position): number {
  return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
}

function orientation(a: Position, b: Position, c: Position): -1 | 0 | 1 {
  const value = cross(a, b, c)
  const tolerance = Number.EPSILON * 8 * (
    Math.abs((b[0] - a[0]) * (c[1] - a[1])) + Math.abs((b[1] - a[1]) * (c[0] - a[0]))
  )
  return value > tolerance ? 1 : value < -tolerance ? -1 : 0
}

function pointOnSegment(point: Position, start: Position, end: Position): boolean {
  return orientation(start, end, point) === 0 &&
    point[0] >= Math.min(start[0], end[0]) &&
    point[0] <= Math.max(start[0], end[0]) &&
    point[1] >= Math.min(start[1], end[1]) &&
    point[1] <= Math.max(start[1], end[1])
}

function segmentsIntersect(a: Position, b: Position, c: Position, d: Position): boolean {
  const abC = orientation(a, b, c)
  const abD = orientation(a, b, d)
  const cdA = orientation(c, d, a)
  const cdB = orientation(c, d, b)

  if (abC * abD < 0 && cdA * cdB < 0) return true
  return (abC === 0 && pointOnSegment(c, a, b)) ||
    (abD === 0 && pointOnSegment(d, a, b)) ||
    (cdA === 0 && pointOnSegment(a, c, d)) ||
    (cdB === 0 && pointOnSegment(b, c, d))
}

function pointInRing(point: Position, ring: Position[]): -1 | 0 | 1 {
  let inside = false
  for (let index = 0, previous = ring.length - 1; index < ring.length; previous = index++) {
    const currentPoint = ring[index]
    const previousPoint = ring[previous]
    if (pointOnSegment(point, previousPoint, currentPoint)) return 0
    const crossesRay = (currentPoint[1] > point[1]) !== (previousPoint[1] > point[1]) &&
      point[0] < ((previousPoint[0] - currentPoint[0]) * (point[1] - currentPoint[1])) /
        (previousPoint[1] - currentPoint[1]) + currentPoint[0]
    if (crossesRay) inside = !inside
  }
  return inside ? 1 : -1
}

function pointInPolygon(point: Position, rings: Position[][]): boolean {
  if (!rings.length || pointInRing(point, rings[0]) === -1) return false
  return !rings.slice(1).some((hole) => pointInRing(point, hole) === 1)
}

function ringIntersectsBounds(ring: Position[], bounds: Bounds): boolean {
  const rectangle: Position[] = [
    [bounds.west, bounds.south],
    [bounds.east, bounds.south],
    [bounds.east, bounds.north],
    [bounds.west, bounds.north],
  ]
  for (let index = 0; index < ring.length; index += 1) {
    const start = ring[index]
    const end = ring[(index + 1) % ring.length]
    for (let side = 0; side < rectangle.length; side += 1) {
      if (segmentsIntersect(start, end, rectangle[side], rectangle[(side + 1) % rectangle.length])) return true
    }
  }
  return false
}

function polygonIntersectsBounds(rings: Position[][], bounds: Bounds): boolean {
  const outerRing = rings[0]
  if (!outerRing?.length) return false
  if (outerRing.some((point) => pointInBounds(point, bounds))) return true

  const rectangleCorners: Position[] = [
    [bounds.west, bounds.south],
    [bounds.east, bounds.south],
    [bounds.east, bounds.north],
    [bounds.west, bounds.north],
  ]
  if (rectangleCorners.some((corner) => pointInPolygon(corner, rings))) return true
  return rings.some((ring) => ringIntersectsBounds(ring, bounds))
}

function polygonBoundsOverlap(rings: Position[][], bounds: Bounds): boolean {
  const polygonBounds = coordinateBounds(rings[0])
  return polygonBounds.west <= bounds.east && polygonBounds.east >= bounds.west &&
    polygonBounds.south <= bounds.north && polygonBounds.north >= bounds.south
}

function polygonMayIntersectBounds(rings: Position[][], bounds: Bounds): boolean {
  return polygonBoundsOverlap(rings, bounds) && polygonIntersectsBounds(rings, bounds)
}

function validQueryBounds(bounds: Bounds): boolean {
  return [bounds.west, bounds.south, bounds.east, bounds.north].every(Number.isFinite) &&
    bounds.west >= -180 && bounds.east <= 180 && bounds.south >= -90 && bounds.north <= 90 &&
    bounds.west < bounds.east && bounds.south < bounds.north
}

export function featureBoundsMatch(
  feature: AssetFeature,
  bounds: Bounds,
  collection?: AssetFeatureCollection,
): 'match' | 'outside' | 'unknown' {
  if (!validQueryBounds(bounds) || getFeatureSpatialMetadata(feature, collection).bounds === null) return 'unknown'
  const geometry = feature.geometry as AssetGeometry
  let intersects: boolean
  switch (geometry.type) {
    case 'Point':
      intersects = pointInBounds(geometry.coordinates, bounds)
      break
    case 'MultiPoint':
      intersects = geometry.coordinates.some((point) => pointInBounds(point, bounds))
      break
    case 'Polygon':
      intersects = polygonMayIntersectBounds(geometry.coordinates, bounds)
      break
    case 'MultiPolygon':
      intersects = geometry.coordinates.some((polygon) => polygonMayIntersectBounds(polygon, bounds))
      break
  }
  return intersects ? 'match' : 'outside'
}

export function featureIntersectsBounds(
  feature: AssetFeature,
  bounds: Bounds,
  collection?: AssetFeatureCollection,
): boolean | null {
  const result = featureBoundsMatch(feature, bounds, collection)
  return result === 'unknown' ? null : result === 'match'
}

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? '' : String(value)
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

function propertyText(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
    ? String(value)
    : ''
}

export function toCompactAssetCsv(features: AssetFeature[]): string {
  const rows = [
    ['asset_id', 'name', 'category', 'geometry'],
    ...features.map((feature) => {
      const properties = isRecord(feature.properties) ? feature.properties : {}
      return [
        propertyText(feature.id ?? properties.asset_id ?? properties.id),
        propertyText(properties.name ?? properties.title),
        propertyText(properties.category ?? properties.type),
        featureGeometryType(feature),
      ]
    }),
  ]
  return `\ufeff${rows.map((row) => row.map(csvCell).join(',')).join('\r\n')}`
}
