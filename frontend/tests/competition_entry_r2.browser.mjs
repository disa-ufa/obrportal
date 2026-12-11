import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import { chromium } from "playwright-core";
import { entryFixture } from "./competition_entry_r2.fixtures.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const evidence = process.env.ENTRY_R2_EVIDENCE;
if (!evidence) throw Error("Explicit evidence directory required");
await mkdir(evidence, { recursive: true });
const server = await createServer({ root, clearScreen: false,
  server: { host: "127.0.0.1", port: 0, hmr: { host: "127.0.0.1" }, forwardConsole: false, watch: null, proxy: {}, fs: { strict: true } },
  optimizeDeps: { noDiscovery: true, include: ["react", "react-dom", "react-dom/client", "react-router-dom", "lucide-react"] } });
await server.listen();
const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
const harnessModule = `
import React from 'react';
import {createRoot} from 'react-dom/client';
import {flushSync} from 'react-dom';
import {MemoryRouter,Routes,Route,useNavigate} from 'react-router-dom';
import '/src/styles/index.css';
import {DistantTeacherModule} from '/src/pages/DistantTeacherModule.jsx';
import * as auth from '/src/api/client.js';
window.calls=[];window.pending=[];window.mode={data:null};
window.fetch=async(url,options={})=>{
  const target=new URL(url,location.origin);
  if(target.pathname!=='/api/v1/competitions/distant-teacher/entry-status')throw Error('Forbidden fetch '+target.pathname);
  window.calls.push({path:target.pathname,method:options.method||'GET',authorized:Boolean(options.headers?.Authorization)});
  const mode=window.mode;
  if(mode.network)throw new TypeError('synthetic offline');
  if(mode.delay)await new Promise(resolve=>window.pending.push(resolve));
  return new Response(mode.invalidJson?'not JSON':JSON.stringify(mode.data),{status:mode.status||200,headers:{'Content-Type':'application/json'}});
};
let updateUser;
function App(){const[user,setUser]=React.useState(null);updateUser=setUser;window.navigate=useNavigate();
return React.createElement(Routes,null,React.createElement(Route,{path:'/distant-teacher/*',element:React.createElement(DistantTeacherModule,{user,isAdmin:false})}));}
const root=createRoot(document.getElementById('root'));
flushSync(()=>root.render(React.createElement(MemoryRouter,{initialEntries:['/distant-teacher/participant']},React.createElement(App))));
window.setUser=(user)=>flushSync(()=>{updateUser(user);if(user)auth.storeToken('synthetic-'+user.id);else auth.clearToken();});
window.tokenOnlyLogout=()=>auth.clearToken();
window.unmount=()=>root.unmount();window.harnessReady=true;`;
// Let Vite handle package interop and its own React preamble instead of assuming
// the internal .vite/deps export layout (which differs between Vite versions).
await writeFile(path.join(root,"__entry_r2_harness.jsx"),harnessModule);
const harness = await server.transformIndexHtml('/__entry_r2', `<!doctype html><html lang="ru"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body><div id="root" class="mx-auto max-w-5xl p-4 md:p-8"></div><script type="module" src="/__entry_r2_harness.jsx"></script></body></html>`);

const browser = await chromium.launch({ executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe", headless: true,
  args: ["--disable-background-networking", "--disable-component-update", "--no-default-browser-check"] });
