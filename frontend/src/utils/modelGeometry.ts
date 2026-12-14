export type ModelPoint = [number, number, number]

export interface ModelGeometry {
  triangles: [ModelPoint, ModelPoint, ModelPoint][]
  bounds: { min: ModelPoint; max: ModelPoint }
  dimensions: ModelPoint
}

export class UnsupportedModelFormatError extends Error {
  constructor(format: string) {
    super(`不支持交互式比较 ${format || '此'} 格式；目前支持 OBJ 和 STL。`)
    this.name = 'UnsupportedModelFormatError'
  }
}

function geometryFromTriangles(triangles: [ModelPoint, ModelPoint, ModelPoint][]): ModelGeometry {
  if (!triangles.length) throw new Error('模型中没有可显示的三角形。')
  const points = triangles.flat()
  const min: ModelPoint = [Infinity, Infinity, Infinity]
  const max: ModelPoint = [-Infinity, -Infinity, -Infinity]
  for (const point of points) {
    for (let axis = 0; axis < 3; axis += 1) {
      min[axis] = Math.min(min[axis], point[axis])
      max[axis] = Math.max(max[axis], point[axis])
    }
  }
  return { triangles, bounds: { min, max }, dimensions: [max[0] - min[0], max[1] - min[1], max[2] - min[2]] }
}

function parseObj(source: string): ModelGeometry {
  const vertices: ModelPoint[] = []
  const triangles: [ModelPoint, ModelPoint, ModelPoint][] = []
  for (const line of source.split(/\r?\n/)) {
    const fields = line.trim().split(/\s+/)
    if (fields[0] === 'v' && fields.length >= 4) {
      const point = fields.slice(1, 4).map(Number)
      if (point.every(Number.isFinite)) vertices.push(point as ModelPoint)
      continue
    }
    if (fields[0] !== 'f') continue
    const indices = fields.slice(1).map((field) => {
      const rawIndex = Number.parseInt(field.split('/')[0], 10)
      if (!Number.isInteger(rawIndex) || rawIndex === 0) throw new Error('OBJ 面包含无效的顶点索引。')
      const index = rawIndex > 0 ? rawIndex - 1 : vertices.length + rawIndex
      if (index < 0 || index >= vertices.length) throw new Error('OBJ 面引用了不存在的顶点。')
      return index
    })
    if (indices.length < 3) continue
    for (let index = 1; index < indices.length - 1; index += 1) {
      triangles.push([vertices[indices[0]], vertices[indices[index]], vertices[indices[index + 1]]])
    }
  }
  return geometryFromTriangles(triangles)
}

function parseBinaryStl(buffer: ArrayBuffer): ModelGeometry | null {
  if (buffer.byteLength < 84) return null
  const view = new DataView(buffer)
  const triangleCount = view.getUint32(80, true)
  if (triangleCount === 0 || 84 + triangleCount * 50 !== buffer.byteLength) return null
  const triangles: [ModelPoint, ModelPoint, ModelPoint][] = []
  let offset = 84
  for (let triangleIndex = 0; triangleIndex < triangleCount; triangleIndex += 1) {
    offset += 12
    const triangle: ModelPoint[] = []
    for (let vertexIndex = 0; vertexIndex < 3; vertexIndex += 1) {
      const point: ModelPoint = [
        view.getFloat32(offset, true),
        view.getFloat32(offset + 4, true),
        view.getFloat32(offset + 8, true),
      ]
      if (!point.every(Number.isFinite)) throw new Error('二进制 STL 包含无效坐标。')
      triangle.push(point)
      offset += 12
    }
    offset += 2
    triangles.push(triangle as [ModelPoint, ModelPoint, ModelPoint])
  }
  return geometryFromTriangles(triangles)
}

function parseAsciiStl(source: string): ModelGeometry {
  const vertices: ModelPoint[] = []
  for (const line of source.split(/\r?\n/)) {
    const match = line.trim().match(/^vertex\s+([^\s]+)\s+([^\s]+)\s+([^\s]+)\s*$/i)
    if (!match) continue
    const point = match.slice(1).map(Number)
    if (!point.every(Number.isFinite)) throw new Error('ASCII STL 包含无效坐标。')
    vertices.push(point as ModelPoint)
  }
  if (!vertices.length || vertices.length % 3 !== 0) throw new Error('无法解析 STL 三角面。')
  const triangles: [ModelPoint, ModelPoint, ModelPoint][] = []
  for (let index = 0; index < vertices.length; index += 3) {
    triangles.push([vertices[index], vertices[index + 1], vertices[index + 2]])
  }
  return geometryFromTriangles(triangles)
}

export function isSupportedModelFilename(filename: string): boolean {
  return /\.(obj|stl)$/i.test(filename)
}

export function parseModelGeometry(filename: string, buffer: ArrayBuffer): ModelGeometry {
  const extension = filename.split('.').pop()?.toLowerCase() ?? ''
  if (extension === 'obj') return parseObj(new TextDecoder().decode(buffer))
  if (extension === 'stl') {
    const binaryGeometry = parseBinaryStl(buffer)
    if (binaryGeometry) return binaryGeometry
    return parseAsciiStl(new TextDecoder('utf-8', { fatal: true }).decode(buffer))
  }
  throw new UnsupportedModelFormatError(extension.toUpperCase())
}
