import { DistantTeacherConsentPanel } from "./DistantTeacherConsentPanel";
import { useEffect, useState, useRef } from "react";
import {
  readCompetitionDraft,
  makeCompetitionSavePayload,
  competitionDraftErrorMessage,
} from "../api/competitionDraftUi.mjs";

const EMPTY_DRAFT = {
  position: "",
  organization_name: "",
  municipality: "",
};

const FIELDS = [
  {
    name: "position",
    label: "Должность",
    placeholder: "Например, учитель информатики",
    maxLength: 255,
  },
  {
    name: "organization_name",
    label: "Образовательная организация",
    placeholder: "Полное наименование организации",
    maxLength: 512,
  },
  {
    name: "municipality",
    label: "Муниципалитет",
    placeholder: "Город или муниципальный район",
    maxLength: 255,
  },
];

export function DistantTeacherParticipantForm({ user, draftApi = null, consentApi = null }) {
  const generation = useRef(0);
  const pendingSave = useRef(null);
  const saving = useRef(false);
  const [reload, setReload] = useState(0);
  const [draft, setDraft] = useState(() => ({ ...EMPTY_DRAFT }));
  const [version, setVersion] = useState(null);
  const [applicationStatus, setApplicationStatus] = useState("draft");
  const [phase, setPhase] = useState(draftApi ? "loading" : "preview");
  const [errorMessage, setErrorMessage] = useState("");
  const [savedMessage, setSavedMessage] = useState("");
  const [versionConflict, setVersionConflict] = useState(false);

  useEffect(() => {
    const epoch = ++generation.current;
    pendingSave.current = null;
    saving.current = false;
    setDraft({ ...EMPTY_DRAFT });
    setVersion(null);
    setApplicationStatus("draft");
    setVersionConflict(false);
    setSavedMessage("");
    if (!draftApi) { setPhase("preview"); return undefined; }

    let active = true;
    setPhase("loading");
    setErrorMessage("");

    Promise.resolve()
      .then(() => draftApi.getMine())
      .then((application) => {
        if (!active || epoch !== generation.current) return;
        const loaded = readCompetitionDraft(application);
        setDraft(loaded.draft);
        setVersion(loaded.version);
        setApplicationStatus(loaded.status);
        setPhase("ready");
      })
      .catch((error) => {
        if (!active || epoch !== generation.current) return;
        setErrorMessage(competitionDraftErrorMessage(error));
        setPhase("load-error");
      });

    return () => {
      active = false;
      generation.current += 1;
    };
  }, [draftApi, user?.id, reload]);

  const inputLocked = Boolean(draftApi) && (
    phase !== "ready" ||
    applicationStatus !== "draft" ||
    versionConflict || Boolean(pendingSave.current)
  );

  const canSave = Boolean(draftApi) && phase === "ready" &&
    applicationStatus === "draft" && !versionConflict;

  async function handleSaveDraft() {
    if (!canSave || saving.current) return;
    saving.current = true;
    const epoch = generation.current;

    setErrorMessage("");
    setSavedMessage("");
    setPhase("saving");

    try {
      const payload = makeCompetitionSavePayload(draft, version);
      const fingerprint = JSON.stringify(payload);
      if (!pendingSave.current || pendingSave.current.fingerprint !== fingerprint) {
        pendingSave.current = { fingerprint, payload, key: crypto.randomUUID() };
      }
      const request = pendingSave.current;
      const result = await draftApi.saveDraft(request.payload, request.key);
      if (epoch !== generation.current) return;
      pendingSave.current = null;
      const saved = readCompetitionDraft(result);
      setDraft(saved.draft);
      setVersion(saved.version);
      setApplicationStatus(saved.status);
      setSavedMessage("Изменения черновика сохранены.");
    } catch (error) {
      if (epoch !== generation.current) return;
      if (error?.status === 409) {
        setVersionConflict(true);
      }
      setErrorMessage(competitionDraftErrorMessage(error));
    } finally {
      if (epoch === generation.current) {
        saving.current = false;
        setPhase("ready");
      }
    }
  }

  const profileName = String(
    user?.full_name ?? user?.fullName ?? user?.name ?? ""
  ).trim();

  const profileEmail = String(user?.email ?? "").trim();

  const hasEnteredData = Object.values(draft).some(
    (value) => value.trim().length > 0
  );

  function updateField(name, value) {
    if (pendingSave.current) return;
    setSavedMessage("");
    setDraft((previous) => ({
      ...previous,
      [name]: value,
    }));
  }

  return (
    <div className="mt-6 space-y-6">
      <div
        role="status"
        className="rounded-2xl border border-amber-200 bg-amber-50 p-5"
      >
        <h2 className="text-lg font-bold text-amber-950">
          Анкета участника
        </h2>
        <p className="mt-2 text-sm leading-7 text-amber-900">
          {draftApi
            ? "Сохраните черновик, чтобы продолжить заполнение позже. Сохранение не отправляет заявку на конкурс."
            : "Анкета доступна для ознакомления. Введенные данные не сохраняются и будут потеряны при закрытии или обновлении страницы."}
        </p>
      </div>

      <form
        className="space-y-6"
        onSubmit={(event) => event.preventDefault()}
        noValidate
      >
        <fieldset className="space-y-4 rounded-2xl border border-slate-200 p-5">
          <legend className="px-2 text-lg font-bold text-slate-900">
            Сведения из учетной записи
          </legend>

          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label
                htmlFor="dt-profile-name"
                className="block text-sm font-semibold text-slate-800"
              >
                Фамилия, имя, отчество
              </label>
              <input
                id="dt-profile-name"
                type="text"
                value={profileName}
                readOnly
                placeholder="Не заполнено в профиле"
                className="mt-2 w-full rounded-xl border border-slate-200 bg-slate-100 px-4 py-3 text-sm text-slate-800"
              />
            </div>

            <div>
              <label
                htmlFor="dt-profile-email"
                className="block text-sm font-semibold text-slate-800"
              >
                Электронная почта
              </label>
              <input
                id="dt-profile-email"
                type="email"
                value={profileEmail}
                readOnly
                placeholder="Не заполнено в профиле"
                className="mt-2 w-full rounded-xl border border-slate-200 bg-slate-100 px-4 py-3 text-sm text-slate-800"
              />
            </div>
          </div>

          <p className="text-xs leading-6 text-slate-500">
            Эти сведения берутся из учетной записи ОбрПортала.
            Редактирование профиля здесь не предусмотрено.
          </p>
        </fieldset>

        <fieldset className="space-y-4 rounded-2xl border border-slate-200 p-5">
          <legend className="px-2 text-lg font-bold text-slate-900">
            Анкета участника
          </legend>

          <div className="grid gap-5 md:grid-cols-2">
            {FIELDS.map((field) => (
              <div
                key={field.name}
                className={
                  field.name === "organization_name"
                    ? "md:col-span-2"
                    : ""
                }
              >
                <label
                  htmlFor={`dt-${field.name}`}
                  className="block text-sm font-semibold text-slate-800"
                >
                  {field.label}
                </label>

                <input
                  id={`dt-${field.name}`}
                  name={field.name}
                  type="text"
                  value={draft[field.name]}
                  maxLength={field.maxLength}
                  disabled={inputLocked}
                  placeholder={field.placeholder}
                  onChange={(event) =>
                    updateField(field.name, event.target.value)
                  }
                  className="mt-2 w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none transition focus:border-blue-600 focus:ring-2 focus:ring-blue-100"
                />
              </div>
            ))}
          </div>
        </fieldset>

        {draftApi && (
          <button type="button" disabled={phase === "saving" || phase === "loading"}
            onClick={() => {
              if (hasEnteredData && !window.confirm("Загрузить сохранённую заявку? Несохранённые изменения будут потеряны.")) return;
              setReload((value) => value + 1);
            }} className="rounded-xl border px-5 py-3">
            Загрузить сохранённую заявку
          </button>
        )}
        {draftApi && <p role="status">Статус: {applicationStatus === "draft" ? "Черновик" : applicationStatus}{version ? ` · Версия ${version}` : " · Ещё не сохранён"}</p>}
        {pendingSave.current && phase === "ready" && !versionConflict && (
          <p role="status">Результат сохранения не подтверждён. Повторите сохранение с теми же данными или загрузите заявку с сервера.</p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          {draftApi ? (
            <button
              type="button"
              disabled={!canSave}
              onClick={handleSaveDraft}
              className="rounded-xl bg-blue-700 px-6 py-3 text-sm font-bold text-white disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {phase === "saving" ? "Сохранение..." : "Сохранить черновик"}
            </button>
          ) : (
            <button
              type="button"
              disabled
              aria-disabled="true"
              className="cursor-not-allowed rounded-xl bg-slate-300 px-6 py-3 text-sm font-bold text-slate-600"
            >
              Сохранить черновик — пока недоступно
            </button>
          )}

          <button
            type="button"
            disabled={!hasEnteredData || inputLocked}
            onClick={() => setDraft({ ...EMPTY_DRAFT })}
            className="rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Очистить введенные поля
          </button>
        </div>

        {draftApi && phase === "loading" && (
          <p role="status" className="text-sm text-slate-600">
            Загрузка черновика...
          </p>
        )}

        {draftApi && applicationStatus !== "draft" && (
          <p role="status" className="text-sm text-slate-700">
            Статус заявки: {applicationStatus}. Редактирование недоступно.
          </p>
        )}

        {errorMessage && (
          <p role="alert" className="text-sm font-semibold text-red-700">
            {errorMessage}
          </p>
        )}

        {savedMessage && (
          <p role="status" className="text-sm text-green-700">
            {savedMessage}
          </p>
        )}

        <p className="text-sm leading-7 text-slate-500">
          Для настоящей подачи заявки потребуется открытие регистрации,
          подключение защищенного API, ознакомление с утвержденными
          конкурсными документами и подтверждение необходимых согласий.
        </p>
        <DistantTeacherConsentPanel key={user?.id ?? "preview"} consentApi={consentApi} />
      </form>
    </div>
  );
}
