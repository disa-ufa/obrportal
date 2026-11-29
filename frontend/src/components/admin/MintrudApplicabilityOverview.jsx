import { useEffect, useState } from 'react';

export default function MintrudApplicabilityOverview({ api, revision = 0, obligations = [] }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [visible, setVisible] = useState(false);
  const [cursor, setCursor] = useState('');
  useEffect(() => {
    let active = true;
    setData(null); setError('');
    api.getAdminMintrudMissingApplicabilityPreview({ after_id: cursor || undefined })
      .then(result => {
        if (!active) return;
        if (result?.read_only !== true || result?.database_writes !== 0 || !Array.isArray(result.items)) {
          throw Error('unverified_preview');
        }
        setData(result);
      }).catch(() => { if (active) setError('Обзор применимости недоступен. Восстановление не запускалось.'); });
    return () => { active = false; };
  }, [api, revision, cursor]);
  const byId = new Map(obligations.map(row => [row.id, row]));
  return <section className="my-4 rounded-xl border border-amber-200 bg-amber-50 p-4" aria-label="Отсутствующая применимость Минтруда">
    <h3 className="font-semibold">Контроль сохранённой применимости</h3>
    {error ? <p role="alert">{error}</p> : <p role="status">
      {data ? `Утверждено без решения: ${data.summary.approved_without_decision}. Без истории выгрузки и событий: ${data.summary.preliminary_no_history}.` : 'Проверяем количество записей…'}
    </p>}
    <button type="button" disabled={!data} onClick={() => setVisible(value => !value)} className="mt-2 underline">
      Предварительный просмотр групповой сверки
    </button>
    {visible && data && <div>
      <p>Только просмотр. Текущее правило не доказывает историческую применимость. Для каждой записи нужны основание сверки и отдельное подтверждение администратора.</p>
      <ul className="my-3 space-y-2">{data.items.map(item => <li key={item.obligation_id}>
        <div className="font-semibold text-slate-900">{byId.get(item.obligation_id)?.user_full_name || "Слушатель вне загруженного списка"}</div><div className="text-sm text-slate-600">{byId.get(item.obligation_id)?.course_title || "Программа не отображается в текущем списке"}</div><details className="text-xs text-slate-500"><summary>Идентификатор записи</summary><code className="break-all">{item.obligation_id}</code></details> — {item.can_reconcile_missing_applicability
          ? 'Технические условия проверены; требуется историческая сверка'
          : `Восстановление заблокировано: ${item.reconciliation_block_reason}`}.
        {item.rule_version && ` Правило ${item.rule_version}.`}
        {item.issues?.length > 0 && ` Замечания: ${item.issues.join(', ')}.`}
      </li>)}</ul>
      <button type="button" disabled={!cursor} onClick={() => setCursor('')} className="mr-4 underline">К началу</button>
      <button type="button" disabled={!data.next_cursor} onClick={() => setCursor(data.next_cursor)} className="underline">Следующие записи</button>
      <p>Массовое восстановление и создание XML здесь не выполняются.</p>
    </div>}
  </section>;
}
