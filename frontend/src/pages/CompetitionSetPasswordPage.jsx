import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowLeft,
  LockKeyhole,
  Mail,
  Eye,
  EyeOff,
  CheckCircle2,
  ShieldCheck,
} from "lucide-react";

import { CompetitionBrandMark } from "../components/auth/CompetitionBrandMark";

const API = "/api/v1/auth/competition-registration";

const COMPLETION_MESSAGES = {
  submitted: {
    title: "Регистрация завершена",
    message:
      "Электронная почта подтверждена, пароль установлен. Запрос допуска к участию в конкурсе направлен оргкомитету. Войти можно с указанным при регистрации адресом и новым паролем.",
  },

  expired: {
    title: "Учётная запись активирована",
    message:
      "Пароль установлен, но период приёма заявок завершён. Запрос допуска к конкурсу не направлен.",
  },

  consent_changed: {
    title: "Требуется принятие актуальных условий",
    message:
      "Учётная запись активирована. Документы конкурса изменились или стали недоступны. Запрос допуска не направлен. Войдите в систему для дальнейших действий.",
  },

  cancelled: {
    title: "Учётная запись активирована",
    message:
      "Пароль установлен. Регистрация конкурса отключена, поэтому запрос допуска не направлен.",
  },
};

async function request(path, data, signal) {
  const response = await fetch(`${API}${path}`, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    referrerPolicy: "no-referrer",
    signal,
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(data),
  });

  const result = await response.json().catch(() => null);

  if (!response.ok || !result) {
    const error = new Error("Competition authentication failed");
    error.status = response.status;
    error.detail =
      typeof result?.detail === "string"
        ? result.detail
        : null;

    throw error;
  }

  return result;
}

function errorMessage(error) {

  if (
    error?.status === 400 ||
    error?.detail === "competition.invalid_setup_token"
  ) {
    return "Ссылка недействительна, просрочена или уже использована. При необходимости запросите новое письмо.";
  }

  if (error?.status === 422) {
    return "Пароль или другие данные не соответствуют требованиям безопасности. Проверьте введённые значения.";
  }

  if (error?.status === 429) {
    return "Слишком много попыток. Повторите запрос позже.";
  }

  if (error?.detail === "competition.registration_closed") {
    return "Приём заявок сейчас закрыт. После возобновления попробуйте эту ссылку снова; если срок её действия истёк, запросите новое письмо.";
  }

  if (
    error?.detail === "competition.registration_email_unavailable"
  ) {
    return "Отправка электронной почты временно недоступна.";
  }

  if (
    error?.detail === "competition.registration_documents_unavailable"
  ) {
    return "Документы конкурса временно недоступны.";
  }

  return "Не удалось выполнить операцию. Попробуйте ещё раз позже.";
}

