import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { readConsentDocument, createConsentController, MAX_CONSENT_BYTES } from '../src/api/competitionConsentUi.mjs';

function document(text='СИНТЕТИЧЕСКИЙ ТЕСТ\r\nНе утверждён.', overrides={}) {
  const bytes=Buffer.isBuffer(text)?text:Buffer.from(text);
  return { revision_id:'synthetic-1', document_id:'SYNTHETIC-NOT-APPROVED', version:'TEST-ONLY',
    content_type:'text/plain', content_encoding:'base64', content_base64:bytes.toString('base64'),
    content_sha256:createHash('sha256').update(bytes).digest('hex'),effective_at:'2020-01-01T00:00:00Z',...overrides };
}
const receipt=(id='synthetic-1')=>({consent_id:'synthetic-consent',revision_id:id,consented_at:'2020-01-02T00:00:00Z'});
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const fake=(value=document())=>({getConsent:async()=>value,acceptConsent:async()=>receipt()});

test('C37A no adapter never loads or accepts',async()=>{
  const c=createConsentController(null,()=>{});
  assert.equal(await c.load(),false);c.setChecked(true);assert.equal(await c.accept(),false);
  assert.equal(c.state.phase,'unavailable');assert.equal(c.state.checked,false);
});
test('C37A complete exact UTF-8 text and metadata',async()=>{
  const d=document();const value=await readConsentDocument(d);
  assert.equal(value.text,'СИНТЕТИЧЕСКИЙ ТЕСТ\r\nНе утверждён.');assert.equal(value.version,'TEST-ONLY');
  assert.equal(value.document_id,d.document_id);
});
for(const field of ['revision_id','document_id','version','content_type','content_encoding','content_base64','content_sha256','effective_at']) {
  test(`C37A missing ${field} rejected`,async()=>{const d=document();delete d[field];await assert.rejects(readConsentDocument(d));});
}
test('C37A rejects HTML MIME',async()=>{await assert.rejects(readConsentDocument(document('x',{content_type:'text/html'})));});
test('C37A raw HTML is text',async()=>{const text='<script>globalThis.syntheticExecuted=true</script>';assert.equal((await readConsentDocument(document(text))).text,text);assert.equal(globalThis.syntheticExecuted,undefined);});
test('C37A strict canonical Base64',async()=>{
  for(const encoded of ['!', 'eA', 'eA==\n', 'eB==','====']) await assert.rejects(readConsentDocument(document('x',{content_base64:encoded})));
});
test('C37A invalid UTF-8 rejected',async()=>{await assert.rejects(readConsentDocument(document(Buffer.from([255,254]))));});
test('C37A size above limit rejected',async()=>{await assert.rejects(readConsentDocument(document(Buffer.alloc(MAX_CONSENT_BYTES+1,65))));});
test('C37A size boundary accepted',async()=>{assert.equal((await readConsentDocument(document(Buffer.alloc(MAX_CONSENT_BYTES,65)))).text.length,MAX_CONSENT_BYTES);});
test('C37A wrong digest rejected',async()=>{await assert.rejects(readConsentDocument(document('x',{content_sha256:'0'.repeat(64)})));});
test('C37A future edition rejected',async()=>{await assert.rejects(readConsentDocument(document('x',{effective_at:'9999-01-01T00:00:00Z'})));});
test('C37A unavailable crypto fails closed',async()=>{
  const descriptor=Object.getOwnPropertyDescriptor(globalThis,'crypto');
  Object.defineProperty(globalThis,'crypto',{configurable:true,value:undefined});
  try {await assert.rejects(readConsentDocument(document()));} finally {Object.defineProperty(globalThis,'crypto',descriptor);}
});
test('C37A checkbox explicit and payload only allowed fields',async()=>{
  const calls=[];const api=fake();api.acceptConsent=async payload=>{calls.push(payload);return receipt();};
  const c=createConsentController(api,()=>{});await c.load();assert.equal(c.state.checked,false);
  assert.equal(await c.accept(),false);c.setChecked(true);assert.equal(await c.accept(),true);
  assert.deepEqual(calls,[{accepted:true,revision_id:'synthetic-1'}]);assert.equal(c.state.phase,'accepted');
  assert.match(c.state.message,/Тестовое/);assert.equal(await c.accept(),false);
});
test('C37A double accept one POST',async()=>{
  const pending=deferred();let calls=0;const api=fake();api.acceptConsent=()=>{calls++;return pending.promise;};
  const c=createConsentController(api,()=>{});await c.load();c.setChecked(true);
  const first=c.accept();assert.equal(await c.accept(),false);assert.equal(calls,1);
  pending.resolve(receipt());assert.equal(await first,true);
});
test('C37A reload edition resets checkbox',async()=>{
  let current=document();const c=createConsentController({getConsent:async()=>current},()=>{});
  await c.load();c.setChecked(true);current=document('new',{revision_id:'synthetic-2'});await c.load();
  assert.equal(c.state.checked,false);assert.equal(c.state.document.revision_id,'synthetic-2');
});
for(const status of [401,404,409,422,500]) {
  test(`C37A GET ${status} safe refusal`,async()=>{
    const c=createConsentController({getConsent:async()=>{throw {status};}},()=>{});await c.load();
    assert.equal(c.state.phase,'error');assert.equal(c.state.document,null);assert.equal(await c.accept(),false);assert.ok(c.state.message);
  });
  test(`C37A POST ${status} no false success`,async()=>{
    const api=fake();api.acceptConsent=async()=>{throw {status};};const c=createConsentController(api,()=>{});
    await c.load();c.setChecked(true);await c.accept();assert.equal(c.state.phase,'error');assert.equal(c.state.checked,false);assert.equal(c.state.document,null);
    c.setChecked(true);assert.equal(await c.accept(),false);
  });
}
test('C37A 409 requires new GET and explicit action',async()=>{
  let gets=0,posts=0;const api=fake();api.getConsent=async()=>{gets++;return document();};api.acceptConsent=async()=>{posts++;throw {status:409};};
  const c=createConsentController(api,()=>{});await c.load();c.setChecked(true);await c.accept();await c.accept();
  assert.equal(posts,1);await c.load();assert.equal(gets,2);assert.equal(c.state.checked,false);
});
test('C37A invalid receipt never accepted',async()=>{
  const api=fake();api.acceptConsent=async()=>receipt('other');const c=createConsentController(api,()=>{});
  await c.load();c.setChecked(true);await c.accept();assert.equal(c.state.phase,'error');
});
test('C37A network error safe',async()=>{
  const c=createConsentController({getConsent:async()=>{throw Error('secret internal detail');}},()=>{});await c.load();
  assert.equal(c.state.phase,'error');assert.doesNotMatch(c.state.message,/secret/);
});
test('C37A unmount ignores outstanding GET',async()=>{
  const pending=deferred();let updates=0;const c=createConsentController({getConsent:()=>pending.promise},()=>updates++);
  const load=c.load();c.dispose();const before=updates;pending.resolve(document());await load;assert.equal(updates,before);
});
test('C37A unmount ignores outstanding POST',async()=>{
  const pending=deferred();let updates=0;const api=fake();api.acceptConsent=()=>pending.promise;
  const c=createConsentController(api,()=>updates++);await c.load();c.setChecked(true);const accept=c.accept();c.dispose();
  const before=updates;pending.resolve(receipt());await accept;assert.equal(updates,before);
});
test('C37A replaced adapter cannot publish stale result',async()=>{
  const pending=deferred();const old=createConsentController({getConsent:()=>pending.promise},()=>{});const load=old.load();old.dispose();
  const current=createConsentController(fake(document('new',{revision_id:'synthetic-2'})),()=>{});await current.load();
  pending.resolve(document());await load;assert.equal(current.state.document.revision_id,'synthetic-2');
});
test('C37A real module keeps consent disconnected and draft activation disabled',()=>{
  const module=readFileSync(new URL('../src/pages/DistantTeacherModule.jsx',import.meta.url),'utf8');
  assert.match(module,/if \(COMPETITION_CABINET_ENABLED\)\s*\{[\s\S]*?<DistantTeacherParticipantForm key=\{user.id\} user=\{user\} draftApi=\{competitionDraftApi\} \/>/);
  const gate=readFileSync(new URL('../src/api/competitionActivation.mjs',import.meta.url),'utf8');
  assert.match(gate,/export const COMPETITION_CABINET_ENABLED = false;/);
  assert.equal((module.match(/<DistantTeacherParticipantForm\b/g)||[]).length,1);
  assert.doesNotMatch(module,/consentApi|competitionConsentUi/);
  assert.match(module,/expert/);assert.match(module,/committee/);
  const panel=readFileSync(new URL('../src/pages/DistantTeacherConsentPanel.jsx',import.meta.url),'utf8');
  assert.doesNotMatch(panel,/dangerouslySetInnerHTML|innerHTML|iframe|\bfetch\(|localStorage|sessionStorage/);
  assert.match(panel,/\{document.text\}/);assert.match(panel,/whitespace-pre-wrap/);
});
