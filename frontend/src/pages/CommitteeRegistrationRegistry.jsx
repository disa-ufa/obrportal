import { useEffect, useRef, useState } from "react";

import {
  captureAuthSession,
  isCurrentAuthSession,
  committeeRegistrationRequest,
} from "../api/client";

import { RegistrationDocumentDialog } from "../components/auth/RegistrationDocumentDialog";

const PAGE_SIZE = 25;

const STATES = {
  pending: "На рассмотрении",
  approved: "Регистрация одобрена",
  rejected: "Регистрация отклонена",
  revoked: "Допуск отозван",
};

const FILTERS = [
  ["", "Все анкеты", "all"],
  ["pending", "На рассмотрении", "pending"],
  ["approved", "Одобрены", "approved"],
  ["rejected", "Отклонены", "rejected"],
  ["revoked", "Допуск отозван", "revoked"],
];

const ACTIONS = {
  approved: "Одобрить регистрацию",
  rejected: "Отклонить",
  revoked: "Отозвать допуск",
};

const BTN =
  "rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50";

const PRIMARY =
  "rounded-lg bg-blue-700 px-4 py-2 text-sm font-bold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50";

const DANGER =
  "rounded-lg border border-red-200 bg-white px-4 py-2 text-sm font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50";

const FIELD =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100";

function display(value) {
  return value == null || value === ""
    ? "Не указано"
    : String(value);
}

function nameOf(form) {
  return [
    form.last_name,
    form.first_name,
    form.middle_name,
  ].filter(Boolean).join(" ");
}

function formatDate(value) {
  if (!value) return "Не указано";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "Некорректная дата";
  }

  return new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Yekaterinburg",
  }).format(date);
}

function errorMessage(error) {

  if (error?.status === 401) {
    return "Сеанс завершён или изменился. Войдите повторно.";
  }

  if (error?.status === 403) {
    return "Недостаточно полномочий для этой операции.";
  }

  if (error?.status === 404) {
    return "Анкета не найдена или больше недоступна.";
  }

  if (error?.status === 409) {
    return "Состояние записи изменилось. Обновите данные и проверьте актуальное решение.";
  }

  if (error?.status === 422) {
    return "Проверьте правильность введённых данных.";
  }

  return "Не удалось выполнить операцию. Обновите данные и повторите проверку.";
}

function Status({ state }) {

  const tone = {
    pending: "bg-amber-100 text-amber-900",
    approved: "bg-green-100 text-green-800",
    rejected: "bg-red-100 text-red-800",
    revoked: "bg-red-100 text-red-800",
  }[state] || "bg-slate-100 text-slate-700";

  return (
    <span className={`inline-flex rounded-full px-3 py-1 text-xs font-semibold ${tone}`}>
      {STATES[state] || "Неизвестный статус"}
    </span>
  );
}

function Info({ label, value }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium text-slate-500">
        {label}
      </dt>
      <dd className="mt-1 break-words text-sm font-medium text-slate-900">
        {display(value)}
      </dd>
    </div>
  );
}

