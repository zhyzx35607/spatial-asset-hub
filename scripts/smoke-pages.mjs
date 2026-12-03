import { chromium as playwright } from 'playwright';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
const launchOptions = process.env.SMOKE_CHROMIUM ? { executablePath: process.env.SMOKE_CHROMIUM, args: ['--no-sandbox'] } : {};
const browser = await playwright.launch({...launchOptions, headless: true, timeout: 5000});

async function readDownload(download) {
  const stream = await download.createReadStream();
  const chunks = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  return Buffer.concat(chunks).toString('utf8');
}

function screenPoint(mapBox, viewBox, bounds, longitude, latitude) {
  const [viewX, viewY, viewWidth, viewHeight] = viewBox.split(' ').map(Number);
  const [west, south, east, north] = bounds.split(',').map(Number);
  const width = 900;
  const height = 520;
  const padding = 34;
  const scale = Math.min((width - padding * 2) / (east - west), (height - padding * 2) / (north - south));
  const offsetX = (width - (east - west) * scale) / 2;
  const offsetY = (height - (north - south) * scale) / 2;
  const x = offsetX + (longitude - west) * scale;
  const y = height - offsetY - (latitude - south) * scale;
  return {
    x: mapBox.x + ((x - viewX) / viewWidth) * mapBox.width,
    y: mapBox.y + ((y - viewY) / viewHeight) * mapBox.height,
  };
}

async function verifyAssetShortlist(page) {
  const sampleText = await readFile(new URL('../frontend/src/data/demo-assets.geojson', import.meta.url), 'utf8');
  const sample = JSON.parse(sampleText);
  await page.context().setOffline(true);
  await page.getByTestId('map-shortlist-tab').click();
  await page.getByTestId('asset-file-input').setInputFiles({
    name: 'demo-assets.geojson',
    mimeType: 'application/geo+json',
    buffer: Buffer.from(sampleText),
  });

  const propertyKey = page.getByTestId('asset-property-key');
  await propertyKey.selectOption('category');
  await page.getByTestId('asset-property-value').fill('Utilities');
  await page.getByTestId('asset-card-water-main-west').waitFor();
  await page.getByTestId('asset-card-pressure-monitor-north').waitFor();
  assert.equal(await page.getByTestId('asset-card-harbor-valve-east').count(), 1, 'property filter should leave the Utilities records available');
  assert.equal(await page.getByTestId('asset-card-greenbelt-riverside').count(), 0, 'property filter should hide Open Space records');

  const map = page.getByTestId('asset-map');
  assert.equal(await map.locator('.map-caption').textContent(), 'LOCAL MAP · NO TILES REQUIRED', 'map must render locally while the browser is offline');
  const mapBox = await map.boundingBox();
  assert.ok(mapBox, 'asset map must be visible');
  const viewBox = await map.getAttribute('viewBox');
  const bounds = await map.getAttribute('data-bounds');
  assert.ok(viewBox && bounds, 'asset map must expose its view and geographic bounds');
  await page.getByTestId('asset-draw-mode').click();
  const start = screenPoint(mapBox, viewBox, bounds, -122.421, 37.780);
  const end = screenPoint(mapBox, viewBox, bounds, -122.413, 37.7745);
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(end.x, end.y, { steps: 8 });
  await page.mouse.up();

  const shortlist = page.getByTestId('asset-selected-list');
  await shortlist.getByText('Canal Water Main', { exact: true }).waitFor();
  await shortlist.getByText('North Pressure Monitor', { exact: true }).waitFor();
  assert.equal(await shortlist.getByText('Harbor Water Valve', { exact: true }).count(), 0, 'rectangle should exclude the eastern utility point');

  await page.getByTestId('asset-draw-mode').click();
  await map.locator('[data-asset-id="water-main-west"]').click();
  const sourceRecord = page.getByTestId('source-record');
  await sourceRecord.getByRole('heading', { name: 'Canal Water Main' }).waitFor();
  await sourceRecord.getByText('Open original GeoJSON record').click();
  const originalRecord = sourceRecord.locator('pre');
  await originalRecord.waitFor();
  assert.match(await originalRecord.innerText(), /"id": "water-main-west"/, 'map marker must open the original imported record');

  await page.getByTestId('asset-card-pressure-monitor-north').getByRole('button', { name: 'Open North Pressure Monitor record' }).click();
  await sourceRecord.getByRole('heading', { name: 'North Pressure Monitor' }).waitFor();
  assert.match(await originalRecord.innerText(), /"id": "pressure-monitor-north"/, 'result row must open its original imported record');

  const [geoJsonDownload] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('asset-export-geojson').click(),
  ]);
  const exported = JSON.parse(await readDownload(geoJsonDownload));
  const exportedIds = exported.features.map((feature) => feature.id).sort();
  const selectedIds = ['pressure-monitor-north', 'water-main-west'].sort();
  assert.deepEqual(exportedIds, selectedIds, 'GeoJSON export must contain only selected assets');
  for (const feature of exported.features) {
    assert.deepEqual(feature, sample.features.find((original) => original.id === feature.id), 'export must preserve each original GeoJSON record');
  }

  const [csvDownload] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('asset-export-csv').click(),
  ]);
  const csv = await readDownload(csvDownload);
  for (const id of selectedIds) assert.ok(csv.includes(id), `CSV index must include ${id}`);
  assert.ok(!csv.includes('harbor-valve-east'), 'CSV index must omit unselected assets');
}

