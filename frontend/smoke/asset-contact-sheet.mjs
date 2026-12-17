import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { createWriteStream } from 'node:fs';
import { access, mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { finished } from 'node:stream/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const temporaryRoot = resolve(tmpdir());
const mode = process.env.SMOKE_CONTACT_SHEET_MODE || 'models';
assert.ok(['images', 'models'].includes(mode), 'SMOKE_CONTACT_SHEET_MODE 必须是 images 或 models');
const outputDir = resolve(process.argv[2] || process.env.SMOKE_OUTPUT_DIR || join(temporaryRoot, 'asset-contact-sheet-smoke'));
const outputRelative = relative(temporaryRoot, outputDir);
assert.ok(
  outputRelative && outputRelative !== '..' && !outputRelative.startsWith(`..${process.platform === 'win32' ? '\\' : '/'}`) && !isAbsolute(outputRelative),
  '输出目录必须是 $TMPDIR 中的子目录，不能在仓库中生成烟测产物。',
);
await mkdir(outputDir, { recursive: true });

const python = process.env.PYTHON || 'python3';
const workDir = await mkdtemp(join(temporaryRoot, 'asset-contact-sheet-work-'));
const username = 'contact-sheet-smoke-admin';
const password = randomBytes(24).toString('base64url');
const sessionSecret = randomBytes(32).toString('hex');
const browserErrors = [];
const checks = [];
const uploads = [];
const assets = [
  { id: 'EQ-STK-101-001', name: '研发工作站', model: join(repoRoot, 'backend/sample_data/models/workstation.obj') },
  { id: 'EQ-STK-101-002', name: '热成像巡检仪', model: join(workDir, 'camera.obj') },
];
const pngSignature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
let appUrl;
let backendLog;
let server;
let browser;
let serverError;
let failure;
let temporaryFilesRemoved = false;
let report = { mode, output_dir: outputDir };

function recordCheck(name) {
  checks.push({ name, status: 'PASS' });
}

function sha256(bytes) {
  return createHash('sha256').update(bytes).digest('hex');
}

function sanitized(value) {
  if (typeof value === 'string') {
    let result = value;
    for (const sensitive of [password, sessionSecret, username, workDir]) {
      result = result.split(sensitive).join('[redacted]');
    }
    return result
      .replace(/https?:\/\/(?:localhost|127(?:\.\d{1,3}){3}|\[::1\])(?::\d+)?/gi, '[local-app]')
      .replace(/\b127(?:\.\d{1,3}){3}\b|\blocalhost\b|\[::1\]/gi, '[loopback]');
  }
  if (Array.isArray(value)) return value.map(sanitized);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([key, entry]) => [key, sanitized(entry)]));
  }
  return value;
}

function assertPng(bytes, label) {
  assert.ok(bytes.length > 100 && bytes.subarray(0, 8).equals(pngSignature), `${label} 不是有效的非空 PNG`);
}

async function runLogged(command, args, logPath, options = {}) {
  const log = createWriteStream(logPath);
  try {
    const child = spawn(command, args, { cwd: repoRoot, ...options, stdio: ['ignore', 'pipe', 'pipe'] });
    child.stdout.pipe(log, { end: false });
    child.stderr.pipe(log, { end: false });
    const [code] = await once(child, 'close');
    assert.equal(code, 0, `${command} 执行失败，请检查 ${logPath}`);
  } finally {
    log.end();
    await finished(log);
  }
}

async function unusedPort() {
  const server = createServer();
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const { port } = server.address();
  await new Promise((accept, reject) => server.close((error) => error ? reject(error) : accept()));
  return port;
}

async function stopServer(server) {
  if (!server?.pid || server.exitCode !== null || server.signalCode !== null) return;
  const stopped = once(server, 'exit');
  server.kill('SIGTERM');
  await Promise.race([stopped, delay(10_000, undefined, { ref: false })]);
  if (server.exitCode === null && server.signalCode === null) {
    server.kill('SIGKILL');
    await stopped;
  }
}

function watchPage(page) {
  page.on('console', (message) => {
    if (message.type() === 'error') browserErrors.push(`console: ${message.text()}`);
  });
  page.on('pageerror', (error) => browserErrors.push(`page: ${error.stack || error.message}`));
}

function watchContext(context) {
  context.on('page', watchPage);
  context.on('response', (response) => {
    if (response.status() >= 500) browserErrors.push(`HTTP ${response.status()}: ${response.url()}`);
  });
}

