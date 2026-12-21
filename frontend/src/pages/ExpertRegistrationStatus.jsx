import React from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, Clock3, LockKeyhole, RefreshCw, ShieldCheck, UserRound, XCircle } from "lucide-react";

// Presentation only: the parent workspace still chooses this view using the
// server-verified membership and can_assess. No new access checks or writes.
export function ExpertRegistrationStatus({ state, user, messageForState, reload }) {
  // Use the original workspace formatter and the exact existing state value.
  const message = messageForState(state);
  const pending = state === "pending";
  const rejected = state === "rejected";
  const revoked = state === "revoked";
  const approved = state === "approved";
  const submitted = pending || rejected || revoked || approved;
  const unsuccessful = rejected || revoked;
  const status = pending ? "На рассмотрении" : rejected ? "Отклонена" : revoked ? "Полномочия отозваны" : approved ? "Одобрена" : "Статус уточняется";
  const tone = pending ? "bg-amber-100 text-amber-900" : unsuccessful ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-700";
  const StatusIcon = pending ? Clock3 : unsuccessful ? XCircle : ShieldCheck;
  const title = pending ? "Заявка отправлена в оргкомитет" : rejected ? "Заявка не одобрена" : revoked ? "Доступ эксперта отозван" : approved ? "Доступ пока не подтверждён" : "Состояние регистрации";
  const next = pending
    ? "Сейчас ничего дополнительно отправлять не нужно. После одобрения обновите статус или войдите повторно — кабинет эксперта станет доступен при подтверждении полномочий."
    : unsuccessful
      ? "Для уточнения дальнейших действий обратитесь в оргкомитет конкурса."
      : "Обновите статус, чтобы получить актуальные сведения о регистрации и доступе к кабинету.";
  const steps = [
    { number: 1, title: "Регистрация", description: submitted ? "Анкета направлена" : "Статус уточняется", icon: submitted ? CheckCircle2 : UserRound, style: submitted ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500" },
    { number: 2, title: "Рассмотрение", description: pending ? "Ожидаем решение" : unsuccessful ? status : approved ? "Решение принято" : "Статус уточняется", icon: StatusIcon, style: pending ? "bg-amber-50 text-amber-800" : unsuccessful ? "bg-red-50 text-red-700" : "bg-slate-100 text-slate-600" },
    { number: 3, title: "Кабинет эксперта", description: "После подтверждения полномочий", icon: LockKeyhole, style: "bg-slate-100 text-slate-500" },
  ];
  return (
    <div data-expert-registration-status="true" className="mx-auto w-full max-w-5xl space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white px-5 py-5 sm:px-7">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex min-w-0 items-center gap-4">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-700"><ShieldCheck size={26} aria-hidden="true" /></div>
            <div className="min-w-0">
              <Link to="/distant-teacher" className="text-xs font-semibold text-blue-700 hover:underline">Учитель дистанционного образования</Link>
              <h1 className="mt-1 text-xl font-black text-slate-900 sm:text-2xl">Заявка эксперта</h1>
              {user?.full_name && <p className="mt-1 break-words text-sm text-slate-600">{user.full_name}</p>}
            </div>
          </div>
          <span className={`inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-xs font-bold ${tone}`}><StatusIcon size={15} aria-hidden="true" />{status}</span>
        </div>
      </section>

      <section aria-labelledby="expert-registration-title" className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
        <div className="border-b border-slate-100 bg-gradient-to-br from-blue-50 to-white p-5 sm:p-8">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
            <div className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl ${tone}`}><StatusIcon size={26} aria-hidden="true" /></div>
            <div className="min-w-0 flex-1">
              <h2 id="expert-registration-title" className="text-xl font-black text-slate-900 sm:text-2xl">{title}</h2>
              <p className="mt-2 text-sm leading-6 text-slate-700" role="status">{message}</p>
              <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">{next}</p>
            </div>
          </div>
        </div>
        <div className="p-5 sm:p-8">
          <h2 className="text-base font-bold text-slate-900">Этапы регистрации</h2>
          <ol className="mt-4 grid gap-3 md:grid-cols-3">
            {steps.map(({ number, title: stepTitle, description, icon: Icon, style }) => (
              <li key={number} aria-current={pending && number === 2 ? "step" : undefined} className={`rounded-xl border p-4 ${pending && number === 2 ? "border-amber-200 bg-amber-50/40" : "border-slate-200 bg-white"}`}>
                <div className="flex items-center gap-3">
                  <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${style}`}><Icon size={21} aria-hidden="true" /></span>
                  <div className="min-w-0"><p className="text-xs font-semibold text-slate-500">Этап {number}</p><p className="mt-1 text-sm font-bold text-slate-900">{stepTitle}</p></div>
                </div>
                <p className="mt-3 text-xs leading-5 text-slate-600">{description}</p>
              </li>
            ))}
          </ol>
          <div className="mt-6 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-5">
            <button type="button" onClick={reload} className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-blue-700 px-5 py-2.5 text-sm font-bold text-white hover:bg-blue-800 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-200"><RefreshCw size={17} aria-hidden="true" />Обновить статус</button>
          </div>
        </div>
      </section>
    </div>
  );
}
