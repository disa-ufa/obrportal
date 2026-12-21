import assert from 'node:assert/strict';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import {chromium,browserPath} from './frdo_browser_runtime.mjs';
const build=resolve(process.env.UI_BUILD_DIR),out=resolve(process.env.UI_EVIDENCE_DIR),base='http://127.0.0.1:18082';
await mkdir(out,{recursive:true});
const docs={rules_reference:'REG3B-TEST-rules',rules_sha256:'a'.repeat(64),rules_text:'ТЕСТОВОЕ ПОЛОЖЕНИЕ. Без юридической силы.',consent_revision_id:'REG3B-TEST-consent',consent_sha256:'b'.repeat(64),consent_text:'ТЕСТОВОЕ СОГЛАСИЕ. Без юридической силы.'};
const user={id:'REG3B-TEST-participant',email:'account@example.com',full_name:'ТЕСТОВЫЙ УЧАСТНИК',is_active:true,is_email_verified:true,mfa_enabled:false,roles:[]};
const config={id:'REG3B-TEST-contest',slug:'distant-teacher',title:'ТЕСТОВЫЙ КОНКУРС',status:'registration',timezone:'Asia/Yekaterinburg',version:1,applications_open_at:'2026-01-01T00:00:00Z',applications_close_at:'2027-12-31T23:59:00Z',criteria:[],allowed_transitions:[]};
const form={id:'REG3B-TEST-intent',status:'submitted',user_id:user.id,last_name:'ТЕСТ-Фамилия',first_name:'ТЕСТ-Имя',middle_name:'ТЕСТ-Отчество',phone:'+79000000000',email:user.email,municipality:'ТЕСТ-Муниципалитет',organization_name:'ТЕСТ-Организация',position:'ТЕСТ-Должность',submitted_at:'2026-12-04T08:00:00Z',accepted_at:'2026-12-04T07:59:00Z',consent_revision_id:docs.consent_revision_id,consent_text_sha256:docs.consent_sha256,membership_id:'REG3B-TEST-member',membership_state:'pending',membership_version:1};
const checks=[],calls=[],failures=[],errors=[];
function check(value,name){assert.ok(value,name);checks.push({check:name,result:'PASS'});}
const browser=await chromium.launch({headless:true,executablePath:browserPath});
let actor='guest',member=null,next=null,hold=false,release=null,completed=false;
const P='competition_participant',E='competition_expert';
let supportsExperts=true,holdExpertStatus=false,releaseExpertStatus=null;
const context=await browser.newContext({serviceWorkers:'block',viewport:{width:1440,height:1050}});
await context.addInitScript(()=>{if(sessionStorage.getItem('REG3B-test-login')==='true')sessionStorage.setItem('obrportal_access_token','REG3B-synthetic-session');else sessionStorage.removeItem('obrportal_access_token');});
await context.route('**/*',async route=>{
 const req=route.request(),u=new URL(req.url()),p=u.pathname,m=req.method();
 if(u.origin!==base){failures.push('external request blocked');return route.abort();}
 const json=(body,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
 if(p.startsWith('/api/')){
  // Never record credentials, tokens, Authorization, passwords or request bodies.
  calls.push({path:p,search:u.search,method:m});
  if(p.endsWith('/auth/login'))return json({access_token:'REG3B-synthetic-session',token_type:'bearer'});
  if(p.endsWith('/auth/me'))return json(actor==='committee'?{...user,id:'REG3B-TEST-committee',roles:[]}:user);
  if(p.endsWith('/ready'))return json({status:'ok'});
  if(p.endsWith('/auth/registration-status'))return json({enabled:true});
  if(p.endsWith('/auth/me/permissions'))return json({mintrud:{read:false,write:false}});
  if(p.endsWith('/capabilities'))return json({enabled:true});
  if(p.endsWith('/public-configuration'))return json({configured:true,synthetic:true,configuration:config});
  if(p.endsWith('/entry-status'))return json({competition_exists:true,competition_status:'registration',timezone:config.timezone,applications_open_at:config.applications_open_at,applications_close_at:config.applications_close_at,evaluated_at:'2026-12-04T08:30:00Z',memberships:member?[{role_code:member.role_code,state:member.state}]:[],admission_verified:member?.state==='approved',role_scope_state:member?.state==='approved'?'roles_confirmed_read_only':'membership_unverified',application_status:null,ui:{state:member?.state==='approved'?'eligible_read_only':'admission_not_verified',reason:'competition.backend_not_qualified',registration_open:true,can_view_own_application:false,can_start_application:false,can_update_draft:false,can_upload_materials:false,can_submit_application:false}});
  if(p.endsWith('/workspace')&&m==='GET')return json({configuration:config,roles:actor==='committee'?['competition_committee']:member?.state==='approved'?[member.role_code]:[],memberships:member?[member]:[],can_manage:actor==='committee',can_participate:member?.state==='approved'&&member.role_code===P,can_assess:member?.state==='approved'&&member.role_code===E});
  if(p.endsWith('/competition-registration/status')||p.endsWith('/workspace/registration')&&m==='GET'){
   const role=u.searchParams.get('requested_role')||P;
   if(holdExpertStatus&&role===E){holdExpertStatus=false;await new Promise(r=>releaseExpertStatus=r);}
   return json({available:!member,period_open:true,synthetic:true,blockers:member?['already_requested']:[],documents:docs,
    ...(supportsExperts?{supported_roles:[P,E]}:{}),...(actor!=='guest'?{mode:'existing_account',requested_role:role,submitted_role:member?.role_code??null,account:{email:user.email},membership:member?.role_code===role?member:null}:{})});
  }
  if(m!=='GET'){
   if(hold)await new Promise(r=>release=r);
   if(next){const response=next;next=null;if(response.abort)return route.abort('failed');return json(response.body,response.status);}
   if(p.endsWith('/competition-registration/register')||p.endsWith('/competition-registration/resend')||p.endsWith('/competition-registration/forgot-password'))return json({status:'accepted',message:'ТЕСТОВЫЙ нейтральный ответ; реальная доставка не выполняется.'},202);
   if(p.endsWith('/competition-registration/set-password'))return json({status:'ok',registration_status:'submitted',return_to:'/distant-teacher'});
   if(p.endsWith('/auth/reset-password'))return json({status:'ok'});
   if(p.endsWith('/workspace/registration')){member={id:form.membership_id,state:'pending',version:1,role_code:req.postDataJSON().requested_role};return json({status:'submitted',membership_id:member.id,membership_state:member.state,membership_version:1});}
   if(p.endsWith('/memberships/'+form.membership_id)&&m==='PUT'){
    const body=req.postDataJSON();check(body.expected_version===form.membership_version&&!!req.headers()['idempotency-key'],'committee decision binds version and idempotency key');
    member={id:form.membership_id,state:body.state,version:form.membership_version+1,role_code:form.requested_role||P};form.membership_state=member.state;form.membership_version=member.version;return json(member);
   }
   failures.push('unhandled write');return json({detail:'test.unhandled'},500);
  }
  if(p.endsWith('/registration-forms')){const role=u.searchParams.get('requested_role')||P,match=role===(form.requested_role||P),state=u.searchParams.get('state');const items=match&&(!state||form.membership_state===state)?[form]:[];return json({requested_role:role,items,totals:{all:match?1:0,pending:match&&form.membership_state==='pending'?1:0,approved:match&&form.membership_state==='approved'?1:0,rejected:match&&form.membership_state==='rejected'?1:0,revoked:match&&form.membership_state==='revoked'?1:0},filtered_total:items.length});}
  if(p.endsWith('/registration-forms/'+form.id))return json({form:{...form,requested_role:form.requested_role||P},registration_checks:{has_form:true,email_verified:true,documents_verified:true},can_decide:true,history:[],consent:{integrity_verified:true,version:'ТЕСТ-1',text:docs.consent_text,approval_document_id:'ТЕСТ-ДОКУМЕНТ'},rules:{reference:docs.rules_reference,sha256:docs.rules_sha256,archived_text_available:true,integrity_verified:true,text:docs.rules_text}});
  if(p.endsWith('/memberships'))return json(member?[{...member,user_id:user.id,full_name:user.full_name,email:user.email,has_registration_form:true}]:[]);
  if(p.endsWith('/applications')||p.endsWith('/materials')||p.endsWith('/assignments'))return json([]);
  if(p.endsWith('/application'))return json(null);
  if(p.endsWith('/consent'))return json({accepted:false,content:'ТЕСТОВОЕ СОГЛАСИЕ',revision_id:'TEST',synthetic:true});
  if(p.endsWith('/result'))return json({published:false,result:null});
  if(p.endsWith('/history'))return json([]);
  failures.push('unhandled GET '+p);return json({});
 }
 const file=resolve(build,p.startsWith('/assets/')?'.'+p:p==='/favicon.ico'?'favicon.ico':'index.html');assert.ok(file.startsWith(build+sep));
 try{return route.fulfill({status:200,contentType:({'.js':'text/javascript','.css':'text/css','.ico':'image/x-icon','.svg':'image/svg+xml','.html':'text/html'})[extname(file)]||'application/octet-stream',body:await readFile(file)});}catch{return route.fulfill({status:404,body:''});}
});
const page=await context.newPage();page.setDefaultTimeout(10000);page.on('pageerror',()=>errors.push('browser page error'));
const body=()=>page.locator('body').innerText();
const submit=()=>page.locator('button[type=submit]').first();
const writes=()=>calls.filter(x=>x.method!=='GET').length;
async function goto(path){await page.goto(base+path);await page.locator('main').first().waitFor();}
async function idle(){await page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));}
async function loginAs(who){actor=who;await page.evaluate(v=>{sessionStorage.setItem('REG3B-test-login',v?'true':'false');sessionStorage.removeItem('obrportal_access_token');localStorage.removeItem('obrportal_access_token');},who!=='guest');}
async function registerForm(){await goto('/distant-teacher/register');await page.getByTestId('competition-register-page').waitFor();await idle();for(const [name,value] of Object.entries({last_name:'  ТЕСТ-Фамилия  ',first_name:'  ТЕСТ   Имя  ',middle_name:'  ',phone:'8 (900) 000-00-00',municipality:'  ТЕСТ-Муниципалитет  ',organization:'  ТЕСТ-Организация  ',position:'  ТЕСТ-Должность  ',...(actor==='guest'?{email:'  REG3B@EXAMPLE.COM  '}:{})}))await page.locator(`input[name=${name}]`).fill(value);await page.locator('[name=accept_rules]').check();await page.locator('[name=accept_personal_data]').check();}
async function setup(){await goto('/distant-teacher/set-password?token=REG3B_SYNTHETIC_ONE_TIME_VALUE');await page.locator('[name=password]').waitFor();await page.waitForURL(base+'/distant-teacher/set-password');}
async function passwords(p='REG3B-test-password'){await page.locator('[name=password]').fill(p);await page.locator('[name=password_confirmation]').fill(p);}
async function dispatchTwice(){await page.locator('form').first().evaluate(f=>{for(let i=0;i<2;i++)f.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));});}
async function heldSubmit(){hold=true;release=null;const before=writes();await dispatchTwice();await page.waitForFunction(()=>!!document.querySelector('button[disabled]'));while(!release)await new Promise(r=>setTimeout(r,10));check(writes()===before+1,'in-flight duplicate submission blocked');hold=false;release();await idle();}
try{
 await registerForm();
 check(await page.getByTestId('competition-register-page').locator('svg').first().evaluate(svg=>svg.getBoundingClientRect().width>=40&&svg.getBoundingClientRect().width<=100),'TAILWIND_LAYOUT_PRESENT');
 check(await page.locator('[name=phone]').getAttribute('required')===null&&await page.locator('[name=middle_name]').getAttribute('required')===null,'optional middle name and phone preserved');
 check(await page.locator('[name=last_name]').getAttribute('maxlength')==='128'&&await page.locator('[name=organization]').getAttribute('maxlength')==='512','field limits match server contract');
 await page.locator('[name=first_name]').fill('   ');let count=writes();await submit().click();await page.getByRole('alert').waitFor();check(writes()===count&&(await body()).includes('Заполните все обязательные поля'),'whitespace-only required field rejected locally');
 await page.locator('[name=first_name]').fill('  ТЕСТ   Имя  ');
 let payload=null;const listener=req=>{if(req.url().endsWith('/competition-registration/register'))payload=req.postDataJSON();};page.on('request',listener);
 await heldSubmit();await page.getByRole('heading',{name:'Подтверждение электронной почты',exact:true}).waitFor();page.off('request',listener);
 check(payload.email==='reg3b@example.com'&&payload.first_name==='ТЕСТ Имя'&&payload.last_name==='ТЕСТ-Фамилия'&&payload.middle_name===null&&payload.phone==='+79000000000','email, spaces, optional fields and phone normalized consistently');payload=null;
 check((await body()).includes('Спам')&&(await body()).includes('установите пароль')&&(await body()).includes('не гарантирует доставку'),'accepted screen provides next steps without promising delivery');
 await page.screenshot({path:resolve(out,'REG3B-registration-accepted.png'),fullPage:true});
 const resend=()=>page.getByRole('button',{name:'Запросить письмо повторно',exact:true});
 for(const response of [{status:429,body:{detail:'rate'}},{status:503,body:{detail:'competition.registration_email_unavailable'}},{abort:true}]){next=response;await resend().click();await page.waitForFunction(()=>!document.querySelector('[aria-busy="true"]'));await page.waitForFunction(()=>document.querySelector('button')&&![...document.querySelectorAll('button')].some(b=>b.textContent.includes('Отправляем запрос')));check((await body()).includes(response.abort?'Не удалось выполнить запрос':response.status===429?'Слишком много запросов':'временно недоступно'),'resend handles '+(response.abort?'network':response.status));}
 await resend().click();await page.getByText('Запрос повторной отправки принят.',{exact:false}).waitFor();check((await body()).includes('Если адрес подходит'),'resend success remains enumeration neutral');
 for(const response of [{status:429,body:{detail:'rate'}},{abort:true},{status:503,body:{detail:'competition.registration_email_unavailable'}}]){await registerForm();next=response;await submit().click();await page.getByRole('alert').waitFor();check((await body()).includes(response.abort?'Не удалось выполнить запрос':response.status===429?'Слишком много запросов':'временно недоступно'),'registration handles '+(response.abort?'network':response.status));check(await page.locator('[name=last_name]').inputValue()==='  ТЕСТ-Фамилия  ','failed registration preserves draft');}
 for(const status of [429,503,422]){await setup();await passwords();next={status,body:{detail:'test'}};await submit().click();await page.getByRole('alert').waitFor();check(!(await body()).includes('Регистрация завершена')&&await page.locator('[name=password]').count()===1,'setup failure does not report completion: '+status);}
 await setup();await page.setViewportSize({width:390,height:844});check(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'mobile setup has no horizontal overflow');await page.screenshot({path:resolve(out,'REG3B-mobile-set-password.png'),fullPage:true});await page.setViewportSize({width:1440,height:1050});check(!page.url().includes('token='),'setup token removed from address immediately');
 check(await page.evaluate(()=>!JSON.stringify({...localStorage,...sessionStorage}).includes('REG3B_SYNTHETIC_ONE_TIME_VALUE')),'setup token never stored in browser storage');
 check((await body()).includes('От 8 до 128 символов'),'setup password policy visible');
 await passwords();await page.locator('[name=password_confirmation]').fill('different-test-password');count=writes();await submit().click();await page.getByRole('alert').waitFor();check(writes()===count&&(await body()).includes('не совпадают'),'setup mismatch blocked before request');
 await passwords();await page.getByRole('button',{name:'Показать пароль',exact:true}).click();check(await page.locator('[name=password]').getAttribute('type')==='text'&&await page.locator('[name=password_confirmation]').getAttribute('type')==='text','setup password show toggle');await page.getByRole('button',{name:'Скрыть пароль',exact:true}).click();
 let setupPrivacy=true;const privacyListener=req=>{if(req.url().endsWith('/competition-registration/set-password'))setupPrivacy=setupPrivacy&&!req.headers()['referer'];};page.on('request',privacyListener);await heldSubmit();page.off('request',privacyListener);check(setupPrivacy,'setup request does not disclose token in Referer');await page.getByRole('heading',{name:'Регистрация завершена',exact:true}).waitFor();check((await body()).includes('направлен оргкомитету')&&await page.getByRole('link',{name:'Войти в кабинет конкурса',exact:true}).getAttribute('href')==='/distant-teacher/login','setup submitted result and contest login');
 await page.screenshot({path:resolve(out,'REG3B-registration-completed.png'),fullPage:true});
 for(const state of ['expired','consent_changed','cancelled']){await setup();await passwords();next={status:200,body:{status:'ok',registration_status:state,return_to:'/distant-teacher'}};await submit().click();await page.getByRole('status').waitFor();check((await body()).includes('не направлен')&&!(await body()).includes('Регистрация завершена'),'account activation is not application submission: '+state);if(state==='consent_changed')await page.screenshot({path:resolve(out,'REG3B-account-only-completion.png'),fullPage:true});}
 for(const kind of ['invalid','expired','used']){await setup();await passwords();next={status:400,body:{detail:'competition.invalid_setup_token'}};await submit().click();await page.locator('[name=email]').waitFor();check((await body()).includes('недействительна, просрочена или уже использована')&&await page.locator('[name=password]').count()===0,'setup invalid-link recovery: '+kind);}
 await page.locator('[name=email]').fill('REG3B@EXAMPLE.COM');await submit().click();await page.getByRole('status').waitFor();check((await body()).includes('Если адрес подходит'),'setup resend remains neutral');
 await goto('/distant-teacher/set-password?token=short&token=duplicate');check(await page.locator('[name=password]').count()===0,'ambiguous setup token is not used');
 await setup();await passwords();next={status:200,body:{status:'ok',registration_status:'unknown',return_to:'/outside'}};await submit().click();await page.getByRole('alert').waitFor();check(!(await body()).includes('Регистрация завершена'),'unknown completion never reports success');
 await loginAs('participant');member=null;await registerForm();check(await page.locator('[name=email]').isEditable()===false,'existing account email bound to session');
 let existingPayload=null;const existingListener=req=>{if(req.method()==='POST'&&req.url().endsWith('/workspace/registration'))existingPayload=req.postDataJSON();};page.on('request',existingListener);count=calls.filter(x=>x.path.endsWith('/register')&&x.method==='POST').length;
 await submit().click();await page.getByRole('heading',{name:'Состояние регистрационной заявки',exact:true}).waitFor();page.off('request',existingListener);
 check(!('email' in existingPayload)&&!('user_id' in existingPayload)&&calls.filter(x=>x.path.endsWith('/register')&&x.method==='POST').length===count,'existing account submits membership without account creation');existingPayload=null;
 check((await body()).includes('ожидает рассмотрения')&&await page.locator('button[type=submit]').count()===0,'existing request blocks repeated submission without password setup');
 for(const state of [null,'pending','approved','rejected','revoked']){member=state?{id:form.membership_id,state,version:2,role_code:'competition_participant'}:null;await goto('/distant-teacher/participant');const panel=page.locator('[data-participant-unified]');await panel.waitFor();const expected=state===null?'Подайте регистрационную анкету':state==='pending'?'Анкета получена':state==='approved'?'Предварительный допуск получен':state==='rejected'?'Регистрация отклонена':'Допуск отозван';await panel.getByText(expected,{exact:true}).first().waitFor();const text=await panel.innerText();check(text.includes(state===null?'Подайте регистрационную анкету':state==='pending'?'Анкета получена':state==='approved'?'Предварительный допуск получен':state==='rejected'?'Регистрация отклонена':'Допуск отозван'),'participant actual initial registration state: '+state);if(state==='approved')check(text.includes('Подготовьте сведения для заявки')&&text.includes('Открыть анкету'),'approval keeps separate application workflow');if(state!=='approved')check(await page.locator('[data-participant-draft-form]').count()===0,'works remain locked for '+state);if(state==='pending')await page.screenshot({path:resolve(out,'REG3B-participant-pending.png'),fullPage:true});}
 // The existing committee component and participant read the same mocked membership.
 await loginAs('committee');member={id:form.membership_id,state:'pending',version:1,role_code:'competition_participant'};form.membership_state='pending';form.membership_version=1;
 async function openRegistry(){await goto('/distant-teacher/committee');const registry=page.getByTestId('committee-registration-registry');await registry.getByRole('button',{name:/Все анкеты/}).click();await registry.getByRole('button',{name:'Подробнее',exact:true}).click();await registry.getByText('Согласие и условия участия',{exact:true}).click();return registry;}
 let registry=await openRegistry();
 check((await registry.innerText()).includes([form.last_name,form.first_name,form.middle_name].join(' ')),'committee full name contains every submitted name field');
 await registry.getByRole('button',{name:'Согласие на обработку персональных данных',exact:true}).click();await page.getByRole('dialog').waitFor();check((await page.getByRole('dialog').innerText()).includes(docs.consent_text),'accepted consent displayed');await page.getByRole('button',{name:'Закрыть документ',exact:true}).click();
 for(const [label,value] of Object.entries({'Телефон':form.phone,'Электронная почта':form.email,'Муниципалитет':form.municipality,'Организация':form.organization_name,'Должность':form.position})){check(await registry.locator('dl div').filter({has:page.locator('dt').getByText(label,{exact:true})}).first().locator('dd').innerText()===value,'committee field visible: '+label);}
 check((await registry.innerText()).includes('Дата подачи (Уфа)')&&(await registry.innerText()).includes('Принятие условий (Уфа)')&&(await registry.innerText()).includes('Принятая редакция доступна.'),'committee dates, consent and state details available');
 await page.screenshot({path:resolve(out,'REG3B-committee-registration.png'),fullPage:true});
 for(const state of ['approved','revoked','rejected']){
  if(state==='rejected'){form.membership_state='pending';member.state='pending';registry=await openRegistry();}
  const action=state==='approved'?'Одобрить регистрацию':state==='revoked'?'Отозвать допуск':'Отклонить';await registry.getByRole('button',{name:action,exact:true}).click();
  if(state!=='approved'){check(await registry.getByRole('button',{name:'Подтвердить решение',exact:true}).isDisabled(),'committee reason mandatory for '+state);await registry.locator('textarea').fill('ТЕСТОВАЯ ПРИЧИНА, только mock.');}
  await registry.getByRole('button',{name:'Подтвердить решение',exact:true}).click();await page.getByText('Решение по регистрационной анкете сохранено',{exact:true}).waitFor();
  await loginAs('participant');await goto('/distant-teacher/participant');await page.locator('[data-participant-unified]').getByText(state==='approved'?'Предварительный допуск получен':state==='revoked'?'Допуск отозван':'Регистрация отклонена',{exact:true}).first().waitFor();check((await body()).includes(state==='approved'?'Предварительный допуск получен':state==='revoked'?'Допуск отозван':'Регистрация отклонена'),'committee '+state+' reflected in participant');
  await loginAs('committee');registry=await openRegistry();
 }
 await loginAs('guest');await goto('/distant-teacher/login');await page.getByRole('link',{name:'Забыли пароль?',exact:true}).click();await page.getByTestId('competition-forgot-password-page').waitFor();check(new URL(page.url()).pathname==='/distant-teacher/forgot-password','contest login links to recovery');
 await page.locator('[name=email]').fill('REG3B@EXAMPLE.COM');await submit().click();await page.getByText('Запрос обработан',{exact:true}).waitFor();check((await body()).includes('Если указанная учётная запись подходит'),'forgot-password response neutral');
 await page.screenshot({path:resolve(out,'REG3B-forgot-password.png'),fullPage:true});
 await page.getByRole('link',{name:'Вернуться ко входу',exact:true}).click();check(new URL(page.url()).pathname==='/distant-teacher/login','recovery returns to contest login');
 await goto('/distant-teacher/reset-password?token=REG3B_SYNTHETIC_RESET_VALUE');await page.locator('[name=new-password]').waitFor();check(!page.url().includes('token='),'reset token removed from URL');
 await page.locator('[name=new-password]').fill('REG3B-test-password');await page.locator('[name=confirm-password]').fill('REG3B-test-password');await heldSubmit();await page.getByText('Пароль успешно изменён',{exact:true}).waitFor();check((await body()).includes('сессии вашей учётной записи становятся недействительными')&&await page.getByRole('link',{name:'Войти в конкурс',exact:true}).getAttribute('href')==='/distant-teacher/login','reset success and shared-session semantics');
 await page.screenshot({path:resolve(out,'REG3B-reset-password.png'),fullPage:true});
 await goto('/distant-teacher/reset-password?token=REG3B_SYNTHETIC_RESET_VALUE');await page.locator('[name=new-password]').waitFor();await page.locator('[name=new-password]').fill('REG3B-test-password');await page.locator('[name=confirm-password]').fill('REG3B-test-password');next={status:400,body:{detail:'invalid'}};await submit().click();await page.getByRole('link',{name:'Запросить ссылку восстановления',exact:true}).waitFor();check((await body()).includes('недействительна, просрочена или уже использована'),'reset invalid token recoverable');
 for(const status of [429,503]){await goto('/distant-teacher/forgot-password');await page.locator('[name=email]').fill('REG3B@EXAMPLE.COM');next={status,body:{detail:'test'}};await submit().click();await page.getByRole('alert').waitFor();check((await body()).includes(status===429?'Слишком много попыток':'временно недоступен'),'recovery handles '+status);}
 member=null;await goto('/distant-teacher/login');await page.locator('#competition-login-email').fill(user.email);await page.locator('#competition-login-password').fill('REG3B-test-password');await page.getByRole('button',{name:'Войти в кабинет конкурса',exact:true}).click();await page.waitForURL(base+'/distant-teacher');check(new URL(page.url()).pathname==='/distant-teacher','shared login returns to contest without role assignment');

 // ER-3: run both roles through the existing form and committee components.
 member=null;await loginAs('guest');await registerForm();
 await page.screenshot({path:resolve(out,'ER3-register-participant.png'),fullPage:true});
 const fieldNames=await page.locator('fieldset input').evaluateAll(nodes=>nodes.map(n=>n.name));
 await page.getByRole('button',{name:'Положение о конкурсе',exact:true}).click();
 // A native modal traps pointer focus; dispatch the role handler to verify dialog cleanup.
 await page.getByRole('button',{name:'Эксперт',exact:true}).evaluate(button=>button.click());await idle();
 check(await page.locator('fieldset input').evaluateAll(nodes=>nodes.map(n=>n.name)).then(x=>JSON.stringify(x)===JSON.stringify(fieldNames)),'SHARED_REGISTRATION_FORM');
 check(await page.locator('[name=last_name]').inputValue()==='  ТЕСТ-Фамилия  '&&!await page.locator('[name=accept_rules]').isChecked()&&!await page.locator('[name=accept_personal_data]').isChecked()&&await page.getByRole('dialog').count()===0,'ROLE_SWITCH_DATA_PRESERVED');
 await page.locator('[name=accept_rules]').check();await page.locator('[name=accept_personal_data]').check();
 let captured=null;const capture=req=>{if(req.method()==='POST'&&(/registration$|register$/.test(new URL(req.url()).pathname)))captured=req.postDataJSON();};page.on('request',capture);
 await page.screenshot({path:resolve(out,'ER3-register-expert.png'),fullPage:true});await submit().click();await page.getByRole('heading',{name:'Подтверждение электронной почты',exact:true}).waitFor();check(captured.requested_role===E,'GUEST_ROLE_PAYLOAD');
 supportsExperts=false;await registerForm();await page.getByRole('button',{name:'Эксперт',exact:true}).click();await idle();check(await submit().isDisabled(),'OLD_BACKEND_EXPERT_SUBMISSION_DENIED');
 await page.getByRole('button',{name:'Участник',exact:true}).click();await idle();check(await page.locator('[name=last_name]').isEnabled(),'OLD_BACKEND_PARTICIPANT_COMPATIBILITY');supportsExperts=true;
 await loginAs('participant');member=null;await registerForm();await page.getByRole('button',{name:'Эксперт',exact:true}).click();await idle();await page.locator('[name=accept_rules]').check();await page.locator('[name=accept_personal_data]').check();
 hold=true;release=null;await submit().click();while(!release)await new Promise(r=>setTimeout(r,10));check(await page.getByRole('button',{name:'Участник',exact:true}).isDisabled(),'ROLE_SWITCH_DURING_SUBMIT_DENIED');hold=false;release();
 await page.getByRole('heading',{name:'Состояние регистрационной заявки',exact:true}).waitFor();check(captured.requested_role===E&&!('email' in captured)&&!('user_id' in captured),'EXISTING_ACCOUNT_ROLE_PAYLOAD');check(await page.locator('button[type=submit]').count()===0,'DUPLICATE_REGISTRATION_PREVENTED');page.off('request',capture);
 await goto('/distant-teacher/expert');await page.getByText('Полномочия эксперта предоставляет администратор или организатор конкурса.',{exact:true}).waitFor();check(await page.locator('[data-expert-dashboard]').count()===0,'EXPERT_ACCESS_BEFORE_APPROVAL');
 await goto('/distant-teacher/participant');await page.getByRole('heading',{name:'Заявка эксперта',exact:true}).waitFor();check((await body()).includes('ожидает рассмотрения'),'EXPERT_PENDING_STATE_AFTER_LOGIN');
 member=null;await registerForm();holdExpertStatus=true;releaseExpertStatus=null;await page.getByRole('button',{name:'Эксперт',exact:true}).click();while(!releaseExpertStatus)await new Promise(r=>setTimeout(r,10));await page.getByRole('button',{name:'Участник',exact:true}).click();releaseExpertStatus();await idle();check(await page.getByRole('heading',{name:'Заявка на участие в конкурсе',exact:true}).count()===1&&await page.locator('[name=last_name]').isEnabled(),'STALE_ROLE_RESPONSE_DENIED');
 await loginAs('committee');member={id:form.membership_id,state:'pending',version:1,role_code:E};form.requested_role=E;form.membership_state='pending';form.membership_version=1;
 await goto('/distant-teacher/committee');let erRegistry=page.getByTestId('committee-registration-registry');await erRegistry.getByText('Регистрационных анкет пока нет',{exact:true}).waitFor().catch(()=>{});
 check(await erRegistry.getByRole('button',{name:'Подробнее',exact:true}).count()===0,'REGISTRY_ROLE_FILTER');await page.screenshot({path:resolve(out,'ER3-registry-participants.png'),fullPage:true});
 await page.getByRole('button',{name:'Эксперты',exact:true}).click();await erRegistry.getByRole('button',{name:'Подробнее',exact:true}).waitFor();await page.screenshot({path:resolve(out,'ER3-registry-experts.png'),fullPage:true});
 await erRegistry.getByRole('button',{name:'Подробнее',exact:true}).click();await erRegistry.getByRole('button',{name:'Одобрить регистрацию',exact:true}).waitFor();check(calls.filter(x=>x.path.endsWith('/registration-forms/'+form.id)).at(-1).search.includes('requested_role=competition_expert'),'REGISTRY_DETAIL_ROLE_SCOPE');
 await page.getByRole('button',{name:'Участники',exact:true}).click();check(await page.getByRole('article',{name:'Регистрационная анкета эксперта'}).count()===0,'REGISTRY_OLD_DETAIL_DISCARDED');await page.getByRole('button',{name:'Эксперты',exact:true}).click();await erRegistry.getByRole('button',{name:'Подробнее',exact:true}).click();await erRegistry.getByRole('button',{name:'Одобрить регистрацию',exact:true}).click();await erRegistry.getByRole('button',{name:'Подтвердить решение',exact:true}).click();await page.getByText('Решение по регистрационной анкете сохранено',{exact:true}).waitFor();check(member.role_code===E&&member.state==='approved','EXPERT_APPROVAL_UI');
 await loginAs('participant');await goto('/distant-teacher/participant');await page.locator('[data-expert-dashboard]').waitFor();check(new URL(page.url()).pathname==='/distant-teacher/expert','EXPERT_CABINET_AFTER_APPROVAL');
 await loginAs('committee');await goto('/distant-teacher/committee?section=team');await page.getByRole('heading',{name:'Назначение экспертов',exact:true}).waitFor();check(await page.getByRole('heading',{name:'Добавить эксперта',exact:true}).count()===1,'MANUAL_EXPERT_APPOINTMENT_UI_PRESERVED');await page.locator('[data-committee-members]').getByText(user.full_name,{exact:true}).waitFor();check(member.role_code===E&&member.state==='approved','REGISTERED_EXPERT_COMMISSION_VISIBLE');

 check(errors.length===0,'no browser page errors');check(failures.length===0,'all API calls intercepted; no unhandled or external request');completed=true;
}finally{
 if(!completed){await page.screenshot({path:resolve(out,'ER3-failure.png'),fullPage:true}).catch(()=>{});await writeFile(resolve(out,'ER3-failure-body.txt'),await body());}
 await writeFile(resolve(out,'REG3B-browser-checks.json'),JSON.stringify({result:completed&&failures.length===0&&errors.length===0?'PASS':'FAIL',kind:'isolated production-bundle browser mocks; no HTTP stand, real SQL, mail, or persisted accounts',checks,calls,failures,errors},null,2));await context.close();await browser.close();
}
console.log('PASS '+checks.length+' targeted browser checks');
