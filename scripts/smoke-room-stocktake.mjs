#!/usr/bin/env node

import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(new URL('../frontend/package.json', import.meta.url))

const ROOM_CODE = 'STK-101'
const OTHER_ROOM_CODE = 'A102'
const ASSET_IDS = Array.from({ length: 5 }, (_, index) => `EQ-STK-101-00${index + 1}`)
const STATUS_LABELS = {
  found: '已找到',
  not_found: '未找到',
  location_mismatch: '位置不符',
}
const smokeRows = ASSET_IDS.map((assetId, index) => ({
  assetId,
  status: index < 3 ? 'found' : index === 3 ? 'not_found' : 'location_mismatch',
  note: `现场盘点记录 ${index + 1}`,
}))

const HELP = `房间资产盘点浏览器冒烟

在运行中的应用中，通过 390 × 844 手机视口验证 STK-101 房间的现场盘点、续盘、状态筛选和 CSV 导出。
脚本会创建并完成一条盘点记录，再创建并结束一条仍有三件资产未核实的记录。
运行前请将应用连接到包含五件虚构演示资产的隔离数据库。

用法
  node scripts/smoke-room-stocktake.mjs [选项]

选项
  --base-url <地址>    前端应用地址，默认 http://127.0.0.1:5173
                       也可通过 SMOKE_BASE_URL 设置
  --chromium <路径>    Chromium 可执行文件路径
                       也可通过 SMOKE_CHROMIUM 设置
  -h, --help           显示此帮助并退出

示例
  node scripts/smoke-room-stocktake.mjs --help
  node scripts/smoke-room-stocktake.mjs --base-url http://127.0.0.1:5173
  node scripts/smoke-room-stocktake.mjs --chromium /usr/bin/chromium
`

function argument(name, fallback) {
  const index = process.argv.indexOf(name)
  return index === -1 ? fallback : process.argv[index + 1]
}

function parseCsv(text) {
  const rows = []
  let row = []
  let cell = ''
  let quoted = false
  const source = text.replace(/^\uFEFF/, '')
  for (let index = 0; index < source.length; index += 1) {
    const character = source[index]
    if (quoted) {
      if (character === '"' && source[index + 1] === '"') {
        cell += '"'
        index += 1
      } else if (character === '"') {
        quoted = false
      } else {
        cell += character
      }
    } else if (character === '"') {
      quoted = true
    } else if (character === ',') {
      row.push(cell)
      cell = ''
    } else if (character === '\n' || character === '\r') {
      if (character === '\r' && source[index + 1] === '\n') index += 1
      row.push(cell)
      if (row.some((value) => value.length > 0)) rows.push(row)
      row = []
      cell = ''
    } else {
      cell += character
    }
  }
  if (cell.length || row.length) {
    row.push(cell)
    rows.push(row)
  }
  assert.equal(quoted, false, '导出的 CSV 引号没有闭合')
  return rows
}

function columnIndex(headers, candidates) {
  const index = headers.findIndex((header) => candidates.includes(header.trim()))
  assert.notEqual(index, -1, `CSV 缺少列：${candidates.join(' / ')}`)
  return index
}

function normalizeStatus(value) {
  const normalized = value.trim()
  if (normalized === 'pending' || normalized === '待核实') return 'pending'
  if (normalized === 'found' || normalized === '已找到') return 'found'
  if (normalized === 'not_found' || normalized === '未找到') return 'not_found'
  if (normalized === 'location_mismatch' || normalized === '位置不符') return 'location_mismatch'
  return normalized
}

async function apiJson(page, path) {
  return page.evaluate(async (apiPath) => {
    const response = await fetch(apiPath)
    if (!response.ok) throw new Error(`${apiPath} 返回 HTTP ${response.status}`)
    return response.json()
  }, path)
}

async function waitForText(page, locator, expected) {
  await locator.waitFor({ state: 'visible' })
  for (let attempt = 0; attempt < 30; attempt += 1) {
    const actual = (await locator.innerText()).trim()
    if (actual === expected) return
    await page.waitForTimeout(100)
  }
  assert.equal((await locator.innerText()).trim(), expected)
}

async function verifySummary(page, counts) {
  const actual = await page.locator('.inventory-counts > div').evaluateAll((items) => items.map((item) => ({
    value: item.querySelector('strong')?.textContent?.trim(),
    label: item.querySelector('span')?.textContent?.trim(),
  })))
  const expected = [
    { value: String(counts.registered), label: '已完成登记' },
    { value: String(counts.pending), label: '未核实' },
    { value: String(counts.found), label: '已找到' },
    { value: String(counts.notFound), label: '未找到' },
    { value: String(counts.locationMismatch), label: '位置不符' },
  ]
  assert.deepEqual(actual, expected, '页面盘点汇总不符')
}

