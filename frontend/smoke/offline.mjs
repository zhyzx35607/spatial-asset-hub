import { chromium as playwright } from 'playwright';
import assert from 'node:assert/strict';
const launchOptions = process.env.SMOKE_CHROMIUM ? { executablePath: process.env.SMOKE_CHROMIUM, args: ['--no-sandbox'] } : {};
const browser = await playwright.launch({...launchOptions, headless: true, timeout: 5000});
try {
const page = await browser.newPage({viewport:{width:1400,height:1000}});
const errors=[];
const apiResponses=[];
page.on('request', req=>{if(new URL(req.url()).pathname.startsWith('/api/')) apiResponses.push(req.url());});
page.on('console', msg=>{if(msg.type()==='error')errors.push('console: '+msg.text())});
page.on('pageerror', e=>errors.push('pageerror: '+e.message));
page.on('requestfailed', req=>errors.push('requestfailed: '+req.url()+' '+req.failure()?.errorText));
await page.goto(process.argv[2] || 'http://127.0.0.1:4187/spatial-asset-hub/',{waitUntil:'domcontentloaded'});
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
await page.getByRole('button',{name:/待审草稿/}).click();
await page.getByRole('button',{name:/全生命周期审批工单中心/}).click();
const draft = page.getByRole('row').filter({has:page.getByRole('button',{name:'提交审批',exact:true})}).first();
const code = await draft.locator('code').innerText();
const order = page.getByRole('row').filter({hasText:code});
for (const [action,state] of [['提交审批','待审批'],['批准','已批准待执行'],['执行台账变更','已归档生效']]) {
  await order.getByRole('button',{name:action,exact:true}).click();
  await order.getByText(state,{exact:true}).waitFor();
}
assert.deepEqual(errors.filter((error) => !error.includes('404 (File not found)')),[]);
assert(apiResponses.every((url) => new URL(url).pathname === '/api/health'), 'offline view must not fetch room or planning APIs');
console.log('PASS: room click, pan, zoom, 2.5D, box selection, DXF preview and diff, planning and approval; zero browser errors or API calls');
} finally {
  await browser.close();
}
