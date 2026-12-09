import assert from 'node:assert/strict';
import { chromium as playwright } from 'playwright';

const baseUrl = new URL(process.env.SMOKE_BASE_URL || 'http://127.0.0.1:5173');
const assetId = process.env.SMOKE_ASSET_ID || 'EQ-STK-101-005';
const runId = process.env.SMOKE_RESERVATION_RUN_ID || new Date().toISOString().replace(/\D/g, '').slice(0, 14);
const adminUsername = process.env.SMOKE_ADMIN_USERNAME;
const adminPassword = process.env.SMOKE_ADMIN_PASSWORD;
const requesterUsername = process.env.SMOKE_REQUESTER_USERNAME;
const requesterPassword = process.env.SMOKE_REQUESTER_PASSWORD;
const secondRequesterUsername = process.env.SMOKE_SECOND_REQUESTER_USERNAME;
const secondRequesterPassword = process.env.SMOKE_SECOND_REQUESTER_PASSWORD;
const verifyPersistence = process.env.SMOKE_VERIFY_PERSISTENCE === '1';

if (!adminUsername || !adminPassword || !requesterUsername || !requesterPassword || !secondRequesterUsername || !secondRequesterPassword) {
  throw new Error('请设置管理员及两名预约使用者对应的 SMOKE_ADMIN_*、SMOKE_REQUESTER_* 和 SMOKE_SECOND_REQUESTER_* 环境变量。');
}

const launchOptions = process.env.SMOKE_CHROMIUM
  ? { executablePath: process.env.SMOKE_CHROMIUM, args: ['--no-sandbox'] }
  : {};
const browser = await playwright.launch({ ...launchOptions, headless: true, timeout: 5000 });
const booking = (label) => `设备预约冒烟 ${runId} ${label}`;
const requesterPurpose = booking('请求者占用时段');
const adjacentPurpose = booking('管理员相邻时段');
const releasedPurpose = booking('管理员重约释放时段');

function reservationPath(id) {
  const url = new URL('/', baseUrl);
  url.searchParams.set('reservation_asset_id', id);
  return `${url.pathname}${url.search}`;
}

