import { useEffect, useRef, useState } from "react";
import {
  captureAuthSession,
  isCurrentAuthSession,
  getAdminMintrudProtocolRegistryReconciliation,
  getAdminMintrudLocalReview,
} from "../../api/client";
import {
  summarizeWorkflow,
  nextMintrudWorkflowAction,
  validateWorkflowPlan,
} from "../../utils/mintrudWorkflowStatus.js";

const buttonClass =
  "rounded-lg border border-blue-300 bg-white px-3 py-2 text-sm font-semibold text-blue-800 disabled:opacity-50";

function StatusItem({ label, value }) {
  return <div className="rounded-lg border border-slate-200 bg-white p-3">
    <dt className="text-xs text-slate-500">{label}</dt>
    <dd className="mt-1 font-semibold text-slate-900">{value}</dd>
  </div>;
}

export function MintrudWorkflowStatusCard({ protocol, onOpenSync, onOpenSigning, onOpenDraft, onRefreshProtocol }) {
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [checkedAt, setCheckedAt] = useState("");
  const generation = useRef(0);

  useEffect(() => {
    return () => { generation.current += 1; };
  }, []);

  async function refresh() {
    if (busy) return;

    const ticket = ++generation.current;
    const owner = captureAuthSession();
    const current = () =>
      ticket === generation.current &&
      isCurrentAuthSession(owner);

    setBusy(true);
    setSummary(null);
    setCheckedAt("");
    setError("");

    try {
      const plan =
        await getAdminMintrudProtocolRegistryReconciliation(protocol.id);

      if (!current()) return;

      const ids = validateWorkflowPlan(protocol, plan);
      const reviews = [];

      // Maximum four read-only requests at a time.
      for (let index = 0; index < ids.length; index += 4) {
        const group = ids.slice(index, index + 4);

        const responses = await Promise.all(
          group.map(id => getAdminMintrudLocalReview(id))
        );

        if (!current()) return;
        reviews.push(...responses);
      }

      const result = summarizeWorkflow(protocol, plan, reviews);

      if (!current()) return;

      setSummary(result);
      setCheckedAt(new Date().toLocaleString("ru-RU"));
    } catch {
      if (current()) {
        setSummary(null);
        setError(
          "Не удалось полностью подтвердить состояние. " +
          "Действия по реестру не разрешены этой проверкой. " +
          "Обновите сведения и повторите чтение."
        );
      }
    } finally {
      if (current()) setBusy(false);
    }
  }

  const primary = nextMintrudWorkflowAction(protocol, summary);

  const primaryHandlers = {
    signing: onOpenSigning,
    draft: onOpenDraft,
    reload: onRefreshProtocol,
    refresh,
    sync: onOpenSync,
  };

  const primaryHandler = primaryHandlers[primary.target];

  const unsigned =
    protocol.status === "recorded" && protocol.is_signed !== true;

  return (
    <section
      data-testid="m4r6-unified-status-card"
      aria-label="Состояние протокола и Минтруда"
      className="mb-5 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-bold text-slate-900">
            Состояние оформления в Минтруде
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            Единая проверка переноса, применимости, готовности
            и утверждения. Только чтение.
          </p>
        </div>
        <button
          type="button"
          className={buttonClass}
          disabled={busy}
          onClick={refresh}
        >
          {busy ? "Проверяем…" : "Обновить состояние"}
        </button>
      </div>

      {!summary && !error && !busy && (
        <p role="status">
          Состояние реестра ещё не проверено. Нажмите
          «Обновить состояние».
        </p>
      )}

      {unsigned && (
        <p className="text-amber-800">
          Результаты комиссии зафиксированы, но подписание
          бумажного оригинала не подтверждено. Официальный
          перенос реквизитов заблокирован.
        </p>
      )}

      {busy && <p role="status">Читаем сведения сервера…</p>}
      {error && <p role="alert" className="text-red-700">{error}</p>}

      <section
        data-testid="m4r6-priority-action"
        data-next-action={primary.key}
        aria-label="Главное следующее действие"
        className="space-y-2 rounded-xl border border-blue-200 bg-white p-4"
      >
        <h3 className="font-bold text-slate-900">
          Главное следующее действие
        </h3>
        <p className="text-sm text-slate-700">
          {primary.reason}
        </p>

        {primary.target === "registry" ? (
          <a
            data-testid="m4r6-primary-link"
            href="/admin/registries?registry=mintrud&mintrudView=learners"
            className="inline-block rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white"
          >
            {primary.label}
          </a>
        ) : (
          <button
            type="button"
            data-testid="m4r6-primary-button"
            className="rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50"
            disabled={busy || typeof primaryHandler !== "function"}
            onClick={primaryHandler}
          >
            {primary.label}
          </button>
        )}
      </section>

      {summary && (
        <>
          <p className="text-xs text-slate-600">
            Проверено: {checkedAt}. Данные являются снимком
            состояния; после изменений выполните проверку снова.
          </p>

          <dl className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            <StatusItem
              label="Подписание"
              value={summary.signed
                ? "Подтверждено сервером"
                : "Не подтверждено"}
            />
            <StatusItem
              label="Реквизиты протокола и реестра"
              value={
                `Совпадают: ${summary.matching} из ${summary.total}. ` +
                `Не заполнены: ${summary.missing}.`
              }
            />
            <StatusItem
              label="Конфликты и защищённая история"
              value={summary.conflicts
                ? `Требуют сверки: ${summary.conflicts}`
                : "Не обнаружены"}
            />
            <StatusItem
              label="Применимость Минтруда"
              value={summary.applicabilityPending
                ? `Требуется подтверждение или проверка: ${summary.applicabilityPending}`
                : "Решения проверены"}
            />
            <StatusItem
              label="Замечания к готовности"
              value={summary.issues
                ? `Есть замечания у ${summary.issues} записей`
                : "По текущему чтению замечаний нет"}
            />
            <StatusItem
              label="Утверждение"
              value={summary.approvalPending
                ? `Нет актуального утверждения у ${summary.approvalPending} записей`
                : "Актуальное утверждение подтверждено"}
            />
          </dl>

          <p className="text-slate-800">
            Разрешение на подготовку XML по текущей серверной
            проверке: {summary.exportEligible} из {summary.total}.
            Перед созданием XML сервер повторно проверяет
            применимость, утверждение и историю.
          </p>

          {summary.signed && summary.eligibleToFill > 0 && (
            <p className="font-medium text-amber-800">
              Есть {summary.eligibleToFill} записей с доступными
              для заполнения реквизитами. Проверьте результат
              автоматической синхронизации и причину пропуска.
            </p>
          )}
        </>
      )}

      <details
        data-testid="m4r6-additional-actions"
        className="rounded-lg border border-slate-200 bg-white p-3"
      >
        <summary className="cursor-pointer font-medium text-blue-800">
          Дополнительные действия
        </summary>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className={buttonClass}
            onClick={onOpenSync}
          >
            Открыть сверку с протоколом
          </button>
          <a
            href="/admin/registries?registry=mintrud&mintrudView=learners"
            className={buttonClass}
          >
            Перейти к записям Минтруда
          </a>
        </div>
      </details>

      <p className="text-xs text-slate-600">
        Карточка не сохраняет решение о применимости,
        не подтверждает подписание, не утверждает записи
        и не создаёт XML.
      </p>
    </section>
  );
}