function RegistryBody({ userId, revision, act, onDetailOpenChange, requestedRole, onBusyChange }) {

  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("pending");
  const [offset, setOffset] = useState(0);
  const [reload, setReload] = useState(0);

  const [list, setList] = useState(null);
  const [listError, setListError] = useState("");

  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailError, setDetailError] = useState("");

  const [decision, setDecision] = useState(null);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [openedDocument, setOpenedDocument] = useState(null);
  const [decisionError, setDecisionError] = useState("");

  const inFlight = useRef(false);
  const detailOwner = useRef(null);
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  useEffect(() => {

    const controller = new AbortController();
    const owner = captureAuthSession();

    let alive = true;

    setList(null);
    setListError("");

    committeeRegistrationRequest(owner, {
      kind: "list",
      query: {
        requested_role: requestedRole,
        q: query,
        state: filter,
        limit: String(PAGE_SIZE),
        offset: String(offset),
      },
      signal: controller.signal,
    })
      .then(result => {

        if (!alive) return;

        if (
          (result?.requested_role !== undefined && result.requested_role !== requestedRole) ||
          (requestedRole === "competition_expert" && result?.requested_role !== requestedRole) ||
          !Array.isArray(result?.items) ||
          !result.totals ||
          !Number.isInteger(result.filtered_total) ||
          result.filtered_total < 0
        ) {
          throw new Error("Invalid registry response");
        }

        for (const [, , key] of FILTERS) {
          if (
            !Number.isInteger(result.totals[key]) ||
            result.totals[key] < 0
          ) {
            throw new Error("Invalid registry totals");
          }
        }

        if (offset > 0 && result.filtered_total <= offset) {
          setOffset(
            Math.max(
              0,
              Math.floor(
                (result.filtered_total - 1) / PAGE_SIZE
              ) * PAGE_SIZE
            )
          );
          return;
        }

        setList(result);
      })
      .catch(error => {
        if (!alive || controller.signal.aborted) return;

        setList(null);
        setListError(errorMessage(error));
      });

    return () => {
      alive = false;
      controller.abort();
    };

  }, [userId, query, filter, offset, reload, revision]);

  useEffect(() => {

    detailOwner.current = null;

    setDetail(null);
    setDetailError("");
    setDecision(null);
    setReason("");

    if (!selected) return;

    const controller = new AbortController();
    const owner = captureAuthSession();

    let alive = true;

    committeeRegistrationRequest(owner, {
      kind: "detail",
      id: selected,
      query: { requested_role: requestedRole },
      signal: controller.signal,
    })
      .then(result => {

        if (!alive) return;

        if (
          result?.form?.id !== selected ||
          (result.form.requested_role !== undefined && result.form.requested_role !== requestedRole) ||
          (requestedRole === "competition_expert" && result.form.requested_role !== requestedRole) ||
          result.form.status !== "submitted" ||
          !STATES[result.form.membership_state] ||
          !Number.isInteger(result.form.membership_version) ||
          result.form.membership_version < 1 ||
          typeof result.form.membership_id !== "string" ||
          !result.form.membership_id ||
          typeof result.can_decide !== "boolean" ||
          !Array.isArray(result.history)
        ) {
          throw new Error("Invalid registration detail");
        }

        detailOwner.current = owner;

        setDetail(result);
      })
      .catch(error => {
        if (!alive || controller.signal.aborted) return;

        detailOwner.current = null;
        setDetail(null);
        setDetailError(errorMessage(error));
      });

    return () => {
      alive = false;
      detailOwner.current = null;
      controller.abort();
    };

  }, [userId, selected, reload, revision]);

  function clearSelection() {

    detailOwner.current = null;

    setOpenedDocument(null);
    setSelected(null);
    setDetail(null);
    setDetailError("");
    setDecision(null);
    setReason("");
    setDecisionError("");
  }

  

  function changeFilter(value) {

    if (inFlight.current) return;

    clearSelection();
    setList(null);
    setFilter(value);
    setOffset(0);
    setReload(value => value + 1);
  }

  function submitSearch(event) {

    event.preventDefault();

    if (inFlight.current) return;

    clearSelection();
    setList(null);
    setQuery(search.trim());
    setOffset(0);
    setReload(value => value + 1);
  }

  function openForm(id) {

    if (inFlight.current) return;

    clearSelection();

    setSelected(id);
    setReload(value => value + 1);
  }

  function acceptedDocument(kind) {
    const revision = detail?.[kind];
    if (!detail?.form || revision?.integrity_verified !== true || typeof revision.text !== "string" || !revision.text.trim()) return null;
    return { identity: `${detail.form.id}:${kind}:${revision.content_sha256 || revision.version || "accepted"}`,
      title: kind === "rules" ? "Принятое положение о конкурсе" : "Принятое согласие на обработку персональных данных",
      text: revision.text, version: revision.version, testOnly: detail.registration_checks?.test_documents === true };
  }

  const form = detail?.form;

  const canDecide = (
    detail?.can_decide === true &&
    form &&
    form.user_id !== userId
  );

  const possibleActions = (!canDecide
    ? []
    : form.membership_state === "pending"
      ? ["approved", "rejected"]
      : form.membership_state === "approved"
        ? ["revoked"]
        : []).filter(state => state !== 'approved' || (detail?.registration_checks?.has_form === true && detail?.registration_checks?.email_verified === true && detail?.registration_checks?.documents_verified === true));

  function startDecision(state) {

    if (
      saving ||
      !possibleActions.includes(state)
    ) return;

    setDecision({
      state,
      intentId: form.id,
      membershipId: form.membership_id,
      version: form.membership_version,
      key: crypto.randomUUID(),
    });

    setReason("");
    setDecisionError("");
  }

  async function confirmDecision() {

    if (
      inFlight.current ||
      !decision ||
      !form ||
      !possibleActions.includes(decision.state) ||
      decision.intentId !== form.id ||
      decision.membershipId !== form.membership_id ||
      decision.version !== form.membership_version
    ) return;

    const explanation = reason.trim();

    if (
      ["rejected", "revoked"].includes(decision.state) &&
      !explanation
    ) {
      setDecisionError("Укажите причину решения.");
      return;
    }

    const owner = detailOwner.current;

    if (!owner || !isCurrentAuthSession(owner)) {

      clearSelection();
      setList(null);
      setListError("Сеанс изменился. Войдите повторно.");

      return;
    }

    const operation = { ...decision };

    inFlight.current = true;

    onBusyChange(true);
    setSaving(true);
    setDecisionError("");

    let started = false;

    try {

      await act(async () => {

        started = true;

        try {

          await committeeRegistrationRequest(owner, {
            kind: "decision",
            id: operation.membershipId,
            key: operation.key,
            data: {
              state: operation.state,
              expected_version: operation.version,
              reason: explanation,
            },
          });

          if (
            active.current &&
            isCurrentAuthSession(owner)
          ) {
            setDecision(null);
            setReason("");
            setDetail(null);
            setList(null);
            detailOwner.current = null;
            setReload(value => value + 1);
          }

        } catch (error) {

          if (active.current) {

            setDecision(null);
            setDetail(null);
            setList(null);

            detailOwner.current = null;

            setDecisionError(
              errorMessage(error) +
              " Перед повторной попыткой обязательно проверьте состояние анкеты."
            );

            setReload(value => value + 1);
          }

          throw error;
        }

      }, "Решение по регистрационной анкете сохранено");

      if (!started && active.current) {
        setDecisionError(
          "Выполняется другая операция. Повторите после её завершения."
        );
      }

    } finally {

      inFlight.current = false;

      if (active.current) { setSaving(false); onBusyChange(false); }
    }
  }

  
  const detailArticle = useRef(null);
  const registryHeading = useRef(null);
  const previousSelection = useRef(null);

  useEffect(() => {
    onDetailOpenChange?.(Boolean(selected));

    return () => {
      onDetailOpenChange?.(false);
    };
  }, [selected, onDetailOpenChange]);

  useEffect(() => {
    const target = selected
      ? detailArticle.current
      : previousSelection.current
        ? registryHeading.current
        : null;

    previousSelection.current = selected;

    if (target) {
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "start" });
    }
  }, [selected]);

