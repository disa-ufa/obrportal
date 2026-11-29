// Isolated local server + synthetic adapter only. No application API requests.
import {createServer} from 'vite';
import {chromium} from 'playwright-core';
import assert from 'node:assert/strict';

const server=await createServer({server:{host:'127.0.0.1',port:0},clearScreen:false,plugins:[{name:'c42e-harness',configureServer(server){server.middlewares.use('/__c42e',async (_req,res)=>{
  res.setHeader('Content-Type','text/html; charset=utf-8');
  res.end(await server.transformIndexHtml('/__c42e',`<html><body><div id="root"></div><script type="module">
import React from '/node_modules/.vite/deps/react.js';
import ReactDOM from '/node_modules/.vite/deps/react-dom_client.js';
import {DistantTeacherParticipantForm as Form} from '/src/pages/DistantTeacherParticipantForm.jsx';
const root=ReactDOM.createRoot(document.getElementById('root'));
window.saved=null;window.calls=[];window.fail=false;window.conflict=false;
const api={getMine:async()=>window.saved,saveDraft:async(payload,key)=>{
window.calls.push({payload,key});
if(window.conflict)throw {status:409};
window.saved={...payload,id:'synthetic-app',status:'draft',version:(payload.expected_version??0)+1};
if(window.fail){window.fail=false;throw new Error('response lost');}
return window.saved;}};
window.mount=()=>root.render(React.createElement(Form,{user:{id:'synthetic-user'},draftApi:api}));
window.mount();
</script></body></html>`));
});}}]});
await server.listen();
const origin=`http://127.0.0.1:${server.httpServer.address().port}`;
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
try {
  const page=await browser.newPage();
  page.setDefaultTimeout(10000);
  page.on('pageerror',error=>console.error(error.message));
  await page.route('**/*',route=>route.request().url().startsWith(origin) &&
    !new URL(route.request().url()).pathname.startsWith('/api/') ? route.continue():route.abort());
  await page.goto(origin+'/__c42e');
  const save=page.getByRole('button',{name:'Сохранить черновик',exact:true});
  await save.waitFor();
  await page.waitForFunction(()=>!document.querySelector('#dt-position').disabled);
  await page.locator('#dt-position').fill('Учитель');
  await page.evaluate(()=>window.fail=true);
  await save.click();
  await page.getByRole('alert').waitFor();
  assert.equal(await page.locator('#dt-position').inputValue(),'Учитель');
  await save.click();
  await page.getByText('Изменения черновика сохранены.',{exact:true}).waitFor();
  assert.equal(await page.evaluate(()=>window.calls[0].key===window.calls[1].key),true);
  await page.reload();
  // New document means empty synthetic server. Install saved response and reopen.
  await page.waitForFunction(()=>Boolean(window.mount));
  await page.evaluate(()=>{window.saved={id:'synthetic-app',status:'draft',version:2,position:'Сохранённый учитель'};});
  await page.getByRole('button',{name:'Загрузить сохранённую заявку'}).click();
  await page.waitForFunction(()=>document.querySelector('#dt-position').value==='Сохранённый учитель');
  await page.locator('#dt-position').fill('Изменение');
  await page.evaluate(()=>window.conflict=true);
  await save.click();
  await page.getByRole('alert').waitFor();
  assert.equal(await save.isDisabled(),true);
  assert.equal(await page.locator('#dt-position').inputValue(),'Изменение');
  console.log('C42E browser: load, save, lost-response retry key, reopen, conflict PASS');
} finally {
  await browser.close();
  await server.close();
}
