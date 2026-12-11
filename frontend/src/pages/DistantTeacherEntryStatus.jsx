import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link } from "react-router-dom";
import { captureAuthSession, isCurrentAuthSession, competitionEntryApi } from "../api/client";
import { createCompetitionEntryController } from "../api/competitionEntry.mjs";

const CONTEST = { draft: "Подготовка конкурса", registration: "Регистрация участников", review: "Заочная экспертиза", final: "Финал", closed: "Конкурс завершён", archived: "Архив" };
const APPLICATION = { draft: "Черновик", submitted: "Подана", under_review: "На рассмотрении", correction_requested: "Запрошено исправление", admitted: "Допущена", rejected: "Отклонена", withdrawn: "Отозвана" };
const MEMBERSHIP = { pending: "Ожидание решения", approved: "Одобрено", rejected: "Отказано", revoked: "Отозвано" };
const ROLE = { competition_participant: "Участник", competition_expert: "Эксперт", competition_committee: "Оргкомитет" };
const LOGIN = "/login?source=distant-teacher&returnTo=%2Fdistant-teacher%2Fparticipant";
const BUTTON = "rounded-xl border border-blue-200 bg-white px-4 py-2 text-sm font-bold text-blue-700 hover:bg-blue-50 disabled:opacity-50";

function subscribeAuth(notify) {
  window.addEventListener("obrportal-auth-change", notify);
  window.addEventListener("storage", notify);
  return () => {
    window.removeEventListener("obrportal-auth-change", notify);
    window.removeEventListener("storage", notify);
  };
}
const authGeneration = () => captureAuthSession().generation;

function admissionText(data) {
  if (!data.competition_exists) return "Конкурс пока не настроен";
  if (data.admission_verified) return "Допуск подтверждён";
  const own = data.memberships.find(row => row.role_code === "competition_participant");
  if (!own) return "Членство участника отсутствует. Для участия требуется подтверждённый допуск.";
  if (own.state === "pending") return "Допуск ожидает решения";
  if (own.state === "rejected") return "В допуске отказано";
  if (own.state === "revoked") return "Допуск отозван";
  return "Членство одобрено, но сервер не подтвердил допуск участника";
}

function periodDate(value, timezone) {
  if (value === null) return "Не установлено";
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "long", timeStyle: "short", timeZone: timezone }).format(new Date(value));
}

export function CompetitionEntryDetails({ data }) {
  return <div className="space-y-5" data-entry-state={data.ui.state}>
    <div className={`rounded-2xl p-5 ring-1 ${data.admission_verified ? "bg-emerald-50 ring-emerald-200" : "bg-blue-50 ring-blue-100"}`}>
      <h3 className="text-lg font-bold text-slate-900">{admissionText(data)}</h3>
      {data.ui.state === "email_verification_required" && <p className="mt-2 text-sm text-slate-700">Для подтверждения допуска требуется подтверждённая электронная почта.</p>}
      {data.memberships.length > 0 && <ul className="mt-3 space-y-1 text-sm text-slate-700">
        {data.memberships.map(row => <li key={row.role_code}>{ROLE[row.role_code]}: {MEMBERSHIP[row.state]}</li>)}
      </ul>}
    </div>
    <dl className="grid gap-5 rounded-2xl border border-slate-200 p-5 sm:grid-cols-2">
      <div><dt className="text-sm text-slate-500">Этап конкурса</dt><dd className="mt-1 font-semibold text-slate-900">{CONTEST[data.competition_status] || "Не установлен"}</dd></div>
      <div><dt className="text-sm text-slate-500">Приём заявок</dt><dd className="mt-1 font-semibold text-slate-900">{!data.competition_exists ? "Не настроен" : ["email_verification_required", "account_inactive", "sign_in_required"].includes(data.ui.state) ? "Состояние приёма не подтверждено сервером" : data.ui.registration_open ? "Приём заявок открыт" : "Приём заявок закрыт"}</dd></div>
      <div className="sm:col-span-2"><dt className="text-sm text-slate-500">Период приёма</dt><dd className="mt-1 text-sm leading-6 text-slate-700">
        {data.applications_open_at === null && data.applications_close_at === null ? "Сроки пока не установлены" : <>
          Начало: {periodDate(data.applications_open_at, data.timezone)}<br />
          Окончание: {periodDate(data.applications_close_at, data.timezone)}<br />
          Часовой пояс: {data.timezone}
        </>}
      </dd></div>
      <div className="sm:col-span-2"><dt className="text-sm text-slate-500">Ваша конкурсная заявка</dt><dd className="mt-1 font-semibold text-slate-900">{data.application_status === null ? "Заявка отсутствует" : APPLICATION[data.application_status]}</dd></div>
    </dl>
  </div>;
}