async function displayedPixels(element) {
  await element.decode();
  const canvas = document.createElement('canvas');
  canvas.width = element.naturalWidth;
  canvas.height = element.naturalHeight;
  const drawing = canvas.getContext('2d');
  drawing.drawImage(element, 0, 0);
  const pixels = drawing.getImageData(0, 0, canvas.width, canvas.height).data;
  const digest = await crypto.subtle.digest('SHA-256', pixels);
  return {
    src: element.currentSrc,
    width: element.naturalWidth,
    height: element.naturalHeight,
    pixel_sha256: Array.from(new Uint8Array(digest), (value) => value.toString(16).padStart(2, '0')).join(''),
  };
}

async function readPreview(context, image, label, expectedPixels) {
  await image.waitFor({ state: 'visible' });
  await image.scrollIntoViewIfNeeded();
  let decoded;
  const deadline = Date.now() + 15_000;
  do {
    decoded = await image.evaluate(displayedPixels);
    if (!expectedPixels || decoded.pixel_sha256 === expectedPixels) break;
    await delay(100);
  } while (Date.now() < deadline);
  assert.ok(decoded.width > 0 && decoded.height > 0, `${label} 无法解码`);
  if (expectedPixels) assert.equal(decoded.pixel_sha256, expectedPixels, `${label} 显示的像素与原图片不符`);
  const response = await context.request.get(decoded.src);
  assert.equal(response.status(), 200, `${label} 获取失败`);
  assert.match(response.headers()['content-type'] || '', /^image\/png/, `${label} 内容类型错误`);
  const bytes = await response.body();
  assertPng(bytes, label);
  return { ...decoded, bytes, cache_control: response.headers()['cache-control'] || '' };
}

async function prepareModels() {
  const sourcePly = (await readFile(join(repoRoot, 'backend/sample_data/models/camera.ply'), 'utf8')).trim().split(/\r?\n/);
  const headerEnd = sourcePly.indexOf('end_header');
  const vertexCount = Number(sourcePly.find((line) => line.startsWith('element vertex ')).split(' ').at(-1));
  const faceCount = Number(sourcePly.find((line) => line.startsWith('element face ')).split(' ').at(-1));
  assert.ok(headerEnd > 0 && vertexCount > 0 && faceCount > 0, '相机样例 PLY 缺少有效几何数据');
  const vertices = sourcePly.slice(headerEnd + 1, headerEnd + 1 + vertexCount).map((line) => `v ${line}`);
  const faces = sourcePly.slice(headerEnd + 1 + vertexCount).map((line) => {
    const [count, ...indices] = line.trim().split(/\s+/).map(Number);
    assert.equal(indices.length, count, '相机样例 PLY 面的顶点数量不匹配');
    return `f ${indices.map((index) => index + 1).join(' ')}`;
  });
  assert.equal(faces.length, faceCount);
  await writeFile(assets[1].model, `${[...vertices, ...faces].join('\n')}\n`);
}

