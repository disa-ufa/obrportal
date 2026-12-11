import { ParticipantPackage, PackageSubmission } from './ParticipantPackage';
import { registrationMembershipMessage } from "../utils/competitionRegistrationFlow";
import { CommitteeRegistrationRegistry } from "./CommitteeRegistrationRegistry";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { competitionWorkspaceApi as api } from '../api/client';
import { DistantTeacherPage } from './DistantTeacherPage';
import { competitionHero } from '../api/competitionHero.mjs';
import {
  UserRound,
  ShieldCheck,
  CalendarDays,
  ClipboardList,
  FolderOpen,
  FileCheck,
  Send,
  Trophy,
  LockKeyhole,
  Check,
  RefreshCw
} from 'lucide-react';
import { COMPETITION_STAGE_LABELS as STAGES, COMPETITION_STATE_LABELS as STATES, workspaceError } from '../api/competitionWorkspace.mjs';

const BTN = 'rounded-xl border border-blue-200 bg-white px-4 py-2 text-sm font-bold text-blue-700 hover:bg-blue-50 disabled:opacity-40';
const INPUT = 'mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-slate-900';
const BOX = 'rounded-2xl border border-slate-200 bg-white p-5 space-y-4';
const ROLE = { competition_participant: 'Участник', competition_expert: 'Эксперт', competition_committee: 'Оргкомитет' };

export function useCompetitionWorkspace() {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => { if (import.meta.env.VITE_COMPETITION_WORKSPACE_ENABLED !== 'true') return; let alive = true; api.capabilities().then(r => { if (alive) setEnabled(r.enabled === true); }).catch(() => { if (alive) setEnabled(false); }); return () => { alive = false; }; }, []);
  return enabled;
}

function Field({ label, ...props }) { return <label className="block text-sm font-semibold text-slate-700">{label}<input className={INPUT} {...props} /></label>; }
function Files({ materials, act }) {
  const [versions, setVersions] = useState({});
  return <div className="space-y-3">{materials.map(m => <div key={m.id} className="rounded-xl bg-slate-50 p-3">
    <div className="font-semibold">{m.original_filename} · версия {m.version_number} · {m.size_bytes} байт</div>
    <div className="mt-2 flex gap-2"><button className={BTN} onClick={() => act(() => api.downloadMaterial(m.current_version_id), 'Файл получен', false)}>Скачать материал</button>
      <button className={BTN} onClick={() => act(async () => setVersions(v => ({ ...v, [m.id]: true })), 'История показана', false)}>История версий</button></div>
    {versions[m.id] && <MaterialVersions id={m.id} act={act} />}
  </div>)}</div>;
}
function MaterialVersions({ id, act }) {
  const [versions, setVersions] = useState(null), [error, setError] = useState('');
  useEffect(() => { let live = true; api.versions(id).then(v => { if (live) setVersions(v); }).catch(e => { if (live) setError(workspaceError(e)); }); return () => { live = false; }; }, [id]);
  return <ul>{error && <li role="alert">{error}</li>}{!versions && !error && <li>Загрузка версий…</li>}{versions?.map(v => <li key={v.id} className="mt-2 flex items-center justify-between">Версия {v.version_number}: {v.original_filename}<button className={BTN} onClick={() => act(() => api.downloadMaterial(v.id), 'Файл получен', false)}>Скачать версию</button></li>)}</ul>;
}


function ParticipantHeader({ user, publicSnapshot }) {
  const hero = competitionHero(publicSnapshot, Date.now());

  return <div data-participant-header="true"
    className="mx-auto w-full max-w-4xl rounded-2xl border border-slate-200 bg-white px-4 py-4 sm:px-6">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
          <UserRound size={24}/>
        </div>
        <div className="min-w-0">
          <p className="text-xs font-semibold text-blue-700">
            Учитель дистанционного образования
          </p>
          <h1 className="text-xl font-black text-slate-900 sm:text-2xl">
            Личный кабинет участника
          </h1>
          <p className="mt-1 break-words text-sm text-slate-600">
            {user?.full_name}
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className={hero.open
          ? 'rounded-full bg-green-100 px-3 py-1 text-xs font-semibold text-green-800'
          : 'rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700'}>
          {hero.status}
        </span>
        
      </div>
    </div>
    <p className="mt-3 text-xs text-slate-500">
      {hero.timezone && (hero.timezone === 'Екатеринбург' ? 'Время Уфы (МСК+2). ' : 'Часовой пояс: ' + hero.timezone + '. ')}
      Демонстрационный режим конкурса.
    </p>
  </div>;
}

function isApplicationWindowOpen(configuration, now = Date.now()) {
  const start = Date.parse(configuration?.applications_open_at);
  const end = Date.parse(configuration?.applications_close_at);

  return configuration?.status === 'registration' &&
    Number.isFinite(start) &&
    Number.isFinite(end) &&
    start < end &&
    start <= now &&
    now < end;
}

function participantReadiness({
  packageReady = null,
  authorized,
  application,
  form,
  consent,
  materials,
  configuration,
  now = Date.now(),
}) {
  const fields = [
    'position',
    'organization_name',
    'municipality',
  ];

  const saved = Boolean(application) &&
    fields.every(name =>
      typeof application[name] === 'string' &&
      Boolean(application[name].trim())
    );

  const clean = saved && fields.every(
    name => form[name] === application[name]
  );

  const consentAccepted = consent?.accepted === true;

  const materialsPresent =
    packageReady?.ready === true &&
    packageReady.application_version === application?.version;

  const windowOpen = isApplicationWindowOpen(
    configuration, now
  );

  const admission = authorized === true;

  const canSubmit = admission &&
    application?.status === 'draft' &&
    saved &&
    clean &&
    consentAccepted &&
    materialsPresent &&
    windowOpen;

  return {
    admission,
    saved,
    clean,
    consentAccepted,
    materialsPresent,
    windowOpen,
    canSubmit,
  };
}

function ParticipantProgress({
  authorized,
  membership,
  application,
  consent,
  materials,
  result,
  ready,
  canSubmit,
}) {
  const hasApplication = ready && Boolean(application);

  const submitted = hasApplication && [
    'submitted',
    'under_review',
    'admitted',
    'rejected'
  ].includes(application.status);

  const steps = [
    {
      title: 'Допуск',
      done: authorized,
      available: true,
      detail: authorized
        ? 'Подтверждён'
        : membership?.state === 'pending'
          ? 'На рассмотрении'
          : 'Ожидает допуска',
    },
    {
      title: 'Анкета',
      done: hasApplication &&
        Boolean(
          application.position?.trim() &&
          application.organization_name?.trim() &&
          application.municipality?.trim()
        ),
      available: authorized && ready,
    },
    {
      title: 'Согласие',
      done: hasApplication && consent?.accepted === true,
      available: hasApplication,
    },
    {
      title: 'Материалы',
      done: hasApplication && materials.length > 0,
      available: hasApplication,
    },
    {
      title: 'Подача',
      done: submitted,
      available: hasApplication && canSubmit,
      detail: submitted
        ? 'Заявка отправлена'
        : canSubmit
          ? 'Готова к подаче'
          : 'Ожидает выполнения условий',
    },
    {
      title: 'Результат',
      done: ready && Boolean(result?.result),
      available: submitted,
    },
  ];

  return <section
    data-participant-progress="true"
    className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6"
  >
    <h2 className="text-xl font-bold text-slate-900">
      Ваш путь в конкурсе
    </h2>

    <ol className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {steps.map((step, index) =>
        <li key={step.title}
          className={`flex min-w-0 flex-col items-center gap-2 rounded-xl border p-3 text-center ${
            step.done
              ? 'border-green-100 bg-green-50'
              : step.available
                ? 'border-blue-200 bg-blue-50'
                : 'border-slate-100 bg-slate-50'
          }`}
        >
          <span className={`flex h-9 w-9 items-center justify-center rounded-full text-sm font-bold ${
            step.done
              ? 'bg-green-600 text-white'
              : step.available
                ? 'bg-blue-600 text-white'
                : 'bg-slate-200 text-slate-500'
          }`}>
            {step.done
              ? <Check size={18}/>
              : step.available
                ? index + 1
                : <LockKeyhole size={15}/>}
          </span>

          <span className="text-sm font-bold text-slate-800">
            {step.title}
          </span>

          <span className="text-xs text-slate-500">
            {step.detail ||
              (step.done
                ? 'Выполнено'
                : step.available
                  ? 'Доступно'
                  : 'Ожидает предыдущих этапов')}
          </span>
        </li>
      )}
    </ol>
  </section>;
}

function LockedParticipantSections() {
  const items = [
    [ClipboardList, 'Моя заявка', 'Заполнение конкурсной анкеты'],
    [FileCheck, 'Согласие', 'Подтверждение условий участия'],
    [FolderOpen, 'Конкурсные материалы', 'Загрузка конкурсных работ'],
    [Send, 'Подача заявки', 'Проверка и отправка заявки'],
    [Trophy, 'Мои результаты', 'Результаты и документы конкурса'],
  ];

  return <div
    data-participant-locked-sections="true"
    className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
  >
    {items.map(([Icon, title, description]) =>
      <section
        key={title}
        className="rounded-2xl border border-slate-200 bg-white p-5"
      >
        <div className="flex items-center justify-between">
          <span className="rounded-xl bg-slate-100 p-3 text-slate-500">
            <Icon size={24}/>
          </span>

          <LockKeyhole size={18} className="text-slate-400"/>
        </div>

        <h3 className="mt-4 font-bold text-slate-800">
          {title}
        </h3>

        <p className="mt-1 text-sm text-slate-500">
          {description}
        </p>

        <p className="mt-4 text-xs font-semibold text-slate-500">
          После получения допуска
        </p>
      </section>
    )}
  </div>;
}

const APPLICATION_FIELDS = [
  {
    name: 'position',
    label: 'Должность',
    placeholder: 'Например, учитель информатики',
    maxLength: 255,
  },
  {
    name: 'organization_name',
    label: 'Образовательная организация',
    placeholder: 'Полное наименование организации',
    maxLength: 512,
  },
  {
    name: 'municipality',
    label: 'Муниципалитет',
    placeholder: 'Например, городской округ город Уфа',
    maxLength: 255,
  },
];

function participantInitialForm(application, registrationForm) {
  const source = application ?? registrationForm ?? {};

  return Object.fromEntries(
    APPLICATION_FIELDS.map(field => [
      field.name,
      typeof source[field.name] === 'string'
        ? source[field.name]
        : '',
    ])
  );
}

function ParticipantApplication({
  user,
  application,
  form,
  setForm,
  act,
  busy,
  windowOpen,
  registrationForm,
}) {
  const editable =
    windowOpen && (!application || application.status === 'draft');

  const filled = APPLICATION_FIELDS.filter(
    field => Boolean(form[field.name]?.trim())
  ).length;

  const valid = filled === APPLICATION_FIELDS.length &&
    APPLICATION_FIELDS.every(field =>
      form[field.name].length <= field.maxLength
    );

  const initialValues = participantInitialForm(application, registrationForm);

  const dirty = APPLICATION_FIELDS.some(field =>
    form[field.name] !==
      initialValues[field.name]
  );

  const stateLabel = application
    ? STATES[application.status] ?? 'Статус уточняется'
    : 'Не создана';

  function saveDraft(event) {
    event.preventDefault();

    if (!editable || !valid || busy) return;

    const fields = Object.fromEntries(
      APPLICATION_FIELDS.map(field => [
        field.name,
        form[field.name].trim(),
      ])
    );

    act(
      () => api.draft({
        ...fields,
        ...(application
          ? { expected_version: application.version }
          : {}),
      }),
      'Черновик сохранён'
    );
  }

  return <section
    id="participant-application"
    data-participant-application="true"
    className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5 sm:p-6"
  >
    <div className="flex flex-wrap items-start gap-4">
      <div className="rounded-xl bg-blue-50 p-3 text-blue-600">
        <ClipboardList size={28}/>
      </div>

      <div className="min-w-0 flex-1">
        <p className="text-xs font-bold tracking-wide text-blue-700">
          КОНКУРСНАЯ АНКЕТА
        </p>

        <h2 className="mt-1 text-xl font-bold text-slate-900">
          Конкурсная заявка
        </h2>

        <p className="mt-1 text-sm text-slate-500">
          Анкета участника конкурса
        </p>
      </div>

      <span className={`rounded-full px-3 py-2 text-xs font-semibold ${
        application?.status === 'draft'
          ? 'bg-blue-100 text-blue-800'
          : 'bg-slate-100 text-slate-700'
      }`}>
        {stateLabel}
      </span>
    </div>

    <div
      data-participant-profile="true"
      className="space-y-4 rounded-xl border border-slate-100 bg-slate-50 p-4 sm:p-5"
    >
      <div className="flex items-center gap-3">
        <UserRound size={23} className="text-blue-600"/>

        <div className="flex-1">
          <h3 className="font-bold text-slate-900">
            Личные данные
          </h3>

          <p className="mt-1 text-xs text-slate-500">
            Сведения из вашего профиля ОбрПортала
          </p>
        </div>

        <LockKeyhole size={18} className="text-slate-400"/>
      </div>

      <dl className="grid gap-4 sm:grid-cols-2">
        <div>
          <dt className="text-xs font-medium text-slate-500">
            Фамилия, имя, отчество
          </dt>
          <dd className="mt-1 break-words text-sm font-semibold text-slate-900">
            {user?.full_name || 'Не указано в профиле'}
          </dd>
        </div>

        <div>
          <dt className="text-xs font-medium text-slate-500">
            Электронная почта
          </dt>
          <dd className="mt-1 break-all text-sm font-semibold text-slate-900">
            {user?.email || 'Не указана в профиле'}
          </dd>
        </div>
      </dl>
    </div>

    <form
      data-participant-draft-form="true"
      className="space-y-5"
      onSubmit={saveDraft}
    >
      <div>
        <h3 className="font-bold text-slate-900">
          Профессиональные сведения
        </h3>

        <p className="mt-1 text-sm text-slate-500">
          {editable
            ? (!application && registrationForm
                ? 'Сведения перенесены из регистрационной анкеты. Проверьте их и сохраните черновик. При необходимости данные можно уточнить.'
                : 'Заполните все обязательные поля, отмеченные звёздочкой.')
            : 'Заявка больше недоступна для редактирования.'}
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {APPLICATION_FIELDS.map(field =>
          <div
            key={field.name}
            className={field.name === 'organization_name'
              ? 'md:col-span-2'
              : ''}
          >
            <label className="block text-sm font-semibold text-slate-700">
              {field.label} *

              <input
                className={INPUT}
                name={field.name}
                value={form[field.name]}
                required
                disabled={!editable || busy}
                maxLength={field.maxLength}
                placeholder={field.placeholder}
                onChange={e => setForm(previous => ({
                  ...previous,
                  [field.name]: e.target.value,
                }))}
              />
            </label>
          </div>
        )}
      </div>

      {editable && <div className="space-y-2">
        <div className="flex items-center justify-between gap-2 text-sm">
          <span className="text-slate-600">
            Заполнено обязательных полей
          </span>

          <span className="font-bold text-slate-900">
            {filled} из 3
          </span>
        </div>

        <progress
          aria-label="Заполнение обязательных полей"
          value={filled}
          max={3}
          className="h-2 w-full accent-blue-600"
        />

        <p className="text-xs text-slate-500">
          Заполнение полей не заменяет проверку заявки сервером.
        </p>
      </div>}

      {editable && <div className="rounded-xl bg-blue-50 p-4 text-sm leading-6 text-slate-700">
        Сохранение черновика не означает окончательную подачу заявки.
        Вы сможете вернуться к заполнению позже.
      </div>}

      {editable && dirty &&
        <p role="status" className="text-sm font-medium text-amber-800">
          Есть несохранённые изменения. Сохраните черновик перед переходом к другим действиям.
        </p>
      }

      <div className="flex flex-wrap items-center gap-3">
        {editable && <button
          type="submit"
          disabled={!valid || busy}
          className="inline-flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-6 py-3 text-sm font-bold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Check size={18}/>
          {busy ? 'Выполняется операция…' : 'Сохранить черновик'}
        </button>}

        

        {application && editable && !dirty &&
          <span className="inline-flex items-center gap-1 text-sm font-medium text-green-700">
            <Check size={16}/> Изменения сохранены
          </span>
        }
      </div>
    </form>
  </section>;
}

function participantEventHistory(history, application) {
  const events = [];

  const labels = {
    pending: {
      title: 'Регистрационная анкета подана',
      description: 'Анкета передана на рассмотрение оргкомитету.',
      tone: 'neutral'
    },
    approved: {
      title: 'Регистрация одобрена',
      description: 'Вы получили предварительный допуск к конкурсу.',
      tone: 'success'
    },
    rejected: {
      title: 'Регистрация отклонена',
      description: 'Оргкомитет принял решение по вашей регистрации.',
      tone: 'danger'
    },
    revoked: {
      title: 'Допуск отозван',
      description: 'Дальнейшая подача конкурсной заявки недоступна.',
      tone: 'danger'
    }
  };

  function timestamp(value) {
    if (typeof value !== 'string' || !value.trim()) return null;

    const parsed = Date.parse(value);

    return Number.isFinite(parsed) ? parsed : null;
  }

  if (Array.isArray(history)) {
    history.forEach((entry, index) => {
      if (!entry || typeof entry !== 'object') return;

      const label = Object.hasOwn(labels, entry.new_state)
        ? labels[entry.new_state]
        : {
            title: 'Статус регистрации изменён',
            description: 'В истории регистрации сохранено событие.',
            tone: 'neutral'
          };

      events.push({
        key: 'membership-' + index,
        ...label,
        reason: typeof entry.reason === 'string'
          ? entry.reason
          : '',
        date: typeof entry.occurred_at === 'string'
          ? entry.occurred_at
          : null,
        time: timestamp(entry.occurred_at),
        order: index
      });
    });
  }

  if (
    application &&
    ['submitted', 'under_review', 'admitted', 'rejected']
      .includes(application.status) &&
    timestamp(application.submitted_at) !== null
  ) {
    events.push({
      key: 'application-submitted',
      title: 'Конкурсная заявка отправлена',
      description: 'Заявка была передана на рассмотрение.',
      tone: 'success',
      reason: '',
      date: application.submitted_at,
      time: timestamp(application.submitted_at),
      order: events.length
    });
  }

  return events.sort((a, b) => {
    if (a.time === null && b.time === null) {
      return b.order - a.order;
    }

    if (a.time === null) return 1;
    if (b.time === null) return -1;

    return b.time - a.time || b.order - a.order;
  });
}

