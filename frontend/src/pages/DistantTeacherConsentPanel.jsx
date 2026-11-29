import { useEffect, useRef, useState } from "react";
import { createConsentController } from "../api/competitionConsentUi.mjs";

export function DistantTeacherConsentPanel({ consentApi = null }) {
  const controllerRef = useRef(null);
  const [snapshot, setSnapshot] = useState(null);

  useEffect(() => {
    const controller = createConsentController(consentApi, (state) => setSnapshot({ source: consentApi, state }));
    controllerRef.current = { source: consentApi, controller };
    setSnapshot({ source: consentApi, state: controller.state });
    if (consentApi) void controller.load();
    return () => { controller.dispose(); controllerRef.current = null; };
  }, [consentApi]);

  const state = snapshot?.source === consentApi ? snapshot.state : null;
  const phase = state?.phase ?? (consentApi ? "loading" : "unavailable");
  const document = state?.document;
  const busy = phase === "loading" || phase === "sending";
  const ready = Boolean(consentApi && phase === "ready" && document);
  function controller() {
    return controllerRef.current?.source === consentApi ? controllerRef.current.controller : null;
  }

  return (
    <section aria-label="Согласие участника" className="space-y-4 rounded-2xl border border-slate-200 bg-slate-50 p-5">
      <h2 className="text-lg font-bold text-slate-900">Документ согласия</h2>
      {!consentApi ? (
        <p role="status" className="text-sm leading-7 text-slate-700">
          Утверждённый документ пока недоступен. Принятие согласия и подача заявки не включены.
        </p>
      ) : (
        <p className="text-sm leading-7 text-amber-900">Тестовый режим. Действия с действующим конкурсом не выполняются.</p>
      )}
      {phase === "loading" && <p role="status">Загрузка и проверка документа…</p>}
      {document && (
        <div className="space-y-3">
          <p className="[overflow-wrap:anywhere] text-sm text-slate-700">Документ: {document.document_id}</p>
          <p className="[overflow-wrap:anywhere] text-sm text-slate-700">Редакция: {document.version}</p>
          <p className="text-sm text-slate-700">Начало действия: {document.effective_at}</p>
          <div data-consent-text className="whitespace-pre-wrap break-words rounded-xl border border-slate-200 bg-white p-4 text-sm leading-7 text-slate-900">{document.text}</div>
        </div>
      )}
      {state?.message && <p role={phase === "accepted" ? "status" : "alert"} className="text-sm font-semibold">{state.message}</p>}
      <label className="flex items-start gap-3 text-sm leading-6 text-slate-800">
        <input type="checkbox" checked={Boolean(state?.checked)} disabled={!ready}
          onChange={(event) => controller()?.setChecked(event.target.checked)} className="mt-1 h-4 w-4" />
        <span>Я ознакомился с документом и принимаю его условия</span>
      </label>
      <div className="flex flex-wrap gap-3">
        <button type="button" disabled={!ready || !state?.checked}
          onClick={() => { void controller()?.accept(); }}
          className="rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white disabled:cursor-not-allowed disabled:bg-slate-300">
          {phase === "sending" ? "Отправка подтверждения…" : "Подтвердить принятие"}
        </button>
        {consentApi && <button type="button" disabled={busy} onClick={() => { void controller()?.load(); }}
          className="rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold disabled:opacity-40">Загрузить актуальный документ</button>}
      </div>
    </section>
  );
}