try {
  const page = await browser.newPage({viewport:{width:1400,height:1000}});
  const errors=[];
  const apiRequests=[];
  page.on('request', req=>{if(/(?:^|\/)api(?:\/|$)/.test(new URL(req.url()).pathname)) apiRequests.push(req.url());});
  page.on('console', msg=>{if(msg.type()==='error')errors.push('console: '+msg.text())});
  page.on('pageerror', e=>errors.push('pageerror: '+e.message));
  page.on('requestfailed', req=>errors.push('requestfailed: '+req.url()+' '+req.failure()?.errorText));
  page.on('response', response=>{if(response.status()>=400)errors.push('http '+response.status()+': '+response.url())});
  const response = await page.goto(process.argv[2] || 'http://127.0.0.1:4187/spatial-asset-hub/', {waitUntil:'domcontentloaded'});
  assert.equal(response?.status(), 200, 'static site must return HTTP 200');
  await page.locator('.room-node').first().waitFor({timeout:30000});
  const room = page.locator('.room-node').filter({hasText:'A203'});
  await room.locator('path').last().click();
  await page.getByRole('dialog',{name:'房间空间资产详情'}).waitFor();
  await page.getByRole('button',{name:'关闭抽屉'}).click();
  const initial = await room.getAttribute('transform');
  const bounds = await page.locator('.floorplan-svg').boundingBox();
  await page.mouse.move(bounds.x+70,bounds.y+70);
  await page.mouse.down();
  await page.mouse.move(bounds.x+95,bounds.y+85,{steps:5});
  await page.mouse.up();
  assert.notEqual(await room.getAttribute('transform'),initial,'drag should pan');
  assert.equal(await page.getByRole('dialog').count(),0,'drag should not select a room');
  await page.getByRole('button',{name:'100%'}).click();
  await page.getByRole('button',{name:/2.5D/}).click();
  if(await page.locator('svg.map-isometric').count()!==1) throw Error('2.5D switch failed');
  await page.locator('.floorplan-svg').hover(); await page.mouse.wheel(0,-400);
  await page.getByRole('button',{name:'112%'}).waitFor();
  await page.getByRole('button',{name:/框选/}).click();
  const svg=page.locator('.floorplan-svg').last(), box=await svg.boundingBox();
  const view=await svg.getAttribute('viewBox'); const [, , vw, vh]=view.split(' ').map(Number);
  const sx=box.width/vw, sy=box.height/vh;
  await page.mouse.move(box.x+400*sx,box.y+100*sy); await page.mouse.down(); await page.mouse.move(box.x+620*sx,box.y+280*sy,{steps:6}); await page.mouse.up();
  await page.getByRole('button',{name:/为 \d+ 间创建草稿/}).waitFor();
  await page.getByRole('button', {name:'2D', exact:true}).click();
  assert.equal(await page.locator('svg.map-isometric').count(), 0);
  await page.getByRole('button',{name:/上传\/解析 DXF/}).click();
  await page.locator('input[type=file]').first().setInputFiles({name:'new-room.dxf',mimeType:'text/plain',buffer:Buffer.from('0\nSECTION\n2\nENTITIES\n0\nLWPOLYLINE\n8\nROOM\n70\n1\n10\n0\n20\n0\n10\n100\n20\n0\n10\n100\n20\n80\n10\n0\n20\n80\n0\nTEXT\n8\nLABEL\n10\n20\n20\n30\n1\nNEW-1\n0\nENDSEC\n0\nEOF\n')});
  await page.getByRole('button',{name:/实时解析预览/}).click();
  await page.getByRole('img',{name:'DXF 实时解析预览平面图'}).waitFor();
  assert.equal(await page.locator('.room-node').filter({hasText:'NEW-1'}).count(), 1, 'uploaded room is rendered');

  await page.getByRole('button',{name:/版本对比/}).click();
  const files=page.locator('input[type=file]');
  const dxf={name:'room.dxf',mimeType:'text/plain',buffer:Buffer.from('0\nSECTION\n2\nENTITIES\n0\nLWPOLYLINE\n8\nROOM\n70\n1\n10\n0\n20\n0\n10\n100\n20\n0\n10\n100\n20\n80\n10\n0\n20\n80\n0\nTEXT\n8\nLABEL\n10\n20\n20\n30\n1\nROOM-1\n0\nENDSEC\n0\nEOF\n')};
  await files.nth(1).setInputFiles(dxf); await files.nth(2).setInputFiles({...dxf,buffer:Buffer.from(dxf.buffer.toString().replace('100','120'))});
  await page.getByRole('button',{name:/生成对比/}).click();
  await page.locator('.dxf-workbench').filter({has:page.getByRole('button',{name:/生成对比/})}).getByText(/面积变更/).waitFor();
  await page.getByRole('button',{name:/智能空间规划/}).click();
  await page.getByRole('button',{name:/预览方案/}).click();
  const stage = page.getByRole('button',{name:/生成 \d+ 张待审草稿/});
  await stage.waitFor();
  const planned = Number((await stage.innerText()).match(/\d+/)?.[0]);
  assert.ok(planned > 0, 'planning preview must propose room moves');
  await stage.click();
  await page.getByRole('button',{name:/全生命周期审批工单中心/}).click();
  const generated = page.getByRole('row').filter({has:page.locator('code').filter({hasText:/^WF-SIM-PLAN-/})});
  await generated.first().waitFor();
  assert.equal(await generated.count(), planned, 'each proposed move must create one order');
  const drafts = generated.filter({has:page.getByRole('button',{name:'提交审批',exact:true})});
  assert.equal(await drafts.count(), planned, 'all generated orders must start as drafts');
  const draft = drafts.first();
  const code = await draft.locator('code').innerText();
  const order = page.getByRole('row').filter({hasText:code});
  for (const [action,state] of [['提交审批','待审批'],['批准','已批准待执行'],['执行台账变更','已归档生效']]) {
    await order.getByRole('button',{name:action,exact:true}).click();
    await order.getByText(state,{exact:true}).waitFor();
  }
  await page.getByRole('button', {name:'折旧与维修 SLA', exact:true}).click();
  await page.getByRole('heading', {name:'折旧方法净值对照'}).waitFor();
  await page.getByRole('heading', {name:'维修 SLA 跟踪'}).waitFor();
  await verifyAssetShortlist(page);
  assert.deepEqual(errors, []);
  assert.deepEqual(apiRequests, [], 'static build must make no backend API requests');
  console.log('PASS: room interactions, DXF workflow, planning and approvals, lifecycle dashboard, plus GeoJSON import, property filter, rectangle selection, map/result source-record links, and selected-only GeoJSON/CSV export while offline; zero browser errors or API calls');
} finally {
  await browser.close();
}
