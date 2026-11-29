import { protocolPresentation, protocolSteps, protocolDateLabel } from "../../utils/knowledgeProtocolPresentation";

export function KnowledgeProtocolOverview({ protocol, canWrite, onStep }) {
  const state = protocolPresentation(protocol);
  return <section className="mb-5 space-y-4" aria-label="Этапы протокола">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="text-2xl font-bold">Протокол № {protocol.protocol_number}</h1><p className="mt-1 text-sm text-slate-600">{protocolDateLabel(protocol.protocol_date)} · {protocol.participant_count ?? protocol.participants?.length ?? 0} участников</p></div>
      <div className="text-right text-sm"><strong className="rounded-lg bg-blue-50 px-3 py-2 text-blue-900">{state.label}</strong><p className="mt-3">{state.scan}</p></div>
    </div>
    <ol className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">{protocolSteps.map((label, index) => <li key={label}>
      <button type="button" aria-current={state.step === index ? "step" : undefined} onClick={() => onStep(index)} className={`h-full w-full rounded-xl border p-3 text-left text-sm ${state.step === index ? "border-blue-600 bg-blue-50 font-bold text-blue-900" : "border-slate-200 bg-white"}`}>
        <span className="block text-xs text-slate-500">Этап {index + 1}</span>{label}
      </button>
    </li>)}</ol>
    <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm" role="status">
      <p className="font-bold">Следующее действие: {state.next}</p><p className="mt-1">{state.reason}</p>
      {!canWrite && <p className="mt-2">Доступен просмотр. Для изменения протокола требуется право записи Минтруда.</p>}
      <button type="button" className="mt-3 rounded-lg border border-blue-600 bg-white px-3 py-2 font-semibold text-blue-800" onClick={() => onStep(state.step)}>{canWrite || state.step >= 4 ? state.next : "Просмотреть текущий этап"}</button>
    </div>
    {state.key === "signed" && (
      <section
        aria-label="Продолжение оформления для Минтруда"
        data-testid="m4r6-mintrud-next-steps"
        className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 text-sm"
      >
        <h2 className="text-base font-bold">Продолжить оформление в Минтруде</h2>
        <p className="text-slate-700">
          Подписание бумажного оригинала подтверждено.
          Теперь проверьте результат автоматического переноса и готовность записей.
          Этот маршрут не подтверждает, что дальнейшие действия уже выполнены.
        </p>
        <ol className="list-decimal space-y-2 pl-5">
          <li>
            Проверить, перенесены ли реквизиты протокола в связанные записи Минтруда.
            При конфликте или неполном переносе требуется сверка.
          </li>
          <li>
            Проверить рассчитанную применимость и при необходимости
            отдельно сохранить подтверждённое решение.
          </li>
          <li>
            Проверить готовность, исправить замечания и отдельно
            утвердить готовые записи.
          </li>
          <li>
            Только после разрешения экспорта подготовить XML ЕИСОТ
            в разделе госреестров.
          </li>
        </ol>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => onStep(5)}
            className="rounded-xl border border-blue-600 bg-blue-50 px-3 py-2 font-semibold text-blue-800"
          >
            Проверить перенос из протокола
          </button>
          <a
            href="/admin/registries"
            className="rounded-xl border border-slate-300 px-3 py-2 font-semibold text-blue-800"
          >
            Открыть госреестры
          </a>
        </div>
        <p className="text-xs text-slate-600">
          Переходы открывают существующие разделы.
          Этот блок не подписывает протокол, не сохраняет решения,
          не утверждает записи и не создаёт XML.
        </p>
      </section>
    )}
  </section>;
}
