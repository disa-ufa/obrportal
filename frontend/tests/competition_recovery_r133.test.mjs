import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, realpathSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';
import { createElement, useContext } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { createServer } from 'vite';
import react from '@vitejs/plugin-react';

const server = await createServer({
  root: realpathSync.native(fileURLToPath(new URL('../', import.meta.url))),
  configFile:false, plugins:[react()], appType:'custom',
  server:{middlewareMode:true,hmr:false,watch:null},
  optimizeDeps:{noDiscovery:true,include:[]},
});
after(()=>server.close());
const load = name => server.ssrLoadModule('/src/'+name);
const render = (component, props={}, path='/distant-teacher') =>
  renderToStaticMarkup(createElement(MemoryRouter,{initialEntries:[path]},createElement(component,props)));
const submitDisabled = html => {
  const buttons = [...html.matchAll(/<button\b[^>]*\btype="submit"[^>]*>/g)];
  assert.ok(buttons.length > 0);
  assert.ok(buttons.every(([tag]) => /\bdisabled(?:="")?(?:\s|>)/.test(tag)));
};

test('CompetitionBrandMark.jsx renders an accessible decorative mark',async()=>{
  const {CompetitionBrandMark} = await load('components/auth/CompetitionBrandMark.jsx');
  const html = render(CompetitionBrandMark,{className:'synthetic-mark'});
  assert.match(html,/<svg\b/); assert.match(html,/class="synthetic-mark"/);
  assert.match(html,/aria-hidden="true"/);
});

test('RegistrationDocumentDialog.jsx has no modal without a revision',async()=>{
  const {RegistrationDocumentDialog} = await load('components/auth/RegistrationDocumentDialog.jsx');
  assert.equal(render(RegistrationDocumentDialog,{revision:null}), '');
});

test('CompetitionLandingContext.js defaults to no granted context and carries explicit value',async()=>{
  const {CompetitionLandingContext:Context} = await load('components/layout/CompetitionLandingContext.js');
  function Probe(){return createElement('span',null,useContext(Context)?.state ?? 'absent');}
  assert.equal(renderToStaticMarkup(createElement(Probe)), '<span>absent</span>');
  assert.equal(renderToStaticMarkup(createElement(Context.Provider,{value:{state:'synthetic'}},createElement(Probe))),'<span>synthetic</span>');
});

test('CompetitionLoginPage.jsx preserves contest paths and blocks duplicate submission',async()=>{
  const {CompetitionLoginPage:Page} = await load('pages/CompetitionLoginPage.jsx');
  const html = render(Page,{email:'',password:'',loading:true,onLogin(){throw Error('SSR must not submit');}},'/distant-teacher/login');
  assert.match(html,/data-testid="competition-login-page"/);
  assert.match(html,/href="\/distant-teacher\/forgot-password"/);
  assert.match(html,/href="\/distant-teacher\/register"/);
  submitDisabled(html);
});

test('CompetitionRegisterPage.jsx blocks submission before approved document evidence',async()=>{
  const {CompetitionRegisterPage:Page} = await load('pages/CompetitionRegisterPage.jsx');
  const html = render(Page,{user:null},'/distant-teacher/register');
  assert.match(html,/data-testid="competition-register-page"/);
  assert.match(html,/Проверяем возможность регистрации/);
  // The pending form is either absent or disabled; no available submit action.
  const buttons=[...html.matchAll(/<button\b[^>]*\btype="submit"[^>]*>/g)];
  assert.ok(buttons.every(([tag])=>/\bdisabled(?:="")?(?:\s|>)/.test(tag)));
});

test('CompetitionRecoveryPage.jsx reset requires a token, forgot page remains separate',async()=>{
  const {CompetitionForgotPasswordPage,CompetitionResetPasswordPage}=await load('pages/CompetitionRecoveryPage.jsx');
  assert.match(render(CompetitionForgotPasswordPage,{},'/distant-teacher/forgot-password'),/data-testid="competition-forgot-password-page"/);
  const html=render(CompetitionResetPasswordPage,{},'/distant-teacher/reset-password');
  assert.match(html,/data-testid="competition-reset-password-page"/);
  const buttons=[...html.matchAll(/<button\b[^>]*\btype="submit"[^>]*>/g)];
  assert.ok(buttons.every(([tag])=>/\bdisabled(?:="")?(?:\s|>)/.test(tag)));
});

test('CompetitionSetPasswordPage.jsx never shows password form for absent token or active session',async()=>{
  const {CompetitionSetPasswordPage:Page}=await load('pages/CompetitionSetPasswordPage.jsx');
  const setupQuery = new URLSearchParams([['token', randomUUID()]]);
  for(const [props,path] of [[{},'/distant-teacher/set-password'],[{user:{id:'synthetic'}},'/distant-teacher/set-password?'+setupQuery.toString()]]){
    const html=render(Page,props,path);
    assert.match(html,/data-testid="competition-set-password-page"/);
    assert.doesNotMatch(html,/id="competition-new-password"/);
  }
});

