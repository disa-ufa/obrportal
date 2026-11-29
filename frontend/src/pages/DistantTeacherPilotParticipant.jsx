import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { DistantTeacherParticipantForm } from "./DistantTeacherParticipantForm";

function usePilotSnapshot(session) {
  const [snapshot, setSnapshot] = useState(() => session.snapshot());
  useEffect(() => session.subscribe(() => setSnapshot(session.snapshot())), [session]);
  return snapshot;
}

const buttonClass = "inline-flex rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white hover:bg-blue-800";

export function DistantTeacherPilotParticipant({ session }) {
  const snapshot = usePilotSnapshot(session);
  return (
    <>
      <p role="status" className="mt-5 rounded-xl bg-blue-50 p-4 text-sm leading-7 text-blue-950">
        Тестовый черновик сохраняется только в памяти этой вкладки. Переходы между разделами пилота сохраняют его;
        обновление страницы, закрытие вкладки или перезапуск удаляют данные.
      </p>
      <DistantTeacherParticipantForm user={session.user} draftApi={session.draftApi} consentApi={session.consentApi} />
      <section aria-label="Демонстрационные материалы" className="mt-6 space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
        <h2 className="text-xl font-bold text-slate-900">Демонстрационные материалы</h2>
        <p className="text-sm leading-7 text-slate-600">Добавьте синтетический пример — настоящий файл выбирать и загружать не нужно.</p>
        <button type="button" onClick={() => session.addMaterial()} className={buttonClass}>Добавить синтетический пример</button>
        {!snapshot.materials.length && <p role="status" className="text-sm text-slate-500">Демонстрационных материалов пока нет.</p>}
        <ul className="space-y-3">
          {snapshot.materials.map((material) => (
            <li key={material.id} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <h3 className="break-words font-semibold text-slate-900">{material.physical_version.original_filename}</h3>
              <p className="mt-2 text-sm text-slate-700">Версия: {material.physical_version.version_number} · Демонстрационный пример, без загрузки</p>
              <p className="mt-2 text-sm leading-6 text-slate-600">{material.description}</p>
              <button type="button" onClick={() => session.removeMaterial(material.id)}
                className="mt-3 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700">Убрать демонстрационный материал</button>
            </li>
          ))}
        </ul>
      </section>
      <div className="mt-6 flex flex-wrap items-center gap-4">
        <Link className={buttonClass} to="/distant-teacher/review?demo=pilot-0">Просмотреть заполненную заявку</Link>
        <p className="text-sm text-slate-600">Это просмотр сохранённого тестового черновика, без подачи заявки.</p>
      </div>
    </>
  );
}

export function DistantTeacherPilotReview({ session }) {
  const snapshot = usePilotSnapshot(session);
  return (
    <section aria-label="Просмотр тестовой заявки" className="space-y-6 rounded-3xl bg-white p-6 shadow-sm ring-1 ring-slate-200 md:p-8">
      <h1 className="text-2xl font-black text-slate-900">Просмотр тестовой заявки</h1>
      {!snapshot.draft ? (
        <p role="status">Тестовый черновик ещё не сохранён. Вернитесь в анкету и нажмите «Сохранить черновик».</p>
      ) : (
        <dl className="grid gap-4 sm:grid-cols-2">
          {[["Участник", session.user.full_name], ["Должность", snapshot.draft.position],
            ["Организация", snapshot.draft.organization_name], ["Муниципалитет", snapshot.draft.municipality],
            ["Версия черновика", snapshot.draft.version], ["Статус", "Тестовый черновик — не подан"]].map(([label, value]) => (
              <div key={label} className="min-w-0 rounded-xl bg-slate-50 p-4">
                <dt className="text-sm text-slate-500">{label}</dt><dd className="mt-2 [overflow-wrap:anywhere] font-semibold text-slate-900">{value || "Не заполнено"}</dd>
              </div>
            ))}
        </dl>
      )}
      <p className="rounded-xl bg-amber-50 p-4 text-sm leading-7 text-amber-950">
        {snapshot.accepted ? "Демонстрационное подтверждение отмечено. Юридическое согласие не оформлено." : "Демонстрационное подтверждение пока не выполнено. Юридическое согласие отключено."}
      </p>
      <div>
        <h2 className="font-bold text-slate-900">Материалы: {snapshot.materials.length}</h2>
        <ul className="mt-3 space-y-2">
          {snapshot.materials.map((material) => <li key={material.id} className="rounded-xl bg-slate-50 p-3 text-sm [overflow-wrap:anywhere]">{material.physical_version.original_filename} · версия {material.physical_version.version_number} · только демонстрация</li>)}
        </ul>
      </div>
      <p className="text-sm leading-7 text-slate-600">Заявка никуда не отправлена. Кнопки настоящей подачи в PILOT-0 нет.</p>
      <Link className={buttonClass} to="/distant-teacher/participant?demo=pilot-0">Вернуться к анкете</Link>
    </section>
  );
}
