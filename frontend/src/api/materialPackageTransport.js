import { captureAuthSession, isCurrentAuthSession } from './client';
const root='/api/v1/competitions/distant-teacher/workspace';
function session(){const owner=captureAuthSession();if(!owner.token)throw Object.assign(new Error('Authentication required'),{status:401});return owner;}
function ensure(owner){if(!isCurrentAuthSession(owner))throw Object.assign(new Error('Authentication changed'),{status:401});}
export async function uploadPackageFile(file,slot,version,onProgress,signal){
  const owner=session();const encoded=new TextEncoder().encode(owner.token);
  const namespace=[...new Uint8Array(await crypto.subtle.digest('SHA-256',encoded))].map(x=>x.toString(16).padStart(2,'0')).join('').slice(0,20);
  const signature='obr-material-upload:'+namespace+JSON.stringify([slot,file.name,file.size,file.lastModified]);
  let record;
  try{record=JSON.parse(sessionStorage.getItem(signature));}catch{}
  if(!record){record={key:crypto.randomUUID(),version};sessionStorage.setItem(signature,JSON.stringify(record));}
  const query=new URLSearchParams({filename:file.name,slot,expected_version:String(record.version)});
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();const abort=()=>xhr.abort();
    const cleanup=()=>signal?.removeEventListener('abort',abort);
    xhr.open('POST',root+'/materials?'+query);xhr.setRequestHeader('Authorization','Bearer '+owner.token);xhr.setRequestHeader('Idempotency-Key',record.key);xhr.setRequestHeader('Content-Type',file.type||'application/octet-stream');
    xhr.upload.onprogress=e=>{if(e.lengthComputable){ensure(owner);onProgress({loaded:e.loaded,total:e.total,percent:Math.round(e.loaded/e.total*100)});}};
    xhr.onerror=xhr.onabort=()=>{cleanup();reject(new Error('Transfer interrupted'));};
    xhr.onload=()=>{cleanup();try{ensure(owner);let result;try{result=JSON.parse(xhr.responseText);}catch{throw Object.assign(new Error('Invalid response'),{status:xhr.status});}if(xhr.status!==202){if(xhr.status>=400&&xhr.status<500)sessionStorage.removeItem(signature);throw Object.assign(new Error(result.detail||'Upload failed'),{status:xhr.status});}sessionStorage.removeItem(signature);resolve(result);}catch(e){reject(e);}};
    signal?.addEventListener('abort',abort,{once:true});if(signal?.aborted){abort();reject(new Error('Aborted'));return;}
    xhr.send(file);
  });
}
export async function packagePreview(version,page,signal){
  const owner=session();const response=await fetch(root+'/material-versions/'+encodeURIComponent(version)+'/previews/'+page,{signal,headers:{Authorization:'Bearer '+owner.token},cache:'no-store'});ensure(owner);
  if(!response.ok)throw Object.assign(new Error('Preview unavailable'),{status:response.status});const blob=await response.blob();ensure(owner);return URL.createObjectURL(blob);
}
export async function nativePackageDownload(version){
  const owner=session();const response=await fetch(root+'/material-versions/'+encodeURIComponent(version)+'/download-session',{method:'POST',headers:{Authorization:'Bearer '+owner.token},cache:'no-store'});ensure(owner);
  if(!response.ok)throw Object.assign(new Error('Download unavailable'),{status:response.status});
  const data=await response.json();const expected=root+'/material-versions/'+encodeURIComponent(version)+'/download';if(data.url!==expected)throw new Error('Invalid download URL');
  const link=document.createElement('a');link.href=data.url;link.download='';link.hidden=true;document.body.appendChild(link);link.click();link.remove();
}
