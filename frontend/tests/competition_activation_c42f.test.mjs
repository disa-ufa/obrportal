import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'vite';
import {fileURLToPath} from 'node:url';

test('real authenticated adapter is prepared but cannot issue network requests', async () => {
  const server=await createServer({root:fileURLToPath(new URL('../',import.meta.url)),server:{middlewareMode:true},optimizeDeps:{noDiscovery:true,include:[]},clearScreen:false});
  const original=globalThis.fetch;
  let calls=0;
  globalThis.fetch=()=>{calls++;throw Error('unexpected network');};
  try {
    const {competitionDraftApi}=await server.ssrLoadModule('/src/api/client.js');
    await assert.rejects(competitionDraftApi.getMine(),{status:503});
    await assert.rejects(competitionDraftApi.saveDraft({position:'Учитель'},'C42F-request-0001'),{status:503});
    assert.equal(calls,0);
  } finally {
    globalThis.fetch=original;
    await server.close();
  }
});

test('prepared activation uses shared Bearer transport and preserves replay header', async () => {
  // Override only the Vite test module graph. Source gate stays false.
  const server=await createServer({root:fileURLToPath(new URL('../',import.meta.url)),
    server:{middlewareMode:true},optimizeDeps:{noDiscovery:true,include:[]},
    plugins:[{name:'synthetic-c42f-gate',enforce:'pre',load(id){
      if(id.endsWith('/competitionActivation.mjs')) return 'export const COMPETITION_CABINET_ENABLED = true;';
    }}],clearScreen:false});
  const originals={fetch:globalThis.fetch,sessionStorage:globalThis.sessionStorage,localStorage:globalThis.localStorage};
  const calls=[];
  globalThis.sessionStorage={getItem:()=> 'synthetic-token'};
  globalThis.localStorage={getItem:()=> null};
  globalThis.fetch=async(path,options)=>{
    calls.push({path,options});
    return new Response(JSON.stringify(options.method==='PUT'?{id:'synthetic',status:'draft',version:1}:null),
      {status:200,headers:{'Content-Type':'application/json'}});
  };
  try {
    const {competitionDraftApi}=await server.ssrLoadModule('/src/api/client.js');
    await competitionDraftApi.getMine();
    await competitionDraftApi.saveDraft({position:'Учитель'},'C42F-request-0001');
    assert.equal(calls.length,2);
    assert.equal(calls[1].options.headers.Authorization,'Bearer synthetic-token');
    assert.equal(calls[1].options.headers['Idempotency-Key'],'C42F-request-0001');
    assert.equal(calls[1].options.method,'PUT');
    assert.deepEqual(JSON.parse(calls[1].options.body),{position:'Учитель'});
  } finally {
    for(const [key,value] of Object.entries(originals)) {
      if(value===undefined) delete globalThis[key]; else globalThis[key]=value;
    }
    await server.close();
  }
});
