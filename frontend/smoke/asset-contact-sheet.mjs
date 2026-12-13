import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { createWriteStream } from 'node:fs';
import { access, mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const temporaryRoot = resolve(tmpdir());
const outputDir = process.argv[2]
  ? resolve(process.argv[2])
  : await mkdtemp(join(temporaryRoot, 'asset-contact-sheet-'));
const outputRelative = relative(temporaryRoot, outputDir);
assert.ok(
  outputRelative && outputRelative !== '..' && !outputRelative.startsWith(`..${process.platform === 'win32' ? '\\' : '/'}`) && !isAbsolute(outputRelative),
  '输出目录必须是 $TMPDIR 中的子目录，不能在仓库中生成烟测产物。',
);
await mkdir(outputDir, { recursive: true });

const playwrightModule = process.env.SMOKE_PLAYWRIGHT_MODULE
  ? pathToFileURL(resolve(process.env.SMOKE_PLAYWRIGHT_MODULE)).href
  : 'playwright';
const { chromium } = await import(playwrightModule);
const python = process.env.PYTHON || 'python3';
const browserErrors = [];
const assets = [
  { id: 'EQ-STK-101-001', name: '研发工作站', model: join(repoRoot, 'backend/sample_data/models/workstation.obj') },
  { id: 'EQ-STK-101-002', name: '热成像巡检仪', model: join(outputDir, 'camera.obj') },
];
const pngSignature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);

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
  if (!server || server.exitCode !== null || server.signalCode !== null) return;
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
  page.on('response', (response) => {
    if (response.status() >= 500) browserErrors.push(`HTTP ${response.status()}: ${response.url()}`);
  });
}

async function readPreview(context, image, label) {
  await image.waitFor({ state: 'visible' });
  const decoded = await image.evaluate(async (element) => {
    await element.decode();
    return { src: element.currentSrc, width: element.naturalWidth, height: element.naturalHeight };
  });
  assert.ok(decoded.width > 0 && decoded.height > 0, `${label} 无法解码`);
  const response = await context.request.get(decoded.src);
  assert.equal(response.status(), 200, `${label} 获取失败`);
  assert.match(response.headers()['content-type'] || '', /^image\/png/, `${label} 内容类型错误`);
  const bytes = await response.body();
  assertPng(bytes, label);
  return { ...decoded, bytes };
}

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

const staticDir = process.env.SMOKE_STATIC_DIR
  ? resolve(process.env.SMOKE_STATIC_DIR)
  : join(outputDir, 'dist');
if (!process.env.SMOKE_STATIC_DIR) {
  await runLogged('npm', ['run', 'build', '--', '--outDir', staticDir], join(outputDir, 'build.log'), {
    cwd: join(repoRoot, 'frontend'),
    env: { ...process.env, VITE_API_BASE_URL: '' },
  });
}
await access(join(staticDir, 'index.html'));

const username = 'contact-sheet-smoke-admin';
const password = randomBytes(24).toString('base64url');
const appUrl = `http://127.0.0.1:${await unusedPort()}`;
const serverArgs = ['-m', 'uvicorn', 'backend.app.main:app', '--host', '127.0.0.1', '--port', new URL(appUrl).port];
const backendLog = createWriteStream(join(outputDir, 'backend.log'));
let server;
let browser;
let serverError;
let report;

