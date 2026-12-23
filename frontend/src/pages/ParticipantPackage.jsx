import { useEffect, useRef, useState } from 'react';
import {
  UserRound, FolderOpen, Video, BookOpen, MousePointerClick,
  Image, Images, ChevronDown, ChevronLeft, ChevronRight,
  Eye, Download, Upload, RefreshCw, Check, X, FileText,
  Building2, GraduationCap, Users, Mail
} from 'lucide-react';
import { competitionWorkspaceApi as api } from '../api/client';
import { packagePreview, uploadPackageFile, nativePackageDownload } from '../api/materialPackageTransport';

const button='rounded-xl border border-blue-200 bg-white px-4 py-2 text-sm font-semibold text-blue-700 disabled:opacity-40';
const primaryButton='inline-flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40';
const quietButton='inline-flex items-center justify-center gap-2 rounded-xl bg-slate-100 px-4 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-200 disabled:cursor-not-allowed disabled:opacity-40';
const box='rounded-2xl border border-slate-200 bg-white p-5 space-y-4';
const input='w-full rounded-xl border border-slate-300 p-3 text-sm';
const labels={general:'Общие сведения',employment:'Место работы',education:'Образование',social_activity:'Общественная деятельность',publication:'Публикации',contacts:'Контакты',video_organization_url:'Ссылка на медиавизитку',video_vk_url:'Альтернативная ссылка на медиавизитку'};
const pendingStates=new Set(['accepted','processing','awaiting_confirmation','review_required']);
const messages={accepted:'Файл принят',processing:'Обработка',awaiting_confirmation:'Ожидание подтверждения',published:'Опубликовано',error:'Ошибка обработки',review_required:'Требуется проверка'};
function errorText(error){
  if(error?.status===409)return 'Данные изменились или пакет ещё не готов. Обновите состояние и повторите действие.';
  if(error?.status===413)return 'Размер файла превышает допустимый предел.';
  if(error?.status===401)return 'Войдите в кабинет повторно.';
  return 'Не удалось выполнить действие. Обновите состояние. При необходимости повторите отправку того же файла.';
}

// Only draft readiness refers to today's required slots. A submitted
// package is described by the immutable submission snapshot, if present.
export function participantPackageSummary(application,ready){
  if(!application || !ready || ready.application_version!==application.version)
    return 'Получаем сведения о комплекте…';
  if(application.status==='draft'){
    const n=ready.accepted_required_count, total=ready.required_count;
    return Number.isInteger(n)&&Number.isInteger(total)&&n>=0&&total>=n
      ? `Обязательных файлов загружено: ${n} из ${total}`
      : 'Комплектность пока недоступна';
  }
  const files=ready.submitted_package?.materials;
  const value=ready.submitted_package?.details?.value;
  const requirements=submittedRequirements(files,value?.sections,value?{...value.links,exercise_url:value.exercise_url}:null);
  return Array.isArray(files)
    ? requirements?`Выполнено требований: ${requirements.fulfilled} из ${requirements.total}`:`В поданном комплекте файлов: ${files.length}`
    : 'Сведения о составе поданного пакета недоступны';
}

// Draft material requirements, not a new submission gate. The backend remains
// authoritative; an information card requires at least one saved nonblank section.
export function packageMaterialProgress(application,ready){
  if(application?.status!=='draft'||ready?.status!=='draft'||
     ready.application_version!==application.version)return null;
  const count=ready.accepted_required_count,total=ready.required_count;
  if(!Number.isInteger(total)||total<=0||!Number.isInteger(count)||count<0||count>total)return null;
  const value=ready.details?.value;
  const profile=profileHasMinimum(value?.sections);
  const video=ready.video_profile_ready===true;
  const exercise=typeof value?.exercise_url==='string'&&Boolean(value.exercise_url.trim());
  return {count,total,profile,video,exercise,fulfilled:count+Number(profile)+Number(video)+Number(exercise),requirements:total+3};
}

export function profileFieldStatus(value,saved){
  const current=String(value??''),previous=String(saved??'');
  if(current!==previous)return 'dirty';
  return current.trim()?'saved':'empty';
}

// Individual fields are optional; at least one saved section is required as a group.
export function profileHasMinimum(sections){
  return Object.values(sections??{}).some(v=>typeof v==='string'&&Boolean(v.trim()));
}

export function nextProfileKey(keys,from,sections){
  const i=keys.indexOf(from);
  return keys.slice(i+1).find(key=>!String(sections?.[key]??'').trim())??null;
}

export function stableDetails(value){
  return JSON.stringify(value,(_key,item)=>item&&typeof item==='object'&&!Array.isArray(item)
    ?Object.fromEntries(Object.keys(item).sort().map(key=>[key,item[key]])):item);
}

const detailScopes={profile:'sections',video:'links',exercise:'exercise_url'};
export function scopeChanged(scope,local,baseline){
  const key=detailScopes[scope];
  if(!key||!local||!baseline)return false;
  return stableDetails(local[key])!==stableDetails(baseline[key]);
}

// The existing API requires a complete document. Copy *only* the selected
// group from local edits; other values must be exactly the verified baseline.
export function scopedSavePayload(scope,local,baseline){
  const key=detailScopes[scope];
  if(!key||!local||!baseline)throw new Error('Invalid save scope');
  return {...baseline,[key]:local[key]};
}

// After acknowledgement retain every not-yet-saved edit in the other groups.
// If another client wrote meanwhile, the original optimistic guard still
// rejects the next save rather than rebasing a stale draft onto remote data.
export function scopedDraftAfterSave(scope,local,acknowledged,baseline){
  if(!detailScopes[scope])throw new Error('Invalid save scope');
  let result={...acknowledged};
  for(const other of Object.keys(detailScopes)){
    if(other!==scope&&scopeChanged(other,local,baseline))
      result={...result,[detailScopes[other]]:local[detailScopes[other]]};
  }
  return result;
}

export function saveConflict(current,fresh,baseline){
  return !current||current.status!=='draft'||fresh?.status!=='draft'||
    fresh.application_version!==current.version||stableDetails(fresh.detailsValue)!==stableDetails(baseline);
}

export async function requestScopedSave(api,scope,local,baseline,defaultValue,signal){
  const current=await api.application();
  const fresh=await api.packageReadiness({signal});
  const serverValue=fresh.details?.value??defaultValue;
  if(saveConflict(current,{...fresh,detailsValue:serverValue},baseline))
    throw Object.assign(new Error('Package changed'),{status:409});
  const payload=scopedSavePayload(scope,local,serverValue);
  const result=await api.savePackageDetails({expected_version:current.version,value:payload});
  if(result?.application_version!==current.version+1||stableDetails(result?.value)!==stableDetails(payload))
    throw new Error('Save acknowledgement mismatch');
  return result;
}

export function scopedSaveMessage(error,scope){
  const detail=error?.payload?.detail;
  const code=typeof detail==='string'?detail:typeof detail?.code==='string'?detail.code:error?.message;
  const messages={
    'package.invalid_profile_value':'Каждое поле информационной карты должно содержать не более 4000 символов.',
    'package.invalid_profile_sections':'Не удалось проверить состав карты. Обновите страницу, предварительно скопировав несохранённый текст.',
    'package.invalid_profile_links':'Не удалось проверить состав ссылок. Обновите страницу.',
    'package.invalid_video_url':'Проверьте ссылки на медиавизитку: нужна доступная извне ссылка HTTP или HTTPS без пробелов.',
    'package.invalid_url':'Проверьте ссылку на интерактивный элемент: нужен полный адрес HTTP или HTTPS, не более 2000 символов.',
    'package.operation_in_progress':'Дождитесь завершения обработки файла, затем повторите сохранение.',
    'competition.registration_closed':'Приём заявок закрыт. Введённые сведения оставлены в форме.',
    'package.intake_paused':'Приём заявок приостановлен. Введённые сведения оставлены в форме.',
    'application.version_or_state_conflict':'Заявка изменена или больше недоступна для редактирования. Несохранённые данные оставлены в форме.',
    'Package changed':'Заявка изменилась в другом окне или во время обработки. Скопируйте несохранённые сведения и обновите страницу.',
    'Save acknowledgement mismatch':'Сервер не подтвердил точный результат сохранения. Скопируйте несохранённые сведения и обновите страницу.'
  };
  if(Object.prototype.hasOwnProperty.call(messages,code))return messages[code];
  if(error?.status===422)return scope==='profile'?'Не удалось проверить сведения карты. Проверьте текст полей.':'Не удалось проверить ссылку. Проверьте адрес.';
  if(error?.status===403)return 'Сохранение недоступно: проверьте текущий этап конкурса и права доступа.';
  if(error?.status===409)return 'Состояние заявки изменилось. Несохранённые данные оставлены в форме; скопируйте их и обновите страницу.';
  if(error?.status===401)return 'Войдите в кабинет повторно.';
  return 'Не удалось сохранить изменения. Введённые данные оставлены в форме. Повторите сохранение после проверки состояния.';
}

