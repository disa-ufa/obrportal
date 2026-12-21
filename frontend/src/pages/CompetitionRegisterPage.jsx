import {
  useState as competitionUseState,
  useEffect as competitionUseEffect,
  useRef as competitionUseRef,
} from "react";
import { Link } from "react-router-dom";
import { RegistrationDocumentDialog } from "../components/auth/RegistrationDocumentDialog";
import { normalizeRegistrationText, normalizeRegistrationPhone, registrationMembershipMessage } from "../utils/competitionRegistrationFlow";
import { registrationDocument } from "../utils/competitionRegistrationDocuments";
import {
  captureAuthSession,
  isCurrentAuthSession,
  competitionAccountRegistrationRequest,
} from "../api/client";
import {
  ArrowLeft,
  UserRoundPlus,
  Mail,
  UserRound,
  Phone,
  Building2,
  MapPin,
  BriefcaseBusiness,
  ShieldCheck,
} from "lucide-react";

import { CompetitionBrandMark } from "../components/auth/CompetitionBrandMark";
import { AuthField } from "../components/auth/AuthField";

function CompetitionRegisterForm({
    user = null,
  registrationAvailable = false,
  onRegister,
  loading = false,
    registrationNotice,
    registrationDocuments,
    registrationError,
    registrationReceipt,
    syntheticRegistration,
    resendLoading,
    resendNotice,
    onResend,
    onRefreshStatus,
    statusLoading,
    accountEmail,
    registrationMembership,
    requestedRole,
    onRoleChange,
}) {
  const isExpertRegistration = requestedRole === "competition_expert";

  const rules = registrationDocument(registrationDocuments, "rules");
  const consent = registrationDocument(registrationDocuments, "consent");
  const [acceptedRules, setAcceptedRules] = competitionUseState("");
  const [acceptedConsent, setAcceptedConsent] = competitionUseState("");
  const [openedDocument, setOpenedDocument] = competitionUseState(null);
  const rulesIdentity = rules?.identity || "";
  const consentIdentity = consent?.identity || "";
  const rulesAccepted = Boolean(rulesIdentity && acceptedRules === rulesIdentity);
  const consentAccepted = Boolean(consentIdentity && acceptedConsent === consentIdentity);

  competitionUseEffect(() => { setAcceptedRules(""); }, [rulesIdentity]);
  competitionUseEffect(() => { setAcceptedConsent(""); }, [consentIdentity]);

  const available =
    registrationAvailable === true &&
    typeof onRegister === "function";

  async function submit(event) {
    event.preventDefault();

    if (!available || loading || !rulesAccepted || !consentAccepted) return;

    const fields = Object.fromEntries(
      new FormData(event.currentTarget).entries()
    );

    await onRegister(fields);
  }

  return (
    <section
      data-testid="competition-register-page"
      className="min-h-screen bg-gradient-to-br from-blue-50 via-slate-50 to-indigo-50 px-4 py-8 sm:px-6 sm:py-12"
      aria-labelledby="competition-register-title"
    >
      <div className="mx-auto max-w-[740px]">
        <Link
          to="/distant-teacher"
          className="mx-auto mb-7 flex w-fit items-center gap-3 text-slate-900"
          aria-label="Главная страница конкурса"
        >
          <CompetitionBrandMark className="h-16 w-16 shrink-0"/>
          <span>
            <span className="block text-lg font-black leading-tight">
              Учитель дистанционного<br/>образования
            </span>
            <span className="mt-1 block text-xs text-slate-600">
              Республиканский конкурс
            </span>
          </span>
        </Link>

        <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xl shadow-blue-900/5 sm:p-9">
          <div className="mb-7 text-center">
            <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-blue-50 text-blue-700">
              <UserRoundPlus size={28} aria-hidden="true"/>
            </div>

            <h1
              id="competition-register-title"
              className="text-2xl font-black tracking-tight text-slate-900"
            >
              {isExpertRegistration
                ? (user
                    ? "Заявка на получение статуса эксперта"
                    : "Регистрация эксперта конкурса")
                : (user
                    ? "Заявка на участие в конкурсе"
                    : "Регистрация участника конкурса")}
            </h1>

            <p className="mt-3 text-sm leading-6 text-slate-600">
              {isExpertRegistration
                ? "Заполните анкету для регистрации в качестве эксперта конкурса."
                : "Заполните анкету для подачи заявки на участие в конкурсе."}
            </p>
          </div>

          {!registrationMembership && !registrationReceipt && (
            <div
              role="group"
              aria-label="Тип регистрации"
              className="mb-6 grid grid-cols-2 gap-1.5 rounded-xl border border-slate-200 bg-slate-100 p-1.5"
            >
              <button
                type="button"
                aria-pressed={!isExpertRegistration}
                disabled={loading}
                onClick={() => {
                  if (!isExpertRegistration) return;
                  onRoleChange("competition_participant");
                  setOpenedDocument(null);
                  setAcceptedRules("");
                  setAcceptedConsent("");
                }}
                className={`flex min-h-12 items-center justify-center gap-2 rounded-lg px-3 py-3 text-sm font-bold transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50 ${
                  !isExpertRegistration
                    ? "bg-blue-700 text-white shadow-sm"
                    : "text-slate-600 hover:bg-white hover:text-blue-700"
                }`}
              >
                <UserRound size={19} aria-hidden="true"/>
                Участник
              </button>

              <button
                type="button"
                aria-pressed={isExpertRegistration}
                disabled={loading}
                onClick={() => {
                  if (isExpertRegistration) return;
                  onRoleChange("competition_expert");
                  setOpenedDocument(null);
                  setAcceptedRules("");
                  setAcceptedConsent("");
                }}
                className={`flex min-h-12 items-center justify-center gap-2 rounded-lg px-3 py-3 text-sm font-bold transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50 ${
                  isExpertRegistration
                    ? "bg-blue-700 text-white shadow-sm"
                    : "text-slate-600 hover:bg-white hover:text-blue-700"
                }`}
              >
                <ShieldCheck size={19} aria-hidden="true"/>
                Эксперт
              </button>
            </div>
          )}

          {user && (
            <div className="mb-6 rounded-xl border border-blue-100 bg-blue-50 p-4 text-sm leading-6 text-blue-900">
              Вы вошли в ОбрПортал. Заполните анкету для участия
              в конкурсе. Повторная регистрация учётной записи
              и установка нового пароля не требуются.
              Данные основного профиля не изменятся.
            </div>
          )}

          {!available && !registrationMembership && !registrationReceipt && (
            <div
              role="status"
              className="mb-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900"
            >
              {registrationNotice}
            </div>
          )}

          <form onSubmit={submit} aria-busy={loading || statusLoading}>
  <div className="mb-6 space-y-4">
    {user && registrationMembership && (
      <section
        aria-live="polite"
        className="rounded-xl border border-blue-200 bg-blue-50 p-5 space-y-3"
      >
        <h3 className="font-semibold text-blue-950">
          Состояние регистрационной заявки
        </h3>
        <p className="text-sm leading-6 text-blue-900">
          {registrationMembershipMessage(registrationMembership.state)}
        </p>
        <Link
          to={isExpertRegistration ? "/distant-teacher/expert" : "/distant-teacher/participant"}
          className="inline-flex rounded-lg bg-blue-700 px-4 py-2 text-sm font-bold text-white hover:bg-blue-800"
        >
          {registrationMembership.state === "approved"
            ? (isExpertRegistration ? "Перейти в кабинет эксперта" : "Перейти в кабинет участника")
            : "Открыть кабинет конкурса"}
        </Link>
      </section>
    )}

    {(!registrationAvailable || registrationMembership) && (!registrationReceipt || user) && (
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={statusLoading}
          onClick={onRefreshStatus}
          className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          {statusLoading ? "Проверяем..." : "Обновить состояние регистрации"}
        </button>
      </div>
    )}


    {!registrationMembership && !registrationReceipt && (
      <section
        aria-label="Документы конкурса"
        className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3"
      >
        <h3 className="text-sm font-semibold text-slate-900">Условия участия</h3>
        {syntheticRegistration && registrationAvailable && (
          <p role="status" className="text-xs leading-5 text-amber-800">
            Тестовые документы. Используйте только вымышленные данные.
          </p>
        )}
        {[["rules", rules, "Положение о конкурсе"],
          ["consent", consent, "Согласие на обработку персональных данных"]].map(([kind, revision, title]) => (
          <div key={kind} className="rounded-lg border border-slate-200 bg-white p-3">
            <button
              type="button"
              onClick={() => setOpenedDocument(kind)}
              disabled={!revision}
              aria-haspopup="dialog"
              className="text-left text-sm font-medium text-blue-700 underline decoration-blue-200 underline-offset-4 hover:text-blue-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-blue-600 disabled:cursor-not-allowed disabled:text-slate-500 disabled:no-underline"
            >
              {title}
            </button>
            {revision?.version && <p className="mt-1 text-xs text-slate-500">Версия: {revision.version}</p>}
            {!revision && <p className="mt-1 text-sm leading-6 text-slate-600">Документ ещё не опубликован или временно недоступен.</p>}
          </div>
        ))}
        <p className="text-xs leading-5 text-slate-500">
          Перед отправкой анкеты ознакомьтесь с актуальными документами и подтвердите принятие условий.
        </p>
      </section>
    )}

    {registrationError && (
      <div
        role="alert"
        className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm leading-6 text-red-800"
      >
        {registrationError}
      </div>
    )}

    {!user && registrationReceipt && (
      <section
        aria-live="polite"
        className="rounded-xl border border-blue-200 bg-blue-50 p-5 space-y-3"
      >
        <h3 className="font-semibold text-blue-950">
          Подтверждение электронной почты
        </h3>

        <p className="text-sm leading-6 text-blue-900">
          {registrationReceipt.message}
        </p>

        <p className="text-sm leading-6 text-blue-900">
          Проверьте электронную почту и папку «Спам». Откройте ссылку из письма и установите пароль. Регистрационная заявка будет передана оргкомитету после успешного подтверждения при соблюдении условий конкурса. Принятие запроса сервером не гарантирует доставку письма.
        </p>

        <button
          type="button"
          onClick={onResend}
          disabled={resendLoading}
          className="rounded-lg border border-blue-300 bg-white px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50"
        >
          {resendLoading ? "Отправляем запрос..." : "Запросить письмо повторно"}
        </button>

        {resendNotice && (
          <p role="status" className="text-sm leading-6 text-blue-900">
            {resendNotice}
          </p>
        )}

        <p className="text-xs leading-5 text-slate-600">
          Если у вас уже есть учётная запись ОбрПортала, используйте существующие данные для входа.
        </p>
      </section>
    )}

  </div>

            {!registrationMembership && !registrationReceipt && (
            <fieldset
              disabled={!available || loading}
              className="space-y-6"
            >
              <section className="space-y-4">
                <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
                  <UserRound size={20} className="text-blue-700"/>
                  Личные данные
                </h2>

                <div className="grid gap-4 sm:grid-cols-2">
                  <AuthField
                    name="last_name"
                    maxLength={128}
                    label="Фамилия"
                    placeholder="Иванов"
                    autoComplete="family-name"
                    required
                  />

                  <AuthField
                    name="first_name"
                    maxLength={128}
                    label="Имя"
                    placeholder="Иван"
                    autoComplete="given-name"
                    required
                  />

                  <AuthField
                    name="middle_name"
                    maxLength={128}
                    label="Отчество"
                    placeholder="Иванович"
                    autoComplete="additional-name"
                  />

                  <AuthField
                    name="phone"
                    maxLength={32}
                    label="Телефон"
                    type="tel"
                    icon={Phone}
                    placeholder="+7 (900) 000-00-00"
                    autoComplete="tel"
                  />
                </div>
              </section>

              <section className="space-y-4 border-t border-slate-200 pt-6">
                <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
                  <Building2 size={20} className="text-blue-700"/>
                  Профессиональные сведения
                </h2>

                <AuthField
                  name="municipality"
                  maxLength={255}
                  label="Муниципалитет"
                  icon={MapPin}
                  placeholder="Укажите муниципалитет"
                  required
                />

                <AuthField
                  name="organization"
                  maxLength={512}
                  label="Образовательная организация"
                  icon={Building2}
                  autoComplete="organization"
                  placeholder="Наименование организации"
                  required
                />

                <AuthField
                  name="position"
                  maxLength={255}
                  label="Должность"
                  icon={BriefcaseBusiness}
                  autoComplete="organization-title"
                  placeholder="Укажите должность"
                  required
                />
              </section>

              <section className="space-y-4 border-t border-slate-200 pt-6">
                <h2 className="text-base font-bold text-slate-900">
                  Электронная почта
                </h2>

                <AuthField
                  name="email"
                  maxLength={320}
                  label="Электронная почта"
                  type="email"
                  icon={Mail}
                  autoComplete="email"
                  placeholder="example@mail.ru"
                  {...(user ? {
                    value: accountEmail || "",
                    readOnly: true,
                    autoComplete: "off",
                  } : {})}
                  required
                />

                <div className="flex items-start gap-3 rounded-xl bg-blue-50 p-4 text-sm leading-6 text-slate-700">
                  <Mail size={21} className="mt-0.5 shrink-0 text-blue-700"/>
                  <p>
                    {user
                      ? "Используется подтверждённый адрес вашей учётной записи. Повторное письмо не требуется."
                      : "На указанную электронную почту будет направлена ссылка для подтверждения регистрации и установки пароля."}
                  </p>
                </div>
              </section>

              <section className="space-y-4 border-t border-slate-200 pt-6">
                <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
                  <ShieldCheck size={20} className="text-blue-700"/>
                  Подтверждение условий участия
                </h2>

                <label className="flex items-start gap-3 text-sm leading-6 text-slate-700">
                  <input
                    name="accept_rules"
                    checked={rulesAccepted}
                    disabled={!rules}
                    onChange={event => setAcceptedRules(event.target.checked ? rulesIdentity : "")}
                    type="checkbox"
                    value="true"
                    required
                    className="mt-1 h-4 w-4 shrink-0 rounded border-slate-300 text-blue-700"
                  />
                  <span>
                    Я ознакомился с положением о конкурсе
                    и принимаю условия участия.
                  </span>
                </label>

                <label className="flex items-start gap-3 text-sm leading-6 text-slate-700">
                  <input
                    name="accept_personal_data"
                    checked={consentAccepted}
                    disabled={!consent}
                    onChange={event => setAcceptedConsent(event.target.checked ? consentIdentity : "")}
                    type="checkbox"
                    value="true"
                    required
                    className="mt-1 h-4 w-4 shrink-0 rounded border-slate-300 text-blue-700"
                  />
                  <span>
                    Я даю согласие на обработку персональных
                    данных для участия в конкурсе.
                  </span>
                </label>
              </section>

              <button
                type="submit"
                disabled={!available || loading || !rulesAccepted || !consentAccepted}
                className="inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white transition hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <UserRoundPlus size={19} aria-hidden="true"/>
                {loading
                  ? "Отправляем заявку..."
                  : user
                    ? (isExpertRegistration
                        ? "Подать заявку эксперта"
                        : "Подать заявку на участие")
                    : "Зарегистрироваться и подать заявку"}
              </button>


            </fieldset>
            )}
          </form>
          <RegistrationDocumentDialog
            revision={openedDocument === "rules" ? rules : openedDocument === "consent" ? consent : null}
            onClose={() => setOpenedDocument(null)}
          />

          {!user && (
            <div className="mt-6 border-t border-slate-200 pt-5 text-center text-sm text-slate-600">
              Уже есть учётная запись?{" "}
              <Link
                to="/distant-teacher/login"
                className="font-bold text-blue-700 hover:text-blue-900"
              >
                Войти
              </Link>
            </div>
          )}
        </div>

        <div className="mt-6 text-center">
          <Link
            to="/distant-teacher"
            className="inline-flex items-center gap-2 text-sm font-bold text-blue-700 hover:text-blue-900"
          >
            <ArrowLeft size={17} aria-hidden="true"/>
            Вернуться на главную конкурса
          </Link>
        </div>

        <p className="mt-8 text-center text-xs text-slate-500">
          Организатор конкурса — РЦДО
        </p>
      </div>
    </section>
  );
}