return (
    <section
      id="committee-registration-forms"
      data-testid="committee-registration-registry"
      className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
    >

      {!selected && (<>
<div className="flex flex-wrap items-start justify-between gap-4">

        <div>
          <h2 ref={registryHeading} tabIndex={-1} className="text-xl font-bold text-slate-900">
            Регистрационные анкеты
          </h2>

          <p className="mt-2 text-sm leading-6 text-slate-600">
            Анкеты, направленные оргкомитету для получения
            допуска. Конкурсные работы рассматриваются отдельно.
          </p>
        </div>

        

      </div>

      <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-5">

        {FILTERS.map(([value, title, totalKey]) => (
          <button
            key={totalKey}
            type="button"
            disabled={saving}
            aria-pressed={filter === value}
            onClick={() => changeFilter(value)}
            className={`rounded-xl border p-4 text-left transition ${
              filter === value
                ? "border-blue-300 bg-blue-50"
                : "border-slate-200 bg-slate-50 hover:bg-slate-100"
            }`}
          >
            <span className="block text-xs font-semibold text-slate-600">
              {title}
            </span>

            <span className="mt-2 block text-2xl font-black text-slate-900">
              {list ? list.totals[totalKey] : "—"}
            </span>
          </button>
        ))}

      </div>

      <form
        onSubmit={submitSearch}
        className="mt-5 flex flex-wrap items-end gap-3"
      >

        <label className="min-w-[220px] flex-1">

          <span className="mb-1 block text-sm font-medium text-slate-700">
            Поиск регистрационных анкет
          </span>

          <input
            type="search"
            maxLength={200}
            value={search}
            disabled={saving}
            onChange={event => setSearch(event.target.value)}
            placeholder="ФИО, организация, муниципалитет"
            className={FIELD}
          />

        </label>

        <button
          type="submit"
          disabled={saving}
          className={PRIMARY}
        >
          Найти
        </button>

        <button
          type="button"
          className={BTN}
          disabled={saving}
          onClick={() => {

            clearSelection();

            setSearch("");
            setQuery("");
            setFilter("");
            setOffset(0);
            setList(null);

            setReload(value => value + 1);
          }}
        >
          Сбросить
        </button>

      </form>

      {listError ? (

        <p
          role="alert"
          className="mt-5 rounded-xl bg-red-50 p-4 text-sm text-red-800"
        >
          {listError}
        </p>

      ) : !list ? (

        <p role="status" className="mt-6 text-sm text-slate-500">
          Загружаем регистрационные анкеты...
        </p>

      ) : (

        <>

          <p className="mt-5 text-sm text-slate-500">
            Найдено: {list.filtered_total}
          </p>

          {list.items.length === 0 ? (

            <div className="mt-3 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 py-10 text-center">

              <p className="font-semibold text-slate-700">
                {list.totals.all === 0
                  ? "Регистрационных анкет пока нет"
                  : "По заданным условиям анкеты не найдены"}
              </p>

              <p className="mt-2 text-sm text-slate-500">
                {list.totals.all === 0
                  ? "Здесь появятся завершённые анкеты, направленные оргкомитету."
                  : "Измените параметры поиска или фильтр."}
              </p>

            </div>

          ) : (

            <div className="mt-3 overflow-x-auto rounded-xl border border-slate-200">

              <table className="w-full min-w-[780px] text-left text-sm">

                <thead className="bg-slate-50 text-xs font-semibold text-slate-600">
                  <tr>
                    <th scope="col" className="p-3">{requestedRole === "competition_expert" ? "Эксперт" : "Участник"}</th>
                    <th scope="col" className="p-3">Организация</th>
                    <th scope="col" className="p-3">Дата подачи</th>
                    <th scope="col" className="p-3">Статус</th>
                    <th scope="col" className="p-3">Действие</th>
                  </tr>
                </thead>

                <tbody className="divide-y divide-slate-100">

                  {list.items.map(item => (
                    <tr
                      key={item.id}
                      className={
                        selected === item.id
                          ? "bg-blue-50"
                          : "hover:bg-slate-50"
                      }
                    >

                      <td className="p-3 align-top font-semibold text-slate-900">
                        {nameOf(item) || "ФИО не указано"}
                      </td>

                      <td className="p-3 align-top text-slate-700">
                        <p>{display(item.organization_name)}</p>

                        <p className="mt-1 text-xs text-slate-500">
                          {display(item.municipality)}
                        </p>
                      </td>

                      <td className="p-3 align-top text-xs text-slate-600">
                        {formatDate(item.submitted_at)}
                      </td>

                      <td className="p-3 align-top">
                        <Status state={item.membership_state} />
                      </td>

                      <td className="p-3 align-top">
                        <button
                          type="button"
                          disabled={saving}
                          className="font-semibold text-blue-700 hover:underline disabled:opacity-50"
                          onClick={() => openForm(item.id)}
                        >
                          Подробнее
                        </button>
                      </td>

                    </tr>
                  ))}

                </tbody>

              </table>

            </div>

          )}

          {list.filtered_total > PAGE_SIZE && (

            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">

              <button
                type="button"
                className={BTN}
                disabled={saving || offset === 0}
                onClick={() => {

                  clearSelection();
                  setList(null);

                  setOffset(value =>
                    Math.max(0, value - PAGE_SIZE)
                  );
                }}
              >
                Назад
              </button>

              <span className="text-xs text-slate-600">
                {offset + 1}–{Math.min(
                  offset + PAGE_SIZE,
                  list.filtered_total
                )} из {list.filtered_total}
              </span>

              <button
                type="button"
                className={BTN}
                disabled={
                  saving ||
                  offset + PAGE_SIZE >= list.filtered_total
                }
                onClick={() => {

                  clearSelection();
                  setList(null);

                  setOffset(value => value + PAGE_SIZE);
                }}
              >
                Далее
              </button>

            </div>

          )}

        </>
      )}
</>)}

      {decisionError && (

        <p
          role="alert"
          className="mt-5 rounded-xl bg-amber-50 p-4 text-sm text-amber-900"
        >
          {decisionError}
        </p>

      )}

      {selected && (

        <article ref={detailArticle} tabIndex={-1} aria-label={requestedRole === "competition_expert" ? "Регистрационная анкета эксперта" : "Регистрационная анкета участника"} className="scroll-mt-28 space-y-5 outline-none">

          <div className="flex flex-wrap items-center justify-between gap-3">

            <h3 className="text-lg font-bold text-slate-900">
              {requestedRole === "competition_expert" ? "Карточка эксперта" : "Карточка участника"}
            </h3>

            <button
              type="button"
              disabled={saving}
              className={BTN}
              onClick={clearSelection}
            >
              ← Вернуться к анкетам
            </button>

          </div>

          {detailError ? (

            <p role="alert" className="text-sm text-red-700">
              {detailError}
            </p>

          ) : !detail ? (

            <p role="status" className="text-sm text-slate-500">
              Загружаем сведения об анкете...
            </p>

          ) : (

            <>

              <div className="flex flex-wrap items-center justify-between gap-3">

                <h4 className="text-2xl font-bold text-slate-900">
                  {nameOf(form)}
                </h4>

                <Status state={form.membership_state} />

              </div>

              

<section className="space-y-4 rounded-xl border border-slate-200 p-4">
  <div>
    <h4 className="mb-3 font-semibold text-slate-900">
      Контактные данные
    </h4>
    <dl className="grid gap-3 sm:grid-cols-2">
      <Info label="Электронная почта" value={form.email} />
      <Info label="Телефон" value={form.phone} />
    </dl>
  </div>

  <div className="border-t border-slate-100 pt-4">
    <h4 className="mb-3 font-semibold text-slate-900">
      Профессиональные сведения
    </h4>

    <dl className="grid gap-3 sm:grid-cols-2">
      <Info label="Организация" value={form.organization_name} />
      <Info label="Муниципалитет" value={form.municipality} />
      <Info label="Должность" value={form.position} />
      <Info label="Дата подачи (Уфа)" value={formatDate(form.submitted_at)} />
    </dl>
  </div>
</section>



              

<div className="space-y-2 rounded-lg bg-slate-50 p-3 text-sm">

  <p className={detail.registration_checks?.email_verified === true
      ? "text-green-700"
      : "text-red-700"}>
    {detail.registration_checks?.email_verified === true
      ? "✓ Электронная почта подтверждена"
      : "Подтверждение электронной почты не пройдено"}
  </p>

  <p className={
      detail.registration_checks?.has_form === true &&
      detail.registration_checks?.documents_verified === true
        ? "text-green-700"
        : "text-red-700"
    }>
    {detail.registration_checks?.has_form === true &&
     detail.registration_checks?.documents_verified === true
      ? "✓ Условия участия и согласие приняты"
      : "Принятие обязательных условий не подтверждено"}
  </p>


  {form.membership_state === "pending" &&
    !(
      detail.registration_checks?.has_form === true &&
      detail.registration_checks?.email_verified === true &&
      detail.registration_checks?.documents_verified === true
    ) && (
      <p role="alert" className="font-medium text-red-700">
        Одобрение недоступно: автоматические проверки не пройдены.
      </p>
  )}

</div>



              

              



<details className="rounded-xl border border-slate-200 p-4">
  <summary className="cursor-pointer font-semibold text-slate-900">Согласие и условия участия</summary>
  <dl className="mt-3"><Info label="Принятие условий (Уфа)" value={formatDate(form.accepted_at)} /></dl>
  {[["rules", "Положение о конкурсе"], ["consent", "Согласие на обработку персональных данных"]].map(([kind, label]) => (
    <div key={kind} className="mt-3">
      <button type="button" className="text-sm font-semibold text-blue-700 underline disabled:text-slate-500"
        disabled={!acceptedDocument(kind)} onClick={() => setOpenedDocument(kind)}>{label}</button>
      <p className="text-xs text-slate-500">{acceptedDocument(kind) ? "Принятая редакция доступна." : "Принятая редакция временно недоступна."}</p>
    </div>
  ))}
</details>

<section className="space-y-3 rounded-xl border border-slate-200 p-4">
  <h4 className="font-semibold text-slate-900">
    Решение оргкомитета
  </h4>

  <p className="text-sm text-slate-600">
    Рассмотрение первоначальной регистрационной анкеты.
  </p>

  {possibleActions.length > 0 && !decision && (

                <div className="flex flex-wrap gap-3">

                  {possibleActions.map(state => (

                    <button
                      key={state}
                      type="button"
                      disabled={saving}
                      className={
                        state === "approved"
                          ? PRIMARY
                          : DANGER
                      }
                      onClick={() => startDecision(state)}
                    >
                      {ACTIONS[state]}
                    </button>

                  ))}

                </div>

              )}

  {decision && (

                <div className="space-y-4 rounded-xl border border-slate-300 bg-slate-50 p-4">

                  <h4 className="font-bold text-slate-900">
                    Подтвердите решение: {ACTIONS[decision.state]}
                  </h4>

                  <p className="text-sm text-slate-700">
                    {requestedRole === "competition_expert" ? "Эксперт" : "Участник"}: {nameOf(form)}
                  </p>

                  <label className="block">

                    <span className="mb-2 block text-sm font-medium text-slate-700">
                      {decision.state === "approved"
                        ? "Комментарий (необязательно)"
                        : "Причина решения (обязательно)"}
                    </span>

                    <textarea
                      className={FIELD}
                      rows={4}
                      maxLength={2048}
                      disabled={saving}
                      value={reason}
                      onChange={event => setReason(event.target.value)}
                    />

                  </label>

                  <div className="flex flex-wrap gap-3">

                    <button
                      type="button"
                      disabled={
                        saving ||
                        (
                          decision.state !== "approved" &&
                          !reason.trim()
                        )
                      }
                      className={
                        decision.state === "approved"
                          ? PRIMARY
                          : DANGER
                      }
                      onClick={confirmDecision}
                    >
                      {saving
                        ? "Сохраняем решение..."
                        : "Подтвердить решение"}
                    </button>

                    <button
                      type="button"
                      disabled={saving}
                      className={BTN}
                      onClick={() => {
                        setDecision(null);
                        setReason("");
                        setDecisionError("");
                      }}
                    >
                      Отмена
                    </button>

                  </div>

                </div>

              )}

</section>

<section className="space-y-3 rounded-xl border border-slate-200 p-4">

                <h4 className="font-bold text-slate-900">
                  История рассмотрения
                </h4>

                {detail.history.length === 0 ? (

                  <p className="text-sm text-slate-500">
                    События не найдены.
                  </p>

                ) : (

                  <ol className="space-y-3">

                    {detail.history.map(event => (

                      <li
                        key={event.membership_version}
                        className="rounded-lg border border-slate-200 p-3"
                      >

                        <div className="flex flex-wrap items-center justify-between gap-2">

                          <Status state={event.new_state} />

                          <span className="text-xs text-slate-500">
                            {formatDate(event.occurred_at)}
                          </span>

                        </div>

                        

                        {event.reason && (

                          <p className="mt-2 whitespace-pre-wrap break-words text-sm text-slate-700">
                            Причина: {event.reason}
                          </p>

                        )}

                      </li>

                    ))}

                  </ol>

                )}

              </section>

              

            </>

          )}

        </article>

      )}

      {!selected && (<p className="mt-5 text-xs leading-5 text-slate-500">
        В реестр включаются только отправленные регистрационные анкеты.
        Ранее оформленные допуски без анкеты представлены ниже.
        Время указано по Уфе.
      </p>)}

      <RegistrationDocumentDialog revision={openedDocument ? acceptedDocument(openedDocument) : null} onClose={() => setOpenedDocument(null)} />
    </section>
  );
}

