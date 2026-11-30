import type { DxfParseResult, ParsedDxfRoom } from '../types/spatial'

interface PolyEntity {
  layer: string
  vertices: Array<[number, number]>
  closed: boolean
}

interface TextEntity {
  text: string
  x: number
  y: number
}

export function shoelaceArea2D(pts: Array<[number, number]>): number {
  if (pts.length < 3) return 0
  let sum = 0
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i]
    const [x2, y2] = pts[(i + 1) % pts.length]
    sum += x1 * y2 - x2 * y1
  }
  return Math.abs(sum) * 0.5
}

export function pointInPolygon2D(pt: [number, number], vs: Array<[number, number]>): boolean {
  const [px, py] = pt
  let inside = false
  for (let i = 0, j = vs.length - 1; i < vs.length; j = i++) {
    const [xi, yi] = vs[i]
    const [xj, yj] = vs[j]
    const intersect =
      yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi || 1e-12) + xi
    if (intersect) inside = !inside
  }
  return inside
}

/**
 * Lightweight browser-side ASCII DXF fallback parser so offline static demo mode
 * can also parse uploaded `.dxf` floorplans identically to the Python backend!
 */
export function parseDxfClientFallback(
  dxfText: string,
  scaleToMeter = 1.0,
  usableRatio = 0.82,
): DxfParseResult {
  const lines = dxfText.replace(/\r\n/g, '\n').split('\n')
  while (lines.length && lines[lines.length - 1].trim() === '') lines.pop()
  if (lines.length < 4) {
    throw new Error('DXF 文件内容为空或格式不完整')
  }

  const pairs: Array<[number, string]> = []
  for (let i = 0; i + 1 < lines.length; i += 2) {
    const code = Number.parseInt(lines[i].trim(), 10)
    if (Number.isNaN(code)) {
      throw new Error(`无效的 DXF 组码: ${lines[i]}`)
    }
    pairs.push([code, lines[i + 1].trim()])
  }

  const polys: PolyEntity[] = []
  const labels: TextEntity[] = []
  const warnings: string[] = []
  const skipLayers = new Set(['OUTLINE', 'GRID', 'AXIS', 'BORDER'])

  let i = 0
  while (i < pairs.length) {
    const [code, val] = pairs[i]
    const upper = val.toUpperCase()
    if (code === 0 && upper === 'LWPOLYLINE') {
      let layer = '0'
      let flags = 0
      const verts: Array<[number, number]> = []
      let px: number | null = null
      i++
      while (i < pairs.length && pairs[i][0] !== 0) {
        const [c, v] = pairs[i]
        if (c === 8) layer = v || '0'
        else if (c === 70) flags = Number.parseInt(v, 10) || 0
        else if (c === 10) px = Number.parseFloat(v)
        else if (c === 20 && px !== null) {
          verts.push([px, Number.parseFloat(v)])
          px = null
        }
        i++
      }
      const closed =
        (flags & 1) === 1 ||
        (verts.length >= 4 &&
          Math.hypot(verts[0][0] - verts[verts.length - 1][0], verts[0][1] - verts[verts.length - 1][1]) < 1e-4)
      polys.push({ layer, vertices: verts, closed })
      continue
    }

    if (code === 0 && (upper === 'TEXT' || upper === 'MTEXT')) {
      let tx: number | null = null
      let ty: number | null = null
      let text = ''
      i++
      while (i < pairs.length && pairs[i][0] !== 0) {
        const [c, v] = pairs[i]
        if (c === 10) tx = Number.parseFloat(v)
        else if (c === 20) ty = Number.parseFloat(v)
        else if (c === 1 || c === 3) text += v
        i++
      }
      const cleaned = text
        .replace(/\\[Pp]/g, ' ')
        .replace(/\{[^{};]*;([^{}]*)\}/g, '$1')
        .replace(/\\[A-Za-z][^;\\]*;/g, '')
        .replace(/[{}]/g, '')
        .trim()
      if (cleaned && tx !== null && ty !== null) {
        labels.push({ text: cleaned, x: tx * scaleToMeter, y: ty * scaleToMeter })
      }
      continue
    }
    i++
  }

  const valid = polys
    .filter((p) => !skipLayers.has(p.layer.toUpperCase()))
    .filter((p) => {
      if (!p.closed || p.vertices.length < 3) {
        warnings.push(`已跳过未闭合多段线 (${p.layer})`)
        return false
      }
      return true
    })
    .map((p) => {
      const scaled: Array<[number, number]> = p.vertices.map(([vx, vy]) => [
        vx * scaleToMeter,
        vy * scaleToMeter,
      ])
      const area = shoelaceArea2D(scaled)
      const cx = scaled.reduce((acc, v) => acc + v[0], 0) / scaled.length
      const cy = scaled.reduce((acc, v) => acc + v[1], 0) / scaled.length
      return { layer: p.layer, verts: scaled, area, cx, cy }
    })
    .filter((item) => item.area >= 0.25)

  if (!valid.length) {
    throw new Error('未在 DXF 图纸中检测到有效的闭合房间多边形')
  }

  const allX = valid.flatMap((v) => v.verts.map((pt) => pt[0]))
  const allY = valid.flatMap((v) => v.verts.map((pt) => pt[1]))
  const minX = Math.min(...allX)
  const maxX = Math.max(...allX)
  const minY = Math.min(...allY)
  const maxY = Math.max(...allY)
  const spanX = Math.max(maxX - minX, 1e-3)
  const spanY = Math.max(maxY - minY, 1e-3)

  const svgWidth = 1000
  const pad = 40
  const svgScale = (svgWidth - 2 * pad) / spanX
  const svgHeight = Number((spanY * svgScale + 2 * pad).toFixed(2))

  const toSvg = ([x, y]: [number, number]): [number, number] => [
    Number((pad + (x - minX) * svgScale).toFixed(2)),
    Number((pad + (maxY - y) * svgScale).toFixed(2)),
  ]

  const usedLabels = new Set<number>()
  const rooms: ParsedDxfRoom[] = valid.map((poly, idx) => {
    let matchedText = ''
    labels.forEach((lbl, lIdx) => {
      if (!usedLabels.has(lIdx) && pointInPolygon2D([lbl.x, lbl.y], poly.verts)) {
        matchedText = matchedText ? `${matchedText} ${lbl.text}` : lbl.text
        usedLabels.add(lIdx)
      }
    })

    let roomCode = `RM-${String(idx + 1).padStart(3, '0')}`
    let roomName = `解析空间 ${idx + 1}`
    if (matchedText) {
      const parts = matchedText.split(/\s+/)
      if (parts.length >= 2) {
        roomCode = parts[0]
        roomName = parts.slice(1).join(' ')
      } else {
        roomCode = matchedText
        roomName = matchedText
      }
    }

    const svgVerts = poly.verts.map(toSvg)
    const svgPoints = svgVerts.map(([sx, sy]) => `${sx},${sy}`).join(' ')
    const svgPath = `M ${svgVerts.map(([sx, sy]) => `${sx} ${sy}`).join(' L ')} Z`
    const [scx, scy] = toSvg([poly.cx, poly.cy])
    const gross = Number(poly.area.toFixed(2))
    const usable = Number((poly.area * usableRatio).toFixed(2))

    return {
      index: idx + 1,
      room_code: roomCode,
      room_name: roomName,
      layer: poly.layer,
      vertices: poly.verts.map(([x, y]) => ({ x, y })),
      gross_area_sqm: gross,
      usable_area_sqm: usable,
      centroid: { x: scx, y: scy },
      svg_points: svgPoints,
      svg_path: svgPath,
      label_matched: Boolean(matchedText),
    }
  })

  return {
    features: [],
    view_box: `0 0 ${svgWidth} ${svgHeight}`,
    bounds: { min_x: minX, min_y: minY, max_x: maxX, max_y: maxY },
    scale_to_meter: scaleToMeter,
    units: 'unitless',
    total_gross_area_sqm: Number(rooms.reduce((s, r) => s + r.gross_area_sqm, 0).toFixed(2)),
    total_usable_area_sqm: Number(rooms.reduce((s, r) => s + r.usable_area_sqm, 0).toFixed(2)),
    unmatched_labels: labels.filter((_, idx) => !usedLabels.has(idx)).map((l) => l.text),
    warnings,
    rooms,
  }
}

export function generateCsvContent(headers: string[], rows: Array<Array<string | number>>): string {
  const escapeCell = (val: string | number): string => {
    const str = String(val ?? '')
    if (/[",\n]/.test(str)) {
      return `"${str.replace(/"/g, '""')}"`
    }
    return str
  }
  const lines = [headers.map(escapeCell).join(',')]
  for (const row of rows) {
    lines.push(row.map(escapeCell).join(','))
  }
  return `\ufeff${lines.join('\n')}`
}