const COMPETITION_REGISTRATION_API =
  "/api/v1/auth/competition-registration";

const COMPETITION_REGISTRATION_BLOCKERS = {
  verified_account_required: "Для подачи заявки нужна активная учётная запись с подтверждённой электронной почтой.",
  synthetic_email_required: "В локальном тестовом режиме допускаются только специальные тестовые учётные записи.",
  already_requested: "Запрос допуска уже зарегистрирован.",
  registration_disabled: "Регистрация отключена организатором.",
  registration_closed: "Период приёма регистрационных анкет завершён или ещё не начался.",
  documents_unavailable: "Не опубликованы обязательные документы конкурса.",
  email_delivery_disabled: "Подтверждение электронной почты временно недоступно.",
  consent_not_presentable: "Текст обязательного согласия недоступен.",
};

const COMPETITION_REGISTRATION_ERRORS = {
  "competition.registration_closed":
    "Приём регистрационных анкет недоступен.",

  "competition.registration_documents_unavailable":
    "Обязательные документы конкурса пока недоступны.",

  "competition.registration_documents_changed":
    "Документы конкурса изменились. Обновите страницу и ознакомьтесь с актуальной редакцией.",

  "competition.registration_email_unavailable":
    "Подтверждение электронной почты временно недоступно.",

  "competition.registration_unavailable":
    "Регистрация временно недоступна.",

  "competition.synthetic_email_required":
    "Для локальной проверки используйте тестовый адрес в домене example.com, example.org или example.net.",

  "competition.registration_invalid_fields":
    "Проверьте правильность заполнения регистрационной анкеты.",

  "competition.registration_consent_required":
    "Необходимо принять условия участия и согласие на обработку данных.",
};

