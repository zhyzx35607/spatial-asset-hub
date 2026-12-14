import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  isSupportedModelFilename,
  parseModelGeometry,
  UnsupportedModelFormatError,
  type ModelPoint,
} from '../src/utils/modelGeometry'

function textBuffer(source: string): ArrayBuffer {
  return new TextEncoder().encode(source).buffer as ArrayBuffer
}

function sampleBuffer(filename: string): ArrayBuffer {
  return Uint8Array.from(readFileSync(resolve('public/sample-data/models', filename))).buffer
}

function binaryStl(points: [ModelPoint, ModelPoint, ModelPoint]): ArrayBuffer {
  const buffer = new ArrayBuffer(134)
  new Uint8Array(buffer).set(new TextEncoder().encode('solid binary fixture'))
  const view = new DataView(buffer)
  view.setUint32(80, 1, true)
  for (const [vertexIndex, point] of points.entries()) {
    for (const [axis, coordinate] of point.entries()) {
      view.setFloat32(96 + vertexIndex * 12 + axis * 4, coordinate, true)
    }
  }
  return buffer
}

describe('交互式模型几何解析', () => {
  it('保留 OBJ 原始坐标和尺寸，不对单个模型居中或归一化', () => {
    const geometry = parseModelGeometry('offset.OBJ', textBuffer([
      'v 100 20 -5', 'v 104 20 -5', 'v 100 22 -2', 'f 1 2 3',
    ].join('\n')))

    expect(geometry.triangles).toEqual([[[100, 20, -5], [104, 20, -5], [100, 22, -2]]])
    expect(geometry.bounds).toEqual({ min: [100, 20, -5], max: [104, 22, -2] })
    expect(geometry.dimensions).toEqual([4, 2, 3])
  })

  it('支持 OBJ 负索引和纹理/法线索引，并将四边形三角化', () => {
    const geometry = parseModelGeometry('quad.obj', textBuffer([
      'o panel', 'v -2 0 -1', 'v 2 0 -1', 'v 2 3 1', 'v -2 3 1',
      'vt 0 0', 'vn 0 1 0', 'f -4/1/1 -3/1/1 -2/1/1 -1/1/1',
    ].join('\n')))

    expect(geometry.triangles).toEqual([
      [[-2, 0, -1], [2, 0, -1], [2, 3, 1]],
      [[-2, 0, -1], [2, 3, 1], [-2, 3, 1]],
    ])
    expect(geometry.dimensions).toEqual([4, 3, 2])
  })

  it('解析 ASCII STL，并原样保留没有单位声明的坐标数量级', () => {
    const geometry = parseModelGeometry('millimeter-scale.stl', textBuffer([
      'solid unitless', 'facet normal 0 0 1', 'outer loop',
      'vertex 1000 2000 -500', 'vertex 2600 2000 -500', 'vertex 1000 3350 300',
      'endloop', 'endfacet', 'endsolid unitless',
    ].join('\n')))

    expect(geometry.bounds).toEqual({ min: [1000, 2000, -500], max: [2600, 3350, 300] })
    expect(geometry.dimensions).toEqual([1600, 1350, 800])
    expect(geometry.triangles).toHaveLength(1)
  })

  it('按二进制结构识别以 solid 开头的 STL，而不误作 ASCII', () => {
    const points: [ModelPoint, ModelPoint, ModelPoint] = [[100, 20, -5], [104, 20, -5], [100, 22, -2]]
    const geometry = parseModelGeometry('binary.STL', binaryStl(points))

    expect(geometry.triangles).toEqual([points])
    expect(geometry.bounds).toEqual({ min: [100, 20, -5], max: [104, 22, -2] })
    expect(geometry.dimensions).toEqual([4, 2, 3])
  })

  it('实际样例与清单一致，工作站和巡检仪维持同一原始比例', () => {
    const manifest = JSON.parse(readFileSync(resolve('public/sample-data/models/model-comparison.json'), 'utf8'))
    const geometries = manifest.models.map((model: {
      filename: string
      bounds: { min: ModelPoint; max: ModelPoint }
      dimensions: { width: number; height: number; depth: number }
      triangleCount: number
    }) => {
      const geometry = parseModelGeometry(model.filename, sampleBuffer(model.filename))
      expect(geometry.bounds).toEqual(model.bounds)
      expect(geometry.triangles).toHaveLength(model.triangleCount)
      expect(geometry.dimensions).toEqual([
        model.dimensions.width, model.dimensions.height, model.dimensions.depth,
      ])
      return geometry
    })

    expect(manifest.coordinateSystem).toEqual({ unit: 'm', upAxis: 'Y', groundPlane: 'XZ' })
    expect(geometries).toHaveLength(2)
    expect(geometries[0].dimensions[0] / geometries[1].dimensions[0]).toBeCloseTo(5)
    expect(geometries[0].dimensions[1] / geometries[1].dimensions[1]).toBeCloseTo(4.5)
    expect(geometries[0].dimensions[2] / geometries[1].dimensions[2]).toBeCloseTo(2)
  })

  it.each([
    ['device.obj', true], ['device.STL', true], ['device.part.OBJ', true],
    ['device.ply', false], ['device.glb', false], ['device.obj.txt', false], ['', false],
  ])('对文件 %s 明确标记支持状态 %s', (filename, supported) => {
    expect(isSupportedModelFilename(filename)).toBe(supported)
  })

  it('不支持的格式抛出可区分的错误，而不尝试生成虚假几何', () => {
    expect(() => parseModelGeometry('camera.ply', textBuffer('ply'))).toThrow(UnsupportedModelFormatError)
    expect(() => parseModelGeometry('camera.ply', textBuffer('ply'))).toThrow('PLY')
  })

  it.each([
    ['', '没有可显示的三角形'],
    ['v 0 0 0\nv 1 0 0\nv 0 1 0\nf 0 2 3', '无效的顶点索引'],
    ['v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 4', '不存在的顶点'],
    ['v 0 0 0\nv 1 0 0\nv 0 1 0\nf -4 -2 -1', '不存在的顶点'],
  ])('损坏的 OBJ 不进入视图：%s', (source, message) => {
    expect(() => parseModelGeometry('invalid.obj', textBuffer(source))).toThrow(message)
  })

  it('拒绝不完整或非有限坐标的 STL', () => {
    expect(() => parseModelGeometry('incomplete.stl', textBuffer('vertex 0 0 0\nvertex 1 0 0'))).toThrow('无法解析 STL 三角面')
    expect(() => parseModelGeometry('invalid.stl', textBuffer('vertex NaN 0 0\nvertex 1 0 0\nvertex 0 1 0'))).toThrow('无效坐标')
    expect(() => parseModelGeometry('invalid-binary.stl', binaryStl([[NaN, 0, 0], [1, 0, 0], [0, 1, 0]]))).toThrow('无效坐标')
  })
})
