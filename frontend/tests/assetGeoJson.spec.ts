import { describe, expect, it } from 'vitest'
import demoAssetsText from '../src/data/demo-assets.geojson?raw'
import {
  featureBoundsMatch,
  featureGeometryType,
  featureIntersectsBounds,
  getCollectionBounds,
  getFeatureBounds,
  getFeatureSpatialMetadata,
  parseAssetCollection,
  toCompactAssetCsv,
} from '../src/utils/assetGeoJson'
import type { AssetFeature, AssetFeatureCollection, Bounds } from '../src/utils/assetGeoJson'

const rectangle: Bounds = { west: 0, south: 0, east: 10, north: 10 }
const demoAssets = parseAssetCollection(JSON.parse(demoAssetsText))

function feature(geometry: unknown, id = 'asset'): AssetFeature {
  return { type: 'Feature', id, properties: {}, geometry }
}

function namedCrs(name: string) {
  return { type: 'name', properties: { name } }
}

function polygon(id: string, rings: number[][][]): AssetFeature {
  return {
    type: 'Feature',
    id,
    properties: {},
    geometry: { type: 'Polygon', coordinates: rings as [number, number][][] },
  }
}

describe('GeoJSON 资产范围契约', () => {
  it('计算范围并精确匹配点、多点和穿过查询矩形的多边形', () => {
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

  it('识别包含关系、排除洞内矩形，并将洞边界接触视为相交', () => {
    const shell = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    const hole = [[3, 3], [7, 3], [7, 7], [3, 7], [3, 3]]
    const feature = polygon('parcel', [shell, hole])

    expect(featureIntersectsBounds(feature, { west: 1, south: 1, east: 2, north: 2 })).toBe(true)
    expect(featureIntersectsBounds(feature, { west: 4, south: 4, east: 6, north: 6 })).toBe(false)
    expect(featureIntersectsBounds(feature, { west: 2, south: 4, east: 4, north: 6 })).toBe(true)
    expect(featureBoundsMatch(feature, { west: 3, south: 4, east: 4, north: 6 })).toBe('match')
  })

  it('不把几何包围盒重叠直接当作命中，支持多面中的任一有效部分', () => {
    const triangle = polygon('triangle', [[[0, 0], [10, 0], [0, 10], [0, 0]]])
    expect(featureBoundsMatch(triangle, { west: 8, south: 8, east: 9, north: 9 })).toBe('outside')
    const multipart = feature({
      type: 'MultiPolygon',
      coordinates: [
        [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]],
        [[[8, 8], [10, 8], [10, 10], [8, 10], [8, 8]]],
      ],
    })
    expect(featureBoundsMatch(multipart, { west: 8, south: 8, east: 9, north: 9 })).toBe('match')
    expect(featureBoundsMatch(multipart, { west: 4, south: 4, east: 6, north: 6 })).toBe('outside')
    expect(featureBoundsMatch(multipart, { west: 2, south: 1, east: 3, north: 2 })).toBe('match')
  })

  it('保留原始 Feature 和自定义字段，将缺失、空值、不支持及损坏几何留作未知', () => {
    const missing: AssetFeature = { type: 'Feature', properties: null, source: '原始资产' }
    const records = [
      missing,
      feature(null, 'null'),
      feature({ type: 'LineString', coordinates: [[1, 1], [2, 2]] }, 'line'),
      feature({ type: 'Point', coordinates: [500000, 4500000] }, 'projected'),
      feature({ type: 'Point', coordinates: [3, 4] }, 'known'),
    ]
    const raw = { type: 'FeatureCollection', features: records, source: { name: '源数据' } }
    const original = JSON.stringify(raw)
    const collection = parseAssetCollection(raw)
    expect(collection).toBe(raw)
    records.forEach((record, index) => expect(collection.features[index]).toBe(record))
    for (const record of collection.features.slice(0, -1)) {
      const metadata = getFeatureSpatialMetadata(record, collection)
      expect(metadata.bounds).toBeNull()
      expect(metadata.reason).toMatch(/[\u4e00-\u9fff]/)
      expect(featureBoundsMatch(record, rectangle, collection)).toBe('unknown')
      expect(featureIntersectsBounds(record, rectangle, collection)).toBeNull()
    }
    expect(featureBoundsMatch(records[4], rectangle, collection)).toBe('match')
    expect(getCollectionBounds(collection)).toEqual({ west: 3, south: 4, east: 3, north: 4 })
    expect(JSON.stringify(raw)).toBe(original)
  })

  it.each([
    ['投影坐标', [500000, 4500000]],
    ['纬度越界或经纬颠倒', [37, -122]],
    ['经度越界', [181, 0]],
    ['非有限坐标', [Number.NaN, 0]],
    ['无穷坐标', [1, Number.POSITIVE_INFINITY]],
    ['坐标维度缺失', [1]],
    ['字符串坐标', ['1', 2]],
    ['附加维度非法', [1, 2, 'bad']],
  ])('将%s标为未知，不猜测或转换坐标', (_label, coordinates) => {
    const record = feature({ type: 'Point', coordinates })
    expect(getFeatureBounds(record)).toBeNull()
    expect(getFeatureSpatialMetadata(record).reason).toMatch(/坐标/)
    expect(featureBoundsMatch(record, rectangle)).toBe('unknown')
  })

  it.each([
    ['空多点', { type: 'MultiPoint', coordinates: [] }],
    ['多点含非法位置', { type: 'MultiPoint', coordinates: [[1, 2], [3, 'bad']] }],
    ['空多边形', { type: 'Polygon', coordinates: [] }],
    ['空多面', { type: 'MultiPolygon', coordinates: [] }],
    ['环未闭合', { type: 'Polygon', coordinates: [[[0, 0], [2, 0], [2, 2], [0, 2]]] }],
    ['环位置不够', { type: 'Polygon', coordinates: [[[0, 0], [2, 0], [0, 0]]] }],
    ['零长度边', { type: 'Polygon', coordinates: [[[0, 0], [0, 0], [2, 2], [0, 0]]] }],
    ['零面积环', { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [2, 0], [0, 0]]] }],
    ['自相交环', { type: 'Polygon', coordinates: [[[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]]] }],
    ['闭合位置维度不同', { type: 'Polygon', coordinates: [[[0, 0, 1], [2, 0], [2, 2], [0, 0, 2]]] }],
    ['几何不是对象', []],
    ['几何类型缺失', { coordinates: [1, 2] }],
  ])('将%s留作未知，兼容接口不返回确定的范围外', (_label, geometry) => {
    const record = feature(geometry)
    expect(getFeatureSpatialMetadata(record)).toEqual({ bounds: null, reason: expect.any(String) })
    expect(featureBoundsMatch(record, rectangle)).toBe('unknown')
    expect(featureIntersectsBounds(record, rectangle)).toBeNull()
  })

  it('将洞在外环之外、与外环相交、洞之间相交或嵌套的多边形留作未知', () => {
    const shell = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
    const firstHole = [[2, 2], [6, 2], [6, 6], [2, 6], [2, 2]]
    const invalidHoles = [
      [[[12, 12], [14, 12], [14, 14], [12, 14], [12, 12]]],
      [[[8, 8], [12, 8], [12, 12], [8, 12], [8, 8]]],
      [firstHole, [[4, 4], [8, 4], [8, 8], [4, 8], [4, 4]]],
      [firstHole, [[3, 3], [4, 3], [4, 4], [3, 4], [3, 3]]],
    ]
    for (const holes of invalidHoles) {
      const record = polygon('invalid-hole', [shell, ...holes])
      expect(getFeatureSpatialMetadata(record).reason).toMatch(/洞/)
      expect(featureBoundsMatch(record, rectangle)).toBe('unknown')
    }
  })

  it.each([
    'OGC:CRS84',
    'urn:ogc:def:crs:OGC:1.3:CRS84',
    'urn:ogc:def:crs:OGC::CRS84',
    'http://www.opengis.net/def/crs/OGC/1.3/CRS84',
    'https://www.opengis.net/def/crs/OGC/1.3/CRS84',
  ])('接受明确的 OGC CRS84 声明：%s', (name) => {
    const record = feature({ type: 'Point', coordinates: [3, 4, 12] })
    const collection = parseAssetCollection({ type: 'FeatureCollection', crs: namedCrs(name), features: [record] })
    expect(getFeatureSpatialMetadata(record, collection)).toEqual({
      bounds: { west: 3, south: 4, east: 3, north: 4 }, reason: null,
    })
    expect(featureBoundsMatch(record, rectangle, collection)).toBe('match')
  })

  it.each([
    namedCrs('EPSG:4326'),
    namedCrs('urn:ogc:def:crs:EPSG::4326'),
    namedCrs('EPSG:3857'),
    { type: 'link', properties: { href: 'https://example.com/crs' } },
    null,
  ])('不推断显式其他或不明确的坐标系：%j', (crs) => {
    const record = feature({ type: 'Point', coordinates: [3, 4] })
    const collection = parseAssetCollection({ type: 'FeatureCollection', crs, features: [record] })
    expect(getFeatureSpatialMetadata(record, collection)).toEqual({ bounds: null, reason: expect.stringMatching(/坐标系/) })
    expect(featureBoundsMatch(record, rectangle, collection)).toBe('unknown')
    expect(getCollectionBounds(collection)).toEqual({ west: -1, south: -1, east: 1, north: 1 })
  })

  it('检查 Feature 和 Geometry 层的坐标系，不通过下层声明覆盖不明确的集合坐标系', () => {
    const atFeature = { ...feature({ type: 'Point', coordinates: [3, 4] }), crs: namedCrs('EPSG:3857') }
    const atGeometry = feature({ type: 'Point', coordinates: [3, 4], crs: namedCrs('EPSG:3857') })
    expect(featureBoundsMatch(atFeature, rectangle)).toBe('unknown')
    expect(featureBoundsMatch(atGeometry, rectangle)).toBe('unknown')
    const explicit = { ...feature({ type: 'Point', coordinates: [3, 4] }), crs: namedCrs('OGC:CRS84') }
    expect(featureBoundsMatch(explicit, rectangle)).toBe('match')
    const collection: AssetFeatureCollection = { type: 'FeatureCollection', crs: namedCrs('EPSG:3857'), features: [explicit] }
    expect(featureBoundsMatch(explicit, rectangle, collection)).toBe('unknown')
  })

  it.each([
    { west: 170, south: -10, east: -170, north: 10 },
    { west: 0, south: 10, east: 10, north: 0 },
    { west: 0, south: 0, east: 0, north: 10 },
    { west: 0, south: 0, east: 10, north: 0 },
    { west: -181, south: 0, east: 10, north: 10 },
    { west: 0, south: -91, east: 10, north: 10 },
    { west: 0, south: 0, east: 181, north: 10 },
    { west: 0, south: 0, east: 10, north: 91 },
    { west: Number.NaN, south: 0, east: 10, north: 10 },
    { west: 0, south: 0, east: Number.POSITIVE_INFINITY, north: 10 },
  ])('不将非法、退化或跨反子午线查询判作确定命中或范围外：%j', (bounds) => {
    const record = feature({ type: 'Point', coordinates: [3, 4] })
    expect(featureBoundsMatch(record, bounds)).toBe('unknown')
    expect(featureIntersectsBounds(record, bounds)).toBeNull()
  })

  it('拒绝推断未切割的跨线多边形，并支持已经切割的多面和经度边界点', () => {
    const uncut = polygon('uncut', [[[179, 0], [-179, 0], [-179, 2], [179, 2], [179, 0]]])
    expect(getFeatureSpatialMetadata(uncut).reason).toMatch(/反子午线/)
    expect(featureBoundsMatch(uncut, { west: -1, south: 0, east: 1, north: 2 })).toBe('unknown')
    const cut = feature({
      type: 'MultiPolygon',
      coordinates: [
        [[[179, 0], [180, 0], [180, 2], [179, 2], [179, 0]]],
        [[[-180, 0], [-179, 0], [-179, 2], [-180, 2], [-180, 0]]],
      ],
    })
    expect(getFeatureSpatialMetadata(cut).reason).toBeNull()
    expect(featureBoundsMatch(cut, { west: -1, south: 0, east: 1, north: 2 })).toBe('outside')
    expect(featureBoundsMatch(cut, { west: 179.5, south: 0, east: 180, north: 1 })).toBe('match')
    expect(featureBoundsMatch(cut, { west: -180, south: 0, east: -179.5, north: 1 })).toBe('match')
    expect(featureBoundsMatch(feature({ type: 'Point', coordinates: [180, 90] }), {
      west: 179, south: 89, east: 180, north: 90,
    })).toBe('match')
    expect(featureBoundsMatch(feature({ type: 'Point', coordinates: [-180, -90] }), {
      west: -180, south: -90, east: -179, north: -89,
    })).toBe('match')
  })

  it('忽略不可信 bbox，并保留很小但有效的多边形', () => {
    const record = { ...feature({ type: 'Point', coordinates: [3, 4] }), bbox: [0, 0, 100, 80] }
    expect(getFeatureBounds(record)).toEqual({ west: 3, south: 4, east: 3, north: 4 })
    const small = polygon('small', [[[0, 0], [1e-7, 0], [1e-7, 1e-7], [0, 1e-7], [0, 0]]])
    expect(featureBoundsMatch(small, { west: 2e-8, south: 2e-8, east: 8e-8, north: 8e-8 })).toBe('match')
    expect(featureBoundsMatch(small, { west: 2e-7, south: 0, east: 3e-7, north: 1e-7 })).toBe('outside')
  })

  it.each([
    null,
    { type: 'FeatureCollection' },
    { type: 'FeatureCollection', features: [null] },
    { type: 'FeatureCollection', features: [{ type: 'Point', coordinates: [1, 2] }] },
    { type: 'FeatureCollection', features: [{ type: 'Feature', properties: [] }] },
    { type: 'FeatureCollection', features: [{ type: 'Feature', id: {} }] },
  ])('只在集合或 Feature 外壳无效时以中文拒绝导入：%j', (value) => {
    expect(() => parseAssetCollection(value)).toThrow(/[\u4e00-\u9fff]/)
  })

  it('使用稳定 id 和 RFC 4180 转义导出紧凑 CSV 索引', () => {
    const feature: AssetFeature = {
      type: 'Feature',
      id: 'AS-4',
      properties: { name: 'Park, "North"', category: 'Open Space' },
      geometry: { type: 'Point', coordinates: [1, 2] },
    }
    const csv = toCompactAssetCsv([feature])

    expect(csv).toBe('\ufeffasset_id,name,category,geometry\r\nAS-4,"Park, ""North""",Open Space,Point')
  })

  it('未知几何仍能安全读取类型并导出 CSV', () => {
    const missing: AssetFeature = { type: 'Feature', id: 'missing', properties: null }
    const unsupported = feature({ type: 'LineString', coordinates: [[0, 0], [1, 1]] }, 'line')
    expect(featureGeometryType(missing)).toBe('未知')
    expect(toCompactAssetCsv([missing, unsupported])).toBe(
      '\ufeffasset_id,name,category,geometry\r\nmissing,,,未知\r\nline,,,LineString',
    )
  })
})