export function packageReasonTarget(reason,missing,rules){
  if(reason==='Загрузите обязательные материалы.'){
    const slot=(Array.isArray(rules)?rules:[]).find(rule=>rule.required&&Array.isArray(missing)&&missing.includes(rule.slot)&&rule.slot!=='video_profile');
    return slot?{slot:slot.slot}:null;
  }
  if(reason==='Заполните информационную карту.')return {step:'profile'};
  if(reason==='Укажите ссылку на медиавизитку.')return {step:'Медиавизитка'};
  if(reason==='Укажите ссылку на интерактивный элемент.')return {step:'Интерактивный элемент',field:'package-interactive-url'};
  return null;
}

function openPackageTarget(root,target){
  if(!root||!target||!root.getClientRects().length)return false;
  const panels=Array.from(root.querySelectorAll('details[data-package-step]'));
  const material=target.slot?Array.from(root.querySelectorAll('[data-testid]')).find(node=>node.dataset.testid==='material-slot-'+target.slot):null;
  const panel=material?.closest('details[data-package-step]')??panels.find(x=>x.dataset.packageStep===target.step);
  if(!panel)return false;
  panel.open=true;
  const field=target.field?Array.from(panel.querySelectorAll('[id]')).find(node=>node.id===target.field):null;
  const focus=field&&!field.disabled?field:material??panel.querySelector(':scope > summary');
  if(!focus)return false;
  focus.focus({preventScroll:true});
  focus.scrollIntoView({block:'start',inline:'nearest',behavior:'auto'});
  return true;
}

export function MaterialProgress({application,ready,compact=false}){
  const progress=packageMaterialProgress(application,ready);
  if(!progress)return null;
  return <div className="space-y-2" data-material-requirements>
    <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
      <span className="font-semibold text-slate-700">Выполнено требований</span>
      <strong className="text-slate-900">{progress.fulfilled} из {progress.requirements}</strong>
    </div>
    <div role="progressbar" aria-label="Готовность конкурсных материалов"
      aria-valuemin={0} aria-valuemax={progress.requirements} aria-valuenow={progress.fulfilled}
      className="h-2.5 overflow-hidden rounded-full bg-slate-200">
      <div className="h-full rounded-full bg-green-600 transition-all" style={{width:100*progress.fulfilled/progress.requirements+'%'}}/>
    </div>
    {compact?<p className="text-xs text-slate-600">Файлы: {progress.count} из {progress.total} · карта и ссылки: {progress.fulfilled-progress.count} из 3</p>:
      <div className="grid gap-2 text-sm sm:grid-cols-2">
        {[
          ['Обязательные файлы',progress.count===progress.total,progress.count+' из '+progress.total],
          ['Информационная карта',progress.profile,progress.profile?'Сохранена':'Не заполнена'],
          ['Медиавизитка',progress.video,progress.video?'Ссылка сохранена':'Нет ссылки'],
          ['Интерактивный элемент',progress.exercise,progress.exercise?'Ссылка сохранена':'Нет ссылки']
        ].map(([label,complete,status])=><div key={label} className="flex min-w-0 items-center gap-2 rounded-lg bg-slate-50 px-3 py-2">
          <span className={complete?'text-green-700':'text-slate-500'}>{complete?<Check size={16}/>:<span aria-hidden="true">○</span>}</span>
          <span className="min-w-0 flex-1 text-slate-700">{label}</span>
          <span className={complete?'text-xs font-semibold text-green-700':'text-xs text-slate-500'}>{status}</span>
        </div>)}
      </div>}
  </div>;
}