function ParticipantEvent({ event, timezone }) {
  const tone = event.tone === 'success'
    ? 'text-green-700'
    : event.tone === 'danger'
      ? 'text-red-700'
      : 'text-blue-700';

  return <div className="flex items-start gap-3 rounded-xl border border-slate-100 bg-slate-50 p-4">
    <div className={'mt-1 shrink-0 ' + tone}>
      {event.tone === 'success'
        ? <Check size={20}/>
        : event.tone === 'danger'
          ? <ShieldCheck size={20}/>
          : <ClipboardList size={20}/>}
    </div>

    <div className="min-w-0 flex-1">
      <p className={'font-semibold ' + tone}>
        {event.title}
      </p>

      <p className="mt-1 text-sm leading-6 text-slate-600">
        {event.description}
      </p>

      <p className="mt-1 text-xs text-slate-500">
        {event.time !== null
          ? formatCompetitionDate(event.date, timezone)
          : 'Дата не указана'}
      </p>

      {event.reason && <div className="mt-3 rounded-lg bg-white p-3">
        <p className="text-xs font-semibold text-slate-500">
          {event.tone === 'danger' ? 'Причина решения' : 'Комментарий оргкомитета'}
        </p>
        <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-800">
          {event.reason}
        </p>
      </div>}
    </div>
  </div>;
}

function participantPreparationChecks(readiness) {
  const checks = [
    {
      key: 'admission',
      label: 'Предварительный допуск получен',
      complete: readiness.admission === true
    },
    {
      key: 'saved',
      label: 'Конкурсная анкета сохранена',
      complete: readiness.saved === true,
      pane: 'application',
      anchor: 'participant-application'
    },
    {
      key: 'clean',
      label: 'Все изменения сохранены',
      complete: readiness.clean === true,
      pane: 'application',
      anchor: 'participant-application'
    },
    {
      key: 'consent',
      label: 'Согласие для заявки подтверждено',
      complete: readiness.consentAccepted === true,
      pane: 'application',
      anchor: 'participant-consent'
    },
    {
      key: 'materials',
      label: 'Конкурсные материалы загружены',
      complete: readiness.materialsPresent === true,
      pane: 'materials',
      anchor: 'participant-materials'
    },
    {
      key: 'window',
      label: 'Приём заявок открыт',
      complete: readiness.windowOpen === true
    }

  ];

  if (!readiness.registrationLocked) return checks;

  return checks
    .filter(item => item.key !== 'clean')
    .map(item => item.key === 'saved'
      ? {
          ...item,
          label: 'Регистрационные сведения подтверждены',
          complete: readiness.saved === true &&
                    readiness.clean === true &&
                    readiness.registrationMatch === true,
          pane: 'application',
          anchor: 'participant-application'
        }
      : item);
}

function participantPreparationStep(application, readiness) {
  if (
    readiness.admission !== true ||
    readiness.windowOpen !== true
  ) return null;

  if (application && application.status !== 'draft') {
    return null;
  }

  if (readiness.registrationLocked &&
      (!readiness.saved ||
       !readiness.clean ||
       !readiness.registrationMatch)) {
    return null;
  }

  if (!application) {
    return {
      pane: 'application',
      anchor: 'participant-application',
      label: 'Подготовить заявку',
      description: 'Проверьте сведения и сохраните конкурсную анкету.'
    };
  }

  if (!readiness.saved || !readiness.clean) {
    return {
      pane: 'application',
      anchor: 'participant-application',
      label: 'Сохранить анкету',
      description: 'Проверьте и сохраните профессиональные сведения.'
    };
  }

  if (!readiness.consentAccepted) {
    return {
      pane: 'application',
      anchor: 'participant-consent',
      label: 'Подтвердить согласие',
      description: 'Ознакомьтесь с условиями для конкурсной заявки.'
    };
  }

  if (!readiness.materialsPresent) {
    return {
      pane: 'materials',
      anchor: 'participant-materials',
      label: 'Добавить материалы',
      description: 'Подготовьте и загрузите конкурсные материалы.'
    };
  }

  if (readiness.canSubmit === true) {
    return {
      pane: 'application',
      anchor: 'participant-submission',
      label: 'Проверить и отправить',
      description: 'Основные условия выполнены. Проверьте заявку перед отправкой.'
    };
  }

  return null;
}

function participantReadinessWithRegistration(options) {
  const {
    registrationForm,
    currentEmail,
    ...baseOptions
  } = options;

  const base = participantReadiness(baseOptions);
  const registrationLocked = registrationForm != null;

  if (!registrationLocked) {
    return {
      ...base,
      registrationLocked: false,
      registrationMatch: true
    };
  }

  const application = options.application;

  const fields = [
    'position',
    'organization_name',
    'municipality'
  ];

  const normalizeEmail = value =>
    typeof value === 'string'
      ? value.trim().toLowerCase()
      : '';

  const expectedEmail = normalizeEmail(registrationForm.email);

  const registrationMatch = Boolean(
    application &&
    fields.every(field =>
      typeof registrationForm[field] === 'string' &&
      Boolean(registrationForm[field].trim()) &&
      application[field] === registrationForm[field]
    ) &&
    expectedEmail &&
    normalizeEmail(currentEmail) === expectedEmail
  );

  return {
    ...base,
    registrationLocked,
    registrationMatch,
    clean: base.clean && registrationMatch,
    canSubmit: base.canSubmit && registrationMatch
  };
}

function participantDeadlineLabel(value, timezone) {
  const fallback = () =>
    'До ' + formatCompetitionDate(value, timezone);

  const instant = Date.parse(value);

  if (
    !Number.isFinite(instant) ||
    typeof timezone !== 'string' ||
    !timezone
  ) return fallback();

  try {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat('en-GB', {
        timeZone: timezone,
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hourCycle: 'h23'
      }).formatToParts(new Date(instant))
        .map(part => [part.type, part.value])
    );

    if (
      parts.hour === '00' &&
      parts.minute === '00' &&
      parts.second === '00' &&
      instant % 1000 === 0
    ) {
      const previousDate = new Intl.DateTimeFormat('ru-RU', {
        timeZone: timezone,
        day: 'numeric',
        month: 'long',
        year: 'numeric'
      }).format(new Date(instant - 1));

      return 'До ' + previousDate + ' включительно';
    }

    return fallback();

  } catch {
    return fallback();
  }
}

function participantUnifiedAction({
  authorized,
  membership,
  ready,
  loadError,
  application,
  result,
  readiness,
  registrationForm,
  consent,
  configuration,
  fileSelected = false,
  consentPending = false,
  now = Date.now()
}) {
  const view = (code, status, title, description,
                panel = null, label = null, stage = null) =>
    ({code, status, title, description, panel, label, stage});

  if (!authorized) {
    if (membership?.state === 'pending')
      return view(
        'pending', 'Анкета получена',
        'Ожидайте решения оргкомитета',
        'Сейчас от вас ничего не требуется. Повторно подавать анкету не нужно.',
        null, null, 0
      );

    if (membership?.state === 'rejected')
      return view(
        'registration-rejected', 'Регистрация отклонена',
        'Ознакомьтесь с решением оргкомитета',
        'Причина решения доступна в истории вашего участия.',
        'history', 'Посмотреть решение'
      );

    if (membership?.state === 'revoked')
      return view(
        'revoked', 'Допуск отозван',
        'Участие приостановлено',
        'Ваши сведения сохранены. Дальнейшие действия недоступны.',
        'history', 'Посмотреть решение'
      );

    if (!membership)
      return view(
        'registration', 'Регистрация не завершена',
        'Подайте регистрационную анкету',
        'Для участия в конкурсе необходимо зарегистрироваться.',
        'register', 'Перейти к регистрации', 0
      );

    return view(
      'access-unavailable', 'Доступ не подтверждён',
      'Уточните состояние участия',
      'Обновите данные. Если доступ не восстановится, обратитесь в оргкомитет.',
      'refresh', 'Обновить данные'
    );
  }

  if (loadError)
    return view(
      'load-error', 'Не удалось получить данные',
      'Повторите загрузку',
      'Пока данные не получены, дальнейшие действия недоступны.',
      'refresh', 'Повторить запрос'
    );

  if (!ready)
    return view(
      'loading', 'Загрузка',
      'Проверяем состояние вашего участия',
      'Получаем актуальные данные.'
    );

  if (result?.published === true && result?.result)
    return view(
      'results', 'Результаты доступны',
      'Посмотрите результаты конкурса',
      'В кабинете доступны опубликованные итоги вашего участия.',
      'result', 'Посмотреть результаты', 3
    );

  switch (application?.status) {
    case 'submitted':
      return view(
        'submitted', 'Заявка отправлена',
        'Ожидайте рассмотрения заявки',
        'Ваш комплект передан на рассмотрение. Повторная отправка не требуется.',
        null, null, 2
      );

    case 'under_review':
      return view(
        'review', 'Заявка на рассмотрении',
        'Ожидайте решения оргкомитета',
        'Сейчас дополнительных действий от вас не требуется.',
        null, null, 2
      );

    case 'admitted':
      return view(
        'admitted', 'Конкурсная заявка допущена',
        'Ожидайте результатов этапа',
        'Следите за сообщениями организаторов.',
        null, null, 2
      );

    case 'rejected':
      return view(
        'application-rejected', 'Конкурсная заявка отклонена',
        'Ознакомьтесь с решением',
        'Информация о рассмотрении доступна в истории участия.',
        'history', 'Посмотреть решение'
      );

    case 'draft':
    case undefined:
    case null:
      break;

    default:
      return view(
        'unknown-application', 'Статус уточняется',
        'Обновите сведения о заявке',
        'Не удалось определить допустимое следующее действие.',
        'refresh', 'Обновить данные'
      );
  }

  if (!readiness.windowOpen) {
    const start = Date.parse(configuration?.applications_open_at);
    const end = Date.parse(configuration?.applications_close_at);

    if (Number.isFinite(start) &&
        Number.isFinite(end) && start < end && now < start)
      return view(
        'not-open', 'Регистрация одобрена',
        'Ожидайте начала приёма заявок',
        'Подача станет доступна после открытия приёма.',
        null, null, 1
      );

    return view(
      'closed', 'Подача сейчас недоступна',
      Number.isFinite(end) && now >= end
        ? 'Срок подачи заявки истёк'
        : 'Приём заявок не открыт',
      'Сохранённые сведения и материалы остаются в кабинете.',
      null, null, 1
    );
  }

  if (registrationForm && !application)
    return view(
      'missing-draft', 'Регистрация одобрена',
      'Конкурсная заявка ещё не подготовлена',
      'Обновите данные. Если состояние не изменится, обратитесь в оргкомитет.',
      'refresh', 'Обновить данные', 1
    );

  if (registrationForm && !readiness.registrationMatch)
    return view(
      'conflict', 'Требуется уточнение сведений',
      'Обратитесь в оргкомитет',
      'Обнаружено расхождение регистрационных данных. Отправка заявки заблокирована.',
      'application', 'Посмотреть состояние заявки', 1
    );

  if (!registrationForm &&
      (!application || !readiness.saved || !readiness.clean))
    return view(
      'legacy-draft', 'Предварительный допуск получен',
      'Подготовьте сведения для заявки',
      'Для этой ранее созданной учётной записи необходимо сохранить конкурсную анкету.',
      'application', 'Открыть анкету', 1
    );

  if (fileSelected)
    return view(
      'selected-file', 'Подготовка конкурсной заявки',
      'Завершите загрузку материала',
      'Файл выбран, но ещё не загружен.',
      'materials', 'Перейти к загрузке', 1
    );

  if (consentPending || !readiness.consentAccepted)
    return view(
      consent ? 'consent' : 'consent-unavailable',
      'Регистрация одобрена',
      consent
        ? 'Подтвердите согласие'
        : 'Согласие пока недоступно',
      consent
        ? 'Ваши регистрационные сведения уже сохранены. Ознакомьтесь с условиями подачи конкурсной заявки.'
        : 'Дождитесь настройки документа или обратитесь в оргкомитет.',
      'consent',
      consent ? 'Ознакомиться с условиями' : 'Посмотреть состояние',
      1
    );

  if (!readiness.materialsPresent)
    return view(
      'materials', 'Подготовка конкурсной заявки',
      'Добавьте конкурсные материалы',
      'Сведения и согласие сохранены. Подготовьте необходимые материалы.',
      'materials', 'Добавить материалы', 1
    );

  if (readiness.canSubmit)
    return view(
      'submit', 'Заявка готова к проверке',
      'Отправьте конкурсную заявку',
      'Проверьте подготовленный комплект и подтвердите окончательную отправку.',
      'submission', 'Проверить и отправить', 1
    );

  return view(
    'blocked', 'Заявка пока не готова',
    'Проверьте комплект заявки',
    'Не все обязательные условия выполнены.',
    'submission', 'Посмотреть готовность', 1
  );
}

function participantUnifiedPanelFromUrl(search, hash) {
  const anchors = {
    '#participant-application': 'application',
    '#participant-consent': 'consent',
    '#participant-materials': 'materials',
    '#participant-submission': 'submission',
    '#participant-result': 'result'
  };

  if (Object.hasOwn(anchors, hash))
    return anchors[hash];

  const section = new URLSearchParams(search).get('section');

  const sections = {
    profile: 'profile',
    application: 'preparation',
    materials: 'materials',
    notifications: 'history',
    results: 'result'
  };

  return Object.hasOwn(sections, section)
    ? sections[section]
    : null;
}

function participantUnifiedStatusClass(code) {
  if ([
    'registration-rejected',
    'application-rejected',
    'revoked'
  ].includes(code)) {
    return 'text-red-700';
  }

  if ([
    'pending',
    'conflict',
    'missing-draft',
    'access-unavailable',
    'load-error',
    'unknown-application',
    'blocked',
    'consent-unavailable'
  ].includes(code)) {
    return 'text-amber-700';
  }

  if ([
    'consent',
    'materials',
    'selected-file',
    'submit',
    'submitted',
    'review',
    'admitted',
    'results'
  ].includes(code)) {
    return 'text-green-700';
  }

  return 'text-slate-700';
}

function participantCanAutoRefresh({
  code,
  busy,
  dirty,
  fileSelected,
  consentPending,
  panelOpen,
  loadError
}) {
  const waiting = [
    'pending',
    'not-open',
    'submitted',
    'review',
    'admitted'
  ].includes(code);

  return waiting &&
    !busy &&
    !dirty &&
    !fileSelected &&
    !consentPending &&
    !panelOpen &&
    !loadError;
}

