import assert from 'node:assert/strict';
import { mkdir, readFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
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
await mkdir(dirname(outputPath), { recursive: true });
const launchOptions = process.env.SMOKE_CHROMIUM
  ? { executablePath: process.env.SMOKE_CHROMIUM, args: ['--no-sandbox'] }
  : {};
const browser = await chromium.launch({ ...launchOptions, headless: true });

try {
  const page = await browser.newPage({ acceptDownloads: true });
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
  for (const assetId of ['EQ-A105-001', 'EQ-STK-101-001', 'EQ-STK-101-002']) {
    await dialog.getByText(assetId, { exact: false }).first().waitFor();
  }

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
  console.log(`PASS：从真实资产列表选择 3 台设备并下载标签 PDF：${outputPath}`);
} finally {
  await browser.close();
}