function CompetitionPasswordSession({ user = null }) {

  const location = useLocation();
  const navigate = useNavigate();

  const [token, setToken] = useState(() => readToken(location.search));

  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [visible, setVisible] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [completed, setCompleted] = useState(null);

  const [showResend, setShowResend] = useState(false);
  const [email, setEmail] = useState("");
  const [resendLoading, setResendLoading] = useState(false);
  const [resendNotice, setResendNotice] = useState("");
  const [resendError, setResendError] = useState("");

  const setupInFlight = useRef(false);
  const resendInFlight = useRef(false);

  const requestRef = useRef(null);
  useEffect(() => () => requestRef.current?.abort(), []);
  useEffect(() => {
    if (!location.search) return;
    requestRef.current?.abort();
    requestRef.current = null;
    setupInFlight.current = false;
    resendInFlight.current = false;
    setToken(readToken(location.search));
    setPassword(""); setConfirmation(""); setVisible(false);
    setError(""); setCompleted(null); setLoading(false); setResendLoading(false);
    setShowResend(false); setResendError(""); setResendNotice("");
    // Keep the one-time token only in this component, outside URL/history/storage.
    navigate({ pathname: location.pathname, search: "", hash: "" }, { replace: true });
  }, [location.search, location.pathname, navigate]);

  async function submit(event) {

    event.preventDefault();

    if (!token || user || completed || setupInFlight.current || resendInFlight.current) {
      return;
    }

    setError("");

    if (password.length < 8 || password.length > 128) {
      setError("Пароль должен содержать от 8 до 128 символов.");
      return;
    }

    if (password !== confirmation) {
      setError("Введённые пароли не совпадают.");
      return;
    }

    const controller = new AbortController();
    requestRef.current = controller;
    setupInFlight.current = true;
    setLoading(true);

    try {

      const result = await request("/set-password", {
        token,
        password,
      }, controller.signal);
      if (controller.signal.aborted || requestRef.current !== controller) return;

      if (
        result.status !== "ok" ||
        result.return_to !== "/distant-teacher" ||
        !Object.prototype.hasOwnProperty.call(
          COMPLETION_MESSAGES,
          result.registration_status,
        )
      ) {
        throw new Error("Invalid completion response");
      }

      setCompleted(result.registration_status);
      setToken(null);

      setPassword("");
      setConfirmation("");
      setVisible(false);
      setEmail("");

      // Remove the consumed token from the browser address.
      // No automatic login or arbitrary redirect is performed.
      navigate(
        "/distant-teacher/set-password",
        { replace: true },
      );

    } catch (requestError) {

      if (controller.signal.aborted || requestRef.current !== controller) return;
      setError(errorMessage(requestError));

      if (requestError.status === 400) {
        setToken(null); setPassword(""); setConfirmation(""); setVisible(false);
        setShowResend(true);
      }

    } finally {
      if (requestRef.current === controller) {
        requestRef.current = null; setupInFlight.current = false; setLoading(false);
      }
    }
  }

  async function resend(event) {

    event.preventDefault();

    if (user || completed || resendInFlight.current || setupInFlight.current) {
      return;
    }

    const controller = new AbortController();
    requestRef.current = controller;
    resendInFlight.current = true;
    setResendLoading(true);
    setResendError("");
    setResendNotice("");

    try {

      const result = await request("/resend", {
        email: email.trim().toLowerCase(),
      }, controller.signal);
      if (controller.signal.aborted || requestRef.current !== controller) return;

      if (result.status !== "accepted") {
        throw new Error("Invalid resend response");
      }

      setResendNotice(
        "Запрос принят. Если адрес подходит для регистрации, на него будет направлено письмо. Проверьте папку «Спам».",
      );

    } catch (requestError) {
      if (controller.signal.aborted || requestRef.current !== controller) return;
      setResendError(errorMessage(requestError));

    } finally {
      if (requestRef.current === controller) {
        requestRef.current = null; resendInFlight.current = false; setResendLoading(false);
      }
    }
  }

  const completion = completed
    ? COMPLETION_MESSAGES[completed]
    : null;

  const inputClass =
    "w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-100";

  return (
    <section
      data-testid="competition-set-password-page"
      aria-labelledby="competition-password-title"
      className="min-h-screen bg-gradient-to-br from-blue-50 via-slate-50 to-indigo-50 px-4 py-8 sm:px-6 sm:py-12"
    >
      <div className="mx-auto max-w-[540px]">

        <div className="mb-7 flex flex-col items-center text-center">
          <CompetitionBrandMark className="h-16 w-16 shrink-0" />

          <p className="mt-4 text-xs font-semibold uppercase tracking-wider text-blue-700">
            Республиканский конкурс
          </p>

          <h1 className="mt-2 text-2xl font-bold text-slate-900 sm:text-3xl">
            Учитель дистанционного образования
          </h1>
        </div>

        <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xl shadow-slate-200/50 sm:p-9">

          <div className="mb-6 flex h-12 w-12 items-center justify-center rounded-xl bg-blue-50 text-blue-700">
            {completion
              ? <CheckCircle2 size={26} />
              : <LockKeyhole size={26} />}
          </div>

          <h2
            id="competition-password-title"
            className="text-xl font-bold text-slate-900 sm:text-2xl"
          >
            {completion
              ? completion.title
              : "Установка пароля"}
          </h2>

          {completion ? (

            <div className="mt-5 space-y-5">

              <div
                role="status"
                className="rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-950"
              >
                {completion.message}
              </div>

              <Link
                to="/distant-teacher"
                replace
                className="block rounded-xl bg-blue-600 px-4 py-3 text-center font-semibold text-white hover:bg-blue-700"
              >
                Перейти на главную страницу конкурса
              </Link>

              <Link
                to="/distant-teacher/login"
                replace
                className="block text-center text-sm font-medium text-blue-700 hover:underline"
              >
                Войти в кабинет конкурса
              </Link>

            </div>

          ) : user ? (

            <div
              role="status"
              className="mt-5 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-900"
            >
              Вы уже вошли в ОбрПортал. Для установки пароля другой учётной записи сначала завершите текущий сеанс.
            </div>

          ) : (

            <>

              <p className="mt-3 text-sm leading-6 text-slate-600">
                Подтвердите электронную почту и установите пароль для дальнейшего входа в систему.
              </p>

              {!token ? (

                <div
                  role="alert"
                  className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900"
                >
                  {error || "Ссылка подтверждения отсутствует или некорректна. Откройте ссылку из полученного письма либо запросите новое."}
                </div>

              ) : (

                <form
                  onSubmit={submit}
                  aria-busy={loading}
                  className="mt-6 space-y-5"
                >

                  <div>
                    <label
                      htmlFor="competition-new-password"
                      className="mb-2 block text-sm font-medium text-slate-700"
                    >
                      Новый пароль
                    </label>

                    <div className="relative">

                      <input
                        id="competition-new-password"
                        name="password"
                        minLength={8}
                        maxLength={128}
                        type={visible ? "text" : "password"}
                        autoComplete="new-password"
                        value={password}
                        onChange={(event) => setPassword(event.target.value)}
                        required
                        disabled={loading || resendLoading}
                        className={`${inputClass} pr-12`}
                      />

                      <button
                        type="button"
                        onClick={() => setVisible((value) => !value)}
                        aria-label={visible ? "Скрыть пароль" : "Показать пароль"}
                        aria-pressed={visible}
                        className="absolute inset-y-0 right-0 flex items-center px-4 text-slate-500"
                      >
                        {visible
                          ? <EyeOff size={19} />
                          : <Eye size={19} />}
                      </button>

                    </div>

                    <p className="mt-2 text-xs leading-5 text-slate-500">
                      От 8 до 128 символов. Используйте надёжный уникальный пароль. Окончательную проверку выполняет сервер.
                    </p>
                  </div>

                  <div>

                    <label
                      htmlFor="competition-confirm-password"
                      className="mb-2 block text-sm font-medium text-slate-700"
                    >
                      Повторите пароль
                    </label>

                    <input
                      id="competition-confirm-password"
                      name="password_confirmation"
                      minLength={8}
                      maxLength={128}
                      type={visible ? "text" : "password"}
                      autoComplete="new-password"
                      value={confirmation}
                      onChange={(event) => setConfirmation(event.target.value)}
                      required
                      disabled={loading || resendLoading}
                      className={inputClass}
                    />

                  </div>

                  {error && (
                    <div
                      role="alert"
                      className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm leading-6 text-red-800"
                    >
                      {error}
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={loading || resendLoading}
                    className="w-full rounded-xl bg-blue-600 px-4 py-3 font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {loading
                      ? "Сохраняем пароль..."
                      : "Установить пароль"}
                  </button>

                </form>

              )}

              <div className="mt-6 border-t border-slate-200 pt-5">

                {token && !showResend && (

                  <button
                    type="button"
                    disabled={loading || resendLoading}
                    onClick={() => setShowResend(true)}
                    className="text-sm font-medium text-blue-700 hover:underline"
                  >
                    Запросить новую ссылку
                  </button>

                )}

                {(!token || showResend) && (

                  <form
                    onSubmit={resend}
                    aria-busy={resendLoading}
                    className="space-y-4"
                  >

                    <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                      <Mail size={18} />
                      Повторная отправка письма
                    </div>

                    <label
                      htmlFor="competition-resend-email"
                      className="block text-sm text-slate-600"
                    >
                      Адрес электронной почты
                    </label>

                    <input
                      id="competition-resend-email"
                      name="email"
                      type="email"
                      autoComplete="email"
                      value={email}
                      onChange={(event) => setEmail(event.target.value)}
                      required
                      maxLength={320}
                      disabled={resendLoading || loading}
                      className={inputClass}
                    />

                    <button
                      type="submit"
                      disabled={resendLoading || loading}
                      className="w-full rounded-xl border border-blue-200 px-4 py-3 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50"
                    >
                      {resendLoading
                        ? "Отправляем запрос..."
                        : "Запросить письмо"}
                    </button>

                    {resendNotice && (
                      <p
                        role="status"
                        className="text-sm leading-6 text-blue-900"
                      >
                        {resendNotice}
                      </p>
                    )}

                    {resendError && (
                      <p
                        role="alert"
                        className="text-sm leading-6 text-red-800"
                      >
                        {resendError}
                      </p>
                    )}

                  </form>

                )}

              </div>

              <div className="mt-6 flex gap-2 rounded-xl bg-slate-50 p-3 text-xs leading-5 text-slate-600">
                <ShieldCheck className="mt-0.5 shrink-0" size={18} />
                Ссылка предназначена для однократного использования. Не передавайте её другим лицам.
              </div>

            </>

          )}

          {!completion && (
            <Link
              to="/distant-teacher"
              replace
              className="mt-7 flex items-center justify-center gap-2 text-sm font-medium text-slate-600 hover:text-blue-700"
            >
              <ArrowLeft size={17} />
              Вернуться на главную страницу конкурса
            </Link>
          )}

        </div>

        <p className="mt-6 text-center text-xs text-slate-500">
          Организатор конкурса — РЦДО
        </p>

      </div>
    </section>
  );
}

function readToken(search) {
  const values = new URLSearchParams(search).getAll("token");
  const value = values.length === 1 ? values[0] : "";
  return value.length >= 16 && value.length <= 512 && !/\s/.test(value) ? value : null;
}

export function CompetitionSetPasswordPage({ user = null }) {
  return <CompetitionPasswordSession key={user?.id ?? "guest"} user={user} />;
}