function Participant({ overview, act: runAction, revision, user, busy, reload }) {
  const [application, setApplication] = useState(null), [form, setForm] = useState({ position: '', organization_name: '', municipality: '' });
  const [materials, setMaterials] = useState([]), [consent, setConsent] = useState(null), [accepted, setAccepted] = useState(false), [file, setFile] = useState(null), [slot, setSlot] = useState('main'), [result, setResult] = useState(null);
  const authorized = overview.roles.includes('competition_participant');
  const registrationForm = overview.registration_form ?? null;
  const [loadError, setLoadError] = useState(''), [loaded, setLoaded] = useState(false);
  useEffect(() => {
    let alive = true;
    if (!authorized) return () => { alive = false; };
    setLoadError(''); setLoaded(false);
    Promise.all([api.application(), api.materials(), api.consent(), api.result()]).then(([a, m, c, r]) => {
      if (!alive) return; setApplication(a); setMaterials(m); setConsent(c); setResult(r); setAccepted(false);
      setForm(participantInitialForm(a, registrationForm));
    }).catch(e => { if (alive) setLoadError(workspaceError(e)); }).finally(() => { if (alive) setLoaded(true); });
    return () => { alive = false; };
  }, [authorized, revision, registrationForm]);

  const [packageReady, setPackageReady] = useState(null);
  const [packageDirty, setPackageDirty] = useState(false);
  async function refreshPackageSubmission() {
    const [ready, app, rows] = await Promise.all([api.packageReadiness(),api.application(),api.materials()]);
    setPackageReady(ready);setApplication(app);setMaterials(rows);
  }
  const [historySnapshot, setHistorySnapshot] = useState(null);
  const [historyAttempt, setHistoryAttempt] = useState(0);

  const membership = overview.memberships.find(
    m => m.role_code === 'competition_participant'
  );



  const membershipId = membership?.id ?? null;

  const historyKey = membershipId
    ? JSON.stringify([
        user?.id,
        membershipId,
        membership.version,
        revision,
        historyAttempt
      ])
    : null;

  useEffect(() => {
    if (!historyKey || !membershipId) return;

    let alive = true;

    Promise.resolve()
      .then(() => api.history(membershipId))
      .then(items => {
        if (!Array.isArray(items)) {
          throw new Error('INVALID_HISTORY_RESPONSE');
        }

        if (alive) setHistorySnapshot({
          key: historyKey,
          items,
          failed: false
        });
      })
      .catch(() => {
        if (alive) setHistorySnapshot({
          key: historyKey,
          items: [],
          failed: true
        });
      });

    return () => { alive = false; };
  }, [historyKey, membershipId]);

  const currentHistory = Boolean(historyKey) &&
    historySnapshot?.key === historyKey
      ? historySnapshot
      : null;

  const historyLoading = Boolean(historyKey) &&
    !currentHistory;

  const historyFailed = currentHistory?.failed === true;

  const history = currentHistory?.items ?? [];

  const retryHistory = () => setHistoryAttempt(value => value + 1);



  const readiness = participantReadinessWithRegistration({
    packageReady: packageDirty ? null : packageReady,
      registrationForm,
      currentEmail: user?.email,
    authorized,
    application,
    form,
    consent,
    materials,
    configuration: overview.configuration,
  });

  const selectedFileValid = Boolean(file) &&
    /[.]txt$/i.test(file.name) &&
    file.size > 0 &&
    file.size <= 1024 * 1024 &&
    Boolean(slot.trim());

  function submitApplication() {
    const current = participantReadinessWithRegistration({
      packageReady: packageDirty ? null : packageReady,
      registrationForm,
      currentEmail: user?.email,
      authorized,
      application,
      form,
      consent,
      materials,
      configuration: overview.configuration,
    });

    if (busy || file || !current.canSubmit) return;

    if (!window.confirm(
      'Подать тестовую конкурсную заявку? После подачи редактирование заявки будет недоступно.'
    )) return;

    act(
      () => api.submit(application.version),
      'Заявка подана. Повторный запрос не создаст дубликат.'
    );
  }

  
  const { search, hash } = useLocation();

  const ready = authorized && loaded && !loadError;

  const events = participantEventHistory(
    history,
    ready ? application : null
  );

  const latestEvent = events[0] ?? null;


  const initialValues = participantInitialForm(application, registrationForm);

  const dirty = authorized && loaded && !loadError &&
    APPLICATION_FIELDS.some(field =>
      form[field.name] !== initialValues[field.name]
    );

  const [navigationMessage, setNavigationMessage] = useState('');

  useEffect(() => {
    if (!dirty && !file && !(accepted && !consent?.accepted)) return;
    const prevent = event => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', prevent);
    return () => window.removeEventListener('beforeunload', prevent);
  }, [dirty, file, accepted, consent?.accepted]);

  function act(call, success, refresh = true) {
    if (refresh && dirty) {
      setNavigationMessage('Сначала сохраните изменения в разделе «Моя заявка».');
      return;
    }
    setNavigationMessage('');
    return runAction(call, success, refresh);
  }

  function refreshWorkspace() {
    if ((dirty || file || packageDirty) && !window.confirm(
      'Несохранённые изменения и выбранный файл могут быть потеряны. Обновить данные?'
    )) return;

    reload();
  }

  function leaveWorkspace(event) {
    if ((dirty || file || packageDirty) && !window.confirm(
      'В кабинете есть несохранённые данные. Покинуть страницу?'
    )) event.preventDefault();
  }

  const sections = [
    ['overview', 'Обзор', ClipboardList],
    ['profile', 'Мои данные', UserRound],
    ...(authorized ? [
      ['application', 'Моя заявка', FileCheck],
      ['materials', 'Материалы', FolderOpen],
    ] : []),
    ['notifications', 'Уведомления', CalendarDays],
    ...(ready && Boolean(result?.result) ? [
      ['results', 'Результаты', Trophy],
    ] : []),
  ];

  const requested = new URLSearchParams(search).get('section');

  const pane = sections.some(([key]) => key === requested)
    ? requested
    : 'overview';

  const panePath = key => '/distant-teacher/participant' +
    (key === 'overview' ? '' : '?section=' + key);


  const nextStep = ready
    ? participantPreparationStep(application, readiness)
    : null;

  const stepPath = step => panePath(step.pane) +
    (step.anchor ? '#' + step.anchor : '');

  useEffect(() => {
    if (!ready) return;

    const allowed = {
      application: [
        '#participant-application',
        '#participant-consent',
        '#participant-submission'
      ],
      materials: ['#participant-materials']
    };

    if (!allowed[pane]?.includes(hash)) return;

    document.getElementById(hash.slice(1))?.scrollIntoView({
      block: 'start'
    });
  }, [ready, pane, hash, application?.id]);

  const title = sections.find(([key]) => key === pane)[1];

  const submitted = ready && [
    'submitted', 'under_review', 'admitted', 'rejected'
  ].includes(application?.status);

  let statusTitle = 'Подайте регистрационную анкету';
  let statusText = 'Для участия необходимо заполнить первоначальную регистрационную анкету.';
  let statusColor = 'text-slate-800';
  let actionLabel = '';
  let actionPath = '';

  if (authorized) {
    statusColor = 'text-green-700';
    statusTitle = 'Регистрация одобрена';

    if (!ready) {
      statusText = loadError
        ? 'Не удалось получить состояние конкурсной заявки. Обновите данные.'
        : 'Получаем состояние вашей конкурсной заявки.';
    } else if (submitted) {
      statusTitle = STATES[application.status] ?? 'Заявка отправлена';
      statusText = 'Конкурсная заявка уже отправлена. Текущее решение доступно в личном кабинете.';
      actionLabel = 'Посмотреть заявку';
      actionPath = panePath('application');

      if (application.status === 'rejected') {
        statusColor = 'text-red-700';
      }
    } else if (!readiness.windowOpen) {
      statusText = 'Приём конкурсных заявок сейчас закрыт.';
      if (application) {
        actionLabel = 'Посмотреть заявку';
        actionPath = panePath('application');
      }
    } else {
      if (registrationForm && !application) {
        statusText = 'Конкурсная заявка ещё не подготовлена системой. Обновите данные или обратитесь в оргкомитет.';
        actionLabel = 'Посмотреть состояние заявки';
        actionPath = panePath('application');
      } else if (registrationForm &&
                 application?.status === 'draft' &&
                 !readiness.registrationMatch) {
        statusText = 'Необходимо уточнить регистрационные сведения. Отправка заявки пока недоступна.';
        actionLabel = 'Посмотреть состояние заявки';
        actionPath = panePath('application');
      } else {
        statusText = nextStep?.description ??
          'Предварительный допуск получен. Проверьте состояние конкурсной заявки.';
        actionLabel = nextStep?.label ?? 'Посмотреть заявку';
        actionPath = nextStep
          ? stepPath(nextStep)
          : panePath('application');
      }
    }

    if (ready && result?.result) {
      statusTitle = 'Результаты опубликованы';
      statusText = 'Результаты вашей конкурсной работы доступны в кабинете.';
      actionLabel = 'Посмотреть результаты';
      actionPath = panePath('results');
    }
  } else if (membership?.state === 'pending') {
    statusTitle = 'Регистрация на рассмотрении';
    statusText = 'Дождитесь решения оргкомитета. Повторно подавать анкету не требуется.';
    statusColor = 'text-amber-800';
  } else if (membership?.state === 'rejected') {
    statusTitle = 'Регистрация отклонена';
    statusText = 'Решение оргкомитета доступно в истории участия.';
    statusColor = 'text-red-700';
    actionLabel = 'Посмотреть решение';
    actionPath = panePath('notifications');
  } else if (membership?.state === 'revoked') {
    statusTitle = 'Допуск отозван';
    statusText = 'Подача конкурсной заявки недоступна. Посмотрите историю решений.';
    statusColor = 'text-red-700';
    actionLabel = 'Посмотреть решение';
    actionPath = panePath('notifications');
  } else if (membership) {
    statusTitle = 'Доступ не подтверждён сервером';
    statusText = 'Обновите данные или обратитесь к организатору конкурса.';
    statusColor = 'text-amber-800';
  } else if (readiness.windowOpen) {
    actionLabel = 'Заполнить регистрационную анкету';
    actionPath = '/distant-teacher/register';
  } else {
    statusText = 'Приём заявок сейчас закрыт. Следите за информацией о конкурсе.';
  }

  const progress = [
    ['Регистрация', authorized ? 'Завершена' :
      membership?.state === 'pending' ? 'На рассмотрении' :
      membership?.state === 'rejected' ? 'Отклонена' :
      membership?.state === 'revoked' ? 'Допуск отозван' : 'Не завершена',
      authorized],
    ['Конкурсная заявка',
      submitted ? 'Отправлена' :
      !authorized ? 'После одобрения регистрации' :
      !ready ? 'Уточняется' :
      application ? 'Подготовка' :
      readiness.windowOpen ? 'Доступна' : 'Приём закрыт',
      submitted],
    ['Рассмотрение',
      submitted ? (STATES[application.status] ?? 'Ожидается') : 'Ожидается',
      submitted && application.status === 'admitted'],
    ['Результаты',
      ready && result?.result ? 'Опубликованы' : 'Ожидаются',
      Boolean(ready && result?.result)],
  ];

  

  const [unifiedPanel, setUnifiedPanel] = useState(
    () => participantUnifiedPanelFromUrl(search, hash)
  );

  const [unifiedFileEpoch, setUnifiedFileEpoch] = useState(0);

  const consentPending = Boolean(
    accepted && consent?.accepted !== true
  );

  const unifiedAction = participantUnifiedAction({
    authorized,
    membership,
    ready,
    loadError,
    application,
    result,
    readiness,
    registrationForm,
    consent,
    configuration: overview.configuration,
    fileSelected: Boolean(file),
    consentPending
  });

  useEffect(() => {
    setUnifiedPanel(
      participantUnifiedPanelFromUrl(search, hash)
    );
  }, [search, hash]);

  const requestedUnifiedPanel =
    unifiedPanel === 'preparation'
      ? (
          ['application','consent','materials','submission']
            .includes(unifiedAction.panel)
              ? unifiedAction.panel
              : application
                ? 'submission'
                : 'application'
        )
      : unifiedPanel;

  const accessibleUnifiedPanel =
    ['profile','history'].includes(requestedUnifiedPanel)
      ? requestedUnifiedPanel
      : ready
        ? (
            requestedUnifiedPanel === 'application' ||
            (
              application &&
              ['consent','materials','submission']
                .includes(requestedUnifiedPanel)
            ) ||
            (
              requestedUnifiedPanel === 'result' &&
              result?.published === true &&
              Boolean(result?.result)
            )
              ? requestedUnifiedPanel
              : null
          )
        : null;

  const unifiedWorkOpen = [
    'application',
    'consent',
    'materials',
    'submission',
    'result'
  ].includes(accessibleUnifiedPanel);

  useEffect(() => {
    if (!accessibleUnifiedPanel) return;

    const target = unifiedWorkOpen
      ? 'participant-unified-action'
      : 'participant-unified-' + accessibleUnifiedPanel;

    document.getElementById(target)
      ?.scrollIntoView({block: 'start'});
  }, [accessibleUnifiedPanel, unifiedWorkOpen]);

  const safeAutoRefresh = participantCanAutoRefresh({
    code: unifiedAction.code,
    busy,
    dirty: dirty || packageDirty,
    fileSelected: Boolean(file),
    consentPending,
    panelOpen: Boolean(unifiedPanel || accessibleUnifiedPanel),
    loadError
  });

  useEffect(() => {
    if (!safeAutoRefresh) return;

    const timer = window.setInterval(() => {
      if (
        document.visibilityState !== 'visible' ||
        !document.hasFocus()
      ) return;

      const cabinet = document.querySelector(
        '[data-participant-unified="true"]'
      );

      if (!cabinet || cabinet.querySelector('details[open]'))
        return;

      const focused = document.activeElement;

      if (
        focused &&
        cabinet.contains(focused) &&
        focused.matches(
          'button,a,input,select,textarea,summary,[contenteditable="true"]'
        )
      ) return;

      refreshWorkspace();
    }, 60000);

    return () => window.clearInterval(timer);
  }, [safeAutoRefresh, refreshWorkspace]);

  function openUnifiedPanel(panel) {
    setUnifiedPanel(panel);
  }

  function toggleUnifiedPanel(panel) {
    setUnifiedPanel(
      accessibleUnifiedPanel === panel ? null : panel
    );
  }

  function refreshUnified() {
    if (consentPending &&
        !window.confirm(
          'Подтверждение согласия ещё не сохранено. Обновить данные?'
        )) return;

    refreshWorkspace();
  }

  const unifiedDeadline =
    overview.configuration?.applications_close_at
      ? participantDeadlineLabel(
          overview.configuration.applications_close_at,
          overview.configuration.timezone
        )
      : null;

  const unifiedPreparationAvailable =
    ready && Boolean(application);

  const latestUnifiedEvent =
    !historyFailed && events.length > 0
      ? events[0]
      : null;


return <div
    data-participant-unified="true"
    className="mx-auto w-full max-w-4xl space-y-4">

    <section
      id="participant-unified-action" data-participant-next-action="true"
      className="scroll-mt-24 space-y-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6">

      <div className="flex flex-wrap items-center justify-between gap-3">

        <p className={"flex items-center gap-2 text-sm font-semibold " + participantUnifiedStatusClass(unifiedAction.code)}>
          <ShieldCheck size={19}/>
          {unifiedAction.status}
        </p>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button"
            className={BTN}
            aria-expanded={accessibleUnifiedPanel === 'profile'}
            onClick={() => toggleUnifiedPanel('profile')}>
            Мои данные
          </button>

          {unifiedAction.panel !== 'refresh' &&
            <button type="button"
              className="rounded-lg px-2 py-2 text-xs text-slate-500 hover:text-blue-700"
              onClick={refreshUnified}
              disabled={busy}
              aria-label="Обновить состояние участия">
              Обновить
            </button>}
        </div>

      </div>

      {!unifiedWorkOpen && <>
<div className="border-t border-slate-100 pt-3">
        <p className="mb-2 text-xs font-bold tracking-wide text-blue-700">
          {unifiedAction.label
            ? 'СЕЙЧАС НЕОБХОДИМО'
            : 'ВАШЕ ТЕКУЩЕЕ СОСТОЯНИЕ'}
        </p>

        <h2 className="text-xl font-bold leading-tight text-slate-900 sm:text-2xl">
          {unifiedAction.title}
        </h2>

        <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-600 sm:text-base">
          {unifiedAction.description}
        </p>
        {['materials','submit'].includes(unifiedAction.code) &&
          packageReady && packageReady.application_version === application?.version &&
          <div className="mt-3 space-y-2">
            <p className="text-sm font-semibold text-slate-700">
              Обязательных файлов загружено: {packageReady.accepted_required_count} из {packageReady.required_count}
            </p>
            <div role="progressbar"
              aria-label="Комплектность пакета"
              aria-valuemin={0}
              aria-valuemax={packageReady.required_count}
              aria-valuenow={packageReady.accepted_required_count}
              className="h-2.5 overflow-hidden rounded-full bg-slate-200">
              <div className="h-full rounded-full bg-green-600"
                style={{width:Math.min(100,100*packageReady.accepted_required_count/Math.max(1,packageReady.required_count))+'%'}}/>
            </div>
          </div>}
      </div>

      {unifiedAction.panel === 'register'
        ? <Link
            to="/distant-teacher/register"
            className={PRIMARY_BTN}>
            {unifiedAction.label}
          </Link>
        : unifiedAction.panel &&
          <button type="button"
            disabled={busy}
            className={PRIMARY_BTN}
            onClick={() =>
              unifiedAction.panel === 'refresh'
                ? refreshUnified()
                : openUnifiedPanel(unifiedAction.panel)}>
            {unifiedAction.label}
          </button>}
</>}

{ready && <>

      <div
        id="participant-unified-application"
        hidden={accessibleUnifiedPanel !== 'application'}>

        <fieldset className="min-w-0 border-0 p-0"
          disabled={busy || Boolean(file) || consentPending}>

          {registrationForm ? <section
  id="participant-application"
  data-participant-registration-summary="true"
  className="min-w-0 space-y-4">

  <div className="flex items-start gap-3">
    <div className="shrink-0 rounded-xl bg-green-50 p-3 text-green-700">
      <ShieldCheck size={26}/>
    </div>

    <div className="min-w-0 flex-1">
      <h3 className="text-lg font-bold text-green-800">
        Регистрационные сведения подтверждены
      </h3>

      <p className="mt-2 text-sm leading-6 text-slate-600">
        Ваши сведения уже получены и одобрены оргкомитетом.
        Повторное заполнение не требуется.
      </p>
    </div>
  </div>

  <Link to={panePath('profile')} className={BTN}>
    Посмотреть мои данные
  </Link>

  {!application ? <div
    role="alert"
    className="rounded-xl bg-amber-50 p-4 text-sm text-amber-900">

    Конкурсная заявка ещё не подготовлена системой.
    Обновите данные. Если состояние не изменится,
    обратитесь в оргкомитет.

  </div> : application.status === 'draft' ? <>

    {readiness.registrationMatch
      ? <div className="rounded-xl bg-green-50 p-4 text-sm text-green-800">
          <p className="flex items-center gap-2 font-semibold">
            <Check size={18}/>
            Конкурсная заявка подготовлена
          </p>
          <p className="mt-2">
            Продолжите подготовку необходимых документов и материалов.
            Окончательная заявка ещё не отправлена.
          </p>
        </div>
      : <div role="alert"
          className="rounded-xl bg-amber-50 p-4 text-sm text-amber-900">

          <p className="font-semibold">
            Необходимо уточнить регистрационные сведения
          </p>

          <p className="mt-2">
            Обнаружено расхождение между регистрационной анкетой,
            конкурсной заявкой или текущей электронной почтой.
            Отправка заявки недоступна.
            Обратитесь в оргкомитет конкурса.
          </p>
        </div>}

  </> : <div className="rounded-xl bg-slate-50 p-4 text-sm text-slate-700">
    <p className="font-semibold">
      {STATES[application.status] ?? 'Статус заявки уточняется'}
    </p>
    <p className="mt-2">
      Ранее сохранённые сведения заявки остаются неизменными.
    </p>
  </div>}

</section> : <ParticipantApplication
        user={user}
        application={application}
        form={form}
        setForm={setForm}
        act={runAction}
        busy={busy} windowOpen={readiness.windowOpen} registrationForm={registrationForm}
      />}

        </fieldset>

      </div>

      {application && <>

        <div
          id="participant-unified-consent"
          hidden={accessibleUnifiedPanel !== 'consent'}>

          {file &&
            <p className="mb-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
              Сначала завершите загрузку выбранного материала
              или отмените выбор файла.
            </p>}

          <fieldset className="min-w-0 border-0 p-0"
            disabled={busy || Boolean(file) || dirty}>

            <section
        id="participant-consent"
        data-participant-consent="true"
        className="min-w-0 space-y-4"
      >
        <div className="flex flex-wrap items-start gap-4">
          <div className="rounded-xl bg-blue-50 p-3 text-blue-600">
            <FileCheck size={28}/>
          </div>

          <div className="min-w-0 flex-1">
            

            <h2 className="mt-1 text-xl font-bold">
              Согласие для конкурсной заявки
            </h2>

            <p className="mt-1 text-sm text-slate-500">
              Отдельное согласие, предусмотренное действующей процедурой подачи заявки.
            </p>
          </div>

          <span className={`rounded-full px-3 py-2 text-xs font-semibold ${
            consent?.accepted === true
              ? 'bg-green-100 text-green-800'
              : 'bg-amber-100 text-amber-900'
          }`}>
            {consent?.accepted === true
              ? 'Подтверждено'
              : 'Не подтверждено'}
          </span>
        </div>

        {consent ? <>
          <div className="rounded-xl border border-amber-100 bg-amber-50 p-4 text-sm leading-6 text-amber-900">
            Тестовый документ. Не является юридически
            утверждённым согласием для официального конкурса.
          </div>

          <div className="whitespace-pre-wrap break-words rounded-xl border border-slate-200 bg-slate-50 p-5 text-sm leading-7 text-slate-700">
            {consent.content}
          </div>

          <details className="text-xs text-slate-500">
            <summary className="cursor-pointer">
              Сведения о редакции документа
            </summary>
            <p className="mt-2 break-all">
              Редакция: {consent.version}
            </p>
          </details>

          {consent.accepted === true &&
            <div className="flex items-center gap-2 rounded-xl bg-green-50 p-4 text-sm font-medium text-green-800">
              <Check size={20}/>
              Согласие сохранено.
            </div>
          }

          {application.status === 'draft' && readiness.windowOpen &&
            !consent.accepted && <>
              <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-200 p-4 text-sm leading-6 text-slate-700">
                <input
                  type="checkbox"
                  className="mt-1 h-5 w-5 shrink-0 accent-blue-600"
                  checked={accepted}
                  disabled={busy}
                  onChange={e => setAccepted(e.target.checked)}
                />

                <span>
                  Я ознакомился с показанной тестовой
                  редакцией документа и явно подтверждаю
                  своё согласие.
                </span>
              </label>

              <button
                type="button"
                className={PRIMARY_BTN}
                disabled={!accepted || busy || !consent.revision_id}
                onClick={() => act(
                  () => api.acceptConsent(consent.revision_id),
                  'Тестовое согласие сохранено'
                )}
              >
                <Check size={18}/>
                Подтвердить согласие
              </button>
            </>}
        </> : <p className="rounded-xl bg-amber-50 p-4 text-sm text-amber-900">
          Действующая тестовая редакция ещё не настроена
          организатором.
        </p>}
      </section>

          </fieldset>

        </div>

        <div
          id="participant-unified-materials"
          hidden={accessibleUnifiedPanel !== 'materials'}>

          {consentPending &&
            <p className="mb-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
              Сначала сохраните подтверждение согласия
              или снимите отметку согласия.
            </p>}

          <fieldset className="min-w-0 border-0 p-0"
            disabled={busy || consentPending || dirty}>

            <div id="participant-materials" data-participant-materials="true">
              <ParticipantPackage application={application}
                registrationData={registrationForm}
                onReview={()=>openUnifiedPanel('submission')}
                canReview={readiness.canSubmit}
                onReady={setPackageReady} onDirty={setPackageDirty}
                onApplication={value=>{setApplication(value);api.materials().then(setMaterials);}} />
            </div>

          </fieldset>

          {file &&
            <button type="button"
              disabled={busy}
              className={BTN + ' mt-3'}
              onClick={() => {
                setFile(null);
                setUnifiedFileEpoch(v => v + 1);
              }}>
              Отменить выбор файла
            </button>}

        </div>

        <div
          id="participant-unified-submission"
          hidden={accessibleUnifiedPanel !== 'submission'}>

          <fieldset className="min-w-0 border-0 p-0"
            disabled={busy || Boolean(file) || consentPending || dirty}>

            <div id="participant-submission" data-participant-submission="true">
              <PackageSubmission ready={packageReady?.application_version === application.version
                ? {...packageReady, ready: readiness.canSubmit}
                : null} application={application} onChanged={refreshPackageSubmission}/>
            </div>

          </fieldset>

        </div>

      </>}

      {result?.published === true && result?.result &&
        <div
          id="participant-unified-result"
          hidden={accessibleUnifiedPanel !== 'result'}>

          <section
        id="participant-result"
        data-participant-result="true"
        className="min-w-0 space-y-4"
      >
        <div className="flex items-start gap-4">
          <div className="rounded-xl bg-blue-50 p-3 text-blue-600">
            <Trophy size={28}/>
          </div>

          <div>
            

            <h2 className="mt-1 text-xl font-bold">
              Мои результаты
            </h2>
          </div>
        </div>

        {result?.result ? <>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl bg-blue-50 p-5">
              <p className="text-sm text-slate-600">
                Место в тестовом рейтинге
              </p>

              <p className="mt-2 text-3xl font-black text-blue-700">
                {result.result.rank}
              </p>
            </div>

            <div className="rounded-xl bg-blue-50 p-5">
              <p className="text-sm text-slate-600">
                Итоговый балл
              </p>

              <p className="mt-2 text-3xl font-black text-blue-700">
                {result.result.score}
              </p>
            </div>
          </div>

          <p className="text-sm text-amber-900">
            Тестовые результаты не являются официальными итогами.
          </p>

          <button
            type="button"
            className={PRIMARY_BTN}
            onClick={() => act(
              () => api.resultDocument(),
              'Тестовый документ получен',
              false
            )}
          >
            Скачать тестовый документ
          </button>
        </> : <div className="rounded-xl bg-slate-50 p-6 text-center">
          <Trophy size={32} className="mx-auto text-slate-400"/>

          <p className="mt-3 font-semibold text-slate-700">
            Результаты ещё не опубликованы
          </p>

          <p className="mt-2 text-sm text-slate-500">
            После завершения конкурса здесь появятся
            опубликованные результаты вашей работы.
          </p>
        </div>}

        {result?.review_history?.length > 0 &&
          <div className="space-y-3">
            <h3 className="font-semibold">
              История рассмотрения заявки
            </h3>

            {result.review_history.map((h, i) =>
              <div key={i}
                className="rounded-xl bg-slate-50 p-4 text-sm"
              >
                <p className="font-medium">
                  Решение оргкомитета:
                  {' '}
                  {STATES[h.after_snapshot?.status] ?? 'Статус уточняется'}
                </p>

                {h.after_snapshot?.reason &&
                  <p className="mt-2 break-words text-slate-600">
                    {h.after_snapshot.reason}
                  </p>
                }
              </div>
            )}
          </div>
        }
      </section>

        </div>}

    </>}
{accessibleUnifiedPanel &&
      !['profile','history'].includes(accessibleUnifiedPanel) &&
      <div className="flex justify-end">
        <button type="button" className={BTN}
          onClick={() => setUnifiedPanel(null)}>
          Свернуть
        </button>
      </div>}

      {unifiedDeadline &&
        [0, 1].includes(unifiedAction.stage) &&
        <div className="flex items-start gap-3 border-t border-slate-100 pt-4">
          <CalendarDays size={21}
            className="mt-1 shrink-0 text-slate-500"/>
          <div>
            <p className="text-xs text-slate-500">
              Срок подачи конкурсной заявки
            </p>
            <p className="mt-1 text-sm font-semibold text-slate-900">
              {unifiedDeadline}
            </p>
            {unifiedAction.code === 'not-open' &&
              overview.configuration.applications_open_at &&
              <p className="mt-1 text-xs text-slate-500">
                Начало приёма: {formatCompetitionDate(
                  overview.configuration.applications_open_at,
                  overview.configuration.timezone
                )}
              </p>}
          </div>
        </div>}

      {(file || consentPending || dirty) &&
        <div className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
          Незавершённое действие ещё не сохранено.
          Завершите его перед обновлением или выходом.
        </div>}

    </section>

    <div
      id="participant-unified-profile"
      className="scroll-mt-24"
      hidden={accessibleUnifiedPanel !== 'profile'}>

      <div className="mb-2 flex justify-end">
        <button type="button" className={BTN}
          onClick={() => setUnifiedPanel(null)}>
          Свернуть сведения
        </button>
      </div>

      <section className={BOX}>
        <h3 className="text-lg font-bold">Личные данные</h3>
        <dl className="grid gap-4 sm:grid-cols-2">
          <div>
            <dt className="text-xs text-slate-500">Фамилия, имя, отчество</dt>
            <dd className="mt-1 break-words font-semibold">
              {(registrationForm ? registrationForm.full_name : user?.full_name) || 'Не указано'}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Электронная почта</dt>
            <dd className="mt-1 break-all font-semibold">
              {(registrationForm ? registrationForm.email : user?.email) || 'Не указана'}
            </dd>
          </div>
        </dl>
        <p className="text-sm text-slate-500">
          {
      registrationForm
        ? 'Сведения зафиксированы в первоначальной регистрационной анкете.'
        : 'Сведения из вашей учётной записи ОбрПортала.'
    }
        </p>

        <div className="border-t border-slate-100 pt-4">
          <h3 className="font-bold text-slate-900">
            Регистрационные сведения
          </h3>

          {registrationForm ? <>

            <div className="mt-3 rounded-xl bg-slate-50 p-3 text-sm">

              {authorized
                ? <p className="flex items-center gap-2 font-semibold text-green-700">
                    <ShieldCheck size={18}/>
                    Регистрационная анкета одобрена
                  </p>
                : <p className="font-semibold text-slate-700">
                    Регистрационная анкета отправлена
                  </p>}

              {registrationForm.accepted_at &&
                <p className="mt-2 text-slate-600">
                  Условия регистрации и согласие приняты.
                </p>}

            </div>

            <dl className="mt-4 grid gap-4 sm:grid-cols-2">
              {[
                ['Телефон', registrationForm.phone],
                ['Муниципалитет', registrationForm.municipality],
                ['Должность', registrationForm.position],
                ['Образовательная организация', registrationForm.organization_name],
              ].map(([label, value]) =>
                <div key={label}>
                  <dt className="text-xs text-slate-500">{label}</dt>
                  <dd className="mt-1 break-words text-sm font-semibold text-slate-900">
                    {value || 'Не указано'}
                  </dd>
                </div>
              )}
            </dl>

            <p className="mt-4 text-xs leading-5 text-slate-500">
              Сведения первоначальной регистрации сохраняются в неизменном виде.
              Если необходимо исправить регистрационные сведения, обратитесь в оргкомитет конкурса.
            </p>
          </> : <p className="mt-2 text-sm text-slate-600">
            Сведения первоначальной регистрационной анкеты недоступны.
            {authorized && ' При необходимости заполните конкурсную анкету вручную.'}
          </p>}
        </div>

      </section>

    </div>

    

    

    {unifiedAction.stage !== null &&
      <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">

        <h3 className="mb-4 text-sm font-semibold text-slate-900">
          Ваше участие
        </h3>

        <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4">

          {['Регистрация','Подготовка','Рассмотрение','Итоги']
            .map((label, index) => {

              const complete = index < unifiedAction.stage;

              const current = index === unifiedAction.stage;

              return <li key={label}
                aria-current={current ? 'step' : undefined}
                className={'flex min-w-0 items-center gap-2 rounded-xl p-3 ' +
                  (current ? 'bg-blue-50' : 'bg-slate-50')}>

                <span className={'flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-bold ' +
                  (complete
                    ? 'bg-green-600 text-white'
                    : current
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-200 text-slate-600')}>

                  {complete
                    ? <Check size={15}/>
                    : index + 1}

                </span>

                <span className={'break-words text-xs font-medium ' +
                  (current ? 'text-blue-800' : 'text-slate-600')}>
                  {label}
                </span>

              </li>;
            })}

        </ol>

      </section>}

    {unifiedPreparationAvailable &&
      <details className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">

        <summary className="cursor-pointer text-sm font-semibold text-slate-900">
          Посмотреть комплект заявки
        </summary>

        <div className="mt-4 space-y-3">

          <div className="flex flex-wrap items-center gap-3 rounded-xl bg-slate-50 p-3">
            <span className="min-w-0 flex-1 text-sm">
              Согласие для конкурсной заявки
              <span className="block text-xs text-slate-500">
                {readiness.consentAccepted
                  ? 'Подтверждено'
                  : 'Не подтверждено'}
              </span>
            </span>
            <button type="button" className={BTN}
              onClick={() => openUnifiedPanel('consent')}>
              {
      readiness.consentAccepted
        ? 'Посмотреть согласие'
        : application?.status === 'draft' && readiness.windowOpen
          ? 'Подтвердить согласие'
          : 'Посмотреть согласие'
    }
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3 rounded-xl bg-slate-50 p-3">
            <span className="min-w-0 flex-1 text-sm">
              Конкурсные материалы
              <span className="block text-xs text-slate-500">
                {packageReady?.application_version === application?.version && packageReady
                  ? `Обязательных файлов загружено: ${packageReady.accepted_required_count} из ${packageReady.required_count}`
                  : 'Проверяем комплектность…'}
              </span>
            </span>
            <button type="button" className={BTN}
              onClick={() => openUnifiedPanel('materials')}>
              {
      application?.status === 'draft' && readiness.windowOpen
        ? readiness.materialsPresent
          ? 'Управлять материалами'
          : 'Добавить материалы'
        : 'Посмотреть материалы'
    }
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3 rounded-xl bg-slate-50 p-3">
            <span className="min-w-0 flex-1 text-sm">
              Состояние конкурсной заявки
            </span>
            <button type="button" className={BTN}
              onClick={() => openUnifiedPanel('submission')}>
              {
      readiness.canSubmit && !file && !consentPending
        ? 'Проверить и отправить'
        : 'Посмотреть готовность'
    }
            </button>
          </div>

          {!registrationForm &&
            <button type="button" className={BTN}
              onClick={() => openUnifiedPanel('application')}>
              Сведения конкурсной анкеты
            </button>}

        </div>

      </details>}

    {membership &&
      <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">

        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-slate-900">
            {latestUnifiedEvent
              ? 'Последнее сообщение'
              : 'История участия'}
          </h3>

          <button type="button" className={BTN}
            aria-expanded={accessibleUnifiedPanel === 'history'}
            onClick={() => toggleUnifiedPanel('history')}>
            {accessibleUnifiedPanel === 'history'
              ? 'Свернуть историю'
              : 'Вся история'}
          </button>
        </div>

        {latestUnifiedEvent &&
          accessibleUnifiedPanel !== 'history' &&
          <ParticipantEvent
            event={latestUnifiedEvent}
            timezone={overview.configuration.timezone}/>}

        <div
          id="participant-unified-history"
          hidden={accessibleUnifiedPanel !== 'history'}
          className="scroll-mt-24 space-y-3">

          <section className={BOX}
  data-participant-notifications="true">

  <div className="flex flex-wrap items-center justify-between gap-3">
    <div>
      <h3 className="text-lg font-bold text-slate-900">
        История вашего участия
      </h3>
      <p className="mt-1 text-sm text-slate-600">
        Регистрация, решения оргкомитета и отправка конкурсной заявки.
      </p>
    </div>

    {membershipId && historyFailed && <button type="button" className={BTN}
      disabled={historyLoading || busy}
      onClick={retryHistory}>
      <RefreshCw size={16}/> Обновить историю
    </button>}
  </div>

  {historyLoading && <p role="status" className="text-sm text-slate-500">
    Получаем историю участия…
  </p>}

  {historyFailed && <p role="alert" className="rounded-xl bg-red-50 p-4 text-sm text-red-800">
    История регистрации недоступна. Повторите загрузку.
  </p>}

  {!historyLoading && !historyFailed && events.length === 0 &&
    <p className="rounded-xl bg-slate-50 p-4 text-sm text-slate-600">
      Пока нет сохранённых событий.
    </p>}

  {events.length > 0 && <div className="space-y-3">
    {events.map(event =>
      <ParticipantEvent
        key={event.key}
        event={event}
        timezone={overview.configuration?.timezone}
      />
    )}
  </div>}

</section>

          {ready && <>

            {result?.review_history?.length > 0 &&
          <div className="space-y-3">
            <h3 className="font-semibold">
              История рассмотрения заявки
            </h3>

            {result.review_history.map((h, i) =>
              <div key={i}
                className="rounded-xl bg-slate-50 p-4 text-sm"
              >
                <p className="font-medium">
                  Решение оргкомитета:
                  {' '}
                  {STATES[h.after_snapshot?.status] ?? 'Статус уточняется'}
                </p>

                {h.after_snapshot?.reason &&
                  <p className="mt-2 break-words text-slate-600">
                    {h.after_snapshot.reason}
                  </p>
                }
              </div>
            )}
          </div>
        }

          </>}

        </div>

      </section>}

    <div className="flex flex-wrap justify-center gap-3 pt-1 text-sm text-slate-500">

      <Link to="/distant-teacher"
          onClick={leaveWorkspace}
          className="block rounded-xl px-3 py-2 text-sm text-slate-600 hover:bg-slate-50">
          Сайт конкурса
        </Link>

    </div>

  </div>;
}


const COMPETITION_LIFECYCLE = [
  'draft', 'registration', 'review', 'final', 'closed', 'archived',
];

function validCompetitionTimezone(zone) {
  if (typeof zone !== 'string' || !zone.trim()) return false;
  try {
    new Intl.DateTimeFormat('ru-RU', { timeZone: zone }).format(0);
    return true;
  } catch {
    return false;
  }
}

function validCompetitionInstant(value) {
  if (typeof value !== 'string') return false;

  const match = value.match(
    /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})$/
  );

  if (!match || !Number.isFinite(Date.parse(value))) return false;

  const [year, month, day, hour, minute, second] =
    match.slice(1).map(v => Number(v ?? 0));

  if (year < 1000 || hour > 23 || minute > 59 || second > 59) {
    return false;
  }

  const check = new Date(Date.UTC(year, month - 1, day));

  return check.getUTCFullYear() === year &&
    check.getUTCMonth() === month - 1 &&
    check.getUTCDate() === day;
}