async function prepareImages() {
  await runLogged(python, ['-c', `
import hashlib
import json
import sys
from pathlib import Path
from PIL import Image, ImageDraw

destination = Path(sys.argv[1])
specifications = [
    ("contact-red.png", "PNG", (240, 160), (170, 32, 36), (255, 194, 37)),
    ("contact-blue.jpg", "JPEG", (160, 220), (24, 68, 171), (26, 209, 130)),
    ("contact-replacement.png", "PNG", (240, 160), (110, 28, 160), (247, 230, 54)),
]
fixtures = []
for filename, image_format, size, background, foreground in specifications:
    image = Image.new("RGB", size, background)
    drawing = ImageDraw.Draw(image)
    drawing.rectangle((12, 15, size[0] // 2, size[1] - 18), fill=foreground)
    drawing.ellipse((size[0] // 3, 28, size[0] - 12, size[1] - 30), fill=(245, 246, 249))
    drawing.line((0, size[1] - 1, size[0] - 1, 0), fill=(8, 21, 35), width=9)
    target = destination / filename
    image.save(target, format=image_format, **({"quality": 94, "subsampling": 0} if image_format == "JPEG" else {}))
    original = target.read_bytes()
    with Image.open(target) as decoded:
        pixels = decoded.convert("RGBA")
        fixtures.append({
            "filename": filename,
            "format": image_format,
            "width": decoded.width,
            "height": decoded.height,
            "bytes": len(original),
            "sha256": hashlib.sha256(original).hexdigest(),
            "pixel_sha256": hashlib.sha256(pixels.tobytes()).hexdigest(),
        })
(destination / "fixtures.json").write_text(json.dumps(fixtures), encoding="utf-8")
`, workDir], join(workDir, 'fixture.log'), { env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' } });
  return JSON.parse(await readFile(join(workDir, 'fixtures.json'), 'utf8'));
}

async function uploadInventoryImage(context, page, roomId, asset, fixture) {
  const uploadPath = `/api/assets/${asset.id}/original-file`;
  const uploaded = page.waitForResponse((response) => response.request().method() === 'PUT'
    && new URL(response.url()).pathname === uploadPath);
  let refreshedInventory;
  const refreshed = page.waitForResponse(async (response) => {
    if (response.request().method() !== 'GET'
      || new URL(response.url()).pathname !== `/api/rooms/${roomId}/inventory`
      || response.status() !== 200) return false;
    const inventory = await response.json();
    const refreshedAsset = inventory.assets.find((item) => item.asset_id === asset.id);
    if (refreshedAsset?.image_preview?.filename !== fixture.filename) return false;
    refreshedInventory = inventory;
    return true;
  });
  const [uploadResponse, inventoryResponse] = await Promise.all([
    uploaded,
    refreshed,
    page.getByLabel(`上传或替换资产 ${asset.id} 的原文件`).setInputFiles(join(workDir, fixture.filename)),
  ]);
  assert.equal(uploadResponse.status(), 200, `${asset.id} 原图片上传失败`);
  const result = await uploadResponse.json();
  assert.equal(result.asset_id, asset.id);
  assert.equal(result.file_name, fixture.filename);
  assert.equal(result.size, fixture.bytes);
  assert.equal(inventoryResponse.status(), 200, '上传后清单自动刷新失败');
  const inventory = refreshedInventory;
  const refreshedAsset = inventory.assets.find((item) => item.asset_id === asset.id);
  assert.equal(refreshedAsset?.image_preview?.filename, fixture.filename, '清单未返回对应原图片预览');
  assert.equal(refreshedAsset.image_preview.thumbnail_url, `${uploadPath}/thumbnail`);
  await page.getByTestId(`asset-contact-sheet-select-${asset.id}`).waitFor({ state: 'visible' });
  const original = await context.request.get(`${appUrl}${uploadPath}`);
  assert.equal(original.status(), 200, '上传原文件无法取回');
  assert.match(original.headers()['content-type'] || '', fixture.format === 'PNG' ? /^image\/png/ : /^image\/jpeg/);
  const originalBytes = await original.body();
  assert.ok(originalBytes.equals(await readFile(join(workDir, fixture.filename))), '原文件与页面上传的图片字节不符');
  assert.equal(sha256(originalBytes), fixture.sha256);
  uploads.push({ asset_id: asset.id, ...fixture, matches_uploaded_bytes: true, uploaded_through_inventory_input: true });
  asset.original = fixture;
  recordCheck(`${asset.id} 通过清单输入上传 ${fixture.format}，原文件字节和刷新元数据一致`);
}

async function verifyDetailNavigation(sourcePage, clickable, asset) {
  const [detail] = await Promise.all([
    sourcePage.waitForEvent('popup'),
    clickable.click(),
  ]);
  try {
    const detailPath = `/assets/${asset.id}`;
    await detail.waitForURL((url) => url.pathname === detailPath || url.pathname === '/auth/login', {
      waitUntil: 'domcontentloaded',
    });
    if (new URL(detail.url()).pathname === '/auth/login') {
      assert.equal(new URL(detail.url()).searchParams.get('next'), detailPath, '登录后应返回原资产详情');
      await detail.getByLabel('账号').fill(username);
      await detail.getByLabel('密码').fill(password);
      await Promise.all([
        detail.waitForURL((url) => url.pathname === detailPath, { waitUntil: 'domcontentloaded' }),
        detail.getByRole('button', { name: '登录', exact: true }).click(),
      ]);
    }
    const body = await detail.locator('body').innerText();
    assert.ok(body.includes(asset.id) && body.includes(asset.name), `${asset.id} 详情链接未打开对应资产`);
  } finally {
    await detail.close();
  }
}

async function savePreview(asset, preview) {
  asset.thumbnail = preview.bytes;
  asset.thumbnailUrl = preview.src;
  asset.width = preview.width;
  asset.height = preview.height;
  asset.pixel_sha256 = preview.pixel_sha256;
  asset.cache_control = preview.cache_control;
  await writeFile(join(outputDir, `${asset.id}-thumbnail.png`), preview.bytes);
}

async function verifySvgPaint(page, element, canvas, label, screenshotPath) {
  const bounds = await element.boundingBox();
  assert.ok(bounds && bounds.width > 0 && bounds.height > 0, `${label} 没有可见尺寸`);
  assert.ok(bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= canvas.width && bounds.y + bounds.height <= canvas.height, `${label} 被 SVG 画布裁切`);
  const clip = {
    x: Math.floor(bounds.x), y: Math.floor(bounds.y),
    width: Math.ceil(bounds.x + bounds.width) - Math.floor(bounds.x),
    height: Math.ceil(bounds.y + bounds.height) - Math.floor(bounds.y),
  };
  const visible = await page.screenshot({ clip, path: screenshotPath });
  await element.evaluate((node) => { node.style.visibility = 'hidden'; });
  let hidden;
  try {
    hidden = await page.screenshot({ clip });
  } finally {
    await element.evaluate((node) => { node.style.removeProperty('visibility'); });
  }
  assert.ok(!visible.equals(hidden), `${label} 未实际绘制到 PNG 中`);
}

try {
  const staticDir = resolve(process.env.SMOKE_STATIC_DIR || join(repoRoot, 'frontend/dist'));
  try {
    await access(join(staticDir, 'index.html'));
  } catch {
    throw new Error('缺少预构建生产前端，请先在 frontend 目录运行 npm run build；烟测不会构建或安装依赖。');
  }
  recordCheck('使用预构建生产前端，不构建、安装依赖或下载浏览器');
  const playwrightModule = process.env.SMOKE_PLAYWRIGHT_MODULE
    ? pathToFileURL(resolve(process.env.SMOKE_PLAYWRIGHT_MODULE)).href
    : 'playwright';
  const { chromium } = await import(playwrightModule);
  const fixtures = mode === 'images' ? await prepareImages() : null;
  if (mode === 'models') await prepareModels();
  appUrl = `http://127.0.0.1:${await unusedPort()}`;
  const serverArgs = ['-m', 'uvicorn', 'backend.app.main:app', '--host', '127.0.0.1', '--port', new URL(appUrl).port];
  backendLog = createWriteStream(join(workDir, 'backend.log'));
  server = spawn(python, serverArgs, {
    cwd: repoRoot,
    env: {
      ...process.env,
      PYTHONDONTWRITEBYTECODE: '1',
      SPATIAL_HUB_DB_PATH: join(workDir, 'contact-sheet.sqlite3'),
      SPATIAL_HUB_SESSION_SECRET: sessionSecret,
      SPATIAL_HUB_AUTH_USERS_JSON: JSON.stringify({ [username]: { password, role: 'admin' } }),
      SPATIAL_HUB_COOKIE_SECURE: 'false',
      SPATIAL_HUB_STATIC_DIR: staticDir,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  server.once('error', (error) => { serverError = error; });
  server.stdout.pipe(backendLog, { end: false });
  server.stderr.pipe(backendLog, { end: false });
  const deadline = Date.now() + 60_000;
  let ready = false;
  while (Date.now() < deadline) {
    if (serverError) throw serverError;
    assert.equal(server.exitCode, null, '临时后端启动后退出');
    try {
      ready = (await fetch(`${appUrl}/api/health`, { signal: AbortSignal.timeout(1000) })).ok;
      if (ready) break;
    } catch {}
    await delay(200);
  }
  assert.ok(ready, '后端启动超时');

  browser = await chromium.launch({
    headless: true,
    ...((process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || process.env.SMOKE_CHROMIUM)
      ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || process.env.SMOKE_CHROMIUM }
      : {}),
    args: ['--no-sandbox'],
  });
  const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 1100 } });
  watchContext(context);
  context.setDefaultTimeout(20_000);
  const page = await context.newPage();
  await page.goto(`${appUrl}/auth/login?next=/`, { waitUntil: 'domcontentloaded' });
  await page.getByLabel('账号').fill(username);
  await page.getByLabel('密码').fill(password);
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForURL(`${appUrl}/`);
  recordCheck('通过真实登录表单进入生产页面');

  if (mode === 'models') {
    for (const asset of assets) {
      await page.goto(`${appUrl}/assets/${asset.id}`);
      const form = page.locator('#asset-model-form');
      await form.locator('input[type="file"]').setInputFiles(asset.model);
      const uploaded = page.waitForResponse((response) => response.request().method() === 'PUT'
        && new URL(response.url()).pathname === `/api/assets/${asset.id}/model`);
      const [uploadResponse] = await Promise.all([
        uploaded,
        page.waitForNavigation({ waitUntil: 'load' }),
        form.getByRole('button', { name: /^(导入模型|替换模型)$/ }).click(),
      ]);
      assert.equal(uploadResponse.status(), 200, `${asset.id} 模型上传失败`);
      await readPreview(context, page.locator('#asset-model-preview img'), `${asset.name} 详情预览`);
      recordCheck(`${asset.id} 真实模型通过详情表单上传并生成 PNG`);
    }
  }

  await page.goto(`${appUrl}/`);
  await page.getByTestId('room-assets-tab').click();
  const roomPicker = page.getByLabel('选择房间');
  const roomValue = await roomPicker.locator('option').evaluateAll((options) =>
    options.find((option) => option.textContent.trim().startsWith('STK-101 ·'))?.value);
  assert.ok(roomValue, '找不到脱敏样例房间 STK-101');
  await roomPicker.selectOption(roomValue);
  const sheet = page.getByTestId('asset-contact-sheet');
  const downloadButton = page.getByTestId('download-asset-contact-sheet');
  await downloadButton.waitFor({ state: 'visible' });
  assert.equal(await downloadButton.isDisabled(), true, '未选择设备时应禁用下载');
  recordCheck('真实房间清单加载，未选择设备时禁用下载');

  if (mode === 'images') {
    const selectVisibleImages = page.getByTestId('asset-contact-sheet-select-visible-images');
    await selectVisibleImages.waitFor({ state: 'visible' });
    assert.equal(await selectVisibleImages.isDisabled(), true, '没有原图片时应禁用批量联系表选择');
    assert.equal(await selectVisibleImages.isChecked(), false, '没有原图片时不应勾选批量联系表选择');
    recordCheck('当前房间没有原图片时，表头批量联系表选择禁用');
    for (const [index, asset] of assets.entries()) {
      await uploadInventoryImage(context, page, roomValue, asset, fixtures[index]);
    }
    assert.equal(await selectVisibleImages.isEnabled(), true, '上传原图片后应启用批量联系表选择');
    for (const selected of [true, false, true]) {
      if (selected) await selectVisibleImages.check();
      else await selectVisibleImages.uncheck();
      assert.equal(await selectVisibleImages.isChecked(), selected, '表头批量联系表勾选状态不正确');
      assert.deepEqual(
        (await sheet.locator('.contact-sheet-card .asset-id').allTextContents()).map((assetId) => assetId.trim()).sort(),
        selected ? assets.map((asset) => asset.id).sort() : [],
        selected ? '一次批量选择应仅生成全部两张图片卡片' : '取消批量选择应清空联系表卡片',
      );
      for (const asset of assets) {
        assert.equal(await page.getByTestId(`asset-contact-sheet-select-${asset.id}`).isChecked(), selected, `${asset.id} 行勾选未跟随批量选择`);
      }
      assert.equal(await downloadButton.isDisabled(), !selected, '下载按钮未跟随批量联系表选择');
    }
    report.bulk_selection = {
      scope: 'visible-images',
      selected_asset_ids: assets.map((asset) => asset.id),
      selected_count: assets.length,
      clears_on_uncheck: true,
      restores_on_recheck: true,
    };
    recordCheck('通过真实表头一次选择两张原图片，取消清空并可重新批量选择，行勾选和下载状态同步');
  }

  for (const [index, asset] of assets.entries()) {
    const row = page.locator('.asset-table tbody tr').filter({ hasText: asset.id });
    assert.ok((await row.innerText()).includes(asset.name), `${asset.id} 清单名称不正确`);
    let tablePreview;
    if (mode === 'models') {
      tablePreview = await readPreview(context, row.locator('.asset-model-preview img'), `${asset.name} 清单缩略图`);
      await page.getByTestId(`asset-contact-sheet-select-${asset.id}`).check();
    }
    assert.equal(await page.getByTestId(`asset-contact-sheet-select-${asset.id}`).isChecked(), true, `${asset.id} 未加入联系表选择`);
    const card = sheet.locator('.contact-sheet-card').filter({ hasText: asset.id });
    assert.equal((await card.locator('strong').textContent()).trim(), asset.name);
    assert.equal((await card.locator('.asset-id').textContent()).trim(), asset.id);
    const selectedPreview = await readPreview(context, card.locator('img'), `${asset.name} 联系表预览`, asset.original?.pixel_sha256);
    if (tablePreview) assert.ok(selectedPreview.bytes.equals(tablePreview.bytes), `${asset.name} 联系表缩略图与清单资产不对应`);
    if (asset.original) {
      assert.equal(selectedPreview.width, asset.original.width);
      assert.equal(selectedPreview.height, asset.original.height);
      assert.match(selectedPreview.cache_control, /(?:^|,)\s*no-store(?:\s*|,|$)/i, '图片缩略图应禁止缓存');
    }
    await savePreview(asset, selectedPreview);
    recordCheck(`${asset.id} 名称、编号和已解码缩略图像素对应`);
    assert.equal(new URL(await card.locator('a').getAttribute('href'), appUrl).pathname, `/assets/${asset.id}`);
    await verifyDetailNavigation(page, card.locator(index === 0 ? 'img' : 'strong'), asset);
    recordCheck(`${asset.id} 联系表${index === 0 ? '缩略图' : '名称'}真实打开资产详情`);
  }
  assert.equal(await sheet.locator('.contact-sheet-card').count(), assets.length, '联系表预览数量与所选资产数量不符');
  assert.notEqual(assets[0].pixel_sha256, assets[1].pixel_sha256, '两个真实资产应显示不同像素内容');
  assert.ok(!assets[0].thumbnail.equals(assets[1].thumbnail), '两个真实资产应生成不同缩略图');
  recordCheck('两项所选资产具有不同的真实 PNG 内容与像素');

  if (mode === 'images') {
    await sheet.screenshot({ path: join(outputDir, 'contact-sheet-before-replacement.png') });
    const asset = assets[0];
    const previous = { url: asset.thumbnailUrl, pixels: asset.pixel_sha256, width: asset.width, height: asset.height };
    await writeFile(join(outputDir, `${asset.id}-thumbnail-before-replacement.png`), asset.thumbnail);
    let navigations = 0;
    page.on('framenavigated', (frame) => { if (frame === page.mainFrame()) navigations += 1; });
    await uploadInventoryImage(context, page, roomValue, asset, fixtures[2]);
    const card = sheet.locator('.contact-sheet-card').filter({ hasText: asset.id });
    const updated = await readPreview(context, card.locator('img'), `${asset.name} 替换后预览`, fixtures[2].pixel_sha256);
    assert.equal(new URL(updated.src).pathname, new URL(previous.url).pathname, '替换图片应保持原缩略图路径');
    assert.notEqual(new URL(updated.src).searchParams.get('contact_sheet_version'), new URL(previous.url).searchParams.get('contact_sheet_version'), '替换图片应刷新缩略图版本');
    assert.equal(updated.width, previous.width);
    assert.equal(updated.height, previous.height);
    assert.notEqual(updated.pixel_sha256, previous.pixels, '替换原图片后浏览器仍显示旧像素');
    assert.match(updated.cache_control, /(?:^|,)\s*no-store(?:\s*|,|$)/i);
    assert.equal(navigations, 0, '替换图片期间不应刷新或导航主页面');
    assert.equal(await sheet.locator('.contact-sheet-card').count(), assets.length, '替换图片后丢失联系表选择');
    assert.equal(await page.getByTestId(`asset-contact-sheet-select-${asset.id}`).isChecked(), true);
    await savePreview(asset, updated);
    report.replacement = {
      asset_id: asset.id,
      thumbnail_path: new URL(updated.src).pathname,
      stable_thumbnail_path: true,
      refresh_version_changed: true,
      before_pixel_sha256: previous.pixels,
      after_pixel_sha256: updated.pixel_sha256,
      main_frame_navigations: navigations,
      browser_pixels_updated_without_reload: true,
      cache_control: updated.cache_control,
    };
    recordCheck('同尺寸原图片替换后，稳定 URL 无缓存且浏览器像素自动更新，无页面刷新');
  }
  await sheet.screenshot({ path: join(outputDir, 'contact-sheet-ui.png') });

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    downloadButton.click(),
  ]);
  assert.match(download.suggestedFilename(), /\.svg$/i);
  const svgPath = join(outputDir, 'contact-sheet.svg');
  await download.saveAs(svgPath);
  assert.equal(await download.failure(), null);
  const svgSource = await readFile(svgPath, 'utf8');
  assert.ok(!svgSource.includes('EQ-STK-101-003'), '下载中包含未选中的资产');
  recordCheck('通过页面下载 SVG，且仅包含所选资产');

  const linkedSvgPage = await context.newPage();
  await linkedSvgPage.goto(pathToFileURL(svgPath).href);
  assert.equal(await linkedSvgPage.locator('svg > a').count(), assets.length, 'SVG 缺少资产详情链接');
  for (const [index, asset] of assets.entries()) {
    const link = linkedSvgPage.locator('svg > a').nth(index);
    assert.equal(new URL(await link.getAttribute('href'), appUrl).pathname, `/assets/${asset.id}`);
    await verifyDetailNavigation(linkedSvgPage, link.locator('image'), asset);
  }
  await linkedSvgPage.close();
  recordCheck('下载 SVG 中的每个缩略图链接真实打开对应资产详情');

  const offline = await browser.newContext({ offline: true, serviceWorkers: 'block', viewport: { width: 1000, height: 700 } });
  watchContext(offline);
  const externalRequests = [];
  offline.on('request', (request) => {
    if (!/^(?:file|data):/.test(request.url())) externalRequests.push(request.url());
  });
  const svgPage = await offline.newPage();
  await svgPage.goto(pathToFileURL(svgPath).href);
  const documentInfo = await svgPage.evaluate(async () => {
    await document.fonts.ready;
    const root = document.documentElement;
    const viewBox = root.viewBox?.baseVal;
    return {
      valid: root.localName === 'svg' && !document.querySelector('parsererror'),
      unsafeCount: document.querySelectorAll('script, foreignObject').length,
      width: viewBox?.width,
      height: viewBox?.height,
      imageCount: root.querySelectorAll('image').length,
      groups: Array.from(document.querySelectorAll('svg > a > g, svg > g')).map((group) => ({
        title: group.querySelector('title')?.textContent,
        texts: Array.from(group.querySelectorAll('text')).map((text) => text.textContent),
        image: group.querySelector('image')?.getAttribute('href'),
        detail: group.parentElement.localName === 'a' ? group.parentElement.getAttribute('href') : null,
      })),
    };
  });
  assert.equal(documentInfo.valid, true, '下载文件不是可解析 SVG');
  assert.equal(documentInfo.unsafeCount, 0, 'SVG 不应包含脚本或外部 HTML');
  assert.equal(documentInfo.groups.length, assets.length, '下载 SVG 资产数量与所选资产数量不符');
  assert.equal(documentInfo.imageCount, assets.length, '下载 SVG 内嵌图片数量与所选资产数量不符');
  assert.ok(documentInfo.width > 0 && documentInfo.height > 0);
  recordCheck('下载 SVG 结构可解析、画布非空且不包含脚本或外部 HTML');
  await svgPage.setViewportSize({ width: documentInfo.width, height: documentInfo.height });

  const verifiedAssets = [];
  for (const [index, asset] of assets.entries()) {
    const groupInfo = documentInfo.groups[index];
    assert.equal(groupInfo.title, `${asset.name} · ${asset.id}`);
    assert.deepEqual(groupInfo.texts, [asset.name, asset.id], `${asset.id} 缺少完整可见名称或编号`);
    assert.equal(new URL(groupInfo.detail, appUrl).pathname, `/assets/${asset.id}`);
    assert.match(groupInfo.image, /^data:image\/png;base64,/);
    assert.ok(Buffer.from(groupInfo.image.split(',')[1], 'base64').equals(asset.thumbnail), `${asset.id} 下载图片与原缩略图不匹配`);
    const decoded = await svgPage.evaluate(async (source) => {
      const image = new Image();
      image.src = source;
      await image.decode();
      return image.naturalWidth > 0 && image.naturalHeight > 0;
    }, groupInfo.image);
    assert.equal(decoded, true, `${asset.id} 内嵌 PNG 无法解码`);

    const group = svgPage.locator('svg > a > g, svg > g').nth(index);
    await verifySvgPaint(svgPage, group.locator('image'), documentInfo, `${asset.name} 图片`, join(outputDir, `${asset.id}-image.png`));
    await verifySvgPaint(svgPage, group.locator('text').first(), documentInfo, `${asset.name} 名称`, join(outputDir, `${asset.id}-name.png`));
    await verifySvgPaint(svgPage, group.locator('text').nth(1), documentInfo, `${asset.id} 编号`, join(outputDir, `${asset.id}-id.png`));
    verifiedAssets.push({
      asset_id: asset.id,
      name: asset.name,
      thumbnail_bytes: asset.thumbnail.length,
      thumbnail_width: asset.width,
      thumbnail_height: asset.height,
      thumbnail_sha256: sha256(asset.thumbnail),
      pixel_sha256: asset.pixel_sha256,
      thumbnail_path: new URL(asset.thumbnailUrl).pathname,
      cache_control: asset.cache_control,
      original: asset.original || null,
      detail_path: `/assets/${asset.id}`,
      svg_embedded_png_matches_thumbnail: true,
      thumbnail_visible_in_png: true,
      name_visible_in_png: true,
      id_visible_in_png: true,
    });
    recordCheck(`${asset.id} 离线 SVG 内嵌 PNG 字节一致，图片、完整名称和编号实际绘制且不裁切`);
  }
  const renderedPngPath = join(outputDir, 'contact-sheet.png');
  await svgPage.screenshot({ path: renderedPngPath, timeout: 15_000 });
  assertPng(await readFile(renderedPngPath), '联系表离线截图');
  assert.deepEqual(externalRequests, [], '离线 SVG 仍依赖外部资源');
  await offline.close();
  recordCheck('离线打开下载 SVG，全部图片可解码并生成 PNG，无外部资源请求');
  assert.deepEqual(browserErrors, [], `浏览器错误：\n${browserErrors.join('\n')}`);
  recordCheck('全部页面无 console.error、pageerror 或 HTTP 5xx');
  report = {
    ...report,
    download: { filename: download.suggestedFilename(), path: 'contact-sheet.svg', asset_count: verifiedAssets.length },
    offline_render: true,
    png: { path: 'contact-sheet.png', width: documentInfo.width, height: documentInfo.height },
    external_requests: externalRequests,
    uploads,
    assets: verifiedAssets,
  };
} catch (error) {
  failure = error;
} finally {
  for (const cleanup of [
    () => browser?.close(),
    () => stopServer(server),
    async () => { if (backendLog) { backendLog.end(); await finished(backendLog); } },
    async () => { await rm(workDir, { recursive: true, force: true }); temporaryFilesRemoved = true; },
  ]) {
    try {
      await cleanup();
    } catch (error) {
      failure ||= error;
    }
  }
  if (browserErrors.length) failure ||= new Error(`浏览器错误：\n${browserErrors.join('\n')}`);
  report = sanitized({
    ...report,
    status: failure ? 'FAIL' : 'PASS',
    ...(failure ? { error: failure.stack || failure.message || String(failure) } : {}),
    checks_passed: checks.length,
    checks_total: checks.length,
    checks,
    temporary_files_removed: temporaryFilesRemoved,
    browser_errors: {
      console: browserErrors.filter((error) => error.startsWith('console:')),
      page: browserErrors.filter((error) => error.startsWith('page:')),
      http_5xx: browserErrors.filter((error) => error.startsWith('HTTP ')),
    },
  });
  await writeFile(join(outputDir, 'report.json'), `${JSON.stringify(report, null, 2)}\n`);
  await writeFile(join(outputDir, 'browser-errors.json'), `${JSON.stringify(sanitized(browserErrors), null, 2)}\n`);
}

if (failure) {
  console.error(`FAIL：联系表烟测失败：${sanitized(failure.message || String(failure))}；报告：${outputDir}`);
  process.exitCode = 1;
} else {
  console.log(`PASS：联系表烟测 ${checks.length}/${checks.length} 项通过（${mode === 'images' ? '真实原图片' : '真实模型'}），产物：${outputDir}`);
  for (const asset of report.assets) {
    const originalEvidence = asset.original
      ? `${asset.original.format} 原图片 ${asset.original.width}×${asset.original.height} / ${asset.original.bytes} 字节 → `
      : '真实模型 → ';
    console.log(`${asset.asset_id}：${originalEvidence}PNG 缩略图 ${asset.thumbnail_width}×${asset.thumbnail_height} / ${asset.thumbnail_bytes} 字节，中文名与离线 SVG/PNG 已验证`);
  }
  console.log(`VERIFIED_CONTACT_SHEET_JSON=${JSON.stringify(report)}`);
}
