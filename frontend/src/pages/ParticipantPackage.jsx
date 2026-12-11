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
const labels={general:'Общие сведения',employment:'Место работы',education:'Образование',social_activity:'Общественная деятельность',publication:'Публикации',contacts:'Контакты',video_organization_url:'Ссылка на медиавизитку',video_vk_url:'Дополнительная ссылка (необязательно)'};
const pendingStates=new Set(['accepted','processing','awaiting_confirmation','review_required']);
const messages={accepted:'Файл принят',processing:'Обработка',awaiting_confirmation:'Ожидание подтверждения',published:'Опубликовано',error:'Ошибка обработки',review_required:'Требуется проверка'};
function errorText(error){
  if(error?.status===409)return 'Данные изменились или пакет ещё не готов. Обновите состояние и повторите действие.';
  if(error?.status===413)return 'Размер файла превышает допустимый предел.';
  if(error?.status===401)return 'Войдите в кабинет повторно.';
  return 'Не удалось выполнить действие. Обновите состояние. При необходимости повторите отправку того же файла.';
}

export function PackageSubmission({ready,application,onChanged}){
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
    <h2 className="text-xl font-bold">Подача конкурсной заявки</h2>
    <p>Обязательных файлов загружено: {ready.accepted_required_count ?? 0} из {ready.required_count ?? 0}.</p>
    {application.status==='draft' ? <>
      <ul className="list-disc pl-5 text-sm text-slate-700">{ready.reasons.map(reason=><li key={reason}>{reason}</li>)}</ul>
      <button className={primaryButton} disabled={!ready.ready || busy || ready.application_version!==application.version} onClick={submit}>Подать конкурсную заявку</button>
      <p className="text-sm text-slate-500">После отправки изменить конкурсные материалы и сведения будет нельзя.</p>
    </> : <>
      <p role="status" className="font-semibold text-green-800">Конкурсная заявка отправлена.</p>
      <h3 className="font-semibold">Состав поданного пакета</h3>
      <ul>{ready.submitted_package?.materials?.map(m=><li key={m.id}>{m.filename}</li>)}</ul>
      {ready.submitted_package?.details?.value && <details><summary>Поданная информационная карта</summary>{Object.entries(ready.submitted_package.details.value.sections).map(([name,value])=><p key={name}><b>{labels[name]??name}</b>: {value}</p>)}</details>}
      <p className="text-sm text-slate-500">Доступны просмотр и скачивание поданных материалов.</p>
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
      JSON.stringify(detailsRef.current)!==savedRef.current;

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
  const dirty=details!==null && JSON.stringify(details)!==saved;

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

  const saveDetails=(profilePanel=null)=>act(async()=>{const a=await api.application();const fresh=await api.packageReadiness({
          signal:controller.current.signal
        });

        const serverValue=fresh.details?.value??{
          sections:Object.fromEntries(
            policy.profile.sections.filter(x=>x!=='photos').map(x=>[x,''])
          ),
          links:Object.fromEntries(
            policy.profile.video_link_fields.map(x=>[x,''])
          ),
          exercise_url:''
        };

        const stable=value=>JSON.stringify(
          value,
          function(key,item){
            if(item && typeof item==='object' && !Array.isArray(item)){
              return Object.fromEntries(
                Object.keys(item).sort().map(k=>[k,item[k]])
              );
            }
            return item;
          }
        );

        if(fresh.application_version!==a.version ||
           stable(serverValue)!==stable(JSON.parse(savedRef.current))){
          throw Object.assign(new Error('Package changed'),{status:409});
        }

        await api.savePackageDetails({
          expected_version:a.version,value:details
        });

        const refreshed=await refresh(
          controller.current.signal,true
        );

        if(refreshed===true &&
           alive.current &&
           profilePanel?.isConnected){
          setSaveNavigation({
            from:profilePanel.dataset.packageStep
          });
        }
  });

  const renderSave=(section='all')=>editable&&<div className="flex flex-wrap items-center gap-3">
    <button type="button" className={dirty?primaryButton:button}
      disabled={busy||pending||!dirty}
      onClick={e=>saveDetails(
        e.currentTarget.closest('details[data-package-step]')
      )}>
      {section==='profile'?'Сохранить информационную карту':'Сохранить изменения'}
    </button>
    {dirty?<span className="text-sm text-amber-700">Есть несохранённые изменения</span>
      :(section==='profile'?profileSavedCount>0:Boolean(ready?.details?.value))&&<span className="inline-flex items-center gap-1 text-sm text-green-700">
        <Check size={16}/> Сохранено
      </span>}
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

  const profileFilledCount=profileKeys.filter(
    key=>String(details.sections[key]??'').trim()
  ).length;

  const profileSavedCount=profileKeys.filter(
    key=>String(savedProfile[key]??'').trim()
  ).length;

  const profileDirty=profileKeys.some(
    key=>details.sections[key]!==String(savedProfile[key]??'')
  );

  const profileComplete=
    !profileDirty &&
    profileKeys.length>0 &&
    profileSavedCount===profileKeys.length;

  const profileStatus=profileComplete
    ? 'Заполнена · '+profileSavedCount+' из '+profileKeys.length
    : profileDirty
    ? 'Изменения не сохранены'
    : profileSavedCount===0
      ? 'Не заполнена'
      : 'Дополнено разделов: '+profileSavedCount+' из '+profileKeys.length;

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

      return {label,key,value};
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

  const savedVideoLinks=ready?.details?.value?.links??{};
  const videoDirty=Object.keys(details.links).some(
    key=>details.links[key]!==(savedVideoLinks[key]??'')
  );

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
      <p>Обязательных файлов загружено: {ready?.accepted_required_count??0} из {ready?.required_count??0}.</p>
      <div role="progressbar"
        aria-label="Комплектность пакета"
        aria-valuemin={0}
        aria-valuemax={ready?.required_count||8}
        aria-valuenow={ready?.accepted_required_count??0}
        className="h-2.5 overflow-hidden rounded-full bg-slate-200">
        <div className="h-full rounded-full bg-green-600 transition-all"
          style={{width:Math.min(100,100*(ready?.accepted_required_count??0)/Math.max(1,ready?.required_count??8))+'%'}}/>
      </div>

      {ready?.reasons?.length>0&&
        <ul className="list-disc pl-5 text-sm text-slate-600">
          {ready.reasons.map(reason=><li key={reason}>{reason}</li>)}
        </ul>}

      {dirty&&<p role="status" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
        Информационная карта изменена. Сохраните сведения перед загрузкой следующего файла.
      </p>}

      {(error||pending||!ready)&&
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
      ? 'group rounded-2xl border border-green-200 bg-green-50 p-5 space-y-4'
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
      <p className="text-sm text-slate-600">Регистрационные сведения уже внесены в карту. Дополните их информацией об образовании, профессиональной деятельности и опыте работы.</p>
      <div className="space-y-3 rounded-xl bg-slate-50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-semibold text-slate-700">
            Заполнено дополнительных разделов
          </span>
          <span className="text-sm font-bold text-slate-900">
            {profileFilledCount} из {profileKeys.length}
          </span>
        </div>

        <div role="progressbar"
          aria-label="Заполненность информационной карты"
          aria-valuemin={0}
          aria-valuemax={profileKeys.length}
          aria-valuenow={profileFilledCount}
          className="h-2 overflow-hidden rounded-full bg-slate-200">
          <div className="h-full rounded-full bg-green-600"
            style={{width:100*profileFilledCount/Math.max(1,profileKeys.length)+'%'}}/>
        </div>

        {editable&&<p className="text-xs leading-relaxed text-slate-500">
          Дополнительные сведения можно изменять до подачи конкурсной заявки.
        </p>}
      </div>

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
          const registered=registrationRows(name);
          const title=labels[name]??name;
          const additionalTitle=supplementaryLabels[name];
          const id='package-profile-'+name;

          return <div key={name}
            className="space-y-3 rounded-xl border border-slate-200 p-4">

            <div className="flex items-center gap-3">
              <span className="rounded-lg bg-blue-50 p-2 text-blue-600">
                <FieldIcon size={20}/>
              </span>

              <label htmlFor={editable?id:undefined}
                className="min-w-0 flex-1 text-sm font-bold text-slate-900">
                {title}
              </label>

              {filled&&<Check size={18} className="text-green-600"
                aria-label="Сведения заполнены"/>}
            </div>

            {editable&&field.hint&&
              <p id={id+'-hint'}
                className="text-sm leading-relaxed text-slate-600">
                {field.hint}
              </p>}

            {registered.length>0&&
              <div className="space-y-3">

                <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                  <svg width="14" height="14" viewBox="0 0 24 24"
                    fill="none" stroke="currentColor" strokeWidth="2"
                    strokeLinecap="round" strokeLinejoin="round"
                    aria-hidden="true">
                    <rect x="3" y="11" width="18" height="11" rx="2"/>
                    <path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                  </svg>
                  Данные из регистрационной анкеты
                </div>

                {!registrationData?
                  <p role="status" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
                    Регистрационные сведения недоступны.
                    Для уточнения обратитесь в оргкомитет.
                  </p>
                  :<dl className="grid gap-3 sm:grid-cols-2">
                    {registered.map(row=>
                      <div key={row.key}
                        className={'min-w-0 rounded-xl bg-slate-50 p-3 '+
                          (row.key==='full_name'||row.key==='organization_name'
                            ?'sm:col-span-2':'')}>
                        <dt className="text-xs text-slate-500">
                          {row.label}
                        </dt>
                        <dd className="mt-1 whitespace-pre-wrap break-words text-sm font-semibold text-slate-900">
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
                className={input+' min-h-24 resize-y bg-white focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50'}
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

            {editable&&value.length>=3600&&
              <p className="text-right text-xs text-slate-500">
                {value.length} / 4000
              </p>}
          </div>;
        })}
      </div>

      {editable&&<p className="text-xs leading-relaxed text-slate-500">
        Регистрационные сведения нельзя изменить в конкурсной заявке. Для их исправления обратитесь в оргкомитет. При сохранении будут сохранены дополнительные сведения и ссылки.
      </p>}



      {renderSave('profile')}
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

      const exerciseDirty=group==='Интерактивный элемент'&&
        details.exercise_url!==
          (ready?.details?.value?.exercise_url??'');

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

      const groupComplete=!optional&&!groupIncomplete&&
        ready?.application_version===application.version;

      return <details
        key={group}
        data-package-step={group}
        data-package-optional={String(optional)}
        data-package-incomplete={String(!optional&&!groupComplete)}
        className={groupComplete
          ?'group rounded-2xl border border-green-200 bg-green-50 p-5 space-y-4'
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
                  : group==='Медиавизитка'
              ? videoDirty
                ? 'Изменения не сохранены'
                : ready?.video_profile_ready
                  ? 'Ссылка сохранена'
                  : 'Не заполнена'
              : rules.every(rule=>!rule.required)
                ? 'Необязательно'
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

      const knownProgress=transferring&&
        Number(progress?.total)>0&&
        Number.isFinite(Number(progress?.loaded));

      const uploadPercent=knownProgress
        ? Math.min(100,Math.max(0,
            Math.round(100*progress.loaded/progress.total)
          ))
        : null;
      return <article key={rule.slot} className={box} data-testid={'material-slot-'+rule.slot}>
        <h3 className="font-bold">{titles[rule.position]??rule.position}{rule.slot.startsWith('profile_photo_')?' · фото '+rule.slot.split('_').pop():''}</h3>
        <p className="text-sm text-slate-600">{rule.required?'Обязательно':'Необязательно'} · {rule.formats.map(x=>x.extension).join(', ')} · до {Math.round(rule.max_bytes/1024/1024)} МБ</p>
        {rule.description&&<p>{rule.description}</p>}
        {material?<div className="flex min-w-0 items-center gap-3 rounded-xl bg-green-50 p-3">
          <span className="rounded-lg bg-white p-2 text-slate-500">
            <FileText size={23}/>
          </span>
          <div className="min-w-0 flex-1">
            <p className="break-all text-sm font-semibold">{material.original_filename}</p>
            <p className="mt-1 flex items-center gap-1 text-sm text-green-700">
              <Check size={16}/> Загружено
            </p>
          </div>
        </div>:!transferring&&!processing
          ?<p className="text-sm text-slate-500">Не загружен</p>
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

          return <div key={o.operation_id}
            role="status"
            aria-live="polite"
            className={attention
              ?'space-y-3 rounded-xl border border-amber-100 bg-amber-50 p-4'
              :'space-y-3 rounded-xl border border-blue-100 bg-blue-50 p-4'}>

            <div className="flex items-start gap-3">

              {attention?
                <FileText size={23} className="shrink-0 text-amber-600"/>
                :<span aria-hidden="true"
                  className="mt-1 h-5 w-5 shrink-0 rounded-full border-2 border-blue-200 border-t-blue-600 motion-safe:animate-spin"/>}

              <div className="min-w-0 flex-1">
                <p className="break-all text-sm font-semibold text-slate-900">
                  {o.filename}
                </p>
                <p className={'mt-1 text-sm font-medium '+
                  (attention?'text-amber-800':'text-blue-800')}>
                  {attention
                    ?'Требуется дополнительная проверка'
                    :o.state==='accepted'
                      ?'Файл получен. Подготовка к обработке…'
                      :'Обработка документа…'}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-slate-600">
                  {attention
                    ?'Обработка пока не завершена. Повторно загружать файл не нужно.'
                    :'Система автоматически проверяет безопасность файла и сохраняет документ.'}
                </p>
              </div>
            </div>

            {!attention&&
              <progress
                aria-label="Автоматическая обработка документа"
                className="h-2 w-full accent-blue-600"/>}

            {material&&<p className="text-xs text-slate-600">
              Предыдущий файл сохранён.
            </p>}

          </div>;
        })}

        {!transferring&&!processing&&
          !operations.some(o=>o.slot===rule.slot&&pendingStates.has(o.state))&&
          operations.some(o=>o.slot===rule.slot&&o.state==='error'&&
            !operations.some(done=>done.slot===rule.slot&&done.state==='published'&&
              Number(done.expected_version)>=Number(o.expected_version)))&&
          <div role="alert" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
            Не удалось обработать файл. Проверьте документ и повторите загрузку.
            {material&&<p className="mt-1">Ранее загруженный документ сохранён.</p>}
          </div>}

        <div className="flex flex-wrap items-center gap-2">

          

          {material&&<button type="button" className={primaryButton} disabled={busy}
            onClick={()=>act(()=>nativePackageDownload(material.current_version_id))}>
            <span className="inline-flex items-center gap-2"><Download size={16}/> Скачать</span>
          </button>}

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
      {group==='Медиавизитка'&&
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

          {ready?.video_profile_ready&&!videoDirty&&
            <p className="flex items-center gap-2 text-sm text-green-700">
              <Check size={17}/> Ссылка сохранена
            </p>}
          {renderSave()}
        </div>}
      {group==='Интерактивный элемент'&&
        <div className="space-y-3 rounded-xl bg-slate-50 p-4">
      <label className="block text-sm font-semibold">Ссылка на интерактивный элемент<input aria-label="Ссылка на интерактивный элемент" type="url" className={input} disabled={!editable||busy||pending} value={details.exercise_url} onChange={e=>setDetails({...details,exercise_url:e.target.value})}/></label>
          {renderSave()}
        </div>}
    </details>;
    })}
    {editable&&<div className={box}>
      <h3 className="font-bold">Готовность к подаче заявки</h3>
      <p className="text-sm text-slate-700">
        Обязательных файлов загружено: {ready?.accepted_required_count??0} из {ready?.required_count??0}
      </p>
      {ready?.reasons?.length>0&&<ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
        {ready.reasons.map(reason=><li key={reason}>{reason}</li>)}
      </ul>}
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
