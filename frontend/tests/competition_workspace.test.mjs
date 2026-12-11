import test from 'node:test';
import assert from 'node:assert/strict';
import { createCompetitionWorkspaceApi,workspaceError } from '../src/api/competitionWorkspace.mjs';

test('failed retry retains idempotency key and successful later edit gets a new key',async()=>{
 let fail=true;const calls=[];
 const api=createCompetitionWorkspaceApi(async(p,o)=>{calls.push([p,o]);if(fail)throw new Error('test');return {};},()=>{});
 const body={position:'ТЕСТ'};
 await assert.rejects(api.draft(body));fail=false;await api.draft(body);await api.draft(body);
 assert.equal(calls[0][1].headers['Idempotency-Key'],calls[1][1].headers['Idempotency-Key']);
 assert.notEqual(calls[1][1].headers['Idempotency-Key'],calls[2][1].headers['Idempotency-Key']);
 assert.equal(calls[1][1].method,'PUT');assert.deepEqual(JSON.parse(calls[1][1].body),body);
});
test('reads do not send mutation headers or caller-selected identity',async()=>{
 const calls=[];const api=createCompetitionWorkspaceApi(async(p,o)=>{calls.push([p,o]);return [];},()=>{});
 await api.application();await api.result();await api.history('a/b');
 assert(calls.every(([,o])=>!o.headers&&!o.body&&o.cache==='no-store'));assert(calls[2][0].endsWith('/a%2Fb/history'));
});
test('upload transport refuses empty or oversized bytes and preserves MIME; slot policy stays server-owned',async()=>{
 const calls=[];const api=createCompetitionWorkspaceApi(async(p,o)=>{calls.push([p,o]);return {};},()=>{});
 await assert.rejects(api.upload(new File([],'empty.pdf'),'application_form',1),e=>e.status===413);
 await assert.rejects(api.upload({size:500*1024*1024+1},'application_form',1),e=>e.status===413);
 const file=new File(['synthetic PDF bytes'],'fixture.pdf',{type:'application/pdf'});
 await api.upload(file,'application_form',3);
 assert.equal(calls.length,1);assert.equal(calls[0][1].headers['Content-Type'],'application/pdf');
 assert.equal(new TextDecoder().decode(calls[0][1].body),'synthetic PDF bytes');
 assert(calls[0][0].includes('expected_version=3'));
});
test('download uses guarded download dependency, not public direct link',async()=>{
 const paths=[];const api=createCompetitionWorkspaceApi(()=>{throw new Error('no request');},p=>paths.push(p));
 await api.downloadMaterial('a/b');await api.resultDocument();assert(paths[0].includes('a%2Fb/content'));assert(paths[1].endsWith('/result/document'));
});
for(const status of [401,403,404,409,413,415,422,503])test('errors are safe user-facing messages '+status,()=>{
 const text=workspaceError({status,message:'PRIVATE_TOKEN'});assert(text.length>20);assert(!text.includes('PRIVATE_TOKEN'));
});