function StatusSession({ generation }) {
  const [state, setState] = useState({ phase: "loading", data: null, error: null });
  const controller = useRef(null);
  useEffect(() => {
    const owner = captureAuthSession();
    const current = () => owner.generation === generation && isCurrentAuthSession(owner);
    const loader = createCompetitionEntryController(competitionEntryApi, setState, current);
    controller.current = loader;
    loader.load();
    return () => { controller.current = null; loader.dispose(); };
  }, [generation]);
  return <div aria-live="polite" aria-busy={state.phase === "loading"}>
    {state.phase === "loading" && <p role="status" className="rounded-2xl bg-slate-50 p-5 text-slate-600">Загружаем статус участия…</p>}
    {state.phase === "error" && <div role="alert" className="rounded-2xl bg-amber-50 p-5 text-slate-800 ring-1 ring-amber-200">
      <p>{state.error.message}</p>
      <p className="mt-2 text-sm">Действия с заявкой недоступны. Ошибка запроса не означает отсутствие допуска.</p>
      {state.error.code === "unauthorized" && <Link className={`${BUTTON} mt-3 inline-flex`} to={LOGIN}>Войти в ОбрПортал</Link>}
    </div>}
    {state.phase === "ready" && <CompetitionEntryDetails data={state.data} />}
    <button type="button" className={`${BUTTON} mt-4`} disabled={state.phase === "loading"} onClick={() => controller.current?.load()}>
      {state.phase === "error" ? "Повторить загрузку" : "Обновить статус"}
    </button>
  </div>;
}

export function DistantTeacherEntryStatus({ user }) {
  const generation = useSyncExternalStore(subscribeAuth, authGeneration, () => 0);
  const owner = captureAuthSession();
  return <section className="mt-6 space-y-4" aria-label="Статус участия в конкурсе">
    <div><p className="text-sm font-semibold text-blue-700">Дистанционный учитель</p><h2 className="mt-1 text-xl font-bold text-slate-900">Личный кабинет участника</h2></div>
    {!owner.token || !user?.id ? <div role="status" className="rounded-2xl bg-blue-50 p-5">
      <p>Для проверки статуса войдите в ОбрПортал повторно.</p><Link to={LOGIN} className={`${BUTTON} mt-3 inline-flex`}>Войти в ОбрПортал</Link>
    </div> : <StatusSession key={`${user.id}:${generation}`} generation={generation} />}
    <div className="grid gap-3 sm:grid-cols-2" aria-label="Доступность конкурсных разделов">
      {[
        ["Анкета участника", "Заполнение и сохранение пока недоступны."],
        ["Согласие на обработку данных", "Принятие согласия пока недоступно."],
        ["Конкурсные материалы", "Загрузка материалов пока недоступна."],
        ["Подача конкурсной заявки", "Отправка заявки пока недоступна."],
      ].map(([title, text]) => <div className="rounded-2xl bg-slate-50 p-4 ring-1 ring-slate-200" key={title}>
        <h3 className="font-semibold text-slate-800">{title}</h3><p className="mt-2 text-sm leading-6 text-slate-600">{text}</p>
      </div>)}
    </div>
    <p className="text-sm leading-6 text-slate-600">Проверка статуса доступна только для чтения. Подтверждённый допуск не открывает анкету, согласия, загрузку или подачу заявки.</p>
  </section>;
}
