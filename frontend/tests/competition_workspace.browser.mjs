import assert from 'node:assert/strict';
import {createServer} from 'vite';
import {chromium} from 'playwright-core';
import {mkdir,writeFile,unlink} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url));
const evidence=process.env.COMPETITION_WORKSPACE_EVIDENCE;if(!evidence)throw Error('Explicit evidence required');await mkdir(evidence,{recursive:true});
const entry='__workspace_test_harness.jsx';
await writeFile(path.join(root,entry),`import React from 'react';import{createRoot}from'react-dom/client';import{flushSync}from'react-dom';import{MemoryRouter,Routes,Route,useNavigate}from'react-router-dom';import{CompetitionWorkspace}from'/src/pages/CompetitionWorkspace.jsx';import{storeToken}from'/src/api/client.js';import'/src/styles/index.css';let change;function App(){const[user,setUser]=React.useState(null);change=setUser;window.go=useNavigate();return <Routes><Route path="/distant-teacher/*" element={<CompetitionWorkspace user={user}/>}/></Routes>}createRoot(document.getElementById('root')).render(<MemoryRouter initialEntries={['/distant-teacher/participant']}><App/></MemoryRouter>);window.login=(id)=>flushSync(()=>{storeToken('synthetic-'+id);change({id,full_name:'ТЕСТ '+id})});window.ready=true;`);
const server=await createServer({root,clearScreen:false,define:{'import.meta.env.VITE_API_BASE_URL':JSON.stringify('')},server:{host:'127.0.0.1',port:0,hmr:false,watch:null,proxy:{},fs:{strict:true}},optimizeDeps:{noDiscovery:true,include:['react','react-dom','react-dom/client','react-router-dom','lucide-react']}});await server.listen();const origin='http://127.0.0.1:'+server.httpServer.address().port;
const html=await server.transformIndexHtml('/__workspace',`<!doctype html><html lang="ru"><head><meta charset="UTF-8"></head><body><main id="root" class="mx-auto max-w-5xl p-4"></main><script type="module" src="/${entry}"></script></body></html>`);
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE||(process.platform==='win32'?'C:/Program Files/Google/Chrome/Application/chrome.exe':undefined),headless:true,args:['--disable-background-networking','--disable-component-update']});
const calls=[],checks=[],errors=[];let role='participant',approved=false,app=null,accepted=false,uploaded=false,published=false;
const config={id:'contest',slug:'distant-teacher',title:'Дистанционный учитель — ТЕСТ',status:'registration',timezone:'Asia/Yekaterinburg',version:2,applications_open_at:'2026-01-01T00:00:00Z',applications_close_at:'2027-01-01T00:00:00Z',allowed_transitions:['review'],criteria:[{code:'clarity',label:'ТЕСТ: ясность',max:10},{code:'method',label:'ТЕСТ: методика',max:10},{code:'presentation',label:'ТЕСТ: представление',max:10}]};
const members=[];const material={id:'material',original_filename:'demo.txt',version_number:1,size_bytes:5,current_version_id:'version'};
const context=await browser.newContext({serviceWorkers:'block',viewport:{width:1280,height:1000}});
try{
 await context.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url());if(u.origin!==origin){errors.push('External request denied: '+u.origin);return route.abort();}
  if(u.pathname==='/__workspace')return route.fulfill({contentType:'text/html; charset=utf-8',body:html});
  if(!u.pathname.startsWith('/api/'))return route.continue();
  const p=u.pathname.split('/workspace')[1]??'';const method=req.method();calls.push({path:u.pathname,method});let data={};
  if(u.pathname.endsWith('/public-configuration'))data={configuration:config};
  else if(u.pathname.endsWith('/published-results'))data={published,rows:published?[{rank:1,work_code:'ТЕСТ-1',score:'24.00'}]:[]};
  else if(p===''&&method==='GET')data={configuration:config,roles:role==='organizer'?['competition_committee']:role==='expert'?['competition_expert']:approved?['competition_participant']:[],memberships:members,can_manage:role==='organizer',can_assess:role==='expert'};
  else if(p==='/memberships'&&method==='POST'){members.push({id:'membership',role_code:JSON.parse(req.postData()).role,state:'pending',version:1});data=members.at(-1);}
  else if(p==='/memberships')data=members.map(x=>({...x,full_name:'ТЕСТ участник',email:'synthetic@example.invalid',user_id:'participant'}));
  else if(p.startsWith('/memberships/')&&method==='PUT'){approved=true;members[0].state='approved';members[0].version=2;data=members[0];}
  else if(p==='/application/draft'){app={id:'application',status:'draft',version:(app?.version??0)+1,...JSON.parse(req.postData())};data=app;}
  else if(p==='/application')data=app;
  else if(p==='/consent')data={content:'ТЕСТОВОЕ СОГЛАСИЕ. Не юридический документ.',revision_id:'revision',version:1,synthetic:true,accepted};
  else if(p==='/application/consent'){accepted=true;data={accepted:true};}
  else if(p==='/materials'&&method==='POST'){uploaded=true;app.version++;data=material;}
  else if(p==='/materials')data=uploaded?[material]:[];
  else if(p==='/application/submit'){app.status='submitted';app.version++;data=app;}
  else if(p==='/applications')data=app?[{...app,full_name:'ТЕСТ участник'}]:[];
  else if(p==='/applications/application')data={application:app,materials:[material]};
  else if(p==='/result')data={published,result:published?{rank:1,score:'24.00'}:null};
  else if(p==='/assignments')data=[{id:'assignment',application_id:'application',criteria:config.criteria,version:1,finalized:false}];
  else if(p==='/assignments/assignment')data={saved:true};
  else if(p==='/results/preview')data={rows:[{rank:1,work_code:'ТЕСТ-1',score:'24.00'}]};
  else if(p==='/results/publish'){published=true;data={published};}
  else if(p.endsWith('/history'))data=[];
  else throw Error('Unhandled test API '+method+' '+p);
  return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
 });
 const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(15000);await page.goto(origin+'/__workspace');await page.waitForFunction(()=>window.ready&&window.go);
 await page.getByText('Требуется вход в отдельную тестовую учётную запись.',{exact:false}).waitFor();checks.push('anonymous_login_required');
 await page.evaluate(()=>window.login('participant'));await page.getByRole('button',{name:'Запросить участие',exact:true}).click();await page.getByText('Участник:',{exact:false}).waitFor();checks.push('membership_pending_request');
 role='organizer';await page.evaluate(()=>{window.login('organizer');window.go('/distant-teacher/committee')});await page.getByRole('button',{name:'Одобрить',exact:true}).click();await page.getByText('Решение о допуске сохранено').waitFor();checks.push('independent_membership_review');
 role='participant';await page.evaluate(()=>{window.login('participant');window.go('/distant-teacher/participant')});await page.getByLabel('Должность *').fill('Учитель ТЕСТ');await page.getByLabel('Организация *').fill('Тестовая организация');await page.getByLabel('Муниципалитет *').fill('Тестовый район');await page.getByRole('button',{name:'Создать черновик',exact:true}).click();await page.getByText('Черновик сохранён').waitFor();checks.push('real_form_saves_via_api');
 await page.getByRole('checkbox').check();await page.getByRole('button',{name:'Подтвердить тестовое согласие'}).click();await page.getByText('Тестовое согласие сохранено').waitFor();checks.push('consent_explicit_revision');
 await page.getByLabel('Текстовый конкурсный материал').setInputFiles({name:'demo.txt',mimeType:'text/plain',buffer:Buffer.from('ТЕСТ')});await page.getByRole('button',{name:'Загрузить материал',exact:true}).click();await page.getByText('Материал сохранён, контрольная сумма проверена').waitFor();checks.push('material_upload_button');
 await page.getByRole('button',{name:'Подать заявку',exact:true}).click();await page.getByText('Заявка подана.',{exact:false}).waitFor();checks.push('submit_confirmation');
 role='organizer';await page.evaluate(()=>{window.login('organizer');window.go('/distant-teacher/committee')});await page.getByRole('button',{name:'Анкета и материалы'}).click();await page.getByText('Анкета выбранной заявки').waitFor();checks.push('detail_not_lost_after_read');
 role='expert';await page.evaluate(()=>{window.login('expert');window.go('/distant-teacher/expert')});await page.getByLabel('ТЕСТ: ясность: 0–10').fill('8');await page.getByLabel('ТЕСТ: методика: 0–10').fill('9');await page.getByLabel('ТЕСТ: представление: 0–10').fill('7');await page.getByRole('button',{name:'Завершить оценивание'}).click();await page.getByText('Оценивание завершено',{exact:true}).first().waitFor();checks.push('expert_scoring');
 role='organizer';await page.evaluate(()=>{window.login('organizer');window.go('/distant-teacher/committee')});await page.getByRole('button',{name:'Рассчитать тестовый рейтинг'}).click();await page.getByText('1. ТЕСТ-1: 24.00').waitFor();await page.getByRole('button',{name:'Утвердить и опубликовать тестовые результаты'}).click();await page.getByText('Тестовые результаты утверждены и опубликованы').waitFor();checks.push('result_approval');
 role='participant';await page.evaluate(()=>{window.login('participant');window.go('/distant-teacher/participant')});await page.getByText('Место 1 · балл 24.00').waitFor();checks.push('own_result');
 await page.screenshot({path:path.join(evidence,'participant-synthetic-contract.png'),fullPage:true});assert.equal(errors.length,0);assert(calls.filter(c=>c.method!=='GET').length>=8);
 await writeFile(path.join(evidence,'browser-contract.json'),JSON.stringify({result:'PASS',kind:'synthetic browser contract; not real DB E2E',checks,calls,page_errors:errors},null,2));console.log('BROWSER_CONTRACT=PASS; checks='+checks.length);
}finally{await browser.close();await server.close();await unlink(path.join(root,entry));}
