import React,{useState} from 'react';
import {useMintrudPermissions} from '../src/hooks/useMintrudPermissions';
import {storeToken} from '../src/api/client';
import {createRoot} from 'react-dom/client';
import {OwnMintrudProtocolsPage} from '../src/pages/OwnMintrudProtocolsPage';
import {MintrudSignaturePanel} from '../src/components/admin/MintrudSignaturePanel';
const initial={id:'synthetic',status:'recorded',protocol_number:'SMOKE-1',protocol_date:'2026-11-04',updated_at:'2026-11-04T00:00:00Z',commission_chair:'Синтетическая комиссия',participants:[]};
let saved={...initial},posts=[],downloads=0,permissionCalls=0,resolveSlow=null;
const nativeClick=HTMLAnchorElement.prototype.click; HTMLAnchorElement.prototype.click=function(){ if(this.href.startsWith('blob:')) return; return nativeClick.call(this); };
sessionStorage.clear();sessionStorage.setItem('obrportal_access_token','limited-synthetic');
window.fetch=async(url,options={})=>{
 const authorizationHeader=options.headers?.Authorization;
 if(String(url).endsWith('/api/v1/auth/me/permissions')) {
  permissionCalls++;
  if(authorizationHeader==='Bearer slow')return new Promise(resolve=>{resolveSlow=()=>resolve(new Response(JSON.stringify({mintrud:{read:true,write:true}})))});
  if(authorizationHeader==='Bearer failure')return new Response('{}',{status:503});
  return new Response(JSON.stringify({mintrud:{read:['Bearer limited-synthetic','Bearer read-only'].includes(authorizationHeader),write:authorizationHeader==='Bearer limited-synthetic'}}));
 }
 if(String(url).endsWith('/api/v1/admin/mintrud/protocol-drafts')) return new Response(JSON.stringify([saved]));
 if(!String(url).includes('/api/v1/admin/mintrud/protocol-drafts/'))throw Error('Unexpected API: no admin roles permitted');
 if(!authorizationHeader)throw Error('Missing authorization');
 if(String(url).endsWith('/confirm-signature')){posts.push(JSON.parse(options.body));saved={...saved,is_signed:true,signed_on:posts[0].signed_on};throw Error('Synthetic lost response');}
 if(String(url).endsWith('/registry-reconciliation'))return new Response(JSON.stringify({members:[{enrollment_id:'e',learner_name:'Синтетический участник',sync_reason:'protected_history'}]}));
 if(String(url).endsWith('/signed-scan')){
  if(options.method==='POST'){if(!(options.body instanceof FormData))throw Error('Expected multipart');saved={...saved,signed_scan_available:true,signed_scan_size:18,signed_scan_uploaded_at:'2026-11-04'};return new Response(JSON.stringify(saved));}
  downloads++;return new Response('%PDF-synthetic %%EOF',{headers:{'Content-Type':'application/pdf'}});
 }
 return new Response(JSON.stringify(saved));
};
function SessionCard({permissions}){const [p,setP]=useState(saved);return <MintrudSignaturePanel protocol={p} onChanged={setP} permissions={permissions}/>;}
function Harness(){return <OwnMintrudProtocolsPage/>;}
createRoot(document.getElementById('root')).render(<Harness/>);
const pause=()=>new Promise(r=>setTimeout(r,150));
const button=text=>[...document.querySelectorAll('button')].find(b=>b.textContent===text);
const check=(v,m)=>{if(!v)throw Error(m)};
try{
 await pause();button('Подтвердить подписание').click();await pause();
 const date=document.querySelector('input[type=date]');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(date,'2026-11-04');date.dispatchEvent(new Event('input',{bubbles:true}));date.dispatchEvent(new Event('change',{bubbles:true}));
 document.querySelector('input[type=checkbox]').click();await pause();
 check(!button('Подтвердить бумажный оригинал').disabled,'Form did not enable');button('Подтвердить бумажный оригинал').click();await pause();await pause();
 check(posts.length===1 && posts[0].confirmed_paper_original_signed===true && posts[0].confirmation_id,'Contract');
 check(document.body.textContent.includes('Подписание подтверждено повторным чтением'),'Lost response readback');
 check(document.body.textContent.includes('Защищённая история'),'Partial sync warning');
 const input=document.querySelector('input[type=file]');check(input && !input.required,'Optional scan');
 const files=new DataTransfer();files.items.add(new File(['%PDF-1.4 test %%EOF'],'scan.pdf',{type:'application/pdf'}));input.files=files.files;input.dispatchEvent(new Event('change',{bubbles:true}));await pause();await pause();
 check(button('Скачать скан'),'Upload readback');check(!document.querySelector('input[type=file]'),'Overwrite blocked');button('Скачать скан').click();await pause();check(downloads===1,'Authenticated download');
 sessionStorage.setItem('obrportal_signature_attempt_v1:synthetic','old');storeToken('read-only');await pause();await pause();
 check(!sessionStorage.getItem('obrportal_signature_attempt_v1:synthetic'),'Old attempt retained');
 check(button('Скачать скан')&&!document.querySelector('input[type=file]')&&!button('Подтвердить подписание'),'Read-only RBAC');
 storeToken('none');await pause();await pause();check(document.querySelector('[data-denied]')&&!button('Скачать скан'),'Previous user UI retained');
 storeToken('failure');await pause();await pause();check(document.querySelector('[data-denied]'),'Error did not fail closed');
 storeToken('slow');await pause();check(resolveSlow,'Delayed request missing');storeToken('none');await pause();resolveSlow();await pause();check(document.querySelector('[data-denied]'),'Stale response restored permissions');
 check(permissionCalls>=5,'Own permissions not requested');
 document.body.dataset.result='PASS';document.getElementById('result').textContent=JSON.stringify({result:'PASS',signature_posts:posts.length,authorized_downloads:downloads,uncertain_readback:true,optional_scan:true,own_permissions:true,read_only:true,user_switch:true,error_closed:true,stale_response_dropped:true});
}catch(e){document.body.dataset.result='FAIL';document.getElementById('result').textContent=JSON.stringify({result:'FAIL',reason:e.message});}
