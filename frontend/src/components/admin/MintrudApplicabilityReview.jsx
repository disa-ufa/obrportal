import React, { useEffect, useState } from "react";
const LABELS = { required: "Требуется по текущему правилу", not_required: "Не требуется по текущему правилу", needs_review: "Требуется отдельное рассмотрение" };
export default function MintrudApplicabilityReview({ obligationId, api, reload, busy, onBusy, onSaved }) {
  const [review, setReview] = useState(null);
  const [message, setMessage] = useState("");
  const [historicalReviewRef, setHistoricalReviewRef] = useState("");
  const [pending, setPending] = useState(false);
  useEffect(() => { setReview(null); setMessage(""); setHistoricalReviewRef(""); }, [obligationId]);
  async function inspect() {
    setPending(true); setMessage(""); setReview(null);
    try { setReview(await api.getAdminMintrudLocalReview(obligationId)); }
    catch { setMessage("Проверка недоступна. Сохранение решения заблокировано."); }
    finally { setPending(false); }
  }
  async function reconcileLegacy() {
    if (!review?.can_reconcile_missing_applicability || pending || busy) return;
    if (!historicalReviewRef.trim()) { setMessage('Укажите документ или номер решения, подтверждающий историческую применимость.'); return; }
    if (!window.confirm('Подтверждаете применимость на дату исходного утверждения по указанному основанию и восстановление сохранённого решения? Сервер проверит историю XML и актуальность утверждения. Само утверждение не меняется, XML не создаётся.')) return;
    setPending(true); onBusy(true); setMessage('');
    try {
      await api.reconcileAdminMintrudMissingApplicability(obligationId, {
        expected_input_fingerprint: review.input_fingerprint,
        expected_approval_event_id: review.reconciliation_approval_event_id,
        expected_rule_version: review.rule_version,
        historical_review_ref: historicalReviewRef.trim(),
        confirmed: true,
      });
      setReview(null);
      onSaved('Применимость восстановлена и записана в аудит. Обновляем готовность к XML.');
      await reload(obligationId);
      try { setReview(await api.getAdminMintrudLocalReview(obligationId)); }
      catch { setMessage('Сверка сохранена, но обновить просмотр не удалось. Повторите проверку готовности.'); }
    } catch (error) {
      setReview(null);
      setMessage(error?.payload?.detail?.message || 'Сверка не выполнена. Обновите расчёт и проверьте историю утверждения.');
    } finally { setPending(false); onBusy(false); }
  }
  async function save() {
    if (!review?.can_save || pending || busy) return;
    if (!window.confirm(`Сохранить результат текущего правила: «${LABELS[review.calculated_decision]}»? Это изменит решение о применимости и создаст запись аудита. Утверждение и XML не создаются.`)) return;
    setPending(true); onBusy(true);
    try {
      await api.confirmAdminMintrudLocalReview(obligationId, { expected_version: review.decision_version, expected_input_fingerprint: review.input_fingerprint, confirmed: true });
      setReview(null); onSaved("Решение сохранено. Повторите проверку готовности."); await reload(obligationId);
    } catch (e) { setReview(null); setMessage(e?.payload?.detail?.message || "Решение не сохранено. Повторите проверку; защищённая история требует отдельной сверки."); }
    finally { setPending(false); onBusy(false); }
  }
  return <div className="mt-3 w-full rounded-xl border border-slate-200 bg-white p-4 text-sm leading-6" data-testid="mintrud-applicability-review">
    <button type="button" className="font-semibold text-blue-700 disabled:opacity-50" disabled={pending || busy} onClick={inspect}>Проверить применимость и готовность</button>
    {review && <button type="button" className="ml-3 rounded-lg border border-slate-200 px-3 py-1 text-sm text-slate-600" disabled={pending || busy} onClick={() => { setReview(null); setHistoricalReviewRef(""); }}>Свернуть проверку</button>}
    {message && <p role="status" className="mt-2">{message}</p>}
    {review && <div className="mt-2 space-y-2">
      {review.can_reconcile_missing_applicability && (
        <button type="button" onClick={reconcileLegacy} disabled={pending || busy}
          className="rounded border border-blue-500 bg-blue-50 px-3 py-2 font-semibold text-blue-900"
          data-testid="mintrud-reconcile-approved-applicability">
          Восстановить готовность для утверждённой записи
        </button>
      )}

      {review.decision_state === 'missing' && <p role="status">Нет сохранённого решения о применимости. Утверждение не заменяет это решение; повторное утверждение не исправляет отсутствие.</p>}
      {review.can_reconcile_missing_applicability && <label className="block">
        Основание исторической сверки (документ или номер решения)
        <input value={historicalReviewRef} onChange={event => setHistoricalReviewRef(event.target.value)}
          maxLength={512} disabled={pending || busy} className="mt-1 block w-full rounded border px-2 py-1" />
        <span>Подтвердите применимость на дату исходного утверждения. Сегодняшнее правило само по себе этого не доказывает.</span>
      </label>}
      {review.reconciliation_block_reason && review.decision_state === 'missing' && <p>Причина отказа в восстановлении: {review.reconciliation_block_reason}</p>}
      <p>{review.message}</p><p>{LABELS[review.calculated_decision]}: {review.rule_reason === "The course is classified as occupational safety training." ? "Программа относится к обучению по охране труда." : review.rule_reason}</p>
      <p>Утверждение: {review.approval_current ? "актуально" : "не подтверждено"}. {review.historical_export ? "Есть история выгрузки — повторное включение запрещено." : ""}</p>
      {review.issues.length > 0 && <><p>Исправьте сведения в профиле слушателя, данных Минтруда или программе курса:</p><ul className="list-disc pl-4">{review.issues.map((issue,i)=><li key={`${issue.code}-${i}`}>{issue.message}</li>)}</ul></>}
      <p>Сохранение расчёта не заменяет решение комиссии и не разрешает экспорт.</p>
      {review.can_save && <button type="button" className="rounded border border-blue-300 px-2 py-1 text-blue-800 disabled:opacity-50" onClick={save} disabled={pending || busy}>Подтвердить и сохранить расчёт</button>}
    </div>}
  </div>;
}
