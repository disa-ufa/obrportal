import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';


const harness=`<!doctype html><html lang="ru"><head><meta charset="UTF-8"></head><body><div id="root"></div>
<script type="module">
import RefreshRuntime from '/@react-refresh';
RefreshRuntime.injectIntoGlobalHook(window);
window.$RefreshReg$ = () => {};
window.$RefreshSig$ = () => (type) => type;
window.__vite_plugin_react_preamble_installed__ = true;
const React = (await import('/node_modules/.vite/deps/react.js')).default;
const {createRoot} = (await import('/node_modules/.vite/deps/react-dom_client.js')).default;
const {DistantTeacherParticipantForm: Form} = await import('/src/pages/DistantTeacherParticipantForm.jsx');
const root=createRoot(document.getElementById('root'));
window.posts=[];window.gets=0;window.getError=0;window.postError=0;window.delayPost=false;
window.text='<script>window.syntheticExecuted=true<\\/script>\\nСИНТЕТИЧЕСКИЙ ТЕСТ. Не утверждён.';
window.makeDoc=async(revision='synthetic-1',text=window.text)=>{
 const bytes=new TextEncoder().encode(text);
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
 return {revision_id:revision,document_id:'SYNTHETIC-NOT-APPROVED',version:'TEST-ONLY',content_type:'text/plain',content_encoding:'base64',
 content_base64:btoa(Array.from(bytes,b=>String.fromCharCode(b)).join('')),content_sha256:hash,effective_at:'2020-01-01T00:00:00Z'};
};
window.doc=await window.makeDoc();
window.api={getConsent:async()=>{window.gets++;if(window.getError)throw {status:window.getError};if(window.waitGet)return window.waitGet;return window.doc;},
 acceptConsent:async(payload)=>{window.posts.push(payload);if(window.postError)throw {status:window.postError};
 if(window.delayPost) await new Promise(resolve=>window.resolvePost=resolve);
 return {consent_id:'synthetic-consent',revision_id:payload.revision_id,consented_at:'2020-01-02T00:00:00Z'};}};
let key=0;
window.mount=(mode)=>root.render(React.createElement(Form,{key:++key,user:{id:'synthetic-user',full_name:'Синтетический участник',email:'synthetic@example.invalid'},...(mode==='mock'?{consentApi:window.api}:{})}));
window.mount('preview');window.harnessReady=true;
</script></body></html>`;

const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--disable-background-networking']});
let checks=0,apiRequests=0;const errors=[];
try {
 const context=await browser.newContext({serviceWorkers:'block',viewport:{width:1100,height:900}});
 await context.route('**/*',async route=>{
  const url=new URL(route.request().url());
  if(url.pathname==='/__c37a_mock_test')return route.fulfill({contentType:'text/html; charset=utf-8',body:harness});
  if(url.pathname.startsWith('/api/')){apiRequests++;return route.abort();}
  if(url.origin!=='http://127.0.0.1:4173')return route.abort();
  return route.continue();
 });
 const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
 page.setDefaultTimeout(12000);
 await page.goto('http://127.0.0.1:4173/__c37a_mock_test');
 await page.waitForFunction(()=>window.harnessReady===true);
 const panel=page.getByRole('region',{name:'Согласие участника'});
 const accept=panel.getByRole('button',{name:'Подтвердить принятие',exact:true});
 const checkbox=panel.getByRole('checkbox');
 assert.equal(await accept.isDisabled(),true);assert.equal(await checkbox.isDisabled(),true);
 assert.match(await panel.textContent(),/Утверждённый документ пока недоступен/);checks++;
 await page.getByLabel('Должность',{exact:true}).fill('Синтетическая должность');
 assert.equal(await page.getByLabel('Должность',{exact:true}).inputValue(),'Синтетическая должность');checks++;
 await page.evaluate(()=>window.mount('mock'));
 await panel.locator('[data-consent-text]').waitFor();
 assert.equal(await panel.locator('[data-consent-text]').textContent(),await page.evaluate(()=>window.text));
 assert.match(await panel.textContent(),/Редакция: TEST-ONLY/);
 assert.equal(await page.evaluate(()=>window.syntheticExecuted),undefined);checks++;
 assert.equal(await checkbox.isChecked(),false);assert.equal(await accept.isDisabled(),true);checks++;
 await checkbox.check();await page.evaluate(()=>window.delayPost=true);
 await accept.evaluate(button=>{button.click();button.click();});
 await page.waitForFunction(()=>window.posts.length===1);
 assert.equal(await checkbox.isDisabled(),true);
 assert.deepEqual(await page.evaluate(()=>window.posts),[{accepted:true,revision_id:'synthetic-1'}]);
 await page.evaluate(()=>window.resolvePost());
 await panel.getByText(/Тестовое подтверждение принято/).waitFor();checks++;
 await page.evaluate(async()=>{window.delayPost=false;window.doc=await window.makeDoc('synthetic-2','ВТОРАЯ СИНТЕТИЧЕСКАЯ РЕДАКЦИЯ');});
 await panel.getByRole('button',{name:'Загрузить актуальный документ'}).click();
 await panel.getByText('ВТОРАЯ СИНТЕТИЧЕСКАЯ РЕДАКЦИЯ',{exact:true}).waitFor();
 assert.equal(await checkbox.isChecked(),false);assert.equal(await accept.isDisabled(),true);checks++;
 await checkbox.check();await page.evaluate(()=>window.postError=409);await accept.click();
 await panel.getByRole('alert').waitFor();assert.equal(await checkbox.isChecked(),false);assert.equal(await accept.isDisabled(),true);
 assert.equal(await panel.locator('[data-consent-text]').count(),0);checks++;
 for(const status of [401,404,422,500]){
  await page.evaluate(value=>{window.postError=0;window.getError=value;},status);
  await panel.getByRole('button',{name:'Загрузить актуальный документ'}).click();
  await panel.getByRole('alert').waitFor();assert.equal(await accept.isDisabled(),true);assert.equal(await panel.locator('[data-consent-text]').count(),0);checks++;
 }
 await page.evaluate(async()=>{window.getError=0;window.doc=await window.makeDoc();window.doc.content_sha256='0'.repeat(64);});
 await panel.getByRole('button',{name:'Загрузить актуальный документ'}).click();
 await panel.getByRole('alert').filter({hasText:'целостность'}).waitFor();
 assert.equal(await panel.locator('[data-consent-text]').count(),0);checks++;
 await page.evaluate(()=>{window.waitGet=new Promise(resolve=>window.resolveGet=resolve);window.mount('mock');});
 await panel.getByText('Загрузка и проверка документа…').waitFor();
 await page.evaluate(()=>window.mount('preview'));
 await panel.getByText(/Утверждённый документ пока недоступен/).waitFor();
 await page.evaluate(async()=>{window.resolveGet(await window.makeDoc());window.waitGet=null;});
 // Drain asynchronous work via browser evaluation, without arbitrary time delays.
 await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 assert.equal(await panel.locator('[data-consent-text]').count(),0);assert.equal(await accept.isDisabled(),true);checks++;
 assert.equal(apiRequests,0);assert.deepEqual(errors,[]);checks++;
 console.log(JSON.stringify({BROWSER_TESTS:'PASS',checks,realApiRequests:apiRequests,pageErrors:errors}));
} catch(error) { console.log(JSON.stringify({pageErrors:errors,checks})); throw error; } finally {await browser.close();}
