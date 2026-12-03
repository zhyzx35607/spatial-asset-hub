export type Position = [number, number, ...number[]]

export type AssetGeometry =
  | { type: 'Point'; coordinates: Position }
  | { type: 'MultiPoint'; coordinates: Position[] }
  | { type: 'Polygon'; coordinates: Position[][] }
  | { type: 'MultiPolygon'; coordinates: Position[][][] }

export interface AssetFeature {
  type: 'Feature'
  id?: string | number
  properties: Record<string, unknown> | null
  geometry: AssetGeometry
}

export interface AssetFeatureCollection {
  type: 'FeatureCollection'
  features: AssetFeature[]
}

export interface Bounds {
  west: number
  south: number
  east: number
  north: number
}

const EMPTY_BOUNDS: Bounds = { west: -1, south: -1, east: 1, north: 1 }
const EPSILON = 1e-10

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

export function getFeatureBounds(feature: AssetFeature): Bounds {
  const coordinates = coordinatesFor(feature.geometry)
  if (coordinates.length === 0) throw new Error('Feature geometry has no coordinates')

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

export function getCollectionBounds(collection: AssetFeatureCollection): Bounds {
  if (collection.features.length === 0) return { ...EMPTY_BOUNDS }
  return collection.features.map(getFeatureBounds).reduce((bounds, featureBounds) => ({
    west: Math.min(bounds.west, featureBounds.west),
    south: Math.min(bounds.south, featureBounds.south),
    east: Math.max(bounds.east, featureBounds.east),
    north: Math.max(bounds.north, featureBounds.north),
  }))
}

export function featureGeometryType(feature: AssetFeature): string {
  return feature.geometry.type
}

function pointInBounds([x, y]: Position, bounds: Bounds): boolean {
  return x >= bounds.west && x <= bounds.east && y >= bounds.south && y <= bounds.north
}

function cross(a: Position, b: Position, c: Position): number {
  return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
}

function pointOnSegment(point: Position, start: Position, end: Position): boolean {
  return Math.abs(cross(start, end, point)) <= EPSILON &&
    point[0] >= Math.min(start[0], end[0]) - EPSILON &&
    point[0] <= Math.max(start[0], end[0]) + EPSILON &&
    point[1] >= Math.min(start[1], end[1]) - EPSILON &&
    point[1] <= Math.max(start[1], end[1]) + EPSILON
}

function segmentsIntersect(a: Position, b: Position, c: Position, d: Position): boolean {
  const abC = cross(a, b, c)
  const abD = cross(a, b, d)
  const cdA = cross(c, d, a)
  const cdB = cross(c, d, b)

  if (((abC > EPSILON && abD < -EPSILON) || (abC < -EPSILON && abD > EPSILON)) &&
      ((cdA > EPSILON && cdB < -EPSILON) || (cdA < -EPSILON && cdB > EPSILON))) return true
  return (Math.abs(abC) <= EPSILON && pointOnSegment(c, a, b)) ||
    (Math.abs(abD) <= EPSILON && pointOnSegment(d, a, b)) ||
    (Math.abs(cdA) <= EPSILON && pointOnSegment(a, c, d)) ||
    (Math.abs(cdB) <= EPSILON && pointOnSegment(b, c, d))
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
  const positions = rings.flat()
  if (!positions.length) return false
  const polygonBounds = positions.reduce<Bounds>(
    (result, [longitude, latitude]) => ({
      west: Math.min(result.west, longitude),
      south: Math.min(result.south, latitude),
      east: Math.max(result.east, longitude),
      north: Math.max(result.north, latitude),
    }),
    {
      west: Number.POSITIVE_INFINITY,
      south: Number.POSITIVE_INFINITY,
      east: Number.NEGATIVE_INFINITY,
      north: Number.NEGATIVE_INFINITY,
    },
  )
  return polygonBounds.west <= bounds.east && polygonBounds.east >= bounds.west &&
    polygonBounds.south <= bounds.north && polygonBounds.north >= bounds.south
}

function polygonMayIntersectBounds(rings: Position[][], bounds: Bounds): boolean {
  return polygonBoundsOverlap(rings, bounds) && polygonIntersectsBounds(rings, bounds)
}

export function featureIntersectsBounds(feature: AssetFeature, bounds: Bounds): boolean {
  switch (feature.geometry.type) {
    case 'Point':
      return pointInBounds(feature.geometry.coordinates, bounds)
    case 'MultiPoint':
      return feature.geometry.coordinates.some((point) => pointInBounds(point, bounds))
    case 'Polygon':
      return polygonMayIntersectBounds(feature.geometry.coordinates, bounds)
    case 'MultiPolygon':
      return feature.geometry.coordinates.some((polygon) => polygonMayIntersectBounds(polygon, bounds))
  }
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
      const properties = feature.properties ?? {}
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