test('CommitteeRegistrationRegistry.jsx requires actor identity',async()=>{
  const {CommitteeRegistrationRegistry:Page}=await load('pages/CommitteeRegistrationRegistry.jsx');
  assert.equal(render(Page,{}),'');
  const html=render(Page,{userId:'synthetic',revision:0,act:()=>{throw Error('SSR must not mutate');}});
  assert.match(html,/data-testid="committee-registration-registry"/);
  assert.match(html,/Регистрационные анкеты/);
  assert.doesNotMatch(html,/synthetic@example/);
});

test('CompetitionWorkspace.jsx does not show guest management navigation',async()=>{
  const {CompetitionWorkspace:Page}=await load('pages/CompetitionWorkspace.jsx');
  const html=render(Page,{user:null,isAdmin:false},'/distant-teacher/committee');
  assert.match(html,/Вход не предоставляет конкурсные полномочия автоматически/);
  assert.doesNotMatch(html,/href="\/distant-teacher\/(committee|settings|expert)"/);
});

test('Committee results validate the maximum for the active operational scale', async () => {
  const { committeeResultsContract } = await load('pages/CompetitionWorkspace.jsx');
  const data = {
    kind: 'committee-progress', method: 'competition-mean-v1', synthetic: false, stage: 'final',
    published: false, can_publish: true,
    summary: { admitted: 1, ready: 1, unassigned: 0, incomplete: 0, invalid: 0, pending_review: 0, drafts: 0 },
    rows: [{
      application_id: 'fixture', work_code: 'work-012345abcdef', full_name: null, organization_name: null,
      assigned: 1, finalized: 1, state: 'ready', rank: 1, score: '25.00', maximum: 25,
    }],
  };
  assert.ok(committeeResultsContract(data, false, 25));
  assert.equal(committeeResultsContract(data, false, 30), false);
  data.rows[0].score = '25.01';
  assert.equal(committeeResultsContract(data, false, 25), false);
  Object.assign(data.rows[0], { score: '30.00', maximum: 30 });
  assert.ok(committeeResultsContract(data, false, 30));
});

test('ParticipantPackage.jsx blocks submission until current version is ready',async()=>{
  const {ParticipantPackage,PackageSubmission}=await load('pages/ParticipantPackage.jsx');
  const application={id:'synthetic',status:'draft',version:3};
  assert.match(render(ParticipantPackage,{application}),/Получаем материалы конкурса/);
  assert.match(render(PackageSubmission,{application,ready:null}),/Проверяем комплектность/);
  for(const ready of [{ready:false,application_version:3},{ready:true,application_version:2}]){
    const html=render(PackageSubmission,{application,ready:{...ready,reasons:[],accepted_required_count:0,required_count:7}});
    assert.match(html,/<button\b[^>]*\bdisabled(?:="")?(?:\s|>)/);
  }
  const submitted=render(PackageSubmission,{application:{...application,status:'submitted'},ready:{ready:true,reasons:[]}});
  assert.doesNotMatch(submitted,/Подать конкурсную заявку/);
});

test('competitionRegistrationFlow.js normalizes registration data and distinguishes admission from submission',async()=>{
  const api=await load('utils/competitionRegistrationFlow.js');
  assert.equal(api.normalizeRegistrationText('  A\t  B  '),'A B');
  assert.equal(api.normalizeRegistrationPhone('8 (900) 000-00-00'),'+79000000000');
  assert.equal(api.normalizeRegistrationPhone(''),null);
  assert.match(api.registrationMembershipMessage('approved'),/не означает окончательную проверку/);
  assert.match(api.registrationMembershipMessage('revoked'),/отозван/);
});

test('materialPackageTransport.js refuses absent and stale auth and foreign download URL',async()=>{
  const raw=readFileSync(new URL('../src/api/materialPackageTransport.js',import.meta.url),'utf8');
  const statement="import { captureAuthSession, isCurrentAuthSession } from './client';";
  assert.equal(raw.split(statement).length,2);
  const code=raw.replace(statement,'').replace(/\bexport\s+(?=async function\b)/g,'');
  let token=null, current=true, requests=0, clicks=0, target='https://example.invalid/foreign';
  const context=vm.createContext({
    captureAuthSession:()=>({token}), isCurrentAuthSession:()=>current,
    fetch:async()=>{requests++;return {ok:true,json:async()=>({url:target})};},
    document:{createElement(){return {click(){clicks++;},remove(){}};},body:{appendChild(){}}},
  });
  vm.runInContext(code+'\nglobalThis.transport={packagePreview,nativePackageDownload,uploadPackageFile};',context);
  await assert.rejects(context.transport.packagePreview('synthetic',1),e=>e.status===401);
  await assert.rejects(context.transport.uploadPackageFile({},'application_form',1,()=>{}),e=>e.status===401);
  assert.equal(requests,0);
  token='synthetic'; current=false;
  await assert.rejects(context.transport.nativePackageDownload('synthetic'),e=>e.status===401);
  current=true;
  await assert.rejects(context.transport.nativePackageDownload('synthetic'),/Invalid download URL/);
  assert.equal(clicks,0);
  target='/api/v1/competitions/distant-teacher/workspace/material-versions/synthetic/download';
  await context.transport.nativePackageDownload('synthetic');
  assert.equal(clicks,1);
});
