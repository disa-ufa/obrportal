import test from 'node:test';
import assert from 'node:assert/strict';
import {createCompetitionDraftApi} from '../src/api/competitionDraft.mjs';

test('retry sends identical key and body, never actor or subject', async () => {
  const calls=[];
  const api=createCompetitionDraftApi(async (path, options) => {
    calls.push({path,options});
    if(calls.length===1) throw new Error('response lost');
    return {id:'a',version:1};
  });
  const fields={position:'Учитель'};
  await assert.rejects(api.saveDraft(fields,'ABCDEF1234567890'));
  await api.saveDraft(fields,'ABCDEF1234567890');
  assert.deepEqual(calls[0],calls[1]);
  assert.equal(calls[0].options.headers['Idempotency-Key'],'ABCDEF1234567890');
});

test('invalid key and injected owner do not send a request', () => {
  let calls=0;
  const api=createCompetitionDraftApi(()=>{calls++;});
  assert.throws(()=>api.saveDraft({},'short'));
  assert.throws(()=>api.saveDraft({user_id:'other'},'ABCDEF1234567890'));
  assert.equal(calls,0);
});