const PACKAGE_GROUPS=[
  ['Информационная карта',[['profile_photo_1','Фотография 1'],['profile_photo_2','Фотография 2'],['profile_photo_3','Фотография 3']]],
  ['Документы участника',[['application_form','Заявка на участие'],['personal_data_consent','Согласие на обработку персональных данных'],['nomination_protocol','Выписка из протокола']]],
  ['Медиавизитка',[['video_profile','Видеозапись']]],
  ['Открытый урок',[['lesson_plan','Сценарий открытого урока'],['presentation','Презентация']]],
  ['Интерактивный элемент',[['interactive_instruction','Инструкция']]],
  ['Информационный плакат',[['poster','Информационный плакат']]],
];
const REQUIRED_SUBMITTED_SLOTS=['application_form','personal_data_consent','nomination_protocol','lesson_plan','presentation','interactive_instruction','poster'];
export function safeMaterialLink(raw){
  if(typeof raw!=='string'||!raw||raw.length>2000||/[\\\s\x00-\x1f\x7f]/.test(raw))return null;
  try{const u=new URL(raw);return ['https:','http:'].includes(u.protocol)&&u.hostname&&!u.username&&!u.password?u.href:null;}catch{return null;}
}
export function displayMaterialSize(bytes){
  if(!Number.isSafeInteger(bytes)||bytes<0)return '';
  if(bytes<1024)return bytes+' Б';
  const unit=bytes>=1024*1024?1024*1024:1024;
  return new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1}).format(bytes/unit)+(unit===1024?' КБ':' МБ');
}
export function displayMaterialDate(raw,zone){
  if(typeof raw!=='string'||!raw)return '';
  try{return new Intl.DateTimeFormat('ru-RU',{dateStyle:'short',timeStyle:'short',...(zone?{timeZone:zone}:{})}).format(new Date(raw));}catch{return '';}
}
export function submittedMaterialGroups(files){
  const known=new Set(PACKAGE_GROUPS.flatMap(([,slots])=>slots.map(([key])=>key)));
  const safe=(Array.isArray(files)?files:[]).filter(f=>f&&typeof f==='object'&&typeof f.version_id==='string'&&f.version_id&&typeof (f.original_filename??f.filename)==='string');
  const groups=PACKAGE_GROUPS.map(([title,slots])=>({title,entries:slots.flatMap(([slot,label])=>safe.filter(f=>f.slot===slot).map(file=>({label,file})))}));
  const other=safe.filter(f=>!known.has(f.slot));
  if(other.length)groups.push({title:'Другие материалы',entries:other.map(file=>({label:'Материал',file}))});
  return groups;
}
export function submittedRequirements(files,sections,links){
  if(!Array.isArray(files)||!sections||!links)return null;
  const slots=new Set(files.filter(f=>f&&typeof f.version_id==='string'&&f.version_id).map(f=>f.slot));
  const filesCount=REQUIRED_SUBMITTED_SLOTS.filter(slot=>slots.has(slot)).length;
  return {fulfilled:filesCount+Number(profileHasMinimum(sections))+Number(Boolean(safeMaterialLink(links.video_organization_url)||safeMaterialLink(links.video_vk_url)))+Number(Boolean(safeMaterialLink(links.exercise_url))),total:10};
}
// Group status is a presentation of the saved receipt, not a new admission rule.
export function submittedGroupStatus(title,entries,sections,links,receiptKnown){
  const count=entries.length;
  const slots=new Set(entries.map(({file})=>file.slot));
  if(!receiptKnown||title==='Другие материалы')
    return {state:'unknown',label:count?'Файлов: '+count:'Сведения недоступны'};
  const result=(fulfilled,total,label)=>({state:fulfilled===total?'complete':'incomplete',label});
  if(title==='Информационная карта'){
    const complete=profileHasMinimum(sections);
    return result(Number(complete),1,complete?'Сведения сохранены':'Нет дополнительных сведений');
  }
  if(title==='Медиавизитка'){
    const complete=Boolean(safeMaterialLink(links?.video_organization_url)||safeMaterialLink(links?.video_vk_url));
    return result(Number(complete),1,complete?'Ссылка сохранена':'Нет ссылки');
  }
  if(title==='Интерактивный элемент'){
    const file=slots.has('interactive_instruction'),url=Boolean(safeMaterialLink(links?.exercise_url));
    return result(Number(file)+Number(url),2,file&&url?'Инструкция и ссылка сохранены':file?'Нет ссылки':url?'Нет инструкции':'Нет инструкции и ссылки');
  }
  const required=(PACKAGE_GROUPS.find(([name])=>name===title)?.[1]??[]).map(([slot])=>slot).filter(slot=>REQUIRED_SUBMITTED_SLOTS.includes(slot));
  const fulfilled=required.filter(slot=>slots.has(slot)).length;
  return result(fulfilled,required.length,'Файлы: '+fulfilled+' из '+required.length);
}
export function submittedVideoLinks(links){
  return [
    ['video_organization_url','Смотреть медиавизитку'],
    ['video_vk_url',safeMaterialLink(links?.video_organization_url)?'Дополнительная ссылка на видео':'Смотреть медиавизитку']
  ].flatMap(([key,label])=>{const href=safeMaterialLink(links?.[key]);return href?[{key,label,href}]:[];});
}
export function PackageFileActions({file,disabled=false,showPreview=true,legacy=false,history}){
  const [page,setPage]=useState(0),[preview,setPreview]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [historyOpen,setHistoryOpen]=useState(false);
  const version=file.version_id;
  const count=showPreview&&!legacy&&Number.isInteger(file.page_count)&&file.page_count>0?file.page_count:0;
  useEffect(()=>{
    if(!page||!count||page>count||!version)return;
    const controller=new AbortController();let alive=true,objectUrl;
    setPreview(null);setError('');
    packagePreview(version,page,controller.signal).then(url=>{objectUrl=url;if(alive)setPreview({version,page,url});else URL.revokeObjectURL(url);}).catch(e=>{if(alive&&!controller.signal.aborted)setError('Не удалось открыть просмотр. Можно скачать оригинал.');});
    return ()=>{alive=false;controller.abort();if(objectUrl)URL.revokeObjectURL(objectUrl);};
  },[version,page,count]);
  async function download(){
    if(!version||busy||disabled)return;
    setBusy(true);setError('');
    try{if(legacy)await api.downloadMaterial(version);else await nativePackageDownload(version);}
    catch(e){setError(errorText(e));}finally{setBusy(false);}
  }
  return <div className="space-y-2" data-material-actions>
    <div className="flex flex-wrap gap-2">
      {count>0&&<button type="button" className={button} disabled={disabled||busy} onClick={()=>{setPreview(null);setError('');setPage(page?0:1);}}>{page?'Закрыть просмотр':'Просмотреть'}</button>}
      <button type="button" className={button} disabled={!version||disabled||busy} onClick={download}>Скачать</button>
      {history&&file.id&&<button type="button" data-history-toggle aria-expanded={historyOpen} className={button} onClick={()=>setHistoryOpen(v=>!v)}>{historyOpen?'Скрыть историю версий':'История версий'}</button>}
    </div>
    {historyOpen&&history&&file.id&&history(file)}
    {page>0&&count>0&&<div className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm"><button type="button" className={button} disabled={page<=1} onClick={()=>{setPreview(null);setError('');setPage(p=>p-1);}}>Назад</button><span>Страница {page} из {count}</span><button type="button" className={button} disabled={page>=count} onClick={()=>{setPreview(null);setError('');setPage(p=>p+1);}}>Далее</button></div>
      {preview?.version===version&&preview?.page===page?<img src={preview.url} alt={'Страница '+page} className="mt-3 max-h-[70vh] w-full object-contain"/>:!error&&<p role="status" className="mt-2 text-sm">Загрузка страницы…</p>}
    </div>}
    {error&&<p role="alert" className="text-sm text-red-700">{error}</p>}
  </div>;
}
export function SubmittedMaterialPanel({files,sections,links,submitted=true,history,zone,showCount=true}){
  const groups=submittedMaterialGroups(files),requirements=submitted?submittedRequirements(files,sections,links):null;
  const renderLinks=rows=>rows.map(({key,label,href})=><a key={key} href={href} target="_blank" rel="noopener noreferrer" className="block text-sm font-semibold text-blue-700 underline break-words">{label} ↗</a>);
  return <div className="space-y-3" data-submitted-material-panel>
    {showCount&&requirements&&<p className="text-sm font-semibold text-slate-700">Выполнено требований: {requirements.fulfilled} из {requirements.total}</p>}
    {groups.map(({title,entries})=>{
      const profileGroup=title==='Информационная карта',videoGroup=title==='Медиавизитка',exerciseGroup=title==='Интерактивный элемент';
      const exerciseHref=safeMaterialLink(links?.exercise_url);
      const urls=videoGroup?submittedVideoLinks(links):exerciseGroup&&exerciseHref?[{key:'exercise_url',label:'Открыть интерактивный элемент',href:exerciseHref}]:[];
      if(!requirements&&!entries.length&&!urls.length&&!(submitted&&profileGroup))return null;
      const status=submittedGroupStatus(title,entries,sections,links,Boolean(requirements));
      const complete=status.state==='complete';
      const profileEntries=profileGroup&&submitted?Object.entries(sections??{}).filter(([k,v])=>labels[k]&&typeof v==='string'&&v.trim()):[];
      return <details key={title} data-submitted-group={title} data-group-state={status.state}
        className={'group rounded-xl border '+(complete?'border-green-200 bg-green-50 open:bg-white':'border-slate-200 bg-white')}>
        <summary className="flex cursor-pointer list-none items-center gap-3 p-3 focus-visible:rounded-xl focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-500 [&::-webkit-details-marker]:hidden">
          {complete&&<Check size={18} className="shrink-0 text-green-700" aria-hidden="true"/>}
          <span className="min-w-0 flex-1">
            <span className={'block font-semibold '+(complete?'text-green-800':'text-slate-900')}>{title}</span>
            <span className={'block text-xs '+(complete?'text-green-700':status.state==='incomplete'?'text-amber-800':'text-slate-500')}>{status.label}</span>
          </span>
          <ChevronDown size={18} className="shrink-0 text-slate-400 transition-transform group-open:rotate-180" aria-hidden="true"/>
        </summary>
        <div className="min-w-0 space-y-3 border-t border-slate-100 p-3">
          {profileGroup&&submitted&&(profileEntries.length?
            <div className="text-sm"><p className="font-semibold text-slate-700">Сведения информационной карты</p><dl className="mt-2 space-y-2">{profileEntries.map(([k,v])=><div key={k}><dt className="text-slate-500">{labels[k]}</dt><dd className="whitespace-pre-wrap [overflow-wrap:anywhere]">{v}</dd></div>)}</dl></div>:
            <p className="text-sm text-slate-500">{requirements?'Дополнительные сведения не указаны.':'Сведения поданной карты недоступны.'}</p>)}
          {renderLinks(urls)}
          {!entries.length&&!urls.length&&!profileGroup&&<p className="text-sm text-slate-500">Материалы не представлены.</p>}
          {entries.map(({label,file})=><div key={file.version_id} className="min-w-0 space-y-2 border-t border-slate-100 pt-2 first:border-t-0 first:pt-0">
            <p className="text-sm font-semibold">{label}</p>
            <p className="text-sm text-slate-700 [overflow-wrap:anywhere]">{file.original_filename??file.filename}</p>
            <p className="text-xs text-slate-500 [overflow-wrap:anywhere]">{[Number.isInteger(file.version_number??file.version)?'Версия '+(file.version_number??file.version):'',displayMaterialSize(file.size_bytes),displayMaterialDate(file.created_at??file.uploaded_at,zone)].filter(Boolean).join(' · ')}</p>
            <PackageFileActions file={file} legacy={file.legacy===true} history={history}/>
          </div>)}
        </div>
      </details>;
    })}
    {submitted&&!requirements&&<p className="text-sm text-slate-500">Полноту исторического комплекта подтвердить по сохранённым сведениям нельзя.</p>}
  </div>;
}

export function PackageSubmission({ready,application,onChanged,zone}){
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const submitting=useRef(false);

  async function submit(){
    if(submitting.current||busy||ready?.ready!==true||
       ready.application_version!==application.version||
       application.status!=='draft')return;

    if(!window.confirm('Отправить конкурсную заявку? После отправки изменять материалы будет нельзя.'))return;

    submitting.current=true;
    setBusy(true);setError('');
    try { await api.submit(ready.application_version);await onChanged(); }
    catch(e){setError(errorText(e));}
    finally{submitting.current=false;setBusy(false);}
  }
  if(!ready)return <p>Проверяем комплектность пакета…</p>;
  return <section className={box} data-testid="package-submission">
    <h2 className="text-xl font-bold">{application.status==='draft'
      ? 'Подача конкурсной заявки' : 'Состояние конкурсной заявки'}</h2>
    <p>{participantPackageSummary(application,ready)}</p>
    {application.status==='draft' ? <>
      <ul className="list-disc pl-5 text-sm text-slate-700">{ready.reasons.map(reason=><li key={reason}>{reason}</li>)}</ul>
      <button className={primaryButton} disabled={!ready.ready || busy || ready.application_version!==application.version} onClick={submit}>Подать конкурсную заявку</button>
      <p className="text-sm text-slate-500">После отправки изменить конкурсные материалы и сведения будет нельзя.</p>
    </> : <>
      <p role="status" className={'font-semibold ' + (application.status==='rejected'?'text-red-700':'text-green-800')}>
        {application.status==='admitted' ? 'Конкурсная заявка допущена.' :
          application.status==='rejected' ? 'Конкурсная заявка отклонена.' :
          application.status==='under_review' ? 'Конкурсная заявка на рассмотрении.' :
          application.status==='submitted' ? 'Конкурсная заявка отправлена.' : 'Статус заявки уточняется.'}
      </p>
      {Array.isArray(ready.submitted_package?.materials)&&<>
        <h3 className="font-semibold">Состав поданного пакета</h3>
        <SubmittedMaterialPanel files={ready.submitted_package.materials}
          sections={ready.submitted_package.details?.value?.sections}
          links={ready.submitted_package.details?.value?{...ready.submitted_package.details.value.links,exercise_url:ready.submitted_package.details.value.exercise_url}:null}
          zone={zone} showCount={false}/>
      </>}
      {!Array.isArray(ready.submitted_package?.materials)&&
        <p className="text-sm text-slate-600">Состав не подтверждён снимком поданного пакета. Это не меняет решение оргкомитета.</p>}
      {['submitted','under_review'].includes(application.status)&&<p className="text-sm text-slate-600">Оргкомитет рассмотрит заявку и сообщит решение о допуске. Следите за историей участия.</p>}
    </>}
    {error&&<p role="alert" className="text-red-700">{error}</p>}
  </section>;
}

