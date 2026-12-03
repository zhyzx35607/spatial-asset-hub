import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const requireFromFrontend = createRequire(new URL('../../frontend/package.json', import.meta.url));
const { chromium } = requireFromFrontend('playwright');

const baseUrl = process.argv[2] || 'http://127.0.0.1:5173';
const browser = await chromium.launch({
  ...(process.env.SMOKE_CHROMIUM ? { executablePath: process.env.SMOKE_CHROMIUM } : {}),
  headless: true,
  args: ['--no-sandbox'],
});

async function readDownload(download) {
  const stream = await download.createReadStream();
  const chunks = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  return Buffer.concat(chunks).toString('utf8');
}

try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(`console: ${message.text()}`);
  });
  page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`));
  page.on('requestfailed', (request) => {
    const reason = request.failure()?.errorText;
    if (reason !== 'net::ERR_ABORTED') errors.push(`requestfailed: ${request.url()} ${reason}`);
  });
  page.on('response', (response) => {
    if (response.status() >= 400) errors.push(`http ${response.status()}: ${response.url()}`);
  });

  const response = await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });
  assert.equal(response?.status(), 200, 'the application should load');
  await page.getByText(/FastAPI.*在线/).waitFor({ timeout: 30000 });
  await page.getByTestId('room-audit-tab').click();

  const roomId = await page.evaluate(async () => {
    const rooms = await (await fetch('/api/rooms')).json();
    return rooms.find((room) => room.room_code === 'A105')?.id ?? null;
  });
  assert.ok(roomId, 'seeded example room A105 must be in the live catalog');
  await page.getByTestId('room-audit-room').selectOption(String(roomId));
  await page.getByTestId('create-room-audit').click();
  const foundEntry = page.getByTestId('audit-entry-EQ-A105-001');
  await foundEntry.waitFor();
  await page.getByTestId('mark-found-EQ-A105-001').click();
  await page.getByTestId('observation-EQ-A105-001').fill('Workstation present; monitor arm is secure.');
  await page.getByTestId('save-entry-EQ-A105-001').click();
  await page.getByText('Saved EQ-A105-001.').waitFor();
  assert.equal(await page.getByTestId('observation-EQ-A105-001').inputValue(), 'Workstation present; monitor arm is secure.');

  // Leave the audit, reload the app, and reopen it from the saved in-progress list.
  await page.getByTestId('room-audit-back').click();
  const activeRows = page.locator('[data-testid^="audit-row-"]');
  await activeRows.first().waitFor();
  const activeRow = activeRows.filter({ hasText: 'A105' }).first();
  await activeRow.getByRole('button', { name: 'Resume audit' }).waitFor();
  const rowTestId = await activeRow.getAttribute('data-testid');
  assert.ok(rowTestId);
  const auditId = rowTestId.replace('audit-row-', '');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.getByText(/FastAPI.*在线/).waitFor({ timeout: 30000 });
  await page.getByTestId('room-audit-tab').click();
  await page.getByTestId(`open-audit-${auditId}`).click();
  await page.getByTestId('audit-entry-EQ-A105-001').waitFor();
  assert.equal(await page.getByTestId('observation-EQ-A105-001').inputValue(), 'Workstation present; monitor arm is secure.', 'saved notes must survive a full page reload');
  assert.equal(await page.getByTestId('audit-entry-EQ-A105-001').locator('.status-found').count(), 1, 'saved Found status must survive reload');

  await page.getByTestId('mark-not-found-EQ-A105-002').click();
  await page.getByTestId('observation-EQ-A105-002').fill('Not in the room during this check.');
  await page.getByTestId('save-entry-EQ-A105-002').click();
  await page.getByText('Saved EQ-A105-002.').waitFor();

  // Exercise both normal catalog search and exact asset-ID lookup.
  await page.getByTestId('asset-search-input').fill('thermal camera');
  await page.getByTestId('search-assets').click();
  await page.getByTestId('asset-search-results').getByText('EQ-A105-002', { exact: false }).waitFor();
  await page.getByTestId('asset-id-input').fill('EQ-A102-001');
  await page.getByTestId('lookup-asset-id').click();
  await page.getByTestId('asset-search-results').getByText('EQ-A102-001', { exact: false }).waitFor();
  await page.getByTestId('unexpected-observation').fill('Found beside the A105 workbench.');
  await page.getByTestId('add-unexpected-EQ-A102-001').click();
  await page.getByText(/EQ-A102-001 recorded as unexpected/).waitFor();

  await page.getByTestId('complete-room-audit').click();
  await page.getByTestId('discrepancy-EQ-A105-002').waitFor();
  await page.getByTestId('discrepancy-EQ-A102-001').waitFor();
  await page.getByText('1 missing', { exact: true }).waitFor();
  await page.getByText('1 unexpected', { exact: true }).waitFor();
  assert.equal(await page.getByTestId('discrepancy-EQ-A105-002').getByRole('link', { name: 'Asset details' }).getAttribute('href'), '/assets/EQ-A105-002');
  assert.equal(await page.getByTestId('discrepancy-EQ-A102-001').getByRole('link', { name: 'Asset details' }).getAttribute('href'), '/assets/EQ-A102-001');
  const [assetDetails] = await Promise.all([
    page.waitForEvent('popup'),
    page.getByTestId('discrepancy-EQ-A105-002').getByRole('link', { name: 'Asset details' }).click(),
  ]);
  await assetDetails.getByRole('heading', { name: 'Thermal Inspection Camera' }).waitFor();
  await assetDetails.getByText('A105 · 边缘计算联调室').waitFor();
  await assetDetails.close();
  assert.match(await page.getByTestId('discrepancy-EQ-A105-002').innerText(), /Not in the room during this check/);
  assert.match(await page.getByTestId('discrepancy-EQ-A102-001').innerText(), /Found beside the A105 workbench/);

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('export-room-audit').click(),
  ]);
  const csv = await readDownload(download);
  for (const expected of ['EQ-A105-002', 'EQ-A102-001', 'Not Found', 'Unexpected', 'Not in the room during this check', 'Found beside the A105 workbench']) {
    assert.ok(csv.includes(expected), `discrepancy CSV should include ${expected}`);
  }
  assert.ok(!csv.includes('EQ-A105-001'), 'CSV should omit the expected asset that was found');

  const assignments = await page.evaluate(async () => Promise.all(
    ['EQ-A105-001', 'EQ-A105-002', 'EQ-A102-001'].map(async (id) => {
      const asset = await (await fetch(`/api/assets/${id}`)).json();
      return [id, asset.assigned_room_code];
    }),
  ));
  assert.deepEqual(Object.fromEntries(assignments), {
    'EQ-A105-001': 'A105',
    'EQ-A105-002': 'A105',
    'EQ-A102-001': 'A102',
  }, 'auditing must leave catalog assignments unchanged');
  assert.deepEqual(errors, [], 'the mobile browser workflow should complete without application or network errors');

  console.log('PASS: mobile A105 audit searched the catalog, saved Found and Not found outcomes, resumed after reload, recorded an unexpected exact-ID asset, completed, linked catalog details, and downloaded the discrepancy CSV without changing assignments.');
} finally {
  await browser.close();
}
