import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import {chromium,browserPath} from './frdo_browser_runtime.mjs';
const build=resolve(process.env.UI_BUILD_DIR),out=resolve(process.env.UI_EVIDENCE_DIR);
await mkdir(out,{recursive:true});
const base='http://127.0.0.1:18082';
const documents={rules_reference:'reg3a-rules-1',rules_sha256:'a'.repeat(64),rules_text:'ТЕСТОВОЕ ПОЛОЖЕНИЕ. НЕ ЯВЛЯЕТСЯ ЮРИДИЧЕСКИМ ДОКУМЕНТОМ.\n'+('Тестовый длинный текст для проверки прокрутки.\n'.repeat(100))+'<img src=x onerror="window.reg3aUnsafe=true">',rules_version:'ТЕСТ-1',consent_revision_id:'reg3a-consent-1',consent_sha256:'b'.repeat(64),consent_text:'ТЕСТОВОЕ СОГЛАСИЕ. Только проверка интерфейса, без юридической силы.',consent_version:'ТЕСТ-1'};
const validStatus=()=>({available:true,period_open:true,synthetic:true,blockers:[],documents:structuredClone(documents)});
const user={id:'reg3a-synthetic-account',email:'account@example.com',full_name:'ТЕСТОВЫЙ аккаунт',is_active:true,is_email_verified:true,mfa_enabled:false,roles:[]};
const checks=[],calls=[],errors=[];
function check(value,name){assert.ok(value,name);checks.push({check:name,result:'PASS'});}
const browser=await chromium.launch({headless:true,executablePath:browserPath});
let state=validStatus(),nextPost=null,posts=[],authenticated=false;
const context=await browser.newContext({serviceWorkers:'block',viewport:{width:1440,height:1000}});
await context.route('**/*',async route=>{
 const req=route.request(),url=new URL(req.url()),p=url.pathname;
 if(url.origin!==base)return route.abort();
 const json=(body,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
 if(p.startsWith('/api/')){
  calls.push({path:p,method:req.method()});
  if(p.endsWith('/auth/me'))return json(user);
  if(p.endsWith('/auth/registration-status'))return json({enabled:true});
  if(p.endsWith('/auth/me/permissions'))return json({mintrud:{read:false,write:false}});
  if(p.endsWith('/competition-registration/status')||p.endsWith('/workspace/registration')){
   if(req.method()==='POST'){
    posts.push(req.postDataJSON());
    if(nextPost){state=nextPost;nextPost=null;return json({detail:'competition.registration_documents_changed'},409);}
    return authenticated?json({status:'submitted',membership_id:'reg3a-membership',membership_state:'pending',membership_version:1}):json({status:'accepted',message:'ТЕСТОВЫЙ ответ. Письмо не отправлялось.'},202);
   }
   return json(authenticated?{...state,mode:'existing_account',account:{email:user.email},membership:null}:state);
  }
  if(p.endsWith('/competition-registration/register')&&req.method()==='POST'){
   posts.push(req.postDataJSON());
   if(nextPost){state=nextPost;nextPost=null;return json({detail:'competition.registration_documents_changed'},409);}
   return json({status:'accepted',message:'ТЕСТОВЫЙ ответ. Письмо не отправлялось.'},202);
  }
  if(req.method()!=='GET')throw Error('Unexpected mocked write route');
  return json({});
 }
 const file=resolve(build,p.startsWith('/assets/')?'.'+p:p==='/favicon.ico'?'favicon.ico':'index.html');
 assert.ok(file.startsWith(build+sep));
 try{return route.fulfill({status:200,contentType:({'.js':'text/javascript','.css':'text/css','.ico':'image/x-icon','.svg':'image/svg+xml','.html':'text/html'})[extname(file)]||'application/octet-stream',body:await readFile(file)});}catch{return route.fulfill({status:404,body:''});}
});
const page=await context.newPage();page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(e.message));
const rulesButton=()=>page.getByRole('button',{name:'Положение о конкурсе',exact:true});
const consentButton=()=>page.getByRole('button',{name:'Согласие на обработку персональных данных',exact:true});
const rules=()=>page.locator('input[name=accept_rules]'),consent=()=>page.locator('input[name=accept_personal_data]');
const submit=()=>page.locator('button[type=submit]');
async function load(status=validStatus()){
 state=status;posts=[];nextPost=null;
 await page.goto(base+'/distant-teacher/register');
 await page.getByTestId('competition-register-page').waitFor();
 await page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));
}
async function fill(){
 for(const [name,value] of Object.entries({last_name:'ТЕСТ-Фамилия',first_name:'ТЕСТ-Имя',municipality:'ТЕСТ-Муниципалитет',organization:'ТЕСТ-Организация',position:'ТЕСТ-Должность',...(authenticated?{}:{email:'reg3a@example.com'})}))await page.locator(`input[name=${name}]`).fill(value);
}
async function accept(){await rules().check();await consent().check();}
try{
 await load({available:false,period_open:true,synthetic:true,blockers:['documents_unavailable','email_delivery_disabled'],documents:null});
 check(await rulesButton().isDisabled()&&await consentButton().isDisabled(),'both missing documents have no fake links');
 check(await page.getByText('Документ ещё не опубликован или временно недоступен.',{exact:true}).count()===2,'individual missing document explanations');
 check(await submit().isDisabled()&&await rules().isDisabled()&&await consent().isDisabled(),'missing documents cannot be accepted or submitted');
 check((await page.locator('body').innerText()).includes('Подтверждение электронной почты временно недоступно.'),'SMTP blocker explained without internal code');
 await page.locator('form').evaluate(f=>f.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
 check(posts.length===0,'fail closed even on synthetic form submit');
 for(const kind of ['rules','consent']){
  const partial=Object.fromEntries(Object.entries(documents).filter(([k])=>k.startsWith(kind+'_')));
  await load({available:false,period_open:true,synthetic:true,blockers:['documents_unavailable'],documents:partial});
  const present=kind==='rules'?rulesButton():consentButton(),absent=kind==='rules'?consentButton():rulesButton();
  check(await present.isEnabled()&&await absent.isDisabled(),kind+' can be read independently while other document missing');
  await present.click();await page.getByRole('dialog').waitFor();
  check(await page.getByLabel('Полный текст документа').textContent()===partial[kind+'_text'],kind+' modal contains the entire exact API text');
  await page.keyboard.press('Escape');
  check(await page.getByRole('dialog').count()===0,kind+' modal closes with Escape');
 }
 await load({...validStatus(),available:false,blockers:['email_delivery_disabled']});
 check(await rulesButton().isEnabled()&&await consentButton().isEnabled()&&await submit().isDisabled(),'both documents remain readable while SMTP disables registration');
 await consentButton().click();await page.getByRole('dialog').waitFor();
 check(await page.getByLabel('Полный текст документа').textContent()===documents.consent_text,'SMTP outage does not hide consent text');await page.keyboard.press('Escape');
 await load();await fill();check(!await rules().isChecked()&&!await consent().isChecked(),'neither acceptance is automatic');
 await rulesButton().click();const dialog=page.getByRole('dialog',{name:'Положение о конкурсе'});await dialog.waitFor();
 check(await dialog.evaluate(el=>el.matches(':modal')),'native modal semantics and focus isolation');
 check((await dialog.innerText()).includes('Версия: ТЕСТ-1'),'API-supplied version displayed');
 check(await dialog.locator('img').count()===0&&await page.evaluate(()=>window.reg3aUnsafe===undefined),'document HTML-looking text is never interpreted');
 check(await dialog.getByLabel('Полный текст документа').evaluate(el=>el.scrollHeight>el.clientHeight),'long document scrolls inside dialog');
 await page.screenshot({path:resolve(out,'REG3A-desktop-documents.png')});
 await page.keyboard.press('Escape');
 check(await rulesButton().evaluate(el=>el===document.activeElement),'Escape restores focus to document button');
 check(await page.locator('input[name=last_name]').inputValue()==='ТЕСТ-Фамилия','opening document preserves draft fields');
 await consentButton().click();await page.getByRole('dialog').getByRole('button',{name:'Закрыть документ'}).click();
 check(await page.getByRole('dialog').count()===0&&await page.locator('input[name=organization]').inputValue()==='ТЕСТ-Организация','close button preserves fields');
 await accept();nextPost={...validStatus(),documents:{...documents,rules_reference:'reg3a-rules-2'}};
 await submit().click();await page.getByRole('alert').waitFor();await page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));
 check(!await rules().isChecked()&&await consent().isChecked(),'only rules acceptance resets when rules edition changes');
 check(await page.locator('input[name=last_name]').inputValue()==='ТЕСТ-Фамилия','edition refresh does not remount form');
 check((await page.getByRole('alert').innerText()).includes('Документы конкурса изменились'),'server edition conflict has understandable message');
 check(posts[0].rules_reference===documents.rules_reference&&posts[0].consent_sha256===documents.consent_sha256,'first request binds exact accepted document identities');
 await rules().check();await submit().click();await page.getByRole('heading',{name:'Подтверждение электронной почты',exact:true}).waitFor();
 check(posts[1].rules_reference==='reg3a-rules-2'&&posts[1].rules_sha256===documents.rules_sha256,'retry submits exact new edition after renewed acceptance');
 await load();await fill();await accept();nextPost={...validStatus(),documents:{...documents,consent_sha256:'c'.repeat(64)}};
 await submit().click();await page.getByRole('alert').waitFor();await page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));
 check(await rules().isChecked()&&!await consent().isChecked(),'only consent acceptance resets when consent SHA changes');
 await load();await fill();await accept();nextPost={...validStatus(),documents:{...documents,consent_version:'ТЕСТ-2'}};
 await submit().click();await page.getByRole('alert').waitFor();await page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));
 check(await rules().isChecked()&&!await consent().isChecked(),'optional consent version change also resets only its acceptance');
 await page.setViewportSize({width:390,height:844});await rulesButton().click();await page.getByRole('dialog').waitFor();
 const box=await page.getByRole('dialog').boundingBox();
 check(box.width<=374&&box.height<=760&&box.x>=0,'mobile modal fits viewport');
 check(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'mobile document causes no horizontal overflow');
 await page.screenshot({path:resolve(out,'REG3A-mobile-document.png')});await page.keyboard.press('Escape');
 authenticated=true;await page.addInitScript(()=>sessionStorage.setItem('obrportal_access_token','reg3a-synthetic-session'));
 await load();await fill();await accept();await submit().click();await page.getByRole('heading',{name:'Состояние регистрационной заявки',exact:true}).waitFor();
 check(posts.length===1&&!('email' in posts[0])&&!('user_id' in posts[0]),'existing-account submission preserves identity contract');
 check(posts[0].consent_revision_id===documents.consent_revision_id&&posts[0].rules_sha256===documents.rules_sha256,'existing-account submission binds exact document editions');
 check(errors.length===0,'no browser page errors');
}finally{
 await writeFile(resolve(out,'REG3A-browser-checks.json'),JSON.stringify({checks,errors,requests:calls,all_api_calls_mocked:true,real_backend_writes:0},null,2));
 await context.close();await browser.close();
}
console.log('PASS '+checks.length+' browser checks; no backend requests forwarded');