export function ParticipantPackage({application,onApplication,onReady,onDirty,onReview,canReview=false,registrationData=null}){
  const [policy,setPolicy]=useState(null),[ready,setReady]=useState(null),[materials,setMaterials]=useState([]),[operations,setOperations]=useState([]);
  const [details,setDetails]=useState(null),[saved,setSaved]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [progress,setProgress]=useState(null),[preview,setPreview]=useState(null);
  const alive=useRef(true),controller=useRef(null),objectUrl=useRef(null),polling=useRef(false),lastOperations=useRef('');
  const callbacks=useRef({onApplication,onReady});callbacks.current={onApplication,onReady};
  const packageRoot=useRef(null);
  const [saveNavigation,setSaveNavigation]=useState(null);

  useEffect(()=>{
    if(!saveNavigation)return;

    const frame=window.requestAnimationFrame(()=>{
      const root=packageRoot.current;

      if(!root || !root.getClientRects().length)return;

      const panels=Array.from(
        root.querySelectorAll('details[data-package-step]')
      );

      if(saveNavigation.field && openPackageTarget(root,{step:'profile',field:saveNavigation.field}))return;

      if(saveNavigation.profileActions){
        const target=root.querySelector('[data-profile-actions]');
        target?.focus({preventScroll:true});
        target?.scrollIntoView({block:'start',inline:'nearest',behavior:'auto'});
        return;
      }

      const currentIndex=panels.findIndex(
        panel=>panel.dataset.packageStep===saveNavigation.from
      );

      const current=panels[currentIndex];

      const incomplete=panel=>
        panel.dataset.packageIncomplete==='true';

      const next=
        panels.slice(currentIndex+1).find(incomplete) ||
        panels.slice(0,Math.max(0,currentIndex)).find(incomplete) ||
        (current && incomplete(current)?current:null);

      // Collapse only after the updated server state
      // has been rendered.
      if(current)current.open=false;

      if(next)next.open=true;
      let target=next?.querySelector(':scope > summary');

      if(!target){
        const review=root.querySelector('[data-package-review]');

        target=review&&!review.disabled
          ? review
          : root.querySelector('[data-package-overview]');
      }

      if(target){
        target.focus({preventScroll:true});
        target.scrollIntoView({
          block:'start',
          inline:'nearest',
          behavior:'auto'
        });
      }
    });

    return ()=>window.cancelAnimationFrame(frame);
  },[saveNavigation]);

  const [transfer,setTransfer]=useState(null);
  const [saveErrors,setSaveErrors]=useState({});
  const fileNavigation=useRef(null);

  useEffect(()=>{
    const target=fileNavigation.current;

    if(!target||busy||!ready||preview||
       ready.application_version!==application.version)return;

    const matching=operations.filter(o=>
      o.slot===target.slot &&
      Number(o.expected_version)===Number(target.expectedVersion)
    );

    if(matching.some(o=>pendingStates.has(o.state)))return;

    const published=matching.find(o=>
      o.state==='published' &&
      o.result?.version_id &&
      ready.materials?.some(m=>
        m.slot===target.slot &&
        m.version_id===o.result.version_id
      )
    );

    if(!published){
      if(matching.some(o=>o.state==='error')){
        fileNavigation.current=null;
      }
      return;
    }

    fileNavigation.current=null;

    const root=packageRoot.current;

    if(!root||!root.getClientRects().length)return;

    const material=Array.from(
      root.querySelectorAll('[data-testid]')
    ).find(node=>
      node.dataset.testid==='material-slot-'+target.slot
    );

    const panel=material?.closest('details[data-package-step]');

    if(!panel||!panel.open||
       panel.dataset.packageIncomplete!=='false'||
       panel.dataset.packageOptional==='true')return;

    // Avoid interrupting work in another section.
    const focused=document.activeElement;

    if(focused&&focused!==document.body&&
       focused!==document.documentElement&&
       !panel.contains(focused))return;

    setSaveNavigation({
      from:panel.dataset.packageStep
    });

  },[ready,operations,busy,preview,application.version]);

  const activePolling=useRef(true);
  const actionBusy=useRef(false);
  const refreshId=useRef(0);
  const detailsRef=useRef(null);
  const savedRef=useRef('');

  detailsRef.current=details;

  async function refresh(signal,replaceDetails=false){
    const requestId=++refreshId.current;
    const [p,r,m,ops,a]=await Promise.all([api.materialSlots(),api.packageReadiness({signal}),api.materials(),api.materialOperations({signal}),api.application()]);
    if(!alive.current || signal?.aborted ||
       requestId!==refreshId.current)return;
    setPolicy(p);setReady(r);setMaterials(m);setOperations(ops);lastOperations.current=JSON.stringify(ops);
    activePolling.current=ops.some(o=>pendingStates.has(o.state));
    callbacks.current.onReady(r);callbacks.current.onApplication(a);
    const value=r.details?.value??{sections:Object.fromEntries(p.profile.sections.filter(x=>x!=='photos').map(x=>[x,''])),links:Object.fromEntries(p.profile.video_link_fields.map(x=>[x,''])),exercise_url:''};
    const dirtyNow=detailsRef.current!==null &&
      stableDetails(detailsRef.current)!==stableDetails(savedRef.current?JSON.parse(savedRef.current):null);

    if(replaceDetails || !dirtyNow){
      const snapshot=JSON.stringify(value);
      detailsRef.current=value;
      savedRef.current=snapshot;
      setDetails(value);
      setSaved(snapshot);
    }

    return true;
  }
  useEffect(()=>{
    alive.current=true;const c=new AbortController();controller.current=c;
    refresh(c.signal).catch(e=>{if(alive.current&&!c.signal.aborted)setError(errorText(e));});
    const interval=setInterval(async()=>{
      if(polling.current || c.signal.aborted ||
         actionBusy.current || !activePolling.current)return;

      polling.current=true;

      try{
        const ops=await api.materialOperations({signal:c.signal});

        if(!alive.current || c.signal.aborted ||
           actionBusy.current)return;

        if(JSON.stringify(ops)!==lastOperations.current ||
           !ops.some(o=>pendingStates.has(o.state))){
          await refresh(c.signal);
        }else{
          setOperations(ops);
        }
      }catch(e){
        if(alive.current&&!c.signal.aborted)
          setError(errorText(e));
      }finally{
        polling.current=false;
      }
    },5000);
    return ()=>{alive.current=false;c.abort();clearInterval(interval);if(objectUrl.current)URL.revokeObjectURL(objectUrl.current);};
  },[]);
  async function act(callback){
    if(actionBusy.current)return;
    actionBusy.current=true;
    ++refreshId.current;
    setError('');setBusy(true);
    try{await callback();}
    catch(e){if(alive.current)setError(errorText(e));}
    finally{
      actionBusy.current=false;
      if(alive.current){setBusy(false);setProgress(null);}
    }
  }
  async function upload(file,rule){
    if(!file)return;
    const extension='.'+file.name.split('.').pop().toLowerCase();
    if(!rule.formats.some(x=>x.extension===extension)||file.size<=0||file.size>rule.max_bytes){setError('Выберите файл допустимого формата и размера для этого материала.');return;}
    await act(async()=>{
      activePolling.current=true;
      fileNavigation.current=null;

      setTransfer({
        slot:rule.slot,
        filename:file.name
      });

      try{
        const current=await api.application();

        await uploadPackageFile(
          file,rule.slot,current.version,
          value=>{
            if(alive.current)setProgress(value);
          },
          controller.current.signal
        );

        fileNavigation.current={
          slot:rule.slot,
          expectedVersion:current.version
        };

        await refresh(controller.current.signal);

      }catch(e){
        fileNavigation.current=null;
        throw e;
      }finally{
        if(alive.current)setTransfer(null);
      }
    });
  }
  async function showPreview(version,page=1,count=1,name='Превью'){
    await act(async()=>{
      const url=await packagePreview(version,page,controller.current.signal);
      if(!alive.current){
        URL.revokeObjectURL(url);
        return;
      }
      if(objectUrl.current)URL.revokeObjectURL(objectUrl.current);objectUrl.current=url;
      setPreview({version,page,count,name,url});
    });
  }
  function closePreview(){
    setPreview(null);
    if(objectUrl.current)URL.revokeObjectURL(objectUrl.current);
    objectUrl.current=null;
  }

  useEffect(()=>{
    if(!preview)return;
    const onKey=e=>{
      if(e.key==='Escape'&&!busy)closePreview();
    };
    window.addEventListener('keydown',onKey);
    return ()=>window.removeEventListener('keydown',onKey);
  },[preview,busy]);

  const pending=operations.some(o=>pendingStates.has(o.state));
  const editable=application.status==='draft';
  const baseline=saved?JSON.parse(saved):null;
  const dirty=details!==null && stableDetails(details)!==stableDetails(baseline);

  useEffect(()=>{
    onDirty?.(dirty);
  },[dirty,onDirty]);

  useEffect(()=>{
    if(!dirty)return;
    const warn=e=>{e.preventDefault();e.returnValue='';};
    window.addEventListener('beforeunload',warn);
    return ()=>window.removeEventListener('beforeunload',warn);
  },[dirty]);
  if(!policy||!details)return <div className={box}>
    {error?<><p role="alert">{error}</p>
      <button className={button} disabled={busy}
        onClick={()=>act(()=>refresh(controller.current.signal))}>
        Повторить загрузку
      </button></>:<p>Получаем материалы конкурса…</p>}
  </div>;
  const titles=Object.fromEntries(policy.positions.map(p=>[p.key,p.title]));

  const scopedDirty=scope=>scopeChanged(scope,details,baseline);
  const scopeError=scope=>saveErrors[scope]&&
    <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{saveErrors[scope]}</p>;

  const profileNavigation=name=>{
    const next=nextProfileKey(profileKeys,name,details.sections);
    return next?{from:'profile',field:'package-profile-'+next}:{from:'profile',profileActions:true};
  };

  const saveDetails=(scope,navigation=null)=>{
    if(!editable||busy||pending||!scopedDirty(scope))return;
    return act(async()=>{
      setSaveErrors(old=>({...old,[scope]:''}));
      const local=detailsRef.current;
      const before=JSON.parse(savedRef.current);
      let acknowledged=false;
      try{
        const defaults={
          sections:Object.fromEntries(policy.profile.sections.filter(x=>x!=='photos').map(x=>[x,''])),
          links:Object.fromEntries(policy.profile.video_link_fields.map(x=>[x,''])),
          exercise_url:''
        };
        const result=await requestScopedSave(api,scope,local,before,defaults,controller.current.signal);
        if(!alive.current)return;
        // Update the baseline from the confirmed response, not from stale local edits.
        const latest=detailsRef.current??local;
        let remaining=scopedDraftAfterSave(scope,latest,result.value,before);
        if(scopeChanged(scope,latest,local))
          remaining=scopedSavePayload(scope,latest,remaining);
        const snapshot=JSON.stringify(result.value);
        detailsRef.current=remaining;savedRef.current=snapshot;
        setDetails(remaining);setSaved(snapshot);
        acknowledged=true;
        const refreshed=await refresh(controller.current.signal);
        if(refreshed!==true)throw new Error('Refresh not confirmed');
        if(navigation&&alive.current)setSaveNavigation(navigation);
      }catch(e){
        if(alive.current)setSaveErrors(old=>({...old,[scope]:acknowledged
          ?'Изменения сохранены сервером, но не удалось обновить состояние. Нажмите «Проверить состояние» или обновите страницу после сохранения других изменений.'
          :scopedSaveMessage(e,scope)}));
      }
    });
  };

  const renderSave=(scope)=>editable&&<div className="space-y-2" data-save-scope={scope}>
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" data-save-action={scope} className={scopedDirty(scope)?primaryButton:button}
        disabled={busy||pending||!scopedDirty(scope)}
        onClick={()=>saveDetails(scope)}>
        {scope==='profile'?'Сохранить черновик':scope==='video'?'Сохранить ссылки на медиавизитку':'Сохранить ссылку'}
      </button>
      {scopedDirty(scope)?<span className="text-sm text-amber-700">Есть несохранённые изменения</span>
        :scope==='profile'?profileSavedCount>0?<span className="inline-flex items-center gap-1 text-sm text-green-700"><Check size={16}/> Сохранено</span>:null
        :scope==='video'?ready?.video_profile_ready?<span className="inline-flex items-center gap-1 text-sm text-green-700"><Check size={16}/> Сохранено</span>:null
        :String(ready?.details?.value?.exercise_url??'').trim()?<span className="inline-flex items-center gap-1 text-sm text-green-700"><Check size={16}/> Сохранено</span>:null}
    </div>
    {scopeError(scope)}
  </div>;

  const groupIcons={
    'Документы участника':FolderOpen,
    'Медиавизитка':Video,
    'Открытый урок':BookOpen,
    'Интерактивный элемент':MousePointerClick,
    'Информационный плакат':Image,
    'Дополнительные фотографии':Images
  };


  const profileFields={
    general:{
      icon:UserRound,
      hint:'Расскажите о своём педагогическом опыте и профессиональных интересах.',
      placeholder:'Педагогический опыт, профессиональные интересы...'
    },
    employment:{
      icon:Building2,
      hint:'Дополните сведения о работе, если это необходимо.',
      placeholder:'Преподаваемые предметы, направления работы, педагогические проекты...'
    },
    education:{
      icon:GraduationCap,
      hint:'Расскажите об образовании и профессиональной подготовке.',
      placeholder:'Учебное заведение, специальность, квалификация, повышение квалификации...'
    },
    social_activity:{
      icon:Users,
      hint:'Расскажите об участии в профессиональных сообществах, проектах и мероприятиях.',
      placeholder:'Проекты, конкурсы, профессиональные объединения, общественная деятельность...'
    },
    publication:{
      icon:BookOpen,
      hint:'Укажите свои публикации и методические разработки, если они есть.',
      placeholder:'Название работы, год, место публикации, ссылка...'
    },
    contacts:{
      icon:Mail,
      hint:'При необходимости укажите дополнительные рабочие контакты.',
      placeholder:'Рабочий сайт или другие дополнительные контакты...'
    }
  };

  const profileOrder=[
    'general',
    'employment',
    'education',
    'social_activity',
    'publication',
    'contacts'
  ];

  const profileKeys=Object.keys(details.sections).sort((a,b)=>{
    const rank=key=>{
      const n=profileOrder.indexOf(key);
      return n<0?profileOrder.length:n;
    };
    return rank(a)-rank(b);
  });

  const savedProfile=ready?.details?.value?.sections??{};

  const profileSavedCount=profileKeys.filter(
    key=>String(savedProfile[key]??'').trim()
  ).length;

  const profileDirty=scopedDirty('profile');
  const readyValue=ready?.details?.value??{
    sections:Object.fromEntries(policy.profile.sections.filter(x=>x!=='photos').map(x=>[x,''])),
    links:Object.fromEntries(policy.profile.video_link_fields.map(x=>[x,''])),
    exercise_url:''
  };
  const currentReadiness=ready?.application_version===application.version&&
    stableDetails(readyValue)===stableDetails(baseline);
  const profileComplete=currentReadiness&&!profileDirty&&profileHasMinimum(savedProfile);
  const submittedValue=ready?.submitted_package?.details?.value;
  const submittedVideoRows=editable?[]:submittedVideoLinks(submittedValue?.links);
  const submittedExerciseHref=editable?null:safeMaterialLink(submittedValue?.exercise_url);
  const profileStatus=!editable?(profileSavedCount?'Сведения сохранены':'Дополнительные сведения отсутствуют')
    :profileDirty?'Изменения не сохранены'
    :!currentReadiness?'Уточняем готовность'
    :profileComplete?'Готова · обязательное условие выполнено'
    :'Нужно сохранить хотя бы один раздел';

  // Registration data are displayed directly.
  // Never copy them into editable profile fields.
  const registrationFields={
    general:[
      ['Фамилия, имя, отчество','full_name']
    ],
    employment:[
      ['Образовательная организация','organization_name'],
      ['Должность','position'],
      ['Муниципалитет','municipality']
    ],
    contacts:[
      ['Электронная почта','email'],
      ['Телефон','phone']
    ]
  };

  function registrationRows(name){
    return (registrationFields[name]??[]).map(([label,key])=>{
      const raw=registrationData?.[key];

      const value=typeof raw==='string'&&raw.trim()
        ? raw.trim()
        : 'Не указано';

      return {label,key,value,present:typeof raw==='string'&&Boolean(raw.trim())};
    });
  }

  const supplementaryLabels={
    general:'Дополнительные сведения о себе',
    employment:'Дополнительные сведения о работе',
    contacts:'Дополнительные рабочие контакты'
  };

  const groupFor=rule=>{
    if(['application_form','personal_data_consent','nomination_protocol'].includes(rule.slot))
      return 'Документы участника';
    if(rule.slot==='video_profile')return 'Медиавизитка';
    if(['lesson_plan','presentation'].includes(rule.slot))
      return 'Открытый урок';
    if(rule.slot==='interactive_instruction')return 'Интерактивный элемент';
    if(rule.slot==='poster')return 'Информационный плакат';
    if(rule.slot.startsWith('profile_photo_'))
      return 'Дополнительные фотографии';
    return 'Другие материалы';
  };

  const groups=Object.entries(policy.files.filter(
    rule=>rule.slot!=='video_profile'
  ).reduce((result,rule)=>{
    const group=groupFor(rule);
    (result[group]??=[]).push(rule);
    return result;
  },{}));

  groups.splice(Math.min(1,groups.length),0,['Медиавизитка',[]]);

  const jump=target=>openPackageTarget(packageRoot.current,target);
  const renderReasons=()=>ready?.reasons?.length>0&&<ul className="space-y-2 text-sm text-slate-700">
    {ready.reasons.map(reason=>{
      const target=packageReasonTarget(reason,ready.missing,policy.files);
      const missingFiles=reason==='Загрузите обязательные материалы.'&&Array.isArray(ready.missing)
        ? policy.files.filter(rule=>rule.required&&ready.missing.includes(rule.slot)&&rule.slot!=='video_profile'):[];
      return <li key={reason} className="flex items-start gap-2">
        <span aria-hidden="true" className="text-slate-400">•</span>
        <div className="min-w-0 flex-1">
          {target?<button type="button" className="text-left font-medium text-blue-700 underline decoration-blue-200 underline-offset-2 hover:decoration-blue-700 focus-visible:outline-blue-500" onClick={()=>jump(target)}>{reason}</button>:reason}
          {missingFiles.length>0&&<div className="mt-1 flex flex-wrap gap-1.5">
            {missingFiles.map(rule=><button type="button" key={rule.slot}
              className="rounded-lg border border-blue-100 px-2 py-1 text-xs text-blue-700 hover:bg-blue-50 focus-visible:outline-blue-500"
              onClick={()=>jump({slot:rule.slot})}>{titles[rule.position]??rule.position}</button>)}
          </div>}
        </div>
      </li>;
    })}
  </ul>;

  const videoDirty=scopedDirty('video');

  function externalLink(value){
    try{
      const url=new URL(value);
      if(!['http:','https:'].includes(url.protocol)||
         url.username||url.password)return null;
      return url.href;
    }catch{
      return null;
    }
  }

  return <section ref={packageRoot} className="space-y-4 [overflow-anchor:none]" data-testid="participant-package">
    <div className={box}>
      <h2
        data-package-overview
        tabIndex={-1}
        className="scroll-mt-28 text-xl font-bold">
        Конкурсные материалы
      </h2>
      {editable?<div className="space-y-4">
        <MaterialProgress application={application} ready={ready}/>
        {!packageMaterialProgress(application,ready)&&<p className="text-sm text-slate-500">Уточняем готовность материалов…</p>}
        {renderReasons()}
      </div>:<p>{participantPackageSummary(application,ready)}</p>}
      {dirty&&<p role="status" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
        Есть несохранённые сведения или ссылки. Сохраните изменения перед загрузкой следующего файла.
      </p>}

      {(error||Object.values(saveErrors).some(Boolean)||pending||!ready)&&
        <button className={button} disabled={busy}
          onClick={()=>act(()=>refresh(controller.current.signal))}>
          Проверить состояние
        </button>}
      {error&&<p role="alert" className="text-red-700">{error}</p>}

      {pending&&<p role="status" className="rounded-xl bg-blue-50 p-3">Выполняется автоматическая обработка файла. Следующий документ можно будет загрузить после её завершения.</p>}
      {pending&&<p className="text-sm text-slate-600">
        Повторная загрузка не требуется.
      </p>}
    </div>
    <details
      data-package-step="profile"
      data-package-incomplete={String(!profileComplete)}
      className={profileComplete
      ? 'group rounded-2xl border border-green-200 bg-green-50 open:bg-white p-5 space-y-4'
      : 'group '+box}>
      <summary className="flex scroll-mt-28 cursor-pointer list-none items-center gap-3 focus-visible:rounded-xl focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-500 [&::-webkit-details-marker]:hidden">
        <span className={profileComplete
          ? 'shrink-0 rounded-xl bg-green-100 p-3 text-green-700'
          : 'shrink-0 rounded-xl bg-blue-50 p-3 text-blue-600'}>
          {profileComplete
            ? <Check size={23}/>
            : <UserRound size={23}/>}
        </span>
        <span className="min-w-0 flex-1">
          <span className={profileComplete
            ? 'block font-bold text-green-800'
            : 'block font-bold text-slate-900'}>{titles.participant_profile}</span>
          <span className={profileComplete
            ? 'mt-1 block text-sm font-medium text-green-700'
            : 'mt-1 block text-sm text-slate-500'}>
            {profileStatus}
          </span>
        </span>
        <ChevronDown size={20} className="shrink-0 text-slate-400 transition-transform group-open:rotate-180"/>
      </summary>
      <p className="text-sm text-slate-600">{editable?'Регистрационные сведения уже внесены в карту. Дополните их информацией об образовании, профессиональной деятельности и опыте работы.':'После подачи конкурсной заявки сведения доступны только для просмотра.'}</p>
      {editable&&<div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4" data-profile-requirement>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-semibold text-slate-900">Обязательное условие карты</span>
          <span className={profileComplete?'inline-flex items-center gap-1 text-sm font-semibold text-green-700':'text-sm font-semibold text-amber-800'}>
            {profileComplete?<><Check size={16}/> Выполнено</>:profileDirty?'Сохраните изменения':'Требуется заполнить'}
          </span>
        </div>
        <p className="text-sm text-slate-700">Заполните и сохраните хотя бы один из шести разделов на выбор. Каждый раздел по отдельности необязателен.</p>
        <p className="text-xs text-slate-600">Сохранено разделов: {profileSavedCount}. Остальные можно дополнить при наличии сведений.</p>
        {profileDirty&&<p className="text-xs text-amber-700">Изменения карты ещё не сохранены.</p>}
        {renderSave('profile')}
      </div>}

      <div className="space-y-4">
        {profileKeys.map(name=>{
          const field=profileFields[name]??{
            icon:FileText,
            hint:'',
            placeholder:''
          };

          const FieldIcon=field.icon;
          const value=details.sections[name]??'';
          const filled=Boolean(value.trim());
          const fieldStatus=profileFieldStatus(value,baseline?.sections?.[name]);
          const registered=registrationRows(name);
          const title=labels[name]??name;
          const additionalTitle=supplementaryLabels[name];
          const id='package-profile-'+name;

          return <div key={name}
            className="space-y-3 rounded-xl border border-slate-200 p-3 sm:p-4">

            <div className="flex items-center gap-3">
              <span className="rounded-lg bg-blue-50 p-2 text-blue-600">
                <FieldIcon size={20}/>
              </span>

              <label htmlFor={editable?id:undefined}
                className="min-w-0 flex-1 text-sm font-bold text-slate-900">
                {title}
              </label>

              <span className={'flex shrink-0 items-center gap-1 text-xs font-medium '+(fieldStatus==='saved'?'text-green-700':fieldStatus==='dirty'?'text-amber-700':'text-slate-500')}>
                {fieldStatus==='saved'&&<Check size={16}/>}
                {fieldStatus==='saved'?'Сохранено':fieldStatus==='dirty'?'Не сохранено':'Необязательно'}
              </span>
            </div>

            {editable&&field.hint&&
              <p id={id+'-hint'}
                className="text-sm leading-relaxed text-slate-600">
                {field.hint}
              </p>}

            {registered.length>0&&
              <div className="space-y-2">
                <div className={'flex items-center gap-2 text-xs font-medium '+(registered.every(row=>row.present)?'text-green-700':'text-slate-500')}>
                  {registered.every(row=>row.present)?<><Check size={15}/> Заполнено из регистрационной анкеты</>:<>Данные из регистрационной анкеты</>}
                </div>

                {!registrationData?
                  <p role="status" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
                    Регистрационные сведения недоступны.
                    Для уточнения обратитесь в оргкомитет.
                  </p>
                  :<dl className="grid gap-x-4 gap-y-2 rounded-lg bg-slate-50 px-3 py-2 sm:grid-cols-2">
                    {registered.map(row=>
                      <div key={row.key}
                        className={'min-w-0 '+
                          (row.key==='full_name'||row.key==='organization_name'
                            ?'sm:col-span-2':'')}>
                        <dt className="text-xs text-slate-500">
                          {row.label}
                        </dt>
                        <dd className="mt-0.5 whitespace-pre-wrap break-words text-sm font-medium text-slate-900">
                          {row.value}
                        </dd>
                      </div>
                    )}
                  </dl>}

                {additionalTitle&&
                  <p className="pt-1 text-sm font-semibold text-slate-800">
                    {additionalTitle}
                  </p>}
              </div>}

            {editable?
              <textarea
                id={id}
                aria-label={additionalTitle??title}
                aria-describedby={field.hint?id+'-hint':undefined}
                className={input+' scroll-mt-28 min-h-24 resize-y bg-white focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50'}
                rows={3}
                maxLength={4000}
                placeholder={field.placeholder}
                disabled={busy||pending}
                value={value}
                onChange={e=>{
                  const next=e.target.value;
                  setDetails(old=>({
                    ...old,
                    sections:{...old.sections,[name]:next}
                  }));
                }}
              />
              :<div className="whitespace-pre-wrap break-words text-sm text-slate-700">
                {filled?value:'Не указано'}
              </div>}

            {editable&&<div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs text-slate-500">Заполняется при наличии сведений</span>
              <button type="button" data-profile-field-action={name} className={fieldStatus==='dirty'?primaryButton:button}
                disabled={busy||pending}
                onClick={()=>{
                  const navigation=profileNavigation(name);
                  if(fieldStatus==='dirty')saveDetails('profile',navigation);
                  else setSaveNavigation(navigation);
                }}>{fieldStatus==='dirty'?'Сохранить и продолжить':filled?'Далее':'Пропустить'}</button>
            </div>}
            {editable&&value.length>=3600&&
              <p className="text-right text-xs text-slate-500">
                {value.length} / 4000
              </p>}
          </div>;
        })}
      </div>

      {editable&&<p className="text-xs leading-relaxed text-slate-500">
        Регистрационные сведения нельзя изменить в конкурсной заявке. Для их исправления обратитесь в оргкомитет. Сохранение карты не изменяет ссылки на конкурсные материалы.
      </p>}



      {editable&&<div className="space-y-3 rounded-xl border border-slate-200 p-4 scroll-mt-28" data-profile-actions tabIndex={-1}>
        {renderSave('profile')}
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" data-profile-complete-action className={primaryButton}
            disabled={busy||pending||!profileComplete}
            onClick={()=>setSaveNavigation({from:'profile'})}>
            Завершить заполнение карты
          </button>
          {profileComplete?<span className="text-sm text-green-700">Обязательное условие выполнено. Остальные разделы можно оставить пустыми.</span>:
            <span className="text-sm text-slate-600">Сохраните хотя бы один раздел, чтобы завершить карту.</span>}
        </div>
      </div>}
    </details>
    {groups.map(([group,rules])=>{
      const GroupIcon=groupIcons[group]??FolderOpen;
      const acceptedCount=rules.filter(rule=>ready?.materials?.some(m=>m.slot===rule.slot)).length;
      const requiredRules=rules.filter(rule=>rule.required);

      const missingRequired=requiredRules.some(rule=>
        !Array.isArray(ready?.missing) ||
        ready.missing.includes(rule.slot) ||
        operations.some(o=>
          o.slot===rule.slot&&pendingStates.has(o.state)
        )
      );

      const incomplete=group==='Медиавизитка'
        ? !ready?.video_profile_ready
        : group==='Интерактивный элемент'
          ? missingRequired ||
            !String(ready?.details?.value?.exercise_url??'').trim()
          : missingRequired;

      const optional=group!=='Медиавизитка'&&
        requiredRules.length===0;

      const exerciseDirty=group==='Интерактивный элемент'&&scopedDirty('exercise');

      const groupTransferring=rules.some(
        rule=>transfer?.slot===rule.slot
      );

      const groupProcessing=rules.some(rule=>
        operations.some(o=>
          o.slot===rule.slot&&pendingStates.has(o.state)
        )
      );

      const groupIncomplete=incomplete||
        groupTransferring||groupProcessing||
        (group==='Медиавизитка'&&videoDirty)||
        exerciseDirty;

      const optionalComplete=optional&&rules.length>0&&acceptedCount===rules.length;
      const groupComplete=(!optional||optionalComplete)&&!groupIncomplete&&
        ready?.application_version===application.version;

      return <details
        key={group}
        data-package-step={group}
        data-package-optional={String(optional)}
        data-package-incomplete={String(!optional&&!groupComplete)}
        className={groupComplete
          ?'group rounded-2xl border border-green-200 bg-green-50 open:bg-white p-5 space-y-4'
          :'group '+box}>
      <summary className="flex scroll-mt-28 cursor-pointer list-none items-center gap-3 focus-visible:rounded-xl focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-500 [&::-webkit-details-marker]:hidden">
        <span className={groupComplete
          ?'shrink-0 rounded-xl bg-green-100 p-3 text-green-700'
          :'shrink-0 rounded-xl bg-blue-50 p-3 text-blue-600'}>
          {groupComplete?<Check size={23}/>:<GroupIcon size={23}/>}
        </span>
        <span className="min-w-0 flex-1">
          <span className={groupComplete
            ?'block font-bold text-green-800'
            :'block font-bold text-slate-900'}>{group}</span>
          <span className={groupComplete
            ?'mt-1 block text-sm font-medium text-green-700'
            :'mt-1 block text-sm text-slate-500'}>
            {groupComplete
              ? group==='Медиавизитка'
                ? 'Ссылка сохранена'
                : group==='Интерактивный элемент'
                  ? 'Инструкция и ссылка сохранены'
                  : 'Загружено · '+acceptedCount+' из '+rules.length
              : groupTransferring
                ? 'Загрузка…'
                : groupProcessing
                  ? 'Обработка…'
                  : exerciseDirty
                    ? 'Изменения не сохранены'
                  : group==='Медиавизитка'
              ? videoDirty
                ? 'Изменения не сохранены'
                : ready?.video_profile_ready
                  ? 'Ссылка сохранена'
                  : 'Не заполнена'
              : rules.every(rule=>!rule.required)
                ? 'Необязательно · '+acceptedCount+' из '+rules.length
                : acceptedCount+' из '+rules.length}
          </span>
        </span>
        <ChevronDown size={20} className="shrink-0 text-slate-400 transition-transform group-open:rotate-180"/>
      </summary>
      {rules.map(rule=>{
      const material=materials.find(m=>m.slot_key==='package_v1_'+rule.slot);
      const current=ready?.materials?.find(m=>m.slot===rule.slot);

      const transferring=transfer?.slot===rule.slot;

      const slotOperations=operations.filter(o=>
        o.slot===rule.slot&&pendingStates.has(o.state)
      );

      const processing=slotOperations.length>0;
      const failureMessages=[...new Set(operations.filter(o=>o.slot===rule.slot&&o.state==='error'&&
        !operations.some(done=>done.slot===rule.slot&&done.state==='published'&&
          Number(done.expected_version)>=Number(o.expected_version)))
        .map(o=>o.code==='material.scan_timeout'
          ?'Антивирусная проверка не успела завершиться. Загрузите документ снова.'
          :o.code==='material.pdf_structure_warning'
            ?'Система отклонила PDF из-за предупреждений о структуре файла. Загрузите другой PDF.'
            :'Не удалось обработать файл. Проверьте документ и повторите загрузку.'))];

      const knownProgress=transferring&&
        Number(progress?.total)>0&&
        Number.isFinite(Number(progress?.loaded));

      const uploadPercent=knownProgress
        ? Math.min(100,Math.max(0,
            Math.round(100*progress.loaded/progress.total)
          ))
        : null;
      return <article key={rule.slot} tabIndex={-1} className={box+' scroll-mt-28 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-500'} data-testid={'material-slot-'+rule.slot}>
        <h3 className="font-bold">{titles[rule.position]??rule.position}{rule.slot.startsWith('profile_photo_')?' · фото '+rule.slot.split('_').pop():''}</h3>
        <p className="text-sm text-slate-600">{rule.required?'Обязательно':'Необязательно'} · {rule.formats.map(x=>x.extension).join(', ')} · до {Math.round(rule.max_bytes/1024/1024)} МБ</p>
        {rule.description&&<p>{rule.description}</p>}
        {material?<div className="flex min-w-0 items-center gap-3 rounded-xl bg-green-50 p-3">
          <span className="rounded-lg bg-white p-2 text-slate-500">
            <FileText size={23}/>
          </span>
          <div className="min-w-0 flex-1">
            <p className="break-all text-sm font-semibold">{material.original_filename}</p>
            <p className="text-xs text-slate-500">{[displayMaterialSize(material.size_bytes),displayMaterialDate(current?.uploaded_at)].filter(Boolean).join(' · ')}</p>
            <p className="mt-1 flex items-center gap-1 text-sm text-green-700">
              <Check size={16}/> Загружено
            </p>
          </div>
        </div>:!transferring&&!processing
          ?<p className="text-sm text-amber-800">Ожидает загрузки</p>
          :null}

        {transferring&&
          <div role="status" aria-live="polite"
            className="space-y-3 rounded-xl border border-blue-100 bg-blue-50 p-4">

            <div className="flex items-start gap-3">
              <Upload size={23} className="shrink-0 text-blue-600"/>

              <div className="min-w-0 flex-1">
                <p className="break-all text-sm font-semibold text-slate-900">
                  {transfer.filename}
                </p>
                <p className="mt-1 text-sm font-medium text-blue-800">
                  {uploadPercent===100
                    ? 'Завершение передачи…'
                    : 'Загрузка документа…'}
                </p>
              </div>

              {uploadPercent!==null&&
                <span className="text-sm font-bold text-blue-700">
                  {uploadPercent}%
                </span>}
            </div>

            {uploadPercent!==null?
              <div role="progressbar"
                aria-label="Передача файла"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={uploadPercent}
                className="h-2 overflow-hidden rounded-full bg-blue-100">
                <div className="h-full rounded-full bg-blue-600 transition-all"
                  style={{width:uploadPercent+'%'}}/>
              </div>
              :<progress aria-label="Передача файла"
                className="h-2 w-full accent-blue-600"/>}

            {material&&<p className="text-xs text-slate-600">
              Предыдущий файл сохранён.
            </p>}
          </div>}

        {!transferring&&slotOperations.map(o=>{
          const attention=o.state==='review_required';
          const paused=o.state==='accepted'&&o.code==='material.intake_paused';

          return <div key={o.operation_id}
            role="status"
            aria-live="polite"
            className={attention||paused
              ?'space-y-3 rounded-xl border border-amber-100 bg-amber-50 p-4'
              :'space-y-3 rounded-xl border border-blue-100 bg-blue-50 p-4'}>

            <div className="flex items-start gap-3">

              {attention||paused?
                <FileText size={23} className="shrink-0 text-amber-600"/>
                :<span aria-hidden="true"
                  className="mt-1 h-5 w-5 shrink-0 rounded-full border-2 border-blue-200 border-t-blue-600 motion-safe:animate-spin"/>}

              <div className="min-w-0 flex-1">
                <p className="break-all text-sm font-semibold text-slate-900">
                  {o.filename}
                </p>
                <p className={'mt-1 text-sm font-medium '+
                  (attention||paused?'text-amber-800':'text-blue-800')}>
                  {paused
                    ?'Приём заявок приостановлен'
                    :attention
                    ?'Требуется дополнительная проверка'
                    :o.state==='accepted'
                      ?'Файл получен. Подготовка к обработке…'
                      :'Обработка документа…'}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">
                  {paused
                    ?'Файл сохранён. После открытия приёма система продолжит обработку, если заявка осталась неизменной. Повторно загружать файл не нужно.'
                    :attention
                    ?'Обработка пока не завершена. Повторно загружать файл не нужно.'
                    :'Система автоматически проверяет безопасность файла и сохраняет документ.'}
                </p>
              </div>
            </div>

            {!attention&&!paused&&
              <progress
                aria-label="Автоматическая обработка документа"
                className="h-2 w-full accent-blue-600"/>}

            {material&&<p className="text-xs text-slate-600">
              Предыдущий файл сохранён.
            </p>}

          </div>;
        })}

        {!transferring&&!processing&&
          failureMessages.length>0&&
          <div role="alert" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
            {failureMessages.join(' ')}
            {material&&<p className="mt-1">Ранее загруженный документ сохранён.</p>}
          </div>}

        <div className="flex flex-wrap items-center gap-2">

          

          {material&&(policy.download_only!==true&&current?.version_id===material.current_version_id&&Number.isInteger(current.page_count)&&current.page_count>0?
            <PackageFileActions key={material.current_version_id} disabled={busy}
              file={{version_id:material.current_version_id,page_count:current.page_count}}/>:
            <button type="button" className={primaryButton} disabled={busy}
              onClick={()=>act(()=>nativePackageDownload(material.current_version_id))}>
              <span className="inline-flex items-center gap-2"><Download size={16}/> Скачать</span>
            </button>)}

          {editable&&
            <label className="relative inline-flex">
              <input
                type="file"
                className="peer sr-only"
                aria-label={(material?'Заменить ':'Загрузить ')+(titles[rule.position]??'файл')}
                accept={rule.formats.map(x=>x.extension).join(',')}
                disabled={busy||pending||dirty}
                onChange={e=>{
                  const file=e.target.files?.[0];
                  e.target.value='';
                  upload(file,rule);
                }}
              />
              <span className={(material?quietButton:primaryButton)+
                ' cursor-pointer peer-focus-visible:ring-2 peer-focus-visible:ring-blue-500 peer-disabled:cursor-not-allowed peer-disabled:opacity-40'}>
                {material?<RefreshCw size={16}/>:<Upload size={16}/>}
                {material?'Заменить':'Загрузить файл'}
              </span>
            </label>}
        </div>

        {material&&rule.slot==='video_profile'&&
          <p className="text-xs text-slate-500">Видеозапись можно скачать.</p>}
      </article>;
      })}
      {group==='Медиавизитка'&&(editable?
        <div className="space-y-3 rounded-xl bg-slate-50 p-4">
          <p className="text-sm leading-relaxed text-slate-700">
            Разместите медиавизитку на видеохостинге,
            сайте организации или в облачном хранилище.
            Укажите хотя бы одну ссылку для просмотра.
          </p>
          {Object.keys(details.links).map(name=>
            <div key={name} className="space-y-2">
              <label className="block text-sm font-semibold">
                {labels[name]??name}
                <input
                  aria-label={labels[name]??name}
                  type="url"
                  placeholder="https://..."
                  className={input}
                  maxLength={2000}
                  disabled={!editable||busy||pending}
                  value={details.links[name]}
                  onChange={e=>setDetails(old=>({
                    ...old,
                    links:{...old.links,[name]:e.target.value}
                  }))}
                />
              </label>

              {ready?.video_profile_links?.[name]===details.links[name]&&
                externalLink(ready?.video_profile_links?.[name])&&
                <a href={externalLink(ready.video_profile_links[name])}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-2 text-sm font-semibold text-blue-700 hover:underline">
                  <Eye size={16}/> Открыть ссылку
                </a>}
            </div>
          )}

          <p className="text-sm text-slate-500">
            Убедитесь, что видеозапись доступна экспертам
            без запроса разрешения.
          </p>

          {renderSave('video')}
        </div>:<div className="space-y-2 rounded-xl bg-slate-50 p-4">
          {submittedVideoRows.map(({key,href,label})=><a key={key} href={href} target="_blank" rel="noopener noreferrer" className="flex items-center gap-2 text-sm font-semibold text-blue-700 underline"><Eye size={16}/> {label} ↗</a>)}
          {!submittedVideoRows.length&&<p className="text-sm text-slate-500">{submittedValue?'Ссылка не указана.':'Ссылка в поданном комплекте недоступна.'}</p>}
        </div>)}
      {group==='Интерактивный элемент'&&(editable?
        <div className="space-y-3 rounded-xl bg-slate-50 p-4">
      <label className="block text-sm font-semibold">Ссылка на интерактивный элемент <span className="text-xs font-normal text-slate-600">· обязательно</span><input id="package-interactive-url" aria-label="Ссылка на интерактивный элемент" type="url" maxLength={2000} className={input} disabled={!editable||busy||pending} value={details.exercise_url} onChange={e=>setDetails({...details,exercise_url:e.target.value})}/></label>
          {renderSave('exercise')}
        </div>:<div className="rounded-xl bg-slate-50 p-4">
          {submittedExerciseHref?<a href={submittedExerciseHref} target="_blank" rel="noopener noreferrer" className="flex items-center gap-2 text-sm font-semibold text-blue-700 underline"><Eye size={16}/> Открыть интерактивный элемент ↗</a>:<p className="text-sm text-slate-500">{submittedValue?'Ссылка не указана.':'Ссылка в поданном комплекте недоступна.'}</p>}
        </div>)}
    </details>;
    })}
    {editable&&<div className={box}>
      <h3 className="font-bold">Готовность к подаче заявки</h3>
      {ready?.ready===true&&currentReadiness&&!dirty&&!busy&&!pending&&canReview?
        <p role="status" className="flex items-center gap-2 rounded-xl bg-green-50 p-3 text-sm font-semibold text-green-800"><Check size={18}/> Комплект готов к проверке и отправке</p>:
        <p role="status" className="text-sm text-slate-600">
          {dirty?'Сохраните изменения перед отправкой.':pending?'Дождитесь обработки документов.':ready?.ready===true&&!canReview?'Проверьте остальные условия подачи заявки.':'Выполните оставшиеся требования.'}
        </p>}
      {ready?.reasons?.length>0&&<button type="button" className={button} onClick={()=>{
        const target=packageRoot.current?.querySelector('[data-package-overview]');
        target?.focus({preventScroll:true});target?.scrollIntoView({block:'start',behavior:'auto'});
      }}>К списку недостающих материалов</button>}
      <button type="button"
        data-package-review
        className={primaryButton+' scroll-mt-28'}
        disabled={!canReview||dirty||busy||pending||
          ready?.ready!==true||
          ready.application_version!==application.version}
        onClick={()=>onReview?.()}>
        Проверить и отправить
      </button>
    </div>}


  </section>;
}