function registrationErrorMessage(error) {
  if (error?.status === 401) {
    return "Сеанс изменился или завершился. Войдите в систему повторно.";
  }

  if (error?.status === 403) {
    return "Для подачи заявки требуется активная учётная запись с подтверждённой электронной почтой.";
  }

  const detail = error?.detail ?? error?.payload?.detail;

  if (typeof detail === "string" &&
      Object.prototype.hasOwnProperty.call(
        COMPETITION_REGISTRATION_ERRORS, detail
      )) {
    return COMPETITION_REGISTRATION_ERRORS[detail];
  }
  if (
    error?.detail &&
    COMPETITION_REGISTRATION_ERRORS[error.detail]
  ) {
    return COMPETITION_REGISTRATION_ERRORS[error.detail];
  }

  if (error?.status === 422) {
    return "Проверьте обязательные поля регистрационной анкеты.";
  }

  if (error?.status === 429) {
    return "Слишком много запросов. Повторите попытку позже.";
  }

  return "Не удалось выполнить запрос. Попробуйте ещё раз позже.";
}

async function competitionRegistrationRequest(
  path,
  { method = "GET", data, signal } = {},
) {
  const response = await fetch(
    `${COMPETITION_REGISTRATION_API}${path}`,
    {
      method,
      signal,
      cache: "no-store",
      credentials: "same-origin",
      redirect: "error",
      referrerPolicy: "no-referrer",
      headers: {
        Accept: "application/json",
        ...(data !== undefined
          ? { "Content-Type": "application/json" }
          : {}),
      },
      ...(data !== undefined
        ? { body: JSON.stringify(data) }
        : {}),
    },
  );

  const result = await response.json().catch(() => null);

  if (!response.ok || !result) {
    const error = new Error("Competition registration request failed");
    error.status = response.status;
    error.detail =
      typeof result?.detail === "string"
        ? result.detail
        : null;

    throw error;
  }

  return result;
}

