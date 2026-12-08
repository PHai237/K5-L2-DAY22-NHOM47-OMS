// Browser smoke test using built-in Node APIs + an already installed Chromium.
// Read-only against the live lab app. No review decisions are submitted.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import {spawn} from 'node:child_process';
import assert from 'node:assert/strict';

const url=process.argv[2] || 'http://127.0.0.1:8765';
assert(['127.0.0.1','localhost'].includes(new URL(url).hostname));
const executable=process.env.OMS_QC_BROWSER;
assert(executable && fs.existsSync(executable),'Set OMS_QC_BROWSER to an existing Chromium/Edge executable; no browser is downloaded.');
const report=path.resolve('reports/visual_qc'); fs.mkdirSync(report,{recursive:true});
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'oms-qc-cdp-'));
const browser=spawn(executable,['--headless=new','--disable-gpu','--disable-background-networking',
  '--disable-component-update','--disable-default-apps','--no-first-run','--no-default-browser-check',
  '--remote-debugging-address=127.0.0.1','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],
  {stdio:'ignore',windowsHide:true});
const pause=ms=>new Promise(r=>setTimeout(r,ms));
let ws;
try {
  const active=path.join(profile,'DevToolsActivePort');
  for(let i=0;i<150&&!fs.existsSync(active);i++)await pause(100);
  assert(fs.existsSync(active),'Chromium did not start');
  const port=fs.readFileSync(active,'utf8').split(/\r?\n/)[0];
  const target=await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`,{method:'PUT'})).json();
  ws=new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r,j)=>{ws.addEventListener('open',r,{once:true});ws.addEventListener('error',j,{once:true});});
  let serial=0; const waiting=new Map(),requests=[],exceptions=[];
  ws.addEventListener('message',e=>{const m=JSON.parse(e.data);if(m.id){const pending=waiting.get(m.id);waiting.delete(m.id);if(m.error)pending?.reject(new Error(m.error.message));else pending?.resolve(m.result);}
    if(m.method==='Network.requestWillBeSent')requests.push({url:m.params.request.url,method:m.params.request.method});
    if(m.method==='Runtime.exceptionThrown')exceptions.push(m.params.exceptionDetails.text+': '+(m.params.exceptionDetails.exception?.description||''));});
  function cdp(method,params={}){return new Promise((resolve,reject)=>{const id=++serial;waiting.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));});}
  async function evaluate(expression){const r=await cdp('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;}
  async function until(expression){for(let i=0;i<150;i++){if(await evaluate(expression))return;await pause(100);}throw new Error('Timed out: '+expression);}
  await cdp('Runtime.enable');await cdp('Page.enable');await cdp('Network.enable');
  await cdp('Emulation.setDeviceMetricsOverride',{width:1500,height:1000,deviceScaleFactor:1,mobile:false});
  await cdp('Page.navigate',{url});
  await until("document.getElementById('image-title')?.textContent==='d22_wb08.jpg' && [...document.images].length>0 && [...document.images].every(i=>i.complete&&i.naturalWidth===960)");
  const catalog=await (await fetch(url+'/api/catalog')).json();
  const sources=catalog.source_audits.map(a=>a.source);
  const hash=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
  const before=Object.fromEntries(sources.map(p=>[p,hash(p)]));
  const initialProgress=await (await fetch(url+'/api/reviews')).json();
  assert.equal(catalog.images.length,20);assert.equal(catalog.pending_oms.length,0);assert.equal(catalog.pending_after_oms.length,0);assert.deepEqual(catalog.available_versions,["before","after"]);
  assert.equal(await evaluate("document.querySelectorAll('[data-mode]').length"),4);
  assert.equal(await evaluate("document.getElementById('status').value"),'');
  assert.equal(await evaluate("document.getElementById('error').hidden"),true);
  const screenshot=async filename=>{const r=await cdp('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});fs.writeFileSync(path.join(report,filename),Buffer.from(r.data,'base64'));};
  await screenshot('smoke-overlay.png');
  const modes=[];
  for(const mode of ['primary','independent','overlay','side']){
    await evaluate(`document.querySelector('[data-mode="${mode}"]').click()`);
    await until('[...document.images].every(i=>i.complete&&i.naturalWidth===960)');
    const result=await evaluate(`({mode:${JSON.stringify(mode)},panels:document.querySelectorAll('.view-cell').length,boxes:document.querySelectorAll('[data-kind="box"]').length,skeletons:document.querySelectorAll('[data-kind="skeleton"]').length,outside_drawn:document.querySelectorAll('[data-state="outside"]').length,point_glyphs:document.querySelectorAll('[data-state]').length})`);
    assert.equal(result.panels,mode==='side'?2:1);assert.equal(result.outside_drawn,0);
    assert.equal(result.boxes,['overlay','side'].includes(mode)?6:3);
    assert.equal(result.skeletons,['overlay','side'].includes(mode)?4:2);
    modes.push(result);
  }
  const image=await (await fetch(url+'/api/image?name=d22_wb08.jpg')).json();
  const expectedGlyphs=Object.values(image.sides).flatMap(s=>s.poses).flatMap(s=>s.points).filter(p=>p.state!=='outside').length;
  assert.equal(modes.at(-1).point_glyphs,expectedGlyphs);
  await screenshot('smoke-side-by-side.png');
  async function choose(name){await evaluate(`[...document.querySelectorAll('#image-list button')].find(b=>b.textContent.includes(${JSON.stringify(name.replace('d22_',''))})).click()`);await until(`document.getElementById('image-title').textContent===${JSON.stringify(name)}`);}
  await choose('d22_wb03.jpg');
  assert(await evaluate("document.getElementById('identity-warnings').textContent.includes('2 skeleton')"));
  await choose('d22_wb13.jpg');
  assert(!(await evaluate("document.getElementById('coverage').textContent.includes('pending')")));
  for(const primary of ["before","after"])for(const independent of ["before","after"]){const data=await (await fetch(url+`/api/image?name=d22_wb13.jpg&primary=${primary}&independent=${independent}`)).json();assert.equal(data.versions.primary,primary);assert.equal(data.versions.independent,independent);assert.equal(data.sides.primary.oms_status,"available");}
  for(const primary of ['before','after'])for(const independent of ['before','after']){
    await evaluate(`document.getElementById('primary-phase').value=${JSON.stringify(primary)};document.getElementById('independent-phase').value=${JSON.stringify(independent)};document.getElementById('primary-phase').dispatchEvent(new Event('change'))`);
    await until(`state.current.versions.primary===${JSON.stringify(primary)}&&state.current.versions.independent===${JSON.stringify(independent)}`);
    assert.equal(await evaluate("state.current.sides.primary.oms_status"),'available');
  }
  for(const name of ['d22_wb11.jpg','d22_wb13.jpg','d22_wb15.jpg','d22_wb17.jpg']){
    const ha=await (await fetch(url+'/api/image?name='+name)).json();
    assert(ha.round_queue.some(q=>q.category==='ha_hai_initial_before'));
    assert.equal(ha.sides.primary.oms_status,'available');
  }
  await evaluate("document.getElementById('primary-phase').value='before';document.getElementById('independent-phase').value='before'");
  await choose('d22_wb20.jpg');
  assert(await evaluate("document.getElementById('coverage').textContent.includes('Independent OMS: ngoài phạm vi')"));
  const csv=await (await fetch(url+'/api/review-log.csv')).text();
  assert(csv.replace(/^\uFEFF/,'').startsWith('image,issue,status,reason,reviewer\n'));
  const finalProgress=await (await fetch(url+'/api/reviews')).json();
  assert.deepEqual(finalProgress,initialProgress);
  for(const p of sources)assert.equal(hash(p),before[p]);
  assert.equal(exceptions.length,0,exceptions.join('\n'));
  const external=requests.filter(r=>!r.url.startsWith(new URL(url).origin+'/')&&!r.url.startsWith('data:'));
  assert.deepEqual(external,[]);
  assert(requests.every(r=>r.method==='GET'),'Live smoke must not POST any review decisions');
  const result={passed:true,at:new Date().toISOString(),url,dataset_id:catalog.dataset_id,
    manifest_images:20,pending_primary_oms:catalog.pending_oms.length,modes,
    tested_images:['d22_wb08.jpg','d22_wb03.jpg','d22_wb13.jpg','d22_wb20.jpg'],
    duplicate_seat_warning:true,outside_never_drawn:true,out_of_scope_not_missing:true,
    source_xml_hashes_unchanged:true,user_reviews_unchanged:true,user_review_count:initialProgress.records.length,
    external_page_requests:external,js_exceptions:exceptions,request_count:requests.length};
  fs.writeFileSync(path.join(report,'browser-smoke.json'),JSON.stringify(result,null,2)+'\n');
  console.log(JSON.stringify(result,null,2));
  await cdp('Browser.close').catch(()=>{});
} finally {
  ws?.close();browser.kill();
  await pause(500);
  // Only this verified, newly created temporary browser profile is removed.
  const resolved=path.resolve(profile),tempRoot=path.resolve(os.tmpdir())+path.sep;
  assert(resolved.startsWith(tempRoot)&&path.basename(resolved).startsWith('oms-qc-cdp-'));
  fs.rmSync(resolved,{recursive:true,force:true,maxRetries:5,retryDelay:200});
}
