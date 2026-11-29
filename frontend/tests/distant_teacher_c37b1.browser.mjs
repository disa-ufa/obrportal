import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const source=readFileSync(new URL('./distant_teacher_c37a.browser.mjs',import.meta.url),'utf8');
const literal=source.slice(source.indexOf('const harness='),source.indexOf('const browser='));
const harness=runInNewContext(literal+'\nharness;').replace('const root=createRoot',"await import('/src/styles/index.css');\nconst root=createRoot");
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--disable-background-networking']});
const measurements=[];let checks=0,apiRequests=0,externalRequests=0;const errors=[];
try {
  const context=await browser.newContext({serviceWorkers:'block',viewport:{width:375,height:900}});
  await context.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(url.origin!=='http://127.0.0.1:4173'){externalRequests++;return route.abort();}
    if(url.pathname==='/__c37b1_metadata')return route.fulfill({contentType:'text/html; charset=utf-8',body:harness});
    if(url.pathname.startsWith('/api/')){apiRequests++;return route.abort();}
    return route.continue();
  });
  const page=await context.newPage();page.setDefaultTimeout(10000);page.on('pageerror',error=>errors.push(error.message));
  await page.goto('http://127.0.0.1:4173/__c37b1_metadata');await page.waitForFunction(()=>window.harnessReady);
  const panel=page.getByRole('region',{name:'Согласие участника'});
  const checkbox=panel.getByRole('checkbox');const accept=panel.getByRole('button',{name:'Подтвердить принятие',exact:true});
  assert.equal(await checkbox.isDisabled(),true);assert.equal(await accept.isDisabled(),true);checks++;

  for(const width of [320,375,1280]){
    await page.setViewportSize({width,height:900});
    for(const mode of ['long-metadata','short-metadata','long-text']){
      const expected=await page.evaluate(async mode=>{
        window.doc=await window.makeDoc();window.getError=0;window.postError=0;
        if(mode!=='short-metadata'){window.doc.document_id='x'.repeat(120);window.doc.version='v'.repeat(64);}
        if(mode==='long-text'){
          const text='СИНТЕТИЧЕСКИЙ ТЕСТ\n'+ 'LONG'.repeat(1500)+'\n<script>window.syntheticExecuted=true</script>\nПОЛНЫЙ ТЕКСТ';
          const bytes=new TextEncoder().encode(text);
          window.doc.content_base64=btoa(Array.from(bytes,b=>String.fromCharCode(b)).join(''));
          window.doc.content_sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
          window.expectedText=text;
        }else window.expectedText=window.text;
        window.mount('mock');return {id:window.doc.document_id,version:window.doc.version,text:window.expectedText};
      },mode);
      await panel.locator('[data-consent-text]').waitFor();
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      const id=panel.getByText('Документ: '+expected.id,{exact:true});const version=panel.getByText('Редакция: '+expected.version,{exact:true});
      assert.equal(await id.textContent(),'Документ: '+expected.id);
      assert.equal(await version.textContent(),'Редакция: '+expected.version);
      for(const element of [id,version]){
        const style=await element.evaluate(el=>{const s=getComputedStyle(el);return {wrap:s.overflowWrap,overflow:s.overflow,textOverflow:s.textOverflow,height:el.clientHeight,line:parseFloat(s.lineHeight)};});
        assert.equal(style.wrap,'anywhere');assert.notEqual(style.overflow,'hidden');assert.notEqual(style.textOverflow,'ellipsis');
        if(width<400&&mode!=='short-metadata')assert.ok(style.height>style.line);
      }
      assert.equal(await panel.locator('[data-consent-text]').textContent(),expected.text);
      assert.equal(await panel.locator('[data-consent-text]').evaluate(el=>getComputedStyle(el).whiteSpace),'pre-wrap');
      const dimensions=await page.evaluate(()=>({client:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth}));
      measurements.push({width,mode,...dimensions});assert.ok(dimensions.scroll<=dimensions.client,JSON.stringify(measurements.at(-1)));
      assert.equal(await checkbox.isChecked(),false);assert.equal(await accept.isDisabled(),true);
      assert.equal(await panel.locator('script,iframe').count(),0);assert.equal(await page.evaluate(()=>window.syntheticExecuted),undefined);checks++;
    }
  }
  await checkbox.focus();await page.keyboard.press('Space');assert.equal(await checkbox.isChecked(),true);assert.equal(await accept.isDisabled(),false);checks++;
  await page.evaluate(()=>window.postError=409);await accept.click();await panel.getByRole('alert').waitFor();
  assert.equal(await accept.isDisabled(),true);assert.equal(await checkbox.isChecked(),false);assert.equal(await panel.getByText(/Тестовое подтверждение принято/).count(),0);checks++;
  assert.deepEqual(await page.evaluate(()=>window.posts),[{accepted:true,revision_id:'synthetic-1'}]);checks++;
  await page.evaluate(()=>window.getError=404);await panel.getByRole('button',{name:'Загрузить актуальный документ'}).click();await panel.getByRole('alert').waitFor();assert.equal(await accept.isDisabled(),true);checks++;
  assert.equal(apiRequests,0);assert.equal(externalRequests,0);assert.deepEqual(errors,[]);checks++;
  console.log(JSON.stringify({NEW_BROWSER_CHECKS:checks,RESULT:'PASS',measurements,realApiRequests:apiRequests,externalRequests,pageErrors:errors}));
}finally{await browser.close();}