try {
  server = spawn(python, serverArgs, {
    cwd: repoRoot,
    env: {
      ...process.env,
      SPATIAL_HUB_DB_PATH: join(outputDir, 'contact-sheet.sqlite3'),
      SPATIAL_HUB_SESSION_SECRET: randomBytes(32).toString('hex'),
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
    assert.equal(server.exitCode, null, `后端已退出，请检查 ${join(outputDir, 'backend.log')}`);
    try {
      ready = (await fetch(`${appUrl}/api/health`, { signal: AbortSignal.timeout(1000) })).ok;
      if (ready) break;
    } catch {}
    await delay(200);
  }
  assert.ok(ready, '后端启动超时');

  browser = await chromium.launch({
    headless: true,
    ...(process.env.SMOKE_CHROMIUM ? { executablePath: process.env.SMOKE_CHROMIUM } : {}),
    args: ['--no-sandbox'],
  });
  const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 1100 } });
  context.on('page', watchPage);
  const page = await context.newPage();
  await page.goto(`${appUrl}/auth/login?next=/`, { waitUntil: 'domcontentloaded' });
  await page.getByLabel('账号').fill(username);
  await page.getByLabel('密码').fill(password);
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await page.waitForURL(`${appUrl}/`);

  for (const asset of assets) {
    await page.goto(`${appUrl}/assets/${asset.id}`);
    const form = page.locator('#asset-model-form');
    await form.locator('input[type="file"]').setInputFiles(asset.model);
    const uploaded = page.waitForResponse((response) => response.request().method() === 'PUT'
      && new URL(response.url()).pathname === `/api/assets/${asset.id}/model`);
    await Promise.all([
      page.waitForNavigation({ waitUntil: 'load' }),
      form.getByRole('button', { name: /^(导入模型|替换模型)$/ }).click(),
    ]);
    assert.equal((await uploaded).status(), 200, `${asset.id} 模型上传失败`);
    await readPreview(context, page.locator('#asset-model-preview img'), `${asset.name} 详情预览`);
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

  for (const asset of assets) {
    const row = page.locator('.asset-table tbody tr').filter({ hasText: asset.id });
    assert.ok((await row.innerText()).includes(asset.name), `${asset.id} 清单名称不正确`);
    const preview = await readPreview(context, row.locator('.asset-model-preview img'), `${asset.name} 清单缩略图`);
    asset.thumbnail = preview.bytes;
    asset.thumbnailUrl = preview.src;
    asset.width = preview.width;
    asset.height = preview.height;
    await writeFile(join(outputDir, `${asset.id}-thumbnail.png`), preview.bytes);
    await page.getByTestId(`asset-contact-sheet-select-${asset.id}`).check();
    const card = sheet.locator('.contact-sheet-card').filter({ hasText: asset.id });
    assert.equal((await card.locator('strong').textContent()).trim(), asset.name);
    const selectedPreview = await readPreview(context, card.locator('img'), `${asset.name} 联系表预览`);
    assert.ok(selectedPreview.bytes.equals(asset.thumbnail), `${asset.name} 联系表缩略图与清单资产不对应`);
  }
  assert.equal(await sheet.locator('.contact-sheet-card').count(), 2);
  assert.ok(!assets[0].thumbnail.equals(assets[1].thumbnail), '两个真实模型应生成不同缩略图');
  await sheet.screenshot({ path: join(outputDir, 'contact-sheet-ui.png') });

  const downloaded = page.waitForEvent('download');
  await downloadButton.click();
  const download = await downloaded;
  assert.match(download.suggestedFilename(), /\.svg$/i);
  const svgPath = join(outputDir, 'contact-sheet.svg');
  await download.saveAs(svgPath);
  assert.equal(await download.failure(), null);
  const svgSource = await readFile(svgPath, 'utf8');
  assert.ok(!svgSource.includes('EQ-STK-101-003'), '下载中包含未选中的资产');

  const offline = await browser.newContext({ offline: true, serviceWorkers: 'block', viewport: { width: 1000, height: 700 } });
  offline.on('page', watchPage);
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
      groups: Array.from(document.querySelectorAll('svg > g')).map((group) => ({
        title: group.querySelector('title')?.textContent,
        texts: Array.from(group.querySelectorAll('text')).map((text) => text.textContent),
        image: group.querySelector('image')?.getAttribute('href'),
      })),
    };
  });
  assert.equal(documentInfo.valid, true, '下载文件不是可解析 SVG');
  assert.equal(documentInfo.unsafeCount, 0, 'SVG 不应包含脚本或外部 HTML');
  assert.equal(documentInfo.groups.length, assets.length);
  assert.ok(documentInfo.width > 0 && documentInfo.height > 0);
  await svgPage.setViewportSize({ width: documentInfo.width, height: documentInfo.height });

  const verifiedAssets = [];
  for (const [index, asset] of assets.entries()) {
    const groupInfo = documentInfo.groups[index];
    assert.equal(groupInfo.title, `${asset.name} · ${asset.id}`);
    assert.deepEqual(groupInfo.texts, [asset.name, asset.id], `${asset.id} 缺少完整可见名称或编号`);
    assert.match(groupInfo.image, /^data:image\/png;base64,/);
    assert.ok(Buffer.from(groupInfo.image.split(',')[1], 'base64').equals(asset.thumbnail), `${asset.id} 下载图片与原缩略图不匹配`);
    const decoded = await svgPage.evaluate(async (source) => {
      const image = new Image();
      image.src = source;
      await image.decode();
      return image.naturalWidth > 0 && image.naturalHeight > 0;
    }, groupInfo.image);
    assert.equal(decoded, true, `${asset.id} 内嵌 PNG 无法解码`);

    const name = svgPage.locator('svg > g').nth(index).locator('text').first();
    const bounds = await name.boundingBox();
    assert.ok(bounds && bounds.width > 0 && bounds.height > 0, `${asset.name} 文本没有可见尺寸`);
    assert.ok(bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= documentInfo.width && bounds.y + bounds.height <= documentInfo.height, `${asset.name} 被 SVG 画布裁切`);
    const clip = {
      x: Math.floor(bounds.x), y: Math.floor(bounds.y),
      width: Math.ceil(bounds.x + bounds.width) - Math.floor(bounds.x),
      height: Math.ceil(bounds.y + bounds.height) - Math.floor(bounds.y),
    };
    const visible = await svgPage.screenshot({ clip, path: join(outputDir, `${asset.id}-name.png`) });
    await name.evaluate((element) => { element.style.visibility = 'hidden'; });
    let hidden;
    try {
      hidden = await svgPage.screenshot({ clip });
    } finally {
      await name.evaluate((element) => { element.style.removeProperty('visibility'); });
    }
    assert.ok(!visible.equals(hidden), `${asset.name} 未实际绘制到 PNG 中`);
    verifiedAssets.push({
      asset_id: asset.id,
      name: asset.name,
      thumbnail_bytes: asset.thumbnail.length,
      thumbnail_width: asset.width,
      thumbnail_height: asset.height,
      name_visible_in_png: true,
    });
  }
  const renderedPngPath = join(outputDir, 'contact-sheet.png');
  await svgPage.screenshot({ path: renderedPngPath, timeout: 15_000 });
  assertPng(await readFile(renderedPngPath), '联系表离线截图');
  assert.deepEqual(externalRequests, [], '离线 SVG 仍依赖外部资源');
  assert.deepEqual(browserErrors, [], `浏览器错误：\n${browserErrors.join('\n')}`);
  report = {
    status: 'PASS',
    output_dir: outputDir,
    backend: { command: [python, ...serverArgs].join(' '), url: appUrl, isolated_port: Number(new URL(appUrl).port) },
    download: { filename: download.suggestedFilename(), path: svgPath },
    offline_render: true,
    png: { path: renderedPngPath, width: documentInfo.width, height: documentInfo.height },
    external_requests: externalRequests,
    browser_errors: {
      console: browserErrors.filter((error) => error.startsWith('console:')),
      page: browserErrors.filter((error) => error.startsWith('page:')),
      http_5xx: browserErrors.filter((error) => error.startsWith('HTTP ')),
    },
    assets: verifiedAssets,
  };
  await writeFile(join(outputDir, 'report.json'), `${JSON.stringify(report, null, 2)}\n`);
} finally {
  try {
    await browser?.close();
  } finally {
    await stopServer(server);
    backendLog.end();
    await writeFile(join(outputDir, 'browser-errors.json'), `${JSON.stringify(browserErrors, null, 2)}\n`);
  }
}

console.log(`PASS：两个不同真实模型的缩略图、中文名及离线 SVG/PNG 均已验证：${outputDir}`);
console.log(`VERIFIED_CONTACT_SHEET_JSON=${JSON.stringify(report)}`);