function validRegistrationDocuments(documents) {
  return Boolean(registrationDocument(documents, "rules") && registrationDocument(documents, "consent"));
}

function validMembership(value) {
  return (
    value &&
    typeof value.id === "string" &&
    value.id.length > 0 &&
    ["pending", "approved", "rejected", "revoked"].includes(value.state)
  );
}

function CompetitionRegistrationController({ user = null }) {
  const [requestedRole, setRequestedRole] = competitionUseState("competition_participant");
  const roleRef = competitionUseRef(requestedRole);
  function changeRole(role) {
    if (registerInFlight.current || role === roleRef.current) return;
    roleRef.current = role;
    ownerRef.current = null;
    setStatus(null); setStatusLoading(true); setStatusFailed(false);
    setError(""); setReceipt(null); setResendNotice("");
    setRequestedRole(role);
  }

  const [status, setStatus] = competitionUseState(null);
  const [statusLoading, setStatusLoading] = competitionUseState(true);
  const [statusFailed, setStatusFailed] = competitionUseState(false);
  const [refreshVersion, setRefreshVersion] = competitionUseState(0);

  const [loading, setLoading] = competitionUseState(false);
  const [error, setError] = competitionUseState("");
  const [receipt, setReceipt] = competitionUseState(null);

  const [resendLoading, setResendLoading] = competitionUseState(false);
  const [resendNotice, setResendNotice] = competitionUseState("");

  const ownerRef = competitionUseRef(null);
  const registerInFlight = competitionUseRef(false);
  const resendInFlight = competitionUseRef(false);

  competitionUseEffect(() => {
    const controller = new AbortController();
    let active = true;

    const owner = user ? captureAuthSession() : null;

    ownerRef.current = null;

    setStatusLoading(true);
    setStatusFailed(false);

    const request = user
      ? competitionAccountRegistrationRequest(owner, {
          signal: controller.signal, requestedRole,
        })
      : competitionRegistrationRequest("/status", {
          signal: controller.signal,
        });

    request
      .then((result) => {
        if (!active || roleRef.current !== requestedRole) return;

        if (
          typeof result?.available !== "boolean" ||
          typeof result.period_open !== "boolean" ||
          typeof result.synthetic !== "boolean" ||
          !Array.isArray(result.blockers)
        ) {
          throw new Error("Invalid registration status");
        }

        if (user) {
          if (
            !isCurrentAuthSession(owner) ||
            result.mode !== "existing_account" ||
            typeof result.account?.email !== "string" ||
            typeof user.email !== "string" ||
            result.account.email.toLowerCase() !== user.email.toLowerCase() ||
            (result.membership !== null &&
              !validMembership(result.membership))
          ) {
            throw new Error("Registration identity mismatch");
          }

          ownerRef.current = owner;
        }

        if (result.requested_role !== undefined && result.requested_role !== requestedRole) {
          throw new Error("Registration role mismatch");
        }
        if (user && ["competition_participant", "competition_expert"].includes(result.submitted_role) && result.submitted_role !== requestedRole) {
          changeRole(result.submitted_role);
          return;
        }
        setStatus(result);
      })
      .catch(() => {
        if (!active || controller.signal.aborted || roleRef.current !== requestedRole) return;

        ownerRef.current = null;
        setStatusFailed(true);
        setStatus(null);
      })
      .finally(() => {
        if (active && roleRef.current === requestedRole) setStatusLoading(false);
      });

    return () => {
      active = false;
      ownerRef.current = null;
      controller.abort();
    };

  }, [refreshVersion, requestedRole]);

  const documents = status?.documents && typeof status.documents === "object"
    ? status.documents
    : null;

  const membership = user
    ? status?.membership ?? receipt?.membership ?? null
    : null;

  const accountEmail = user
    ? status?.account?.email ?? ""
    : "";

  const serverAvailable =
    !statusLoading &&
    !statusFailed &&
    status?.available === true &&
    (requestedRole !== "competition_expert" ||
      (Array.isArray(status.supported_roles) && status.supported_roles.includes("competition_expert") &&
       (!user || status.requested_role === requestedRole))) &&
    !status.submitted_role &&
    status?.period_open === true &&
    status.blockers.length === 0 &&
    validRegistrationDocuments(documents) &&
    (!user || (ownerRef.current && accountEmail));

  const available = Boolean(
    serverAvailable &&
    !membership &&
    !receipt
  );

  let notice = "Регистрация временно недоступна.";

  if (statusLoading) {
    notice = "Проверяем возможность регистрации...";
  } else if (statusFailed) {
    notice = "Не удалось получить состояние регистрации. Обновите данные или войдите повторно.";
  } else if (requestedRole === "competition_expert" && !(Array.isArray(status?.supported_roles) && status.supported_roles.includes("competition_expert"))) {
    notice = "Приём заявок экспертов пока недоступен. Попробуйте позже.";
  } else if (status?.blockers?.length) {
    notice = status.blockers
      .map(code =>
        COMPETITION_REGISTRATION_BLOCKERS[code] ||
        "Одно из обязательных условий регистрации не выполнено."
      )
      .join(" ");
  } else if (!documents) {
    notice = "Обязательные документы конкурса недоступны.";
  }

  function refreshStatus() {
    if (registerInFlight.current) return;

    setStatusLoading(true);
    setStatusFailed(false);
    setError("");

    if (user) setReceipt(null);

    setRefreshVersion(version => version + 1);
  }

  async function register(fields) {

    if (!available || registerInFlight.current) return;

    const owner = ownerRef.current;

    if (user && (!owner || !isCurrentAuthSession(owner))) {
      setError("Сеанс изменился. Обновите страницу.");
      setStatus(null);
      setStatusFailed(true);
      return;
    }

    const acceptedRules = ["true", "on"].includes(
      fields.accept_rules
    );

    const acceptedPersonalData = ["true", "on"].includes(
      fields.accept_personal_data
    );

    if (!acceptedRules || !acceptedPersonalData) {
      setError("Подтвердите принятие условий участия и согласие на обработку данных.");
      return;
    }

    const email = user
      ? accountEmail
      : String(fields.email ?? "").trim().toLowerCase();

    const body = {
      requested_role: requestedRole,
      last_name: normalizeRegistrationText(fields.last_name),
      first_name: normalizeRegistrationText(fields.first_name),
      middle_name: normalizeRegistrationText(fields.middle_name) || null,
      phone: normalizeRegistrationPhone(fields.phone),
      municipality: normalizeRegistrationText(fields.municipality),
      organization_name: normalizeRegistrationText(fields.organization_name ?? fields.organization),
      position: normalizeRegistrationText(fields.position),
      terms_accepted: true,
      personal_data_consent: true,
      consent_revision_id: documents.consent_revision_id,
      consent_sha256: documents.consent_sha256,
      rules_reference: documents.rules_reference,
      rules_sha256: documents.rules_sha256,
    };

    if (
      !body.last_name ||
      !body.first_name ||
      !email ||
      !body.municipality ||
      !body.organization_name ||
      !body.position
    ) {
      setError("Заполните все обязательные поля.");
      return;
    }

    if ([body.last_name, body.first_name, body.middle_name].filter(Boolean).join(" ").length > 255) {
      setError("Суммарная длина фамилии, имени и отчества не должна превышать 255 символов.");
      return;
    }
    if (body.phone && (body.phone.length < 5 || body.phone.length > 32)) {
      setError("Проверьте номер телефона: от 5 до 32 символов после удаления пробелов, скобок и дефисов.");
      return;
    }

    registerInFlight.current = true;

    setLoading(true);
    setError("");
    setResendNotice("");

    try {
      if (user) {

        // Do not send email or user_id in the authenticated payload.
        const result = await competitionAccountRegistrationRequest(
          owner,
          { method: "POST", data: body, requestedRole },
        );

        if (!["submitted", "already_requested"].includes(result.status)) {
          throw new Error("Invalid registration response");
        }

        const member = {
          id: result.membership_id,
          state: result.membership_state,
          version: result.membership_version,
        };

        if (
          !validMembership(member) ||
          (result.status === "submitted" && member.state !== "pending")
        ) {
          throw new Error("Invalid membership response");
        }

        setReceipt({ membership: member });

        setStatus(previous => ({
          ...previous,
          available: false,
          membership: member,
        }));

      } else {

        const result = await competitionRegistrationRequest(
          "/register",
          {
            method: "POST",
            data: { ...body, email },
          },
        );

        if (result.status !== "accepted") {
          throw new Error("Unexpected registration response");
        }

        setReceipt({
          email,
          message: "Запрос принят. Если указанный адрес может быть использован для регистрации, на него будет направлено письмо с дальнейшими инструкциями.",
        });

      }

    } catch (requestError) {

      setError(registrationErrorMessage(requestError));

      if (
        requestError.status === 401 ||
        requestError.status === 409 ||
        requestError.status === 503
      ) {
        setStatusLoading(true);
        setRefreshVersion(version => version + 1);
      }

    } finally {

      registerInFlight.current = false;
      setLoading(false);
    }
  }

  async function resend() {

    if (user || !receipt?.email || resendInFlight.current) {
      return;
    }

    resendInFlight.current = true;

    setResendLoading(true);
    setResendNotice("");

    try {
      const result = await competitionRegistrationRequest(
        "/resend",
        {
          method: "POST",
          data: { email: receipt.email },
        },
      );

      if (result.status !== "accepted") {
        throw new Error("Unexpected resend response");
      }

      setResendNotice(
        "Запрос повторной отправки принят. Проверьте электронную почту и папку «Спам». Если адрес подходит для регистрации, на него будет направлено письмо."
      );

    } catch (requestError) {

      setResendNotice(registrationErrorMessage(requestError));

    } finally {

      resendInFlight.current = false;
      setResendLoading(false);
    }
  }

  return (
    <CompetitionRegisterForm
      user={user}
      requestedRole={requestedRole}
      onRoleChange={changeRole}
      registrationAvailable={available}
      onRegister={register}
      loading={loading}
      registrationNotice={notice}
      registrationDocuments={documents}
      registrationError={error}
      registrationReceipt={receipt}
      registrationMembership={membership}
      accountEmail={accountEmail}
      syntheticRegistration={status?.synthetic === true}
      resendLoading={resendLoading}
      resendNotice={resendNotice}
      onResend={resend}
      onRefreshStatus={refreshStatus}
      statusLoading={statusLoading}
    />
  );
}

export function CompetitionRegisterPage(props) {

  const [generation, setGeneration] = competitionUseState(0);

  competitionUseEffect(() => {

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

  const identity = props.user
    ? props.user.id ?? props.user.email
    : "guest";

  return (
    <CompetitionRegistrationController
      key={`${identity}:${generation}`}
      {...props}
    />
  );
}
