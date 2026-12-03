import { describe, expect, it } from 'vitest'
import demoAssetsText from '../src/data/demo-assets.geojson?raw'
import {
  featureIntersectsBounds,
  getCollectionBounds,
  getFeatureBounds,
  toCompactAssetCsv,
} from '../src/utils/assetGeoJson'
import type { AssetFeature, AssetFeatureCollection, Bounds } from '../src/utils/assetGeoJson'

const rectangle: Bounds = { west: 0, south: 0, east: 10, north: 10 }
const demoAssets = JSON.parse(demoAssetsText) as AssetFeatureCollection

function polygon(id: string, rings: number[][][]): AssetFeature {
  return {
    type: 'Feature',
    id,
    properties: {},
    geometry: { type: 'Polygon', coordinates: rings as [number, number][][] },
  }
}

describe('GeoJSON shortlist spatial selection', () => {
  it('finds bounds and selects point, multipoint, and polygon records in a rectangle', () => {
    const point: AssetFeature = {
      type: 'Feature',
      properties: {},
      geometry: { type: 'Point', coordinates: [3, 4] },
    }
    const multipoint: AssetFeature = {
      type: 'Feature',
      properties: {},
      geometry: { type: 'MultiPoint', coordinates: [[-2, -2], [10, 8]] },
    }
    const crossingPolygon = polygon('crossing', [[[-2, 4], [12, 4], [12, 6], [-2, 6], [-2, 4]]])

    expect(getFeatureBounds(point)).toEqual({ west: 3, south: 4, east: 3, north: 4 })
    expect(featureIntersectsBounds(point, rectangle)).toBe(true)
    expect(featureIntersectsBounds(multipoint, rectangle)).toBe(true)
    expect(featureIntersectsBounds(crossingPolygon, rectangle)).toBe(true)
    expect(getCollectionBounds(demoAssets).west).toBe(-122.42)
  })

  it('handles contained rectangles and excludes a rectangle wholly inside a polygon hole', () => {
    const shell = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    const hole = [[3, 3], [7, 3], [7, 7], [3, 7], [3, 3]]
    const feature = polygon('parcel', [shell, hole])

    expect(featureIntersectsBounds(feature, { west: 1, south: 1, east: 2, north: 2 })).toBe(true)
    expect(featureIntersectsBounds(feature, { west: 4, south: 4, east: 6, north: 6 })).toBe(false)
    expect(featureIntersectsBounds(feature, { west: 2, south: 4, east: 4, north: 6 })).toBe(true)
  })

  it('exports a compact CSV index with stable ids and RFC 4180 escaping', () => {
    const feature: AssetFeature = {
      type: 'Feature',
      id: 'AS-4',
      properties: { name: 'Park, "North"', category: 'Open Space' },
      geometry: { type: 'Point', coordinates: [1, 2] },
    }
    const csv = toCompactAssetCsv([feature])

    expect(csv).toBe('\ufeffasset_id,name,category,geometry\r\nAS-4,"Park, ""North""",Open Space,Point')
  })
})