function formatCompetitionDate(value, timezone) {
  if (!value) return 'Не задано';

  if (!validCompetitionInstant(value) ||
      !validCompetitionTimezone(timezone)) {
    return 'Некорректная дата или часовой пояс';
  }

  return new Intl.DateTimeFormat('ru-RU', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(new Date(value));
}

function validCompetitionFields(form, requirePeriod = false) {
  if (!form || typeof form.title !== 'string' ||
      !form.title.trim() ||
      !validCompetitionTimezone(form.timezone)) return false;

  const start = form.applications_open_at;
  const end = form.applications_close_at;

  if (!start && !end) return !requirePeriod;

  return validCompetitionInstant(start) &&
    validCompetitionInstant(end) &&
    Date.parse(start) < Date.parse(end);
}

function configurationPayload(configuration, fields, target) {
  const values = configuration.status === 'draft'
    ? fields
    : configuration;

  return {
    title: values.title,
    timezone: values.timezone,
    applications_open_at: values.applications_open_at ?? null,
    applications_close_at: values.applications_close_at ?? null,
    status: target,
    expected_version: configuration.version,
  };
}

function canTransitionCompetition(overview, target) {
  const config = overview?.configuration;

  if (overview?.can_manage !== true || !config ||
      !Number.isInteger(config.version) || config.version < 1 ||
      ['closed', 'archived'].includes(config.status) ||
      !Array.isArray(config.allowed_transitions) ||
      !config.allowed_transitions.includes(target) ||
      !['registration', 'review', 'final', 'closed'].includes(target)) {
    return false;
  }

  const index = COMPETITION_LIFECYCLE.indexOf(config.status);

  const reopening = config.status === 'review' &&
    target === 'registration';

  if (index < 0 ||
      (!reopening &&
        COMPETITION_LIFECYCLE[index + 1] !== target)) return false;

  if (reopening) {
    const start = Date.parse(config.applications_open_at);
    const end = Date.parse(config.applications_close_at);
    const now = Date.now();

    if (!Number.isFinite(start) ||
        !Number.isFinite(end) ||
        now < start || now >= end) return false;
  }

  if (target === 'registration') {
    return Boolean(config.active_consent_revision_id) &&
      validCompetitionFields(config, true);
  }

  return validCompetitionFields(config, true);
}

function canReviewApplication(overview, row, userId) {
  return overview?.can_manage === true &&
    overview.configuration?.status === 'review' &&
    Boolean(userId) &&
    Boolean(row?.id) &&
    row.user_id !== userId &&
    ['submitted', 'under_review'].includes(row.status);
}

function canAssignApplication(overview, row, expertId, approvedExperts) {
  return overview?.can_manage === true &&
    overview.configuration?.status === 'review' &&
    row?.status === 'admitted' &&
    Boolean(row.id) &&
    Boolean(expertId) &&
    Array.isArray(approvedExperts) &&
    approvedExperts.some(m =>
      m.user_id === expertId &&
      m.role_code === 'competition_expert' &&
      m.state === 'approved'
    );
}

function Configuration({ overview, act, revision }) {
  const configuration = overview.configuration;
  const [form, setForm] = useState(configuration);
  const [confirmation, setConfirmation] = useState(null);

  useEffect(() => {
    setForm(configuration);
    setConfirmation(null);
  }, [configuration, revision]);

  if (overview.can_manage !== true) {
    return <p className={BOX}>
      Нет подтверждённых полномочий оргкомитета этого конкурса.
    </p>;
  }

  const draft = configuration.status === 'draft';
  const stageIndex = COMPETITION_LIFECYCLE.indexOf(configuration.status);
  const fields = [
    'title', 'timezone', 'applications_open_at', 'applications_close_at',
  ];

  const dirty = draft && fields.some(key =>
    (form[key] ?? null) !== (configuration[key] ?? null)
  );

  const valid = validCompetitionFields(form);
  const periodReady = validCompetitionFields(configuration, true);

  const next = COMPETITION_LIFECYCLE[stageIndex + 1];

  const nextAllowed = canTransitionCompetition(overview, next);

  const reopenAllowed = configuration.status === 'review' &&
    canTransitionCompetition(overview, 'registration');

  const reopeningMessage =
    'Приём заявок будет открыт повторно. Ранее поданные заявки, назначения экспертов и оценки сохранятся. Оценивание будет приостановлено.';

  const criteria = configuration.criteria ?? [];

  const maximum = criteria.reduce((sum, criterion) =>
    sum + criterion.max, 0
  );

  const effects = {
    registration: 'Открывается этап приёма заявок. Название, сроки и часовой пояс будут зафиксированы.',
    review: 'Приём новых заявок прекращается. Оргкомитет сможет рассматривать работы и назначать экспертов.',
    final: 'Оценивание прекращается. Сервер проверит, что все заявки рассмотрены и оценки завершены.',
    closed: 'Конкурс закрывается. Сервер проверит наличие опубликованных результатов.',
  };

  function updateField(key, value) {
    if (!draft) return;
    setConfirmation(null);
    setForm(previous => ({ ...previous, [key]: value }));
  }

  function saveSettings() {
    if (!draft || !dirty || !valid) return;

    act(() => api.configure(
      configurationPayload(configuration, form, 'draft')
    ), 'Настройки конкурса сохранены');
  }

  function beginTransition(target = next) {
    if (dirty || !canTransitionCompetition(overview, target)) return;

    setConfirmation({
      target,
      version: configuration.version,
      status: configuration.status,
    });
  }

  function confirmTransition() {
    if (!confirmation || dirty ||
        confirmation.version !== configuration.version ||
        confirmation.status !== configuration.status ||
        !canTransitionCompetition(overview, confirmation.target)) {
      return;
    }

    const target = confirmation.target;

    act(async () => {
      await api.configure(
        configurationPayload(configuration, configuration, target)
      );
      setConfirmation(null);
    }, target === 'registration' && configuration.status === 'review' ? 'Приём заявок повторно открыт' : 'Этап конкурса изменён');
  }

  return <div data-competition-settings="true" className="space-y-5">
    <section className={BOX} data-competition-lifecycle="true">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            Жизненный цикл конкурса
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            Последовательное прохождение этапов
          </p>
        </div>
        <span className="rounded-full bg-blue-50 px-3 py-2 text-xs font-semibold text-blue-800">
          Версия настроек: {configuration.version}
        </span>
      </div>

      <ol className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {COMPETITION_LIFECYCLE.map((stage, index) => {
          const done = stageIndex >= 0 && index < stageIndex;
          const current = index === stageIndex;

          return <li key={stage}
            className={`flex flex-col items-center gap-2 rounded-xl border p-4 text-center ${
              done ? 'border-green-100 bg-green-50' :
              current ? 'border-blue-200 bg-blue-50' :
              'border-slate-100 bg-slate-50'
            }`}
          >
            <span className={`flex h-9 w-9 items-center justify-center rounded-full ${
              done ? 'bg-green-600 text-white' :
              current ? 'bg-blue-600 text-white' :
              'bg-slate-200 text-slate-500'
            }`}>
              {done ? <Check size={18}/> :
               current ? index + 1 : <LockKeyhole size={16}/>}
            </span>
            <span className="text-sm font-bold">
              {STAGES[stage]}
            </span>
            <span className="text-xs text-slate-500">
              {done ? 'Завершён' : current ? 'Текущий этап' : 'Ожидается'}
            </span>
          </li>;
        })}
      </ol>
    </section>

    <section className={BOX} data-competition-settings-fields="true">
      <div className="flex items-start gap-3">
        <span className="rounded-xl bg-blue-50 p-3 text-blue-600">
          <CalendarDays size={26}/>
        </span>
        <div>
          <h2 className="text-xl font-bold">Основные параметры</h2>
          <p className="mt-1 text-sm text-slate-500">
            Название, часовой пояс и сроки приёма заявок
          </p>
        </div>
      </div>

      {!draft && <p className="flex items-start gap-3 rounded-xl bg-slate-50 p-4 text-sm text-slate-700">
        <LockKeyhole size={18} className="shrink-0 text-slate-500"/>
        Основные параметры зафиксированы после открытия регистрации.
      </p>}

      <Field
        label="Название конкурса"
        value={form.title ?? ''}
        readOnly={!draft}
        onChange={e => updateField('title', e.target.value)}
      />

      <Field
        label="Часовой пояс конкурса (IANA)"
        value={form.timezone ?? ''}
        readOnly={!draft}
        onChange={e => updateField('timezone', e.target.value)}
      />

      <div className="grid gap-4 md:grid-cols-2">
        {[
          ['applications_open_at', 'Начало приёма заявок'],
          ['applications_close_at', 'Окончание приёма заявок'],
        ].map(([key, label]) => <div key={key} className="space-y-2">
          {draft
            ? <Field
                label={label}
                value={form[key] ?? ''}
                placeholder="2026-12-01T00:00:00+05:00"
                onChange={e => updateField(key, e.target.value || null)}
              />
            : <Field
                label={label}
                value={formatCompetitionDate(configuration[key], configuration.timezone)}
                readOnly
              />
          }

          {draft && <p className="text-xs text-slate-500">
            В часовом поясе конкурса: {formatCompetitionDate(form[key], form.timezone)}
          </p>}
        </div>)}
      </div>

      <p className="text-xs leading-5 text-slate-500">
        Время показывается в часовом поясе конкурса.
        {draft && ' При настройке дат укажите ISO 8601 с явным смещением UTC.'}
        {' '}Момент окончания не входит в период приёма.
      </p>

      {draft && <>
        {!valid && <p role="alert" className="text-sm text-red-700">
          Проверьте название, часовой пояс и даты. Начало должно быть раньше окончания.
        </p>}

        <button type="button" className={PRIMARY_BTN}
          disabled={!dirty || !valid}
          onClick={saveSettings}
        >
          Сохранить основные параметры
        </button>
      </>}

      <details className="rounded-xl bg-slate-50 p-3 text-xs text-slate-600">
        <summary className="cursor-pointer">Технические сведения о сроках</summary>
        <p className="mt-2 break-all">
          Начало: {configuration.applications_open_at ?? 'Не задано'}
        </p>
        <p className="mt-1 break-all">
          Окончание: {configuration.applications_close_at ?? 'Не задано'}
        </p>
      </details>
    </section>

    <section className={BOX} data-competition-stage-transition="true">
      <h2 className="text-xl font-bold">Управление этапом конкурса</h2>

      <p className="text-sm text-slate-600">
        Текущий этап: <b>{STAGES[configuration.status] ?? 'Неизвестен'}</b>
      </p>

      {(nextAllowed || reopenAllowed) ? <>
        {nextAllowed && <>
        <div className="rounded-xl border border-amber-100 bg-amber-50 p-4 text-sm leading-6 text-amber-900">
          <p className="font-bold">Следующий этап: {STAGES[next]}</p>
          <p className="mt-2">{effects[next]}</p>
          <p className="mt-2">Повторное открытие приёма возможно на этапе рассмотрения работ, если установленный срок ещё не истёк.</p>
          {next === 'review' && <p className="mt-2">
            Переход прекращает приём заявок даже до плановой даты окончания.
          </p>}
        </div>

        <button type="button" className={PRIMARY_BTN}
          disabled={dirty || Boolean(confirmation)}
          onClick={() => beginTransition(next)}
        >
          Перейти: {STAGES[next]}
        </button>

        </>}

        {reopenAllowed && <div
          data-competition-reopen-registration="true"
          className="space-y-3 rounded-xl border border-blue-200 bg-blue-50 p-4"
        >
          <h3 className="font-bold text-slate-900">
            Повторное открытие приёма заявок
          </h3>
          <p className="text-sm leading-6 text-slate-700">
            {reopeningMessage}
          </p>
          <button type="button" className={PRIMARY_BTN}
            disabled={dirty || Boolean(confirmation)}
            onClick={() => beginTransition('registration')}
          >
            Повторно открыть приём заявок
          </button>
        </div>}

        {confirmation && <div
          data-stage-confirmation="true"
          className="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-4"
        >
          <p className="font-bold text-amber-900">
            Подтвердите переход на этап «{STAGES[confirmation.target]}».
          </p>
          <p className="text-sm text-amber-900">
            {confirmation.target === 'registration' && configuration.status === 'review' ? reopeningMessage : effects[confirmation.target]} Сервер повторно проверит допустимость операции.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={PRIMARY_BTN}
              onClick={confirmTransition}
            >
              Подтвердить переход
            </button>
            <button type="button" className={BTN}
              onClick={() => setConfirmation(null)}
            >
              Отмена
            </button>
          </div>
        </div>}
      </> : <p className="rounded-xl bg-slate-50 p-4 text-sm text-slate-600">
        {draft && (!periodReady || !configuration.active_consent_revision_id)
          ? 'Сначала сохраните корректные сроки и настройте тестовое согласие.'
          : 'Разрешённого перехода через текущие настройки нет.'}
      </p>}

      {dirty && <p className="text-sm text-amber-800">
        Сначала сохраните изменённые основные параметры.
      </p>}
    </section>

    <section className={BOX} data-competition-settings-consent="true">
      <h2 className="text-xl font-bold">Согласие участников</h2>
      <p className="text-sm text-slate-600">
        {configuration.active_consent_revision_id
          ? 'Тестовая редакция согласия настроена.'
          : 'Действующая редакция согласия ещё не настроена.'}
      </p>
      {draft && <button type="button" className={BTN}
        disabled={dirty}
        onClick={() => {
          if (window.confirm('Установить новую тестовую редакцию согласия?')) {
            act(() => api.installTestConsent(), 'Установлена новая тестовая редакция согласия');
          }
        }}
      >
        Установить тестовое согласие
      </button>}
      <p className="text-xs text-slate-500">
        Демонстрационное согласие не является юридически утверждённым документом.
      </p>
    </section>

    <section className={BOX} data-competition-settings-criteria="true">
      <div className="flex items-start gap-3">
        <span className="rounded-xl bg-blue-50 p-3 text-blue-600">
          <Trophy size={26}/>
        </span>
        <div>
          <h2 className="text-xl font-bold">Критерии оценивания</h2>
          <p className="mt-1 text-sm text-slate-500">
            Тестовая методика, полученная от сервера
          </p>
        </div>
      </div>

      <div className="divide-y divide-slate-100 rounded-xl border border-slate-200">
        {criteria.map(criterion =>
          <div key={criterion.code}
            className="flex items-center justify-between gap-3 p-4 text-sm"
          >
            <span>{criterion.label}</span>
            <b>0–{criterion.max}</b>
          </div>
        )}
      </div>

      <div className="flex items-center justify-between rounded-xl bg-blue-50 p-4">
        <span className="font-semibold">Максимальный балл</span>
        <span className="text-2xl font-black text-blue-700">{maximum}</span>
      </div>

      <p className="text-xs text-slate-500">
        Методика доступна для просмотра. Официальные критерии не утверждены.
      </p>
    </section>
  </div>;
}

function CommitteeHeader({ user, publicSnapshot, settings = false }) {
  const hero = competitionHero(publicSnapshot, Date.now());

  return (
    <div
      data-committee-header="true"
      className="rounded-2xl border border-slate-200 bg-white px-4 py-4 sm:px-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
            <ShieldCheck size={24}/>
          </div>

          <div className="min-w-0">
            <p className="text-xs font-semibold text-blue-700">
              Учитель дистанционного образования
            </p>

            <h1 className="text-xl font-black text-slate-900 sm:text-2xl">
              {settings ? 'Настройки конкурса' : 'Кабинет оргкомитета'}
            </h1>

            {user?.full_name && (
              <p className="mt-1 break-words text-xs text-slate-500">
                {user.full_name}
              </p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className={
            hero.open
              ? 'rounded-full bg-green-100 px-3 py-1 text-xs font-semibold text-green-800'
              : 'rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700'
          }>
            {hero.status}
          </span>

          {hero.period && (
            <span className="inline-flex items-center gap-2 text-xs font-medium text-slate-600">
              <CalendarDays size={16}/>
              {hero.period}
            </span>
          )}
        </div>
      </div>

      <p className="mt-3 text-xs text-slate-500">
        {hero.timezone && ('Часовой пояс: ' + hero.timezone + '. ')}
        Демонстрационный режим конкурса.
      </p>
    </div>
  );
}


const APPROVE_BTN = 'inline-flex items-center justify-center gap-2 rounded-xl bg-green-700 px-4 py-2.5 text-sm font-bold text-white hover:bg-green-800 disabled:opacity-40';

const PRIMARY_BTN = 'inline-flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-bold text-white hover:bg-blue-700 disabled:opacity-40';

const DANGER_BTN = 'inline-flex items-center justify-center gap-2 rounded-xl border border-red-200 bg-white px-4 py-2.5 text-sm font-bold text-red-700 hover:bg-red-50 disabled:opacity-40';

const MEMBER_FILTERS = [
  ['pending', 'Ожидают решения'],
  ['approved', 'Одобренные'],
  ['rejected', 'Отклонённые'],
  ['revoked', 'Отозванные'],
  ['', 'Все'],
];

function CommitteeStatus({ state }) {
  const tone =
    state === 'approved' || state === 'admitted'
      ? 'bg-green-100 text-green-800'
      : state === 'pending' || state === 'submitted' || state === 'under_review'
        ? 'bg-amber-100 text-amber-900'
        : state === 'rejected' || state === 'revoked'
          ? 'bg-red-100 text-red-800'
          : 'bg-slate-100 text-slate-700';

  return <span className={`inline-flex rounded-full px-3 py-1 text-xs font-semibold ${tone}`}>
    {STATES[state] ?? 'Статус уточняется'}
  </span>;
}

function CommitteeDecision({
  decision,
  onChange,
  onCancel,
  onConfirm,
}) {
  const adverse = ['rejected', 'revoked'].includes(decision.state);

  const titles = {
    approved: 'Подтверждение допуска',
    admitted: 'Подтверждение конкурсной заявки',
    rejected: 'Отклонение',
    revoked: 'Отзыв допуска',
  };

  return <div className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
    <h4 className="font-bold text-slate-900">
      {titles[decision.state]}
    </h4>

    <p className="text-sm text-slate-600 break-words">
      {decision.subject}
    </p>

    <label className="block text-sm font-semibold text-slate-700">
      {adverse ? 'Причина решения (обязательно)' : 'Комментарий (необязательно)'}

      <textarea
        className={`${INPUT} min-h-20`}
        value={decision.reason}
        required={adverse}
        maxLength={2048}
        onChange={e => onChange(e.target.value)}
      />
    </label>

    <div className="flex flex-wrap gap-2">
      <button
        type="button"
        className={adverse ? DANGER_BTN : APPROVE_BTN}
        disabled={adverse && !decision.reason.trim()}
        onClick={onConfirm}
      >
        Подтвердить решение
      </button>

      <button type="button" className={BTN} onClick={onCancel}>
        Отмена
      </button>
    </div>
  </div>;
}

function ExpertAppointments({ overview, act }) {
  const [query, setQuery] = useState('');
  const [matches, setMatches] = useState(null);

  const allowed = overview.can_manage === true &&
    ['draft', 'registration', 'review'].includes(overview.configuration?.status);

  function search() {
    if (!allowed || query.trim().length < 2) return;
    act(async () => {
      setMatches(null);
      setMatches(await api.expertCandidates(query.trim()));
    }, 'Поиск пользователей завершён', false);
  }

  return <section
    id="committee-experts"
    data-committee-experts="true"
    className={`${BOX} scroll-mt-28`}
  >
    <div className="flex items-start gap-3">
      <div className="rounded-xl bg-blue-50 p-3 text-blue-600">
        <UserRound size={25}/>
      </div>
      <div>
        <h2 className="text-xl font-bold text-slate-900">
          Назначение экспертов
        </h2>
        <p className="mt-1 text-sm text-slate-500">
          Формирование экспертной комиссии
        </p>
      </div>
    </div>

    

    {allowed ? <div className="space-y-3 rounded-xl border border-slate-200 p-4">
      <h3 className="font-bold">Добавить эксперта</h3>

      <Field
        label="Поиск зарегистрированного пользователя"
        placeholder="ФИО или электронная почта"
        value={query}
        maxLength={120}
        onChange={e => {
          setQuery(e.target.value);
          setMatches(null);
        }}
      />

      <button
        type="button"
        className={PRIMARY_BTN}
        disabled={query.trim().length < 2}
        onClick={search}
      >
        Найти пользователя
      </button>

      {matches?.length === 0 &&
        <p className="text-sm text-slate-500">
          Подходящие пользователи не найдены.
        </p>
      }

      {matches?.map(person =>
        <div key={person.user_id}
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-4"
        >
          <div className="min-w-0">
            <p className="font-bold break-words">
              {person.full_name || person.email}
            </p>
            <p className="text-sm text-slate-500 break-all">{person.email}</p>
          </div>
          <button
            type="button"
            className={APPROVE_BTN}
            onClick={() => {
              if (!window.confirm(
                `Назначить ${person.full_name || person.email} экспертом конкурса?`
              )) return;

              act(
                () => api.appointExpert(person.user_id),
                'Эксперт назначен'
              );
            }}
          >
            Назначить экспертом
          </button>
        </div>
      )}
    </div> : <p className="rounded-xl bg-slate-50 p-4 text-sm">
      Назначение новых экспертов на текущем этапе недоступно.
    </p>}

    </section>;
}

function Organizer({ overview, act, revision, userId , committeePane = 'participants' }) {
  const [registrationDetailOpen, setRegistrationDetailOpen] = useState(false);

  const [members, setMembers] = useState(null);
  const [memberError, setMemberError] = useState('');
  const [memberState, setMemberState] = useState('');
  const [memberRole, setMemberRole] = useState('');
  const [memberSearch, setMemberSearch] = useState('');

  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [appSnapshot, setAppSnapshot] = useState(null);
  const [appError, setAppError] = useState(null);

  const [experts, setExperts] = useState({});
  const [detail, setDetail] = useState(null);
  const [history, setHistory] = useState(null);
  const [decision, setDecision] = useState(null);

  const [preview, setPreview] = useState(null);
  const [confirmPublish, setConfirmPublish] = useState(false);

  const allowed = overview.can_manage === true;
  const reviewStage = overview.configuration?.status === 'review';

  const appKey = JSON.stringify([q, status, revision]);

  useEffect(() => {
    if (!allowed) return undefined;

    let alive = true;

    api.memberships().then(rows => {
      if (!alive) return;
      if (!Array.isArray(rows) || rows.some(m =>
        typeof m.has_registration_form !== 'boolean'
      )) {
        throw new Error('Membership registration contract mismatch');
      }

      setMembers(rows);
      setMemberError('');
    }).catch(e => {
      if (!alive) return;
      setMembers(null);
      setMemberError(workspaceError(e));
    });

    return () => { alive = false; };
  }, [allowed, revision]);

  useEffect(() => {
    if (!allowed) return undefined;

    let alive = true;

    api.applications(q, status).then(rows => {
      if (!alive) return;
      setAppSnapshot({ key: appKey, rows });
      setAppError(null);
    }).catch(e => {
      if (!alive) return;
      setAppSnapshot(null);
      setAppError({ key: appKey, message: workspaceError(e) });
    });

    return () => { alive = false; };
  }, [allowed, q, status, revision, appKey]);

  if (!allowed) {
    return <p className={BOX}>
      Кабинет доступен только при подтверждённых полномочиях оргкомитета.
    </p>;
  }

  const allMembers = members ?? [];

  const rows = allMembers.filter(m =>
    committeePane === 'participants'
      ? m.role_code === 'competition_participant' &&
        m.has_registration_form === false
      : m.role_code !== 'competition_participant'
  );

  const applications = appSnapshot?.key === appKey
    ? appSnapshot.rows
    : null;

  const currentAppError = appError?.key === appKey
    ? appError.message
    : '';

  const count = (role, state) =>
    rows.filter(m =>
      (!role || m.role_code === role) &&
      (!state || m.state === state)
    ).length;

  const pending = count('', 'pending');

  const approvedExperts = allMembers.filter(m =>
    m.state === 'approved' &&
    m.role_code === 'competition_expert'
  );

  const search = memberSearch.trim().toLocaleLowerCase('ru-RU');

  const visibleMembers = rows
    .filter(m =>
      (!memberState || m.state === memberState) &&
      (!memberRole || m.role_code === memberRole) &&
      (!search || `${m.full_name ?? ''} ${m.email ?? ''}`
        .toLocaleLowerCase('ru-RU').includes(search))
    )
    .sort((a, b) => {
      const byPending =
        Number(b.state === 'pending') -
        Number(a.state === 'pending');

      return byPending ||
        String(a.full_name ?? '').localeCompare(
          String(b.full_name ?? ''), 'ru-RU'
        );
    });

  const cards = [
    [CalendarDays, 'Ожидают решения', pending, 'amber'],
    
    [ClipboardList, 'Эксперты', approvedExperts.length, 'blue'],
    [ShieldCheck, 'Оргкомитет', count('competition_committee', 'approved'), 'blue'],
  ];

  function beginDecision(kind, row, state) {
    if (kind === 'membership' &&
        !rows.some(m => m.id === row.id)) return;
    if (kind === 'application' &&
        (!canReviewApplication(overview, row, userId) ||
         !['admitted', 'rejected'].includes(state))) return;

    setDecision({
      kind,
      id: row.id,
      version: row.version,
      state,
      subject: row.full_name || row.email || row.id,
      reason: '',
    });
  }

  function confirmDecision(row) {
    const current = decision;

    if (!current || current.id !== row.id ||
        current.version !== row.version) {
      return;
    }

    if (['rejected', 'revoked'].includes(current.state)
        && !current.reason.trim()) {
      return;
    }

    if (current.kind === 'membership') {
      if (row.user_id === userId || !rows.some(m => m.id === row.id)) return;

      act(async () => {
        await api.decideMembership(row.id, {
          state: current.state,
          expected_version: row.version,
          reason: current.reason.trim(),
        });

        setDecision(null);
      }, 'Решение о допуске сохранено');
    } else {
      if (current.kind !== 'application' ||
          !canReviewApplication(overview, row, userId) ||
          !['admitted', 'rejected'].includes(current.state)) return;

      act(async () => {
        await api.review(row.id, {
          status: current.state,
          expected_version: row.version,
          reason: current.reason.trim(),
        });

        setDecision(null);
      }, 'Решение по заявке сохранено');
    }
  }

  function decisionPanel(row, kind) {
    if (decision?.kind !== kind || decision.id !== row.id) {
      return null;
    }

    if (kind === 'application' &&
        !canReviewApplication(overview, row, userId)) {
      return null;
    }

    if (decision.version !== row.version) {
      return <p role="alert" className="mt-3 text-sm text-red-700">
        Данные изменились. Обновите страницу и выберите решение повторно.
      </p>;
    }

    return <CommitteeDecision
      decision={decision}
      onChange={reason => setDecision(d => ({ ...d, reason }))}
      onCancel={() => setDecision(null)}
      onConfirm={() => confirmDecision(row)}
    />;
  }

  const finalStage = overview.configuration?.status === 'final';

  const membershipSection = <section
      id="committee-members"
      data-committee-members="true"
      className={`${BOX} scroll-mt-28`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            {committeePane === 'participants' ? 'Ранее оформленные допуски' : 'Полномочия команды'}
          </h2>

          <p className="mt-1 text-sm text-slate-500">
            {committeePane === 'participants' ? 'Допуски, оформленные до введения регистрационной анкеты' : 'Организаторы и эксперты конкурса'}
          </p>
        </div>

        {members !== null && pending > 0 &&
          <span className="rounded-full bg-amber-100 px-3 py-2 text-xs font-bold text-amber-900">
            Ожидают решения: {pending}
          </span>
        }
      </div>

      <div className="flex flex-wrap gap-2">
        {MEMBER_FILTERS.map(([value, title]) =>
          <button
            key={value || 'all'}
            type="button"
            aria-pressed={memberState === value}
            className={memberState === value ? PRIMARY_BTN : BTN}
            onClick={() => {
              setMemberState(value);
              setDecision(null);
              setHistory(null);
            }}
          >
            {title}
            {members !== null && ` (${count('', value)})`}
          </button>
        )}
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <Field
          label="Поиск пользователя"
          placeholder="ФИО или электронная почта"
          value={memberSearch}
          onChange={e => {
            setMemberSearch(e.target.value);
            setDecision(null);
          }}
        />

        {committeePane === 'team' && (<label className="block text-sm font-semibold text-slate-700">
          Конкурсная роль

          <select
            className={INPUT}
            value={memberRole}
            onChange={e => {
              setMemberRole(e.target.value);
              setDecision(null);
              setHistory(null);
            }}
          >
            <option value="">Все роли</option>

            {Object.entries(ROLE).filter(([code]) => code !== 'competition_participant').map(([code, title]) =>
              <option key={code} value={code}>{title}</option>
            )}
          </select>
        </label>)}
      </div>

      {memberError &&
        <p role="alert" className="rounded-xl bg-red-50 p-4 text-sm text-red-800">
          {memberError}
        </p>
      }

      {members === null && !memberError &&
        <p role="status" className="text-sm text-slate-500">
          Загрузка запросов…
        </p>
      }

      {members !== null && visibleMembers.length === 0 &&
        <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center">
          <p className="font-semibold text-slate-700">
            {memberState === 'pending' && !search && !memberRole
              ? 'Нет запросов, ожидающих решения'
              : 'Пользователи не найдены'}
          </p>

          <p className="mt-2 text-sm text-slate-500">
            Измените параметры поиска или фильтры.
          </p>
        </div>
      }

      {visibleMembers.map(m =>
        <article
          key={m.id}
          className="rounded-xl border border-slate-200 bg-white p-4"
        >
          <div className="flex flex-wrap items-start gap-3">
            <div className="rounded-xl bg-blue-50 p-3 text-blue-600">
              <UserRound size={22}/>
            </div>

            <div className="min-w-0 flex-1">
              <p className="break-words font-bold text-slate-900">
                {m.full_name}
              </p>

              <p className="mt-1 break-all text-sm text-slate-500">
                {m.email}
              </p>

              <div className="mt-2 flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-slate-700">
                  {ROLE[m.role_code] ?? m.role_code}
                </span>

                <CommitteeStatus state={m.state}/>
              </div>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap gap-2">
            {m.user_id !== userId && m.state === 'pending' && <>
              <button
                type="button"
                className={APPROVE_BTN}
                onClick={() => beginDecision('membership', m, 'approved')}
              >
                <Check size={16}/> Одобрить
              </button>

              <button
                type="button"
                className={DANGER_BTN}
                onClick={() => beginDecision('membership', m, 'rejected')}
              >
                Отклонить
              </button>
            </>}

            {m.user_id !== userId && m.state === 'approved' &&
              <button
                type="button"
                className={DANGER_BTN}
                onClick={() => beginDecision('membership', m, 'revoked')}
              >
                Отозвать допуск
              </button>
            }

            <button
              type="button"
              className={BTN}
              onClick={() => {
                if (history?.id === m.id) {
                  setHistory(null);
                } else {
                  act(async () => {
                    const events = await api.history(m.id);
                    setHistory({ id: m.id, events });
                  }, 'История решений загружена', false);
                }
              }}
            >
              {history?.id === m.id ? 'Закрыть историю' : 'История решений'}
            </button>
          </div>

          {m.user_id === userId &&
            <p className="mt-3 text-xs text-slate-500">
              Ваша учётная запись. Собственные допуски здесь не изменяются.
            </p>
          }

          {decisionPanel(m, 'membership')}

          {history?.id === m.id &&
            <div className="mt-4 space-y-3 rounded-xl bg-slate-50 p-4">
              <h4 className="font-bold">История решений</h4>

              {history.events.length === 0 &&
                <p className="text-sm text-slate-500">
                  История пока пуста.
                </p>
              }

              {history.events.map((h, i) =>
                <div key={h.id ?? i} className="text-sm">
                  <CommitteeStatus state={h.new_state}/>

                  <p className="mt-1 text-slate-500">
                    {new Date(h.occurred_at).toLocaleString('ru-RU', {
                      timeZone: overview.configuration.timezone
                    })}
                  </p>

                  {h.reason &&
                    <p className="mt-1 break-words text-slate-700">{h.reason}</p>
                  }
                </div>
              )}
            </div>
          }
        </article>
      )}
    </section>;

  return <>
    {committeePane === 'participants' && <>
{allowed && (
      <CommitteeRegistrationRegistry
        userId={userId}
        revision={revision}
        act={act}
       onDetailOpenChange={setRegistrationDetailOpen} />
    )}
    {!registrationDetailOpen && membershipSection}
    </>}
    {committeePane === 'team' && <>
<section
      data-committee-dashboard="true"
      className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3"
    >
      {cards.map(([Icon, title, value, tone]) =>
        <div key={title}
          className="rounded-2xl border border-slate-200 bg-white p-5"
        >
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm font-semibold text-slate-600">
              {title}
            </span>

            <span className={`rounded-xl p-3 ${
              tone === 'amber'
                ? 'bg-amber-50 text-amber-700'
                : 'bg-blue-50 text-blue-600'
            }`}>
              <Icon size={22}/>
            </span>
          </div>

          <p className={`mt-4 text-3xl font-black ${
            tone === 'amber'
              ? 'text-amber-700'
              : 'text-slate-900'
          }`}>
            {members === null ? '—' : value}
          </p>
        </div>
      )}
    </section>
<ExpertAppointments overview={overview} act={act} />
{membershipSection}
    </>}
    {committeePane === 'applications' && <>
<section
      id="committee-applications"
      data-committee-applications="true"
      className={`${BOX} scroll-mt-28`}
    >
      <div className="flex items-start gap-3">
        <div className="rounded-xl bg-blue-50 p-3 text-blue-600">
          <ClipboardList size={25}/>
        </div>

        <div>
          <h2 className="text-xl font-bold">
            Конкурсные заявки
          </h2>

          <p className="mt-1 text-sm text-slate-500">
            Просмотр работ, решения о допуске и назначение экспертов
          </p>
        </div>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <Field
          label="Поиск по заявкам"
          placeholder="Поиск участника или организации"
          value={q}
          onChange={e => {
            setQ(e.target.value);
            setDetail(null);
            setDecision(null);
          }}
        />

        <label className="block text-sm font-semibold text-slate-700">
          Состояние заявки

          <select
            className={INPUT}
            value={status}
            onChange={e => {
              setStatus(e.target.value);
              setDecision(null);
              setDetail(null);
            }}
          >
            <option value="">Все заявки</option>

            {['draft', 'submitted', 'under_review', 'admitted', 'rejected'].map(s =>
              <option key={s} value={s}>{STATES[s]}</option>
            )}
          </select>
        </label>
      </div>

      {currentAppError &&
        <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-800">
          {currentAppError}
        </p>
      }

      {applications === null && !currentAppError &&
        <p role="status" className="text-sm text-slate-500">
          Загрузка конкурсных заявок…
        </p>
      }

      {applications !== null &&
        <p className="text-sm text-slate-500">
          Найдено заявок: {applications.length}
        </p>
      }

      {applications?.length === 0 &&
        <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center">
          <ClipboardList size={32} className="mx-auto text-slate-400"/>

          <p className="mt-3 font-semibold text-slate-700">
            {q || status ? 'Заявки по фильтрам не найдены' : 'Конкурсных заявок пока нет'}
          </p>

          <p className="mt-2 text-sm text-slate-500">
            Здесь будут отображаться заявки участников, доступные оргкомитету.
          </p>
        </div>
      }

      {!reviewStage && <div
        data-review-stage-locked="true"
        className="flex items-start gap-3 rounded-xl bg-slate-50 p-4 text-sm text-slate-700"
      >
        <LockKeyhole size={18} className="shrink-0 text-slate-500"/>
        <div>
          <p className="font-semibold">Рассмотрение заявок недоступно</p>
          <p className="mt-1">
            Решения о допуске работ и назначение экспертов доступны только
            на этапе рассмотрения и оценивания.
            Анкеты и материалы можно просматривать.
          </p>
        </div>
      </div>}

      {applications?.map(a =>
        <article key={a.id}
          className="space-y-3 rounded-xl border border-slate-200 p-4"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="break-words font-bold text-slate-900">
                {a.full_name}
              </p>

              <p className="mt-1 break-words text-sm text-slate-600">
                {a.organization_name} · {a.position}
              </p>
            </div>

            <CommitteeStatus state={a.status}/>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={BTN}
              onClick={() => act(async () => {
                setDetail({ id: a.id, data: await api.detail(a.id) });
              }, 'Анкета загружена', false)}
            >
              Анкета и материалы
            </button>

            {['submitted', 'under_review'].includes(a.status) && <>
              <button
                type="button"
                className={APPROVE_BTN}
                disabled={!canReviewApplication(overview, a, userId)}
                onClick={() => beginDecision('application', a, 'admitted')}
              >
                Допустить заявку
              </button>

              <button
                type="button"
                className={DANGER_BTN}
                disabled={!canReviewApplication(overview, a, userId)}
                onClick={() => beginDecision('application', a, 'rejected')}
              >
                Отклонить заявку
              </button>
            </>}
          </div>

          {decisionPanel(a, 'application')}

          {a.status === 'admitted' &&
            <div className="rounded-xl bg-blue-50 p-4">
              <h4 className="font-semibold text-slate-800">
                Назначение эксперта
              </h4>

              {approvedExperts.length === 0 &&
                <p className="mt-2 text-sm text-slate-600">
                  {members === null
                    ? 'Список экспертов недоступен.'
                    : 'Пока нет подтверждённых экспертов.'}
                </p>
              }

              <select
                aria-label="Эксперт для заявки"
                disabled={!reviewStage || members === null}
                className={INPUT}
                value={experts[a.id] ?? ''}
                onChange={e => setExperts(v => ({
                  ...v,
                  [a.id]: e.target.value
                }))}
              >
                <option value="">Выберите эксперта</option>

                {approvedExperts.map(m =>
                  <option key={m.id} value={m.user_id}>
                    {m.full_name}
                  </option>
                )}
              </select>

              <button
                type="button"
                className={`${PRIMARY_BTN} mt-3`}
                disabled={
                  members === null ||
                  !canAssignApplication(overview, a, experts[a.id], approvedExperts)
                }
                onClick={() => {
                  if (!canAssignApplication(overview, a, experts[a.id], approvedExperts)) return;
                  act(
                    () => api.assign(a.id, experts[a.id]),
                    'Эксперт назначен'
                  );
                }}
              >
                Назначить эксперта
              </button>
            </div>
          }

          {detail?.id === a.id &&
            <div className="space-y-3 rounded-xl bg-slate-50 p-4">
              <h4 className="font-bold">Анкета участника</h4>

              <dl className="grid gap-3 sm:grid-cols-2 text-sm">
                <div>
                  <dt className="text-slate-500">Должность</dt>
                  <dd className="font-medium">{detail.data.application.position}</dd>
                </div>

                <div>
                  <dt className="text-slate-500">Организация</dt>
                  <dd className="font-medium">{detail.data.application.organization_name}</dd>
                </div>

                <div>
                  <dt className="text-slate-500">Муниципалитет</dt>
                  <dd className="font-medium">{detail.data.application.municipality}</dd>
                </div>
              </dl>

              <h4 className="font-semibold">Конкурсные материалы</h4>

              <Files materials={detail.data.materials} act={act}/>

              <button type="button" className={BTN}
                onClick={() => setDetail(null)}
              >
                Закрыть анкету
              </button>
            </div>
          }
        </article>
      )}
    </section>
    </>}
    {committeePane === 'results' && <>
<section
      id="committee-results"
      data-committee-results="true"
      className={`${BOX} scroll-mt-28`}
    >
      <div className="flex items-start gap-3">
        <div className="rounded-xl bg-blue-50 p-3 text-blue-600">
          <Trophy size={25}/>
        </div>

        <div>
          <h2 className="text-xl font-bold">
            Результаты конкурса
          </h2>

          <p className="mt-1 text-sm text-slate-500">
            Расчёт рейтинга и публикация тестовых результатов
          </p>
        </div>
      </div>

      {!finalStage &&
        <p className="rounded-xl bg-slate-50 p-4 text-sm leading-6 text-slate-600">
          Публикация пока недоступна.
          Сначала завершите оценивание всех допущенных работ,
          затем переведите конкурс на этап утверждения результатов.
        </p>
      }

      <button
        type="button"
        className={BTN}
        onClick={() => act(async () => {
          setPreview(null);
          setConfirmPublish(false);
          setPreview(await api.preview());
        }, 'Рейтинг рассчитан', false)}
      >
        Рассчитать тестовый рейтинг
      </button>

      {preview &&
        <div className="overflow-x-auto rounded-xl border border-slate-200">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50">
              <tr>
                <th scope="col" className="p-3">Место</th>
                <th scope="col" className="p-3">Код работы</th>
                <th scope="col" className="p-3">Балл</th>
              </tr>
            </thead>

            <tbody>
              {(preview.rows ?? []).map(r =>
                <tr key={r.work_code} className="border-t border-slate-200">
                  <td className="p-3 font-bold">{r.rank}</td>
                  <td className="p-3">{r.work_code}</td>
                  <td className="p-3">{r.score}</td>
                </tr>
              )}
            </tbody>
          </table>

          {preview.rows?.length === 0 &&
            <p className="p-4 text-sm text-slate-500">
              Нет строк рейтинга.
            </p>
          }
        </div>
      }

      <button
        type="button"
        className={PRIMARY_BTN}
        disabled={!finalStage || !preview || confirmPublish}
        onClick={() => setConfirmPublish(true)}
      >
        Утвердить и опубликовать тестовые результаты
      </button>

      {confirmPublish && finalStage &&
        <div className="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-4">
          <p className="font-semibold text-amber-900">
            Подтвердите публикацию тестового рейтинга.
          </p>

          <p className="text-sm text-amber-900">
            Сервер повторно проверит готовность результатов.
            Это не официальные итоги конкурса.
          </p>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={PRIMARY_BTN}
              onClick={() => act(async () => {
                await api.publish();
                setConfirmPublish(false);
              }, 'Тестовые результаты опубликованы')}
            >
              Подтвердить публикацию
            </button>

            <button type="button" className={BTN}
              onClick={() => setConfirmPublish(false)}
            >
              Отмена
            </button>
          </div>
        </div>
      }
    </section>
    </>}
</>;
}

function ExpertHeader({ user, publicSnapshot }) {
  const hero = competitionHero(publicSnapshot, Date.now());
  const status = publicSnapshot?.configuration?.status;

  return <div
    data-expert-header="true"
    className="rounded-2xl bg-gradient-to-br from-blue-50 to-sky-100 p-5 sm:p-8"
  >
    <div className="flex items-start justify-between gap-5">
      <div className="min-w-0">
        <p className="mb-3 text-xs font-extrabold tracking-wider text-blue-700">
          УЧИТЕЛЬ ДИСТАНЦИОННОГО ОБРАЗОВАНИЯ
        </p>

        <h1 className="text-2xl font-black tracking-tight text-slate-900 sm:text-4xl">
          Кабинет эксперта
        </h1>

        <p className="mt-3 text-sm text-slate-600 sm:text-base">
          Рассмотрение и оценивание конкурсных работ
        </p>

        {user?.full_name && <p className="mt-2 text-sm font-medium text-slate-700">
          {user.full_name}
        </p>}

        <div className="mt-5 flex flex-wrap items-center gap-3">
          <span className={`inline-flex items-center gap-2 rounded-full px-3 py-2 text-xs font-bold ${
            hero.open || status === 'review'
              ? 'bg-green-100 text-green-800'
              : 'bg-slate-200 text-slate-700'
          }`}>
            <span className="h-2 w-2 rounded-full bg-current"/>
            {status === 'registration' ? hero.status : STAGES[status] ?? hero.status}
          </span>

          {hero.period &&
            <span className="inline-flex items-center gap-2 text-sm font-semibold text-slate-700">
              <CalendarDays size={18} className="text-blue-600"/>
              {hero.period}
            </span>
          }
        </div>

        <p className="mt-3 text-xs text-slate-500">
          {hero.timezone && `Часовой пояс: ${hero.timezone}. `}
          Демонстрационный режим конкурса.
        </p>
      </div>

      <div className="hidden shrink-0 rounded-2xl bg-white p-5 text-blue-600 shadow-sm sm:block">
        <ShieldCheck size={36}/>
      </div>
    </div>
  </div>;
}


function Expert({ overview, act, revision }) {
  const [assignments, setAssignments] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [filter, setFilter] = useState('all');
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [scores, setScores] = useState({});
  const [comment, setComment] = useState('');
  const [dirty, setDirty] = useState(false);
  const [confirmFinal, setConfirmFinal] = useState(false);

  const allowed = overview.can_assess === true;
  const review = overview.configuration?.status === 'review';

  useEffect(() => {
    let alive = true;

    if (!allowed) return () => { alive = false; };

    api.assignments().then(rows => {
      if (alive) setAssignments(rows);
    }).catch(error => {
      if (alive) setLoadError(workspaceError(error));
    });

    return () => { alive = false; };
  }, [allowed, revision]);

  if (!allowed) return <section className={BOX}>
    <h2 className="text-xl font-bold">Кабинет эксперта</h2>
    <p>Полномочия эксперта предоставляет администратор или организатор конкурса.</p>
  </section>;

  const rows = assignments ?? [];
  const completed = rows.filter(j => j.finalized === true).length;
  const pending = rows.filter(j => j.finalized === false).length;

  const active = rows.find(j => j.id === selected);
  const criteria = active?.criteria ?? [];

  const editable = Boolean(review && active && active.finalized === false);

  const scoreValid = c => {
    const raw = scores[c.code];
    if (raw === undefined || raw === null || String(raw).trim() === '') return false;
    const value = Number(raw);
    return Number.isInteger(value) &&
      Number.isFinite(c.max) &&
      value >= 0 && value <= c.max;
  };

  const valid = criteria.length > 0 && criteria.every(scoreValid);

  const total = criteria.reduce(
    (sum, c) => sum + (scoreValid(c) ? Number(scores[c.code]) : 0),
    0
  );

  const maximum = criteria.reduce((sum, c) => sum + c.max, 0);

  const visible = rows.filter(j =>
    filter === 'all' ||
    (filter === 'pending' && j.finalized === false) ||
    (filter === 'completed' && j.finalized === true)
  );

  function openWork(j) {
    if (j.id === selected && detail) return;

    if (dirty && !window.confirm('Несохранённые оценки будут потеряны. Открыть другую работу?')) {
      return;
    }

    act(async () => {
      const loaded = await api.detail(j.application_id);
      setSelected(j.id);
      setDetail(loaded);
      setScores(Object.fromEntries(
        j.criteria.map(c => [
          c.code,
          j.scores?.[c.code] === undefined || j.scores?.[c.code] === null
            ? ''
            : String(j.scores[c.code])
        ])
      ));
      setComment(j.comment ?? '');
      setDirty(false);
      setConfirmFinal(false);
    }, 'Конкурсная работа загружена', false);
  }

  function save(finalized) {
    if (!editable || !valid || !detail) return;
    if (finalized && !confirmFinal) return;

    const payload = {
      expected_version: active.version,
      scores: Object.fromEntries(
        criteria.map(c => [c.code, Number(scores[c.code])])
      ),
      comment,
      finalized
    };

    act(
      () => api.score(active.id, payload),
      finalized ? 'Оценивание завершено' : 'Черновик оценки сохранён'
    );
  }

  return <>
    <section
      data-expert-dashboard="true"
      className="grid gap-4 sm:grid-cols-3"
    >
      {[
        ['Всего работ', rows.length, 'text-slate-900'],
        ['Ожидают оценки', pending, 'text-amber-700'],
        ['Оценено', completed, 'text-green-700']
      ].map(([label, count, color]) =>
        <div key={label} className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-sm font-medium text-slate-600">{label}</p>
          <p className={`mt-3 text-3xl font-black ${color}`}>
            {assignments === null ? '—' : count}
          </p>
        </div>
      )}
    </section>

    <section data-expert-assignments="true" className={BOX}>
      <h2 className="text-xl font-bold">Назначенные конкурсные работы</h2>
      <p className="text-sm text-slate-500">
        Вам доступны только работы, назначенные оргкомитетом.
      </p>

      <div className="flex flex-wrap gap-2">
        {[
          ['all', 'Все', rows.length],
          ['pending', 'Ожидают оценки', pending],
          ['completed', 'Завершённые', completed]
        ].map(([key, title, count]) =>
          <button
            key={key}
            type="button"
            className={filter === key ? PRIMARY_BTN : BTN}
            aria-pressed={filter === key}
            onClick={() => setFilter(key)}
          >
            {title} ({assignments === null ? '—' : count})
          </button>
        )}
      </div>

      {!review && <p className="rounded-xl bg-slate-50 p-4 text-sm text-slate-600">
        Оценивание доступно только на этапе рассмотрения и оценивания.
      </p>}

      {loadError && <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-800">
        {loadError}
      </p>}

      {assignments === null && !loadError &&
        <p role="status">Загрузка назначенных работ…</p>
      }

      {assignments !== null && !loadError && rows.length === 0 &&
        <div className="rounded-2xl border border-dashed border-slate-200 bg-slate-50 px-5 py-10 text-center">
          <UserRound size={36} className="mx-auto mb-4 text-slate-400"/>
          <h3 className="font-bold text-slate-900">Работы пока не назначены</h3>
          <p className="mx-auto mt-2 max-w-xl text-sm text-slate-500">
            {overview.configuration?.status === 'registration'
              ? 'После завершения приёма заявок оргкомитет распределит конкурсные работы между экспертами.'
              : 'Назначенные оргкомитетом работы появятся в этом разделе.'}
          </p>
        </div>
      }

      {rows.length > 0 && visible.length === 0 &&
        <p className="text-sm text-slate-500">В выбранной категории работ нет.</p>
      }

      {visible.map(j =>
        <div key={j.id}
          className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 p-4"
        >
          <div>
            <h3 className="font-bold">Работа {j.application_id.slice(0, 8)}</h3>
            <p className="mt-1 text-sm text-slate-500">
              {j.finalized
                ? 'Экспертное заключение завершено'
                : Object.keys(j.scores ?? {}).length
                  ? 'Оценки сохранены'
                  : 'Ожидает оценивания'}
            </p>
          </div>

          <button type="button" className={BTN} onClick={() => openWork(j)}>
            {j.finalized ? 'Посмотреть заключение' : 'Открыть работу'}
          </button>
        </div>
      )}
    </section>

    {active && detail && <section data-expert-assessment="true" className={BOX}>
      <h2 className="text-xl font-bold">
        Экспертное заключение
      </h2>

      <p className="text-sm text-slate-500">
        Работа {active.application_id.slice(0, 8)}
      </p>

      <div className="rounded-xl bg-slate-50 p-4">
        <h3 className="font-bold">Сведения о конкурсной работе</h3>
        <p className="mt-2 text-sm">{detail.application?.position || '—'}</p>
        <p className="text-sm">{detail.application?.organization_name || '—'}</p>
        <p className="text-sm">{detail.application?.municipality || '—'}</p>
      </div>

      <h3 className="font-bold">Конкурсные материалы</h3>
      <Files materials={detail.materials ?? []} act={act}/>

      <h3 className="text-lg font-bold">Оценивание по критериям</h3>

      {criteria.map(c =>
        <div key={c.code} className="rounded-xl border border-slate-200 p-4">
          <Field
            label={`${c.label}: от 0 до ${c.max}`}
            type="number"
            min="0"
            max={c.max}
            step="1"
            disabled={!editable}
            value={scores[c.code] ?? ''}
            onChange={e => {
              setScores(v => ({...v, [c.code]: e.target.value}));
              setDirty(true);
              setConfirmFinal(false);
            }}
          />

          {String(scores[c.code] ?? '') !== '' && !scoreValid(c) &&
            <p className="mt-2 text-sm text-red-700">
              Укажите целое число от 0 до {c.max}.
            </p>
          }
        </div>
      )}

      <div className="flex items-center justify-between rounded-xl bg-blue-50 p-5">
        <div>
          <p className="font-bold">Суммарный балл</p>
          <p className="text-xs text-slate-500">
            {valid ? 'Все критерии заполнены' : 'Заполните все критерии'}
          </p>
        </div>
        <p className="text-3xl font-black text-blue-700">
          {total} / {maximum}
        </p>
      </div>

      <label className="block space-y-2">
        <span className="text-sm font-bold">Комментарий эксперта</span>
        <textarea
          className="min-h-28 w-full rounded-xl border border-slate-300 p-3 text-sm"
          value={comment}
          maxLength={2048}
          disabled={!editable}
          placeholder="Обоснование выставленных баллов и рекомендации"
          onChange={e => {
            setComment(e.target.value);
            setDirty(true);
            setConfirmFinal(false);
          }}
        />
      </label>

      {dirty && editable && <p className="text-sm text-amber-700">
        Есть несохранённые изменения.
      </p>}

      {active.finalized && <p className="rounded-xl bg-green-50 p-4 font-medium text-green-800">
        Оценивание завершено. Заключение доступно только для просмотра.
      </p>}

      {editable && <div className="flex flex-wrap gap-3">
        <button
          type="button"
          className={BTN}
          disabled={!valid}
          onClick={() => save(false)}
        >
          Сохранить черновик оценки
        </button>

        <button
          type="button"
          className={APPROVE_BTN}
          disabled={!valid}
          onClick={() => setConfirmFinal(true)}
        >
          Завершить оценивание
        </button>
      </div>}

      {editable && confirmFinal &&
        <div className="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-5">
          <h3 className="font-bold">Подтвердите экспертное заключение</h3>
          <p className="text-sm">
            Итоговый балл: {total} из {maximum}.
            После завершения оценивания редактирование будет недоступно.
          </p>

          <div className="flex flex-wrap gap-3">
            <button type="button" className={APPROVE_BTN}
              disabled={!valid}
              onClick={() => save(true)}
            >
              Подтвердить оценивание
            </button>
            <button type="button" className={BTN}
              onClick={() => setConfirmFinal(false)}
            >
              Отмена
            </button>
          </div>
        </div>
      }
    </section>}
  </>;
}

function PublicResults({ revision }) {
  const [data, setData] = useState(null), [error, setError] = useState('');
  useEffect(() => { let alive = true; api.publicResults().then(r => { if (alive) setData(r); }).catch(e => { if (alive) setError(workspaceError(e)); }); return () => { alive = false; }; }, [revision]);
  return <section className={BOX}><h2 className="text-xl font-bold">Тестовые результаты</h2>{error && <p role="alert">{error}</p>}{!data && !error && <p role="status">Загрузка результатов…</p>}{data?.published ? <><p>Тестовая методика: среднее суммы трёх критериев. Это не официальный итог конкурса.</p><table className="w-full text-left"><thead><tr><th>Место</th><th>Код работы</th><th>Балл</th></tr></thead><tbody>{data.rows.map(r => <tr key={r.work_code}><td>{r.rank}</td><td>{r.work_code}</td><td>{r.score}</td></tr>)}</tbody></table></> : data && <p>Результаты ещё не опубликованы.</p>}</section>;
}

export function CompetitionWorkspace({
  user,
  isAdmin = false,
  initializingAuth = false,
}) {
  const { pathname , search: committeeSearch, hash: committeeHash } = useLocation();
  const [overview, setOverview] = useState(null), [publicSnapshot, setPublicSnapshot] = useState(undefined), [revision, setRevision] = useState(0), [busy, setBusy] = useState(false), [message, setMessage] = useState(''), [error, setError] = useState(''), [loading, setLoading] = useState(true);
  const [overviewOwner, setOverviewOwner] = useState(null);
  const publicConfig = publicSnapshot === undefined
    ? undefined
    : publicSnapshot?.configuration ?? null;
  const userId = user?.id;
  const actor = useRef(userId); actor.current = userId;
  useEffect(() => { setBusy(false); setMessage(''); setError(''); }, [userId]);
  const reload = useCallback(() => setRevision(r => r + 1), []);
  useEffect(() => { let alive = true; setLoading(true); setOverview(null); setOverviewOwner(null); setError(''); api.publicConfiguration().then(r => { if (alive) setPublicSnapshot(r); }).catch(e => { if (alive) { setPublicSnapshot(null); setError(workspaceError(e)); } }); if (!userId) { setLoading(false); return () => { alive = false; }; } api.overview().then(r => { if (alive) { setOverview(r); setOverviewOwner(userId); } }).catch(e => { if (alive) setError(workspaceError(e)); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, [userId, revision]);
  async function act(call, success, refresh = true) { if (busy) return; const owner = actor.current; setBusy(true); setError(''); setMessage(''); try { await call(); if (actor.current === owner) { setMessage(success); if (refresh) reload(); } } catch (e) { if (actor.current === owner) setError(workspaceError(e)); } finally { if (actor.current === owner) setBusy(false); } }
  const page = pathname.split('/')[2] ?? '';
  const showPublic = !page || ['about', 'rules', 'results'].includes(page);
  const isLanding = /^\/distant-teacher\/?$/.test(pathname);

  const verifiedOverview =
    userId && overviewOwner === userId && !loading
      ? overview
      : null;

  const canManage = verifiedOverview?.can_manage === true;
  const canAssess = verifiedOverview?.can_assess === true;

  if (isLanding) {
    return <DistantTeacherPage
      user={user}
      isAdmin={isAdmin}
      initializingAuth={initializingAuth || Boolean(userId && loading)}
      workspaceMode
      workspaceAccess={verifiedOverview}
    />;
  }

  
  
  if (page === 'participant' && user) {
    return <div className="space-y-4">
      <ParticipantHeader
        user={{
          ...user,
          full_name: verifiedOverview?.registration_form?.full_name ??
            user?.full_name
        }}
        publicSnapshot={publicSnapshot}
      />

      <div aria-live="polite">
        {message && <p role="status" className="rounded-xl bg-green-50 p-4 text-green-900">
          {message}
        </p>}
        {error && <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
          {error}
        </p>}
      </div>

      {busy && <p role="status" className="text-sm text-slate-500">
        Сохраняем изменения…
      </p>}

      {loading ? <p className={BOX} role="status">
        Получаем состояние кабинета…
      </p> : verifiedOverview ?
        <fieldset disabled={busy} className="min-w-0">
          <Participant
            key={user.id}
            overview={verifiedOverview}
            act={act}
            revision={revision}
            user={user}
            busy={busy}
            reload={reload}
          />
        </fieldset>
        : <section className={BOX}>
          <p>Не удалось получить состояние кабинета участника.</p>
          <button type="button" className={BTN} onClick={reload}>
            Повторить загрузку
          </button>
        </section>}
    </div>;
  }

if (user && canManage && ['committee', 'settings'].includes(page)) {
    const legacyPanes = {
      '#committee-registration-forms': 'participants',
      '#committee-members': 'team',
      '#committee-experts': 'team',
      '#committee-applications': 'applications',
      '#committee-results': 'results'
    };

    const requestedPane =
      new URLSearchParams(committeeSearch).get('section') ||
      legacyPanes[committeeHash] ||
      'participants';

    const activePane = page === 'settings'
      ? 'settings'
      : ['participants', 'team', 'applications', 'results'].includes(requestedPane)
        ? requestedPane
        : 'participants';

    const sections = [
      ['participants', 'Участники', '/distant-teacher/committee'],
      ['team', 'Команда', '/distant-teacher/committee?section=team'],
      ['applications', 'Конкурсные работы', '/distant-teacher/committee?section=applications'],
      ['results', 'Результаты', '/distant-teacher/committee?section=results'],
      ['settings', 'Настройки', '/distant-teacher/settings']
    ];

    const descriptions = {
      participants: 'Регистрационные анкеты и предварительный допуск',
      team: 'Оргкомитет, эксперты и управление полномочиями',
      applications: 'Конкурсные заявки и материалы участников',
      results: 'Результаты и публикация итогов конкурса',
      settings: 'Организационные параметры, сроки и этапы конкурса'
    };

    const sectionTitle =
      sections.find(item => item[0] === activePane)[1];

    return (
      <div data-committee-shell="true" className="space-y-4">
        <CommitteeHeader
          user={user}
          publicSnapshot={publicSnapshot}
          settings={activePane === 'settings'}
        />

        <div className="grid min-w-0 items-start gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
          <aside className="rounded-2xl border border-slate-200 bg-white p-3 lg:sticky lg:top-24">
            <p className="px-2 pb-3 text-xs font-bold tracking-wide text-slate-500">
              УПРАВЛЕНИЕ КОНКУРСОМ
            </p>

            <nav
              aria-label="Разделы кабинета оргкомитета"
              className="grid grid-cols-2 gap-1 lg:grid-cols-1"
            >
              {sections.map(([key, title, path]) => (
                <Link
                  key={key}
                  to={path}
                  aria-current={activePane === key ? 'page' : undefined}
                  className={
                    activePane === key
                      ? 'rounded-xl bg-blue-50 px-3 py-3 text-sm font-bold text-blue-700'
                      : 'rounded-xl px-3 py-3 text-sm font-medium text-slate-700 hover:bg-slate-50'
                  }
                >
                  {title}
                </Link>
              ))}
            </nav>

            <div className="mt-4 border-t border-slate-100 pt-3">
              <Link
                to="/distant-teacher"
                className="block rounded-xl px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50"
              >
                Сайт конкурса
              </Link>

              {canAssess && (
                <Link
                  to="/distant-teacher/expert"
                  className="block rounded-xl px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50"
                >
                  Кабинет эксперта
                </Link>
              )}
            </div>
          </aside>

          <main className="min-w-0 space-y-4" data-committee-pane={activePane}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-2xl font-black text-slate-900">
                  {sectionTitle}
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  {descriptions[activePane]}
                </p>
              </div>

              <button
                type="button"
                className={BTN + ' inline-flex items-center gap-2'}
                onClick={reload}
                disabled={busy}
              >
                <RefreshCw size={16}/>
                Обновить
              </button>
            </div>

            <div aria-live="polite">
              {message && (
                <p role="status" className="rounded-xl bg-green-50 p-4 text-green-900">
                  {message}
                </p>
              )}

              {error && (
                <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
                  {error}
                </p>
              )}
            </div>

            {busy && (
              <p role="status" className="text-sm text-slate-500">
                Сохраняем изменения…
              </p>
            )}

            <fieldset disabled={busy} className="min-w-0 space-y-4">
              {activePane === 'settings' ? (
                <Configuration
                  overview={overview}
                  act={act}
                  revision={revision}
                />
              ) : (
                <Organizer
                  key={userId + ':' + activePane}
                  overview={overview}
                  act={act}
                  revision={revision}
                  userId={userId}
                  committeePane={activePane}
                />
              )}
            </fieldset>
          </main>
        </div>
      </div>
    );
  }

return <div className="space-y-5">
    <header className={BOX}>
      {['committee', 'settings'].includes(page) && user && canManage
        ? <CommitteeHeader
            user={user}
            publicSnapshot={publicSnapshot}
            settings={page === 'settings'}
          />
        : page === 'expert' && user && canAssess
        ? <ExpertHeader
            user={user}
            publicSnapshot={publicSnapshot}
          />
        : page === 'participant' && user
        ? <ParticipantHeader
            user={user}
            publicSnapshot={publicSnapshot}
          />
        : <><p className="text-sm font-bold text-amber-800">ЛОКАЛЬНЫЙ ТЕСТОВЫЙ КОНКУРС — НЕ ОФИЦИАЛЬНЫЙ ПРИЁМ</p><h1 className="text-3xl font-black text-slate-900">{publicConfig?.title ?? 'Учитель дистанционного образования'}</h1><p>{publicConfig === undefined ? 'Загрузка конфигурации…' : publicConfig ? STAGES[publicConfig.status] : 'Конкурс пока не настроен'} · {publicConfig?.timezone ?? 'Часовой пояс не задан'}</p>{publicConfig?.applications_open_at && <p>{formatCompetitionDate(publicConfig.applications_open_at, publicConfig.timezone)} — {formatCompetitionDate(publicConfig.applications_close_at, publicConfig.timezone)}</p>}</>}
    <nav aria-label="Рабочие кабинеты конкурса" className="flex flex-wrap gap-2">{[['', 'Главная'], ['rules', 'Положение'], ['participant', 'Участнику'], ['committee', 'Оргкомитет'], ['settings', 'Настройки'], ['expert', 'Эксперту'], ['results', 'Результаты']].filter(([path]) => {
      if (path === 'committee' || path === 'settings') {
        return canManage;
      }
      if (path === 'expert') {
        return canAssess;
      }
      return true;
    }).map(([path, title]) => <NavLink key={path} to={'/distant-teacher' + (path ? '/' + path : '')} end className={BTN}>{title}</NavLink>)}</nav></header>
    <div aria-live="polite">{message && <p role="status" className="rounded-xl bg-green-50 p-4 text-green-900">{message}</p>}{error && <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">{error}</p>}</div>
    {busy && <p role="status">Сохраняем и проверяем фактическое состояние…</p>}
    <fieldset disabled={busy} className="space-y-5">
      {showPublic && page !== 'results' && <section className={BOX}><h2 className="text-xl font-bold">Локальная демонстрация сквозного конкурса</h2><p>Работают запрос допуска, решение оргкомитета, черновик, отдельное подтверждение тестового согласия, текстовые материалы, подача, назначение эксперта, оценка и публикация тестового рейтинга.</p><p>Юридически утверждённые положение, согласие, критерии и дипломы в эту демонстрацию не включены. Публичные результаты не содержат персональных данных.</p><Link className={BTN} to="/distant-teacher/participant">Открыть кабинет участника</Link></section>}
      {page === 'results' && <PublicResults revision={revision} />}
      {!showPublic && !user && <section className={BOX}><p>Войдите в личный кабинет ОбрПортала. Вход не предоставляет конкурсные полномочия автоматически.</p><Link className={BTN} to={'/login?source=distant-teacher&returnTo=' + encodeURIComponent(pathname)}>Войти в ОбрПортал</Link></section>}
      {!showPublic && user && loading && <p className={BOX}>Загрузка фактического состояния…</p>}
      {!showPublic && user && !loading && verifiedOverview && <>
        {page === 'participant' && <Participant key={user.id} overview={overview} act={act} revision={revision} user={user} busy={busy} />}
        {page === 'settings' && <Configuration overview={overview} act={act} revision={revision} />}
        {page === 'committee' && <Organizer overview={overview} act={act} revision={revision} userId={userId} />}
        {page === 'expert' && <Expert key={user.id} overview={overview} act={act} revision={revision} />}
        <button className={`${BTN} inline-flex items-center gap-2`} onClick={reload}><RefreshCw size={16}/>Обновить фактические данные</button>
      </>}
      {!showPublic && user && !loading && !overview && <section className={BOX}><p>Если конкурс ещё не создан, операция доступна только по отдельному контролируемому разрешению оператора.</p><button className={BTN} onClick={() => act(() => api.create({ slug: 'distant-teacher', title: 'Учитель дистанционного образования', timezone: 'Asia/Yekaterinburg' }), 'Тестовый конкурс создан в draft')}>Создать тестовый конкурс</button></section>}
    </fieldset>
  </div>;
}