const blocked = [], errors = [], checks = [], screenshots = [];
const user = id => ({ id, full_name: `Синтетический участник ${id}`, email: `${id}@example.invalid`, roles: [{ code: "learner" }] });
try {
  const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 1000 } });
  await context.route("**/*", async route => {
    const req = route.request(), url = new URL(req.url());
    if (url.origin !== origin || url.pathname.startsWith("/api/") || req.method() !== "GET") {
      blocked.push({ origin: url.origin, path: url.pathname, method: req.method() }); return route.abort();
    }
    if (url.pathname === "/__entry_r2") return route.fulfill({ contentType: "text/html; charset=utf-8", body: harness });
    return route.continue();
  });
  const page = await context.newPage(); page.setDefaultTimeout(15000);
  page.on("pageerror", e => { if (!errors.includes(e.stack || e.message)) errors.push(e.stack || e.message); });
  await page.goto(origin+"/__entry_r2"); await page.waitForFunction(() => window.harnessReady);
  const status = page.getByRole("region", { name: "Статус участия в конкурсе", exact: true });
  const tick = () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  async function shot(name) { const file=path.join(evidence,name+".png"); await page.screenshot({ path:file, fullPage:true }); screenshots.push(file); }
  async function scenario(mode) {
    await page.evaluate(data => { window.mode={data}; window.setUser({id:'u1',full_name:'Синтетический участник',email:'u1@example.invalid',roles:[{code:'admin'}]}); }, entryFixture(mode));
    await status.locator("[data-entry-state]").waitFor();
  }
  assert.equal(await page.getByRole("link", { name: "Войти в ОбрПортал", exact:true }).count(),1);
  assert.deepEqual(await page.evaluate(() => window.calls),[]); checks.push("guest: no authenticated request");
  const href=await page.getByRole("link",{name:"Войти в ОбрПортал",exact:true}).getAttribute("href");
  assert.match(href,/source=distant-teacher&returnTo=%2Fdistant-teacher%2Fparticipant/); checks.push("auth return intent preserved");

  for (const [mode,text] of [["none","Членство участника отсутствует"],["pending","Допуск ожидает решения"],
    ["approved","Допуск подтверждён"],["rejected","В допуске отказано"],["revoked","Допуск отозван"],
    ["unconfirmed","сервер не подтвердил допуск"],["unconfigured","Конкурс пока не настроен"],
    ["closed","Приём заявок закрыт"],["existing","Подана"]]) {
    await scenario(mode); await status.getByText(text,{exact:false}).first().waitFor();
    assert.equal(await status.locator("input,textarea,select,input[type=file]").count(),0);
    assert.equal(await status.getByRole("button").count(),1);
    await shot(mode+"-desktop"); checks.push(mode+": server state, read-only sections");
  }
  await scenario("approved"); await page.setViewportSize({width:390,height:844}); await tick();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth),true);
  await shot("approved-mobile"); checks.push("mobile: no document horizontal overflow");
  await page.setViewportSize({width:1280,height:1000});

  for (const [mode,text] of [[{status:401},"Сеанс завершён"],[{status:403},"Сервер запретил"],
    [{status:404},"Сервис статуса участия не найден"],[{status:503},"Сервер временно недоступен"],
    [{network:true},"Не удалось связаться"],[{invalidJson:true},"Не удалось проверить ответ"],
    [{data:{bad:true}},"Не удалось проверить ответ"]]) {
    await page.evaluate(mode => { window.mode=mode; },mode);
    await status.getByRole("button").click(); await status.getByRole("alert").waitFor();
    assert.match(await status.getByRole("alert").textContent(),new RegExp(text));
    assert.equal(await status.locator("[data-entry-state]").count(),0); checks.push("error: "+text);
  }
  await shot("invalid-response-desktop");
  await page.evaluate(data=>{window.mode={data};},entryFixture("pending"));
  await status.getByRole("button",{name:"Повторить загрузку"}).click();
  await status.getByText("Допуск ожидает решения",{exact:true}).waitFor(); checks.push("retry recovers without stale data");

  // Keep the original response alive even after AbortSignal, to prove fencing.
  await page.evaluate(data=>{window.mode={data,delay:true};},entryFixture("approved"));
  await status.getByRole("button").click(); await page.waitForFunction(()=>window.pending.length===1);
  await status.getByText("Загружаем статус участия…").waitFor(); await shot("loading-desktop");
  await page.evaluate(data=>{window.mode={data};window.setUser({id:'u2',full_name:'Другой синтетический пользователь',roles:[{code:'learner'}]});},entryFixture("rejected"));
  await status.getByText("В допуске отказано",{exact:true}).waitFor();
  await page.evaluate(()=>window.pending.shift()()); await tick();
  assert.equal(await status.getByText("Допуск подтверждён",{exact:true}).count(),0);
  await status.getByText("В допуске отказано",{exact:true}).waitFor(); checks.push("user switch ignores stale response");

  await page.evaluate(data=>{window.mode={data,delay:true};},entryFixture("approved"));
  await status.getByRole("button").click(); await page.waitForFunction(()=>window.pending.length===1);
  const beforeLogout=await page.evaluate(()=>window.calls.length);
  await page.evaluate(()=>window.setUser(null)); await page.getByRole("link",{name:"Войти в ОбрПортал",exact:true}).waitFor();
  await page.evaluate(()=>window.pending.shift()()); await tick();
  assert.equal(await status.count(),0); assert.equal(await page.evaluate(()=>window.calls.length),beforeLogout);
  checks.push("logout during request clears view and emits no guest fetch");

  await scenario("approved"); await page.evaluate(()=>window.tokenOnlyLogout());
  await status.getByText("Для проверки статуса войдите в ОбрПортал повторно.").waitFor();
  assert.equal(await status.locator("[data-entry-state]").count(),0); checks.push("token-only logout hides resolved status immediately");
  await page.evaluate(()=>window.setUser(null));
  await page.evaluate(()=>window.navigate('/distant-teacher'));
  await page.locator('#dt-landing-title').waitFor();
  assert.equal(await page.locator('[data-brand-mark="true"]').count(),1);
  await shot("public-landing-desktop"); checks.push("public landing and brand preserved");
  await page.evaluate(()=>window.navigate('/distant-teacher/participant'));
  await scenario("approved");
  await page.evaluate(data=>{window.mode={data,delay:true};},entryFixture("approved"));
  await status.getByRole("button").click(); await page.waitForFunction(()=>window.pending.length===1);
  await page.evaluate(()=>window.unmount()); await page.evaluate(()=>window.pending.shift()()); await tick();
  assert.equal(await page.locator('#root').textContent(),""); checks.push("unmount ignores pending request");
  const calls=await page.evaluate(()=>window.calls);
  assert(calls.every(c=>c.method==="GET"&&c.authorized&&c.path==="/api/v1/competitions/distant-teacher/entry-status"));
  assert.deepEqual(await page.evaluate(()=>Object.keys(localStorage)),[]);
  assert.deepEqual(blocked,[]); assert.deepEqual(errors,[]); checks.push("no write requests, external API, persisted data or browser errors");
  const report={result:"PASS",checks:checks.length,passed:checks,requests:calls,writeRequests:0,realApiRequests:0,blocked,pageErrors:errors,screenshots};
  await writeFile(path.join(evidence,"browser-results.json"),JSON.stringify(report,null,2));
  console.log(JSON.stringify({BROWSER_TESTS:"PASS",checks:checks.length,writeRequests:0,realApiRequests:0,screenshots:screenshots.length}));
} catch(error) {
  await writeFile(path.join(evidence,"browser-failure.json"),JSON.stringify({message:error.message,checks,blocked,pageErrors:errors},null,2));
  throw error;
} finally { await browser.close(); await server.close(); }
