import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdir, readFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const [appUrl, outputArg] = process.argv.slice(2);
const username = process.env.SPATIAL_HUB_SMOKE_USERNAME;
const password = process.env.SPATIAL_HUB_SMOKE_PASSWORD;
if (!appUrl || !outputArg || !username || !password) {
  throw new Error(
    '用法：SPATIAL_HUB_SMOKE_USERNAME=账号 SPATIAL_HUB_SMOKE_PASSWORD=密码 node frontend/smoke/asset-labels.mjs <应用地址> <PDF输出路径>',
  );
}

const outputPath = resolve(outputArg);
const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const assetIds = ['EQ-A105-001', 'EQ-STK-101-002', 'EQ-STK-101-004'];
await mkdir(dirname(outputPath), { recursive: true });
const launchOptions = process.env.SMOKE_CHROMIUM
  ? { executablePath: process.env.SMOKE_CHROMIUM, args: ['--no-sandbox'] }
  : {};
const browser = await chromium.launch({ ...launchOptions, headless: true });

try {
  const page = await browser.newPage({ acceptDownloads: true });
  const browserErrors = [];
  page.on('console', (message) => {
    if (message.type() === 'error') browserErrors.push(`console: ${message.text()}`);
  });
  page.on('pageerror', (error) => browserErrors.push(`page: ${error.stack ?? error.message}`));
  page.on('response', (response) => {
    if (response.status() >= 500) {
      browserErrors.push(`HTTP ${response.status()}: ${response.url()}`);
    }
  });
  await page.goto(new URL('/auth/login?next=/', appUrl).href, { waitUntil: 'domcontentloaded' });
  await page.getByLabel('账号').fill(username);
  await page.getByLabel('密码').fill(password);
  await page.getByRole('button', { name: '登录' }).click();

  await page.getByRole('button', { name: '资产借还与到期', exact: true }).click();
  await page.getByLabel('按房间筛选').waitFor();
  const roomFilter = page.getByLabel('按房间筛选');
  const selectRoom = async (roomCode) => {
    const roomValue = await roomFilter.locator('option').evaluateAll((options, code) => {
      const room = options.find((option) => option.textContent.trim().startsWith(`${code} ·`));
      return room?.value ?? null;
    }, roomCode);
    assert.ok(roomValue, `真实资产列表中没有房间 ${roomCode}`);
    await roomFilter.selectOption(roomValue);
  };
  const selectAsset = async (assetId) => {
    const checkbox = page.getByLabel(`勾选 ${assetId} 打印标签`, { exact: true });
    await checkbox.waitFor({ state: 'visible' });
    await checkbox.check();
  };

  await selectRoom('A105');
  await selectAsset('EQ-A105-001');
  await selectRoom('STK-101');
  await selectAsset('EQ-STK-101-001');
  await selectAsset('EQ-STK-101-002');
  await page.getByText('已勾选 3 台', { exact: true }).waitFor();
  await page.getByTestId('print-selected-asset-labels').click();

  const dialog = page.getByRole('dialog', { name: '批量打印资产二维码标签' });
  await dialog.waitFor();
  const preview = dialog.getByRole('region', { name: '打印预览' });
  await page.waitForFunction(() => {
    const heading = document.querySelector('.label-preview-heading > span');
    return heading?.textContent?.startsWith('第 1 / 1 页')
      && document.querySelectorAll('[aria-label="打印预览"] .label-preview-item').length === 27;
  });
  const firstPageSlots = await preview.locator('.label-preview-item').count();
  assert.equal(firstPageSlots, 27, 'A4 标签预览应显示 27 个网格位置');

  const readPreviewSlots = () => preview.locator('.label-preview-item').evaluateAll((items) =>
    items.map((item) => {
      if (item.classList.contains('empty')) return null;
      const assetCode = item.querySelector('.label-preview-copy span')?.textContent ?? '';
      return assetCode.replace(/^资产编号\s*/, '').trim();
    }),
  );
  const expectPreviewPage = async (pageNumber, expectedSlots) => {
    await page.waitForFunction((number) => {
      const heading = document.querySelector('.label-preview-heading > span');
      return heading?.textContent?.startsWith(`第 ${number} / 2 页`);
    }, pageNumber);
    assert.deepEqual(await readPreviewSlots(), expectedSlots, `预览第 ${pageNumber} 页的标签格位不正确`);
  };

  const startingPosition = dialog.getByLabel('首张标签位置');
  await startingPosition.selectOption('26');
  const firstPageSlotsWithLabels = Array.from({ length: firstPageSlots }, () => null);
  firstPageSlotsWithLabels[25] = assetIds[0];
  firstPageSlotsWithLabels[26] = assetIds[1];
  await expectPreviewPage(1, firstPageSlotsWithLabels);

  const pagination = preview.getByRole('navigation', { name: '预览分页' });
  const previousPage = pagination.getByRole('button', { name: '上一页' });
  const nextPage = pagination.getByRole('button', { name: '下一页' });
  assert.equal(await previousPage.isDisabled(), true, '第一页的“上一页”按钮应禁用');
  assert.equal(await nextPage.isDisabled(), false, '第一页的“下一页”按钮应启用');

  await nextPage.click();
  const secondPageSlots = Array.from({ length: firstPageSlots }, () => null);
  secondPageSlots[0] = assetIds[2];
  await expectPreviewPage(2, secondPageSlots);
  assert.equal(await previousPage.isDisabled(), false, '第二页的“上一页”按钮应启用');
  assert.equal(await nextPage.isDisabled(), true, '最后一页的“下一页”按钮应禁用');

  await previousPage.click();
  await expectPreviewPage(1, firstPageSlotsWithLabels);

  const downloadButton = page.getByTestId('download-asset-label-pdf');
  await page.waitForFunction(() => {
    const button = document.querySelector('[data-testid="download-asset-label-pdf"]');
    return button && !button.disabled;
  });
  const downloadEvent = page.waitForEvent('download', { timeout: 60_000 });
  await downloadButton.click();
  const download = await downloadEvent;
  await download.saveAs(outputPath);
  const pdf = await readFile(outputPath);
  assert.ok(pdf.subarray(0, 5).equals(Buffer.from('%PDF-')), '下载内容不是有效 PDF');

  const verifier = spawnSync(
    process.env.PYTHON ?? 'python3',
    [
      'scripts/smoke-asset-labels.py',
      '--api-url',
      appUrl,
      '--application-base-url',
      appUrl,
      '--asset-ids',
      assetIds.join(','),
      '--start-position',
      '26',
      '--verify-pdf',
      outputPath,
    ],
    {
      cwd: repoRoot,
      encoding: 'utf8',
      env: process.env,
    },
  );
  if (verifier.error) throw verifier.error;
  assert.equal(
    verifier.status,
    0,
    `标签二维码解码或资产详情检查失败：\n${verifier.stdout}\n${verifier.stderr}`,
  );
  const verifiedLabelsLine = verifier.stdout
    .split(/\r?\n/)
    .find((line) => line.startsWith('VERIFIED_ASSET_LABELS_JSON='));
  assert.ok(verifiedLabelsLine, '二维码验证器没有返回已解码的标签地址');
  const verifiedLabels = JSON.parse(verifiedLabelsLine.slice('VERIFIED_ASSET_LABELS_JSON='.length));
  assert.deepEqual(
    verifiedLabels.map(({ asset_id }) => asset_id),
    assetIds,
    '解码的二维码没有匹配所选资产顺序',
  );

  for (const label of verifiedLabels) {
    await page.goto(label.asset_url, { waitUntil: 'domcontentloaded' });
    assert.equal(await page.locator('h1').first().textContent(), label.name);
    assert.ok((await page.locator('dd').allTextContents()).includes(label.asset_id));
  }

  assert.deepEqual(browserErrors, [], `浏览器报告错误：\n${browserErrors.join('\n')}`);
  console.log(`PASS：A4 预览跨两页并验证第 26 格开始的三个二维码及对应资产详情：${outputPath}`);
} finally {
  await browser.close();
}