export function CommitteeRegistrationRegistry(props) {

  const [generation, setGeneration] = useState(0);
  const [requestedRole, setRequestedRole] = useState("competition_participant");
  const [busy, setBusy] = useState(false);

  useEffect(() => {

    function resetSession() {
      setGeneration(value => value + 1);
    }

    window.addEventListener(
      "obrportal-auth-change", resetSession
    );

    window.addEventListener(
      "storage", resetSession
    );

    return () => {

      window.removeEventListener(
        "obrportal-auth-change", resetSession
      );

      window.removeEventListener(
        "storage", resetSession
      );
    };

  }, []);

  if (!props.userId) return null;

  return (
    <>
      <div role="group" aria-label="Роль регистрационных анкет" className="flex gap-2">
        {[["competition_participant", "Участники"], ["competition_expert", "Эксперты"]].map(([role, title]) => (
          <button type="button" key={role} disabled={busy} aria-pressed={requestedRole === role}
            onClick={() => { if (!busy) setRequestedRole(role); }}
            className={requestedRole === role ? PRIMARY : BTN}>{title}</button>
        ))}
      </div>
      <RegistryBody key={`${props.userId}:${generation}:${requestedRole}`} {...props}
        requestedRole={requestedRole} onBusyChange={setBusy} />
    </>
  );
}