async function verifyMobileLayout(page) {
  const dimensions = await page.evaluate(() => ({
    viewport: window.innerWidth,
    document: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
  }))
  assert.equal(dimensions.viewport, 390, '移动浏览器的 CSS 视口应为 390px')
  assert.equal(dimensions.document, 390, '页面布局宽度应与手机视口一致')
  assert.ok(dimensions.content <= dimensions.document,
    `页面出现横向溢出：内容宽度 ${dimensions.content}px，视口宽度 ${dimensions.document}px`)
}

async function verifyFilter(page, label, count) {
  const filters = page.getByRole('group', { name: '筛选资产状态' })
  await filters.getByRole('button', { name: new RegExp(label) }).click()
  assert.equal(await page.locator('.inventory-entry-list [data-testid^="inventory-entry-"]').count(), count,
    `筛选「${label}」后的资产数量不符`)
}

async function run() {
  const baseUrl = argument('--base-url', process.env.SMOKE_BASE_URL || 'http://127.0.0.1:5173')
  if (process.argv.includes('--help') || process.argv.includes('-h')) {
    console.log(HELP)
    return
  }

  const { chromium } = require('playwright')
  const launchOptions = { headless: true }
  const chromiumPath = argument('--chromium', process.env.SMOKE_CHROMIUM)
  if (chromiumPath) launchOptions.executablePath = chromiumPath
  const browser = await chromium.launch(launchOptions)
  try {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      deviceScaleFactor: 1,
      isMobile: true,
      hasTouch: true,
      acceptDownloads: true,
    })
    let page = await context.newPage()
    await page.goto(baseUrl, { waitUntil: 'commit' })
    await page.locator('.conn-live').waitFor({ state: 'visible', timeout: 20_000 })
    await verifyMobileLayout(page)

    const baseline = await page.evaluate(async (assetIds) => {
      const getJson = async (path) => {
        const response = await fetch(path)
        if (!response.ok) throw new Error(`${path} 返回 HTTP ${response.status}`)
        return response.json()
      }
      const rooms = await getJson('/api/rooms')
      const room = rooms.find((item) => item.room_code === 'STK-101')
      if (!room) throw new Error('找不到 STK-101 示例房间')
      const assets = await getJson(`/api/assets?room_id=${room.id}`)
      return {
        roomId: room.id,
        assets: assets.filter((asset) => assetIds.includes(asset.asset_id))
          .map((asset) => ({ asset_id: asset.asset_id, assigned_room_id: asset.assigned_room_id })),
      }
    }, ASSET_IDS)
    assert.equal(baseline.assets.length, 5, 'STK-101 必须有五件示例资产')
    for (const asset of baseline.assets) {
      assert.equal(asset.assigned_room_id, baseline.roomId, `${asset.asset_id} 初始位置不在 STK-101`)
    }

    await page.getByTestId('room-inventory-tab').click()
    const roomPicker = page.getByTestId('inventory-room')
    const roomValue = await roomPicker.locator('option').evaluateAll((options) => {
      const option = options.find((candidate) => candidate.textContent?.includes('STK-101'))
      return option?.value ?? null
    })
    assert.ok(roomValue, `盘点范围选择器中找不到 ${ROOM_CODE}`)
    await roomPicker.selectOption(roomValue)
    const createResponse = page.waitForResponse((response) => {
      const request = response.request()
      return request.method() === 'POST' && /\/api\/(room-stocktakes|room-inventories)$/.test(new URL(response.url()).pathname)
    })
    await page.getByTestId('create-room-inventory').click()
    const created = await (await createResponse).json()
    const inventoryId = created.id ?? created.stocktake_id
    assert.ok(inventoryId, '创建盘点接口没有返回盘点编号')
    await page.getByTestId(`inventory-entry-${ASSET_IDS[0]}`).waitFor({ state: 'visible' })
    await verifyMobileLayout(page)

    async function recordEntry(item) {
      const row = page.getByTestId(`inventory-entry-${item.assetId}`)
      await row.waitFor({ state: 'visible' })
      await page.getByTestId(`mark-${item.status.replace('_', '-')}-${item.assetId}`).click()
      if (item.status === 'location_mismatch') {
        const observedRoom = page.getByTestId(`observed-room-${item.assetId}`)
        const otherRoomValue = await observedRoom.locator('option').evaluateAll((options) => {
          const option = options.find((candidate) => candidate.textContent?.includes('A102'))
          return option?.value ?? null
        })
        assert.ok(otherRoomValue, `找不到 ${OTHER_ROOM_CODE} 实物位置选项`)
        await observedRoom.selectOption(otherRoomValue)
      }
      await page.getByTestId(`observation-${item.assetId}`).fill(item.note)
      await page.getByTestId(`save-inventory-entry-${item.assetId}`).click()
      await waitForText(page, row.locator('.inventory-status'), STATUS_LABELS[item.status])
    }

    for (const item of smokeRows.slice(0, 3)) await recordEntry(item)
    await verifySummary(page, { registered: 3, pending: 2, found: 3, notFound: 0, locationMismatch: 0 })
    await verifyFilter(page, '已找到', 3)
    await verifyFilter(page, '未核实', 2)

    // 离开时仍有两件待核实，重新进入应保留已录结果并继续盘点。
    await page.getByTestId('room-inventory-back').click()
    await page.getByTestId(`open-inventory-${inventoryId}`).waitFor({ state: 'visible' })
    await page.close()

    page = await context.newPage()
    await page.goto(baseUrl, { waitUntil: 'commit' })
    await page.locator('.conn-live').waitFor({ state: 'visible', timeout: 20_000 })
    await page.getByTestId('room-inventory-tab').click()
    await page.getByTestId(`open-inventory-${inventoryId}`).click()
    for (const item of smokeRows.slice(0, 3)) {
      const row = page.getByTestId(`inventory-entry-${item.assetId}`)
      await waitForText(page, row.locator('.inventory-status'), STATUS_LABELS[item.status])
      assert.equal(await page.getByTestId(`observation-${item.assetId}`).inputValue(), item.note, `${item.assetId} 备注未在重新进入后保留`)
    }
    await verifySummary(page, { registered: 3, pending: 2, found: 3, notFound: 0, locationMismatch: 0 })
    for (const item of smokeRows.slice(3)) await recordEntry(item)

    await verifySummary(page, { registered: 5, pending: 0, found: 3, notFound: 1, locationMismatch: 1 })
    await verifyFilter(page, '已找到', 3)
    await verifyFilter(page, '未找到', 1)
    await verifyFilter(page, '位置不符', 1)
    await verifyFilter(page, '未核实', 0)
    await verifyFilter(page, '全部资产', 5)
    await page.getByRole('searchbox', { name: '搜索盘点资产' }).fill(ASSET_IDS[3])
    assert.equal(await page.locator('.inventory-entry-list [data-testid^="inventory-entry-"]').count(), 1, '编号搜索没有精确缩小资产列表')
    await page.getByRole('searchbox', { name: '搜索盘点资产' }).fill('')
    const mismatchRoom = page.getByTestId(`observed-room-${ASSET_IDS[4]}`)
    assert.match(await mismatchRoom.locator('option:checked').innerText(), /A102/, '重新进入后实物位置没有保留为 A102')

    const completeResponse = page.waitForResponse((response) => response.request().method() === 'POST' && /\/(complete|finish)$/.test(new URL(response.url()).pathname))
    await page.getByTestId('complete-room-inventory').click()
    await completeResponse
    await page.getByText('已完成盘点', { exact: true }).waitFor({ state: 'visible' })
    await verifyMobileLayout(page)
    await verifySummary(page, { registered: 5, pending: 0, found: 3, notFound: 1, locationMismatch: 1 })

    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.getByTestId('export-room-inventory').click(),
    ])
    const csvPath = await download.path()
    assert.ok(csvPath, '浏览器没有生成 CSV 下载文件')
    const csv = parseCsv(await readFile(csvPath, 'utf8'))
    assert.ok(csv.length >= 2, 'CSV 没有导出盘点明细')
    const [headers, ...values] = csv
    const assetColumn = columnIndex(headers, ['资产编号'])
    const statusColumn = columnIndex(headers, ['盘点状态', '状态', '差异类型'])
    const expectedRoomColumn = columnIndex(headers, ['预期位置', '应在位置', '预期房间'])
    const observedRoomColumn = columnIndex(headers, ['发现位置', '实物位置', '实际位置'])
    const noteColumn = columnIndex(headers, ['备注'])
    assert.equal(values.length, 5, 'CSV 必须包含本次盘点的全部五件资产')
    const exported = new Map(values.map((row) => [row[assetColumn], row]))
    assert.equal(exported.size, 5, 'CSV 中资产编号重复')
    for (const item of smokeRows) {
      const row = exported.get(item.assetId)
      assert.ok(row, `CSV 缺少 ${item.assetId}`)
      assert.equal(normalizeStatus(row[statusColumn]), item.status, `${item.assetId} CSV 状态不符`)
      assert.match(row[expectedRoomColumn], /STK-101/, `${item.assetId} CSV 预期位置不符`)
      assert.equal(row[noteColumn], item.note, `${item.assetId} CSV 备注不符`)
      if (item.status === 'found') {
        assert.match(row[observedRoomColumn], /STK-101/, `${item.assetId} CSV 发现位置不符`)
      } else if (item.status === 'location_mismatch') {
        assert.match(row[observedRoomColumn], /A102/, `${item.assetId} CSV 发现位置不符`)
      } else {
        assert.equal(row[observedRoomColumn], '未记录', `${item.assetId} CSV 发现位置应为空`)
      }
    }

    const afterMatches = await apiJson(page, `/api/assets?id=${encodeURIComponent(ASSET_IDS[4])}`)
    assert.equal(afterMatches.length, 1, '位置不符设备无法通过资产目录查询')
    const after = afterMatches[0]
    assert.equal(after.assigned_room_id, baseline.roomId, '盘点把原资产位置改写了')
    for (const asset of baseline.assets) {
      const matches = await apiJson(page, `/api/assets?id=${encodeURIComponent(asset.asset_id)}`)
      assert.equal(matches.length, 1, `${asset.asset_id} 无法通过资产目录查询`)
      const current = matches[0]
      assert.equal(current.assigned_room_id, asset.assigned_room_id, `${asset.asset_id} 的资产归属被盘点改写`)
    }

    // 第二次盘点只登记两件，其余三件保持未核实并随记录完成。
    await page.getByTestId('room-inventory-back').click()
    await page.getByTestId('inventory-room').selectOption(roomValue)
    const partialCreateResponse = page.waitForResponse((response) => {
      const request = response.request()
      return request.method() === 'POST' && /\/api\/(room-stocktakes|room-inventories)$/.test(new URL(response.url()).pathname)
    })
    await page.getByTestId('create-room-inventory').click()
    const partialCreated = await (await partialCreateResponse).json()
    assert.ok(partialCreated.id ?? partialCreated.stocktake_id, '第二次盘点接口没有返回盘点编号')
    for (const item of smokeRows.slice(0, 2)) await recordEntry(item)
    await verifySummary(page, { registered: 2, pending: 3, found: 2, notFound: 0, locationMismatch: 0 })

    const partialCompleteResponse = page.waitForResponse((response) => response.request().method() === 'POST' && /\/(complete|finish)$/.test(new URL(response.url()).pathname))
    await page.getByTestId('complete-room-inventory').click()
    await partialCompleteResponse
    await page.getByText('已完成盘点', { exact: true }).waitFor({ state: 'visible' })
    await verifySummary(page, { registered: 2, pending: 3, found: 2, notFound: 0, locationMismatch: 0 })
    const unverified = page.locator('[data-testid="completed-inventory-unverified"] [data-testid^="unverified-entry-"]')
    assert.equal(await unverified.count(), 3, '完成后的未核实清单必须保留三件资产')
    for (const item of smokeRows.slice(2)) {
      const pendingEntry = page.getByTestId(`unverified-entry-${item.assetId}`)
      assert.match(await pendingEntry.locator('.inventory-expected-location').innerText(), /STK-101/, `${item.assetId} 未核实清单缺少预期位置`)
    }

    const [partialDownload] = await Promise.all([
      page.waitForEvent('download'),
      page.getByTestId('export-room-inventory').click(),
    ])
    const partialCsvPath = await partialDownload.path()
    assert.ok(partialCsvPath, '部分完成盘点没有生成 CSV 下载文件')
    const partialCsv = parseCsv(await readFile(partialCsvPath, 'utf8'))
    const [partialHeaders, ...partialValues] = partialCsv
    const partialAssetColumn = columnIndex(partialHeaders, ['资产编号'])
    const partialStatusColumn = columnIndex(partialHeaders, ['盘点状态', '状态', '差异类型'])
    const partialExpectedRoomColumn = columnIndex(partialHeaders, ['预期位置', '应在位置', '预期房间'])
    assert.equal(partialValues.length, 5, '部分完成盘点 CSV 必须包含快照中的五件资产')
    const partialExport = new Map(partialValues.map((row) => [row[partialAssetColumn], row]))
    const recordedAssetIds = new Set(smokeRows.slice(0, 2).map((item) => item.assetId))
    for (const item of smokeRows) {
      const row = partialExport.get(item.assetId)
      assert.ok(row, `部分完成盘点 CSV 缺少 ${item.assetId}`)
      assert.match(row[partialExpectedRoomColumn], /STK-101/, `${item.assetId} 部分完成盘点 CSV 预期位置不符`)
      const expectedStatus = recordedAssetIds.has(item.assetId) ? 'found' : 'pending'
      assert.equal(normalizeStatus(row[partialStatusColumn]), expectedStatus, `${item.assetId} 部分完成盘点 CSV 状态不符`)
    }
    console.log(`房间盘点浏览器冒烟通过：${ROOM_CODE} 五件资产、手机端筛选、断点续盘、完整与部分完成及 CSV 导出。`)
  } finally {
    await browser.close()
  }
}

run().catch((error) => {
  console.error(`房间盘点浏览器冒烟失败：${error.message}`)
  process.exitCode = 1
})