function localDateTime(date) {
  const pad = (value) => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function reservationPostPath() {
  return `/api/equipment-reservations/assets/${encodeURIComponent(assetId)}/reservations`;
}

async function login(context, username, password, nextPath) {
  const page = await context.newPage();
  const loginUrl = new URL('/auth/login', baseUrl);
  loginUrl.searchParams.set('next', nextPath);
  await page.goto(loginUrl.toString(), { waitUntil: 'domcontentloaded' });
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[name="password"]').fill(password);
  await Promise.all([
    page.waitForNavigation({ waitUntil: 'domcontentloaded' }),
    page.getByRole('button', { name: '登录', exact: true }).click(),
  ]);
  assert.equal(new URL(page.url()).origin, baseUrl.origin, '登录后应留在当前应用');
  return page;
}

async function openReservationEntryFromAssetDetail(page) {
  await page.getByRole('button', { name: /资产借还与到期/ }).click();
  await page.locator('.checkout-table a.checkout-asset-link').first().waitFor();
  const assetRow = page.locator('.checkout-table tbody tr').filter({ hasText: assetId }).first();
  const assetLink = assetRow.locator('a.checkout-asset-link').first();
  assert.ok(await assetLink.count(), `设备列表应包含 ${assetId}`);
  await Promise.all([
    page.waitForURL((url) => url.pathname === `/assets/${encodeURIComponent(assetId)}`),
    assetLink.click(),
  ]);
  const reservationLink = page.getByRole('link', { name: '查看预约日程', exact: true });
  await reservationLink.waitFor();
  await Promise.all([
    page.waitForURL((url) => url.pathname === '/' && url.searchParams.get('reservation_asset_id') === assetId),
    reservationLink.click(),
  ]);
  await page.getByTestId('reservation-start').waitFor();
  assert.equal(await page.getByLabel('选择预约设备').inputValue(), assetId, '设备详情入口应带入当前设备');
  return page;
}

async function fillReservation(page, startsAt, endsAt, purpose) {
  await page.getByTestId('reservation-start').fill(startsAt);
  await page.getByTestId('reservation-end').fill(endsAt);
  await page.getByTestId('reservation-purpose').fill(purpose);
}

try {
  const adminContext = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  const requesterContext = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  const secondRequesterContext = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  const adminPage = await login(adminContext, adminUsername, adminPassword, reservationPath(assetId));
  await adminPage.getByTestId('reservation-start').waitFor();
  await adminPage.getByText(`当前账号：${adminUsername}`, { exact: true }).waitFor();

  if (!verifyPersistence) {
    const openButton = adminPage.getByRole('button', { name: '开放预约', exact: true });
    if (await openButton.count()) await openButton.click();
    await adminPage.getByText('预约状态：开放预约', { exact: true }).waitFor();

    const requesterPage = await login(requesterContext, requesterUsername, requesterPassword, '/');
    await requesterPage.getByText(`当前账号：${requesterUsername}`, { exact: true }).waitFor();
    await openReservationEntryFromAssetDetail(requesterPage);
    await requesterPage.getByText('预约状态：开放预约', { exact: true }).waitFor();

    const secondRequesterPage = await login(secondRequesterContext, secondRequesterUsername, secondRequesterPassword, reservationPath(assetId));
    await secondRequesterPage.getByTestId('reservation-start').waitFor();
    await secondRequesterPage.getByText(`当前账号：${secondRequesterUsername}`, { exact: true }).waitFor();

    const starts = new Date();
    starts.setDate(starts.getDate() + 2);
    starts.setHours(10, 0, 0, 0);
    const ends = new Date(starts.getTime() + 60 * 60 * 1000);
    const overlapStarts = new Date(starts.getTime() + 30 * 60 * 1000);
    const overlapEnds = new Date(starts.getTime() + 90 * 60 * 1000);
    const adjacentEnds = new Date(ends.getTime() + 60 * 60 * 1000);

    await fillReservation(requesterPage, localDateTime(starts), localDateTime(ends), requesterPurpose);
    const firstResponse = requesterPage.waitForResponse((response) =>
      new URL(response.url()).pathname === reservationPostPath() && response.request().method() === 'POST');
    await requesterPage.getByTestId('reservation-submit').click();
    assert.ok((await firstResponse).ok(), '请求者的首次预约应保存成功');
    await requesterPage.getByRole('status').filter({ hasText: '预约已提交' }).waitFor();

    await secondRequesterPage.reload({ waitUntil: 'domcontentloaded' });
    await secondRequesterPage.getByText(requesterPurpose, { exact: false }).waitFor();
    await fillReservation(secondRequesterPage, localDateTime(overlapStarts), localDateTime(overlapEnds), booking('第二位使用者重叠申请'));
    const conflictResponsePromise = secondRequesterPage.waitForResponse((response) =>
      new URL(response.url()).pathname === reservationPostPath() && response.request().method() === 'POST');
    await secondRequesterPage.getByTestId('reservation-submit').click();
    const conflictResponse = await conflictResponsePromise;
    assert.equal(conflictResponse.status(), 409, '重叠时段应由服务端明确拒绝');
    const conflictMessage = await secondRequesterPage.getByRole('alert').innerText();
    assert.match(conflictMessage, /已有占用|冲突/, '页面应明确说明时段冲突');
    assert.ok(conflictMessage.includes(requesterPurpose), '冲突提示应指出已占用的预约及用途');

    await fillReservation(secondRequesterPage, localDateTime(ends), localDateTime(adjacentEnds), adjacentPurpose);
    const adjacentResponsePromise = secondRequesterPage.waitForResponse((response) =>
      new URL(response.url()).pathname === reservationPostPath() && response.request().method() === 'POST');
    await secondRequesterPage.getByTestId('reservation-submit').click();
    assert.ok((await adjacentResponsePromise).ok(), '紧邻前一预约结束的时段应成功保存');
    await secondRequesterPage.getByRole('status').filter({ hasText: '预约已提交' }).waitFor();

    await requesterPage.getByTestId('reservation-mine').click();
    const requesterCard = requesterPage.locator('.reservation-card').filter({ hasText: requesterPurpose });
    await requesterCard.waitFor();
    requesterPage.once('dialog', (dialog) => dialog.accept());
    await requesterCard.getByTestId('reservation-cancel').click();
    await requesterPage.getByRole('status').filter({ hasText: '预约已取消' }).waitFor();
    await assert.doesNotReject(() => requesterCard.waitFor({ state: 'detached' }), '取消后我的预约列表应移除此时段');

    await secondRequesterPage.reload({ waitUntil: 'domcontentloaded' });
    await secondRequesterPage.getByTestId('reservation-start').waitFor();
    await fillReservation(secondRequesterPage, localDateTime(starts), localDateTime(ends), releasedPurpose);
    const releasedResponsePromise = secondRequesterPage.waitForResponse((response) =>
      new URL(response.url()).pathname === reservationPostPath() && response.request().method() === 'POST');
    await secondRequesterPage.getByTestId('reservation-submit').click();
    assert.ok((await releasedResponsePromise).ok(), '取消后另一个用户应能预约释放的时段');
    await secondRequesterPage.getByRole('status').filter({ hasText: '预约已提交' }).waitFor();

    await secondRequesterPage.getByTestId('reservation-mine').click();
    await secondRequesterPage.getByText(adjacentPurpose, { exact: true }).waitFor();
    await secondRequesterPage.getByText(releasedPurpose, { exact: true }).waitFor();
    await adminPage.getByRole('button', { name: '设备预约管理', exact: true }).click();
    await adminPage.getByText(adjacentPurpose, { exact: true }).waitFor();
    await adminPage.getByText(releasedPurpose, { exact: true }).waitFor();
    console.log(`冒烟通过：设备详情跳转、${requesterUsername} 与 ${secondRequesterUsername} 的重叠拒绝和相邻预约、取消后重新预约。持久化复核编号：${runId}`);
    console.log('如需验证服务重启后的记录，请保持同一数据库路径重启后再次运行，并设置 SMOKE_VERIFY_PERSISTENCE=1、SMOKE_RESERVATION_RUN_ID 为上面的编号。');
  } else {
    await adminPage.getByRole('button', { name: '设备预约管理', exact: true }).click();
    await adminPage.getByText(adjacentPurpose, { exact: true }).waitFor();
    await adminPage.getByText(releasedPurpose, { exact: true }).waitFor();
    assert.equal(await adminPage.getByText(requesterPurpose, { exact: true }).count(), 0, '已取消的预约不应作为有效记录保留');
    console.log(`重启后记录复核通过：${assetId} 上的相邻预约和取消后重约均已保留（编号 ${runId}）。`);
  }
} finally {
  await browser.close();
}
