// Synthetic UI-only test. No real backend, auth token, PostgreSQL or XML.
import {createServer} from 'vite';
import {chromium} from 'playwright-core';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

const server=await createServer({root:fileURLToPath(new URL('../',import.meta.url)),
  optimizeDeps:{noDiscovery:true,include:['react','react-dom/client']},server:{host:'127.0.0.1',port:5189,strictPort:true},
  plugins:[{name:'mintrud-root-harness',configureServer(server){
    server.middlewares.use('/__mintrud_root',async(_req,res)=>{
      res.setHeader('Content-Type','text/html; charset=utf-8');
      res.end(await server.transformIndexHtml('/__mintrud_root',`<html><body><div id="root"></div><script type="module">
import React from '/node_modules/.vite/deps/react.js';
import ReactDOM from '/node_modules/.vite/deps/react-dom_client.js';
import Review from '/src/components/admin/MintrudApplicabilityReview.jsx';
import Overview from '/src/components/admin/MintrudApplicabilityOverview.jsx';
window.posts=[];window.refreshes=[];window.recovered=false;
const api={getAdminMintrudLocalReview:async()=>({decision_state:window.recovered?'current':'missing',
can_reconcile_missing_applicability:!window.recovered,calculated_decision:'required',rule_version:'v1',
rule_reason:'rule',input_fingerprint:'a'.repeat(64),reconciliation_approval_event_id:'synthetic-event',
approval_current:true,historical_export:false,issues:[],can_save:false}),
reconcileAdminMintrudMissingApplicability:async(id,payload)=>{window.posts.push({id,payload});window.recovered=true;},
getAdminMintrudMissingApplicabilityPreview:async()=>({summary:{approved_without_decision:window.recovered?1:2,
preliminary_no_history:window.recovered?1:2},items:[],read_only:true,database_writes:0})};
function App(){const [revision,setRevision]=React.useState(0);return React.createElement(React.Fragment,null,
React.createElement(Overview,{api,revision}),React.createElement(Review,{obligationId:'synthetic-obligation',api,
busy:false,onBusy:()=>{},onSaved:()=>{},reload:async id=>{window.refreshes.push(id);setRevision(x=>x+1);}}));}
ReactDOM.createRoot(document.getElementById('root')).render(React.createElement(App));
</script></body></html>`));
    });
  }}],clearScreen:false});
await server.listen();
const origin='http://127.0.0.1:5189';
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
try {
  const page=await browser.newPage();page.setDefaultTimeout(15000);
  await page.route('**/*',route=>route.request().url().startsWith(origin) &&
    !new URL(route.request().url()).pathname.startsWith('/api/')?route.continue():route.abort());
  page.on('dialog',dialog=>dialog.accept()); // synthetic confirmation only
  await page.goto(origin+'/__mintrud_root');
  await page.getByText('Утверждено без решения: 2.',{exact:false}).waitFor();
  await page.getByRole('button',{name:'Предварительный просмотр групповой сверки'}).click();
  await page.getByText('Массовое восстановление и создание XML здесь не выполняются.').waitFor();
  assert.equal(await page.evaluate(()=>window.posts.length),0);
  await page.getByRole('button',{name:'Проверить применимость и готовность',exact:true}).click();
  const recover=page.getByRole('button',{name:'Восстановить готовность для утверждённой записи',exact:true});
  await recover.click();
  assert.equal(await page.evaluate(()=>window.posts.length),0);
  await page.getByRole('textbox',{name:'Основание исторической сверки',exact:false}).fill('commission-review-123');
  await recover.click();
  await page.getByText('Утверждено без решения: 1.',{exact:false}).waitFor();
  assert.equal(await page.evaluate(()=>window.posts.length),1);
  assert.deepEqual(await page.evaluate(()=>window.refreshes),['synthetic-obligation']);
  assert.equal(await page.evaluate(()=>window.posts[0].payload.expected_rule_version),'v1');
  assert.equal(await page.evaluate(()=>window.posts[0].payload.historical_review_ref),'commission-review-123');
  assert.equal(page.url(),origin+'/__mintrud_root');
  console.log('PASS: aggregate/preview read-only, historical evidence required, scoped refresh without page reload');
} finally {await browser.close();await server.close();}
