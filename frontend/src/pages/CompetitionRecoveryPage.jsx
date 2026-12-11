import {
  useEffect,
  useRef,
  useState,
} from "react";

import {
  Link,
  useLocation,
  useNavigate,
} from "react-router-dom";

import {
  ArrowLeft,
  Mail,
  LockKeyhole,
  Eye,
  EyeOff,
  CheckCircle2,
  ShieldCheck,
} from "lucide-react";

import {
  CompetitionBrandMark,
} from "../components/auth/CompetitionBrandMark";

const HOME = "/distant-teacher";
const LOGIN = HOME + "/login";
const FORGOT = HOME + "/forgot-password";

const FORGOT_API =
  "/api/v1/auth/competition-registration/forgot-password";

const RESET_API =
  "/api/v1/auth/reset-password";

const INPUT =
  "w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-100";

const PRIMARY =
  "flex w-full items-center justify-center gap-2 rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white transition hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50";

const LINK =
  "font-semibold text-blue-700 hover:text-blue-900 hover:underline";

function readToken(search) {

  const tokens = new URLSearchParams(search)
    .getAll("token");

  if (tokens.length !== 1) return null;

  const value = tokens[0];

  return (
    value.length >= 16 &&
    value.length <= 512 &&
    value.trim() === value &&
    !/\s/.test(value)
  ) ? value : null;
}

async function submitRequest(path, data, signal) {

  const response = await fetch(path, {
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

    const error = new Error(
      "Password recovery request failed"
    );

    error.status = response.status;

    throw error;
  }

  return result;
}

function recoveryError(error, reset) {

  if (error?.status === 400 && reset) {
    return "Ссылка недействительна, просрочена или уже использована. Запросите новую ссылку восстановления.";
  }

  if (error?.status === 422) {
    return reset
      ? "Пароль не соответствует требованиям. Проверьте введённые данные."
      : "Проверьте правильность адреса электронной почты.";
  }

  if (error?.status === 429) {
    return "Слишком много попыток. Повторите запрос позже.";
  }

  if (error?.status === 503) {
    return "Сервис восстановления пароля временно недоступен. Попробуйте позже.";
  }

  return "Не удалось выполнить операцию. Проверьте соединение и повторите попытку.";
}

function RecoveryLayout({
  reset,
  title,
  description,
  children,
}) {

  const Icon = reset ? LockKeyhole : Mail;

  return (
    <section
      data-testid={
        reset
          ? "competition-reset-password-page"
          : "competition-forgot-password-page"
      }
      aria-labelledby="competition-recovery-title"
      className="min-h-screen bg-gradient-to-br from-blue-50 via-slate-50 to-indigo-50 px-4 py-8 sm:px-6 sm:py-12"
    >

      <div className="mx-auto max-w-[500px]">

        <Link
          to={HOME}
          className="mx-auto mb-7 flex w-fit items-center gap-3 text-slate-900"
          aria-label="Главная страница конкурса"
        >

          <CompetitionBrandMark
            className="h-16 w-16 shrink-0"
          />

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
              <Icon size={28} aria-hidden="true" />
            </div>

            <h1
              id="competition-recovery-title"
              className="text-2xl font-black leading-tight tracking-tight text-slate-900"
            >
              {title}
            </h1>

            <p className="mt-3 text-sm leading-6 text-slate-600">
              {description}
            </p>

          </div>

          {children}

          <div className="mt-6 border-t border-slate-100 pt-5 text-center">

            <Link
              to={LOGIN}
              className={`inline-flex items-center gap-2 text-sm ${LINK}`}
            >
              <ArrowLeft size={16} aria-hidden="true"/>
              Вернуться ко входу
            </Link>

          </div>

        </div>

        <p className="mt-6 text-center text-xs leading-5 text-slate-500">
          Восстановление пароля единой учётной записи ОбрПортала.
        </p>

      </div>

    </section>
  );
}

function Notice({ error, children }) {

  return (
    <div
      role={error ? "alert" : "status"}
      className={`rounded-xl border p-4 text-sm leading-6 ${
        error
          ? "border-red-200 bg-red-50 text-red-800"
          : "border-green-200 bg-green-50 text-green-800"
      }`}
    >
      {children}
    </div>
  );
}

function RecoveryForm({ reset, user }) {

  const location = useLocation();
  const navigate = useNavigate();

  const [token, setToken] = useState(
    () => reset ? readToken(location.search) : null
  );

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");

  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(false);
  const [completed, setCompleted] = useState(false);
  const [error, setError] = useState("");

  const requestRef = useRef(null);

  useEffect(() => {

    return () => {
      requestRef.current?.abort();
      requestRef.current = null;
    };

  }, []);

  useEffect(() => {

    if (!reset || !location.search) return;

    requestRef.current?.abort();
    requestRef.current = null;

    setToken(readToken(location.search));

    setPassword("");
    setConfirmation("");
    setError("");
    setCompleted(false);
    setLoading(false);

    // Keep the token only in the current component.
    // Do not store it in localStorage or sessionStorage.

    navigate(
      {
        pathname: location.pathname,
        search: "",
        hash: "",
      },
      { replace: true },
    );

  }, [
    reset,
    location.pathname,
    location.search,
    navigate,
  ]);

  async function submit(event) {

    event.preventDefault();

    if (
      user ||
      completed ||
      requestRef.current ||
      (reset && !token)
    ) return;

    setError("");

    if (reset) {

      if (
        password.length < 8 ||
        password.length > 128
      ) {
        setError("Пароль должен содержать от 8 до 128 символов.");
        return;
      }

      if (password !== confirmation) {
        setError("Введённые пароли не совпадают.");
        return;
      }

    } else if (!email.trim()) {

      setError("Укажите электронную почту.");

      return;
    }

    const controller = new AbortController();

    requestRef.current = controller;

    setLoading(true);

    try {

      const result = await submitRequest(
        reset ? RESET_API : FORGOT_API,
        reset
          ? {
              token,
              password,
            }
          : {
              email: email.trim().toLowerCase(),
            },
        controller.signal,
      );

      if (
        controller.signal.aborted ||
        requestRef.current !== controller
      ) return;

      if (
        result.status !==
        (reset ? "ok" : "accepted")
      ) {
        throw new Error("Unexpected recovery response");
      }

      setCompleted(true);

      setPassword("");
      setConfirmation("");
      setVisible(false);

      if (reset) setToken(null);

    } catch (requestError) {

      if (
        controller.signal.aborted ||
        requestRef.current !== controller
      ) return;

      setError(
        recoveryError(requestError, reset)
      );

      if (
        reset &&
        requestError?.status === 400
      ) {

        setToken(null);
        setPassword("");
        setConfirmation("");
      }

    } finally {

      if (requestRef.current === controller) {

        requestRef.current = null;

        setLoading(false);
      }
    }
  }

  const title = reset
    ? "Установка нового пароля"
    : "Восстановление пароля";

  const description = reset
    ? "Установите новый пароль для вашей учётной записи."
    : "Укажите электронную почту, которую используете для входа в ОбрПортал.";

  return (
    <RecoveryLayout
      reset={reset}
      title={title}
      description={description}
    >

      {user ? (

        <div className="space-y-4">

          <p className="rounded-xl bg-blue-50 p-4 text-sm leading-6 text-blue-900">
            Вы уже вошли в ОбрПортал. Для восстановления
            пароля завершите текущий сеанс и откройте
            ссылку восстановления повторно.
          </p>

          <Link
            to={HOME}
            className={PRIMARY}
          >
            Вернуться на главную конкурса
          </Link>

        </div>

      ) : completed ? (

        <div className="space-y-5">

          <div className="flex justify-center text-green-700">
            <CheckCircle2 size={48} aria-hidden="true" />
          </div>

          <Notice>

            <p className="font-bold">
              {reset
                ? "Пароль успешно изменён"
                : "Запрос обработан"}
            </p>

            <p className="mt-2">
              {reset
                ? "Теперь вы можете войти с новым паролем. Ранее выданные сессии вашей учётной записи становятся недействительными."
                : "Если указанная учётная запись подходит для восстановления пароля, на её электронную почту будет направлена ссылка. Проверьте также папку «Спам»."}
            </p>

          </Notice>

          {reset ? (

            <Link
              className={PRIMARY}
              to={LOGIN}
            >
              Войти в конкурс
            </Link>

          ) : (

            <button
              type="button"
              className={PRIMARY}
              onClick={() => {
                setCompleted(false);
                setError("");
              }}
            >
              Запросить новую ссылку
            </button>

          )}

        </div>

      ) : reset && !token ? (

        <div className="space-y-4">

          <Notice error>
            {error ||
              "Для восстановления пароля откройте одноразовую ссылку из письма или запросите новую."}
          </Notice>

          <Link
            className={PRIMARY}
            to={FORGOT}
          >
            Запросить ссылку восстановления
          </Link>

        </div>

      ) : (

        <form
          onSubmit={submit}
          className="space-y-5"
        >

          {error && (
            <Notice error>{error}</Notice>
          )}

          {reset ? (

            <>

              <label className="block">

                <span className="mb-2 block text-sm font-bold text-slate-700">
                  Новый пароль
                </span>

                <div className="relative">

                  <input
                    type={visible ? "text" : "password"}
                    name="new-password"
                    autoComplete="new-password"
                    minLength={8}
                    maxLength={128}
                    required
                    disabled={loading}
                    className={`${INPUT} pr-12`}
                    value={password}
                    onChange={
                      event => setPassword(event.target.value)
                    }
                  />

                  <button
                    type="button"
                    disabled={loading}
                    className="absolute inset-y-0 right-0 flex items-center px-4 text-slate-500"
                    aria-label={
                      visible
                        ? "Скрыть пароль"
                        : "Показать пароль"
                    }
                    aria-pressed={visible}
                    onClick={() => setVisible(value => !value)}
                  >

                    {visible
                      ? <EyeOff size={19} aria-hidden="true" />
                      : <Eye size={19} aria-hidden="true" />}

                  </button>

                </div>

              </label>

              <label className="block">

                <span className="mb-2 block text-sm font-bold text-slate-700">
                  Подтвердите пароль
                </span>

                <input
                  type={visible ? "text" : "password"}
                  name="confirm-password"
                  autoComplete="new-password"
                  minLength={8}
                  maxLength={128}
                  required
                  disabled={loading}
                  value={confirmation}
                  className={INPUT}
                  onChange={
                    event => setConfirmation(event.target.value)
                  }
                />

              </label>

              <p className="flex items-start gap-2 rounded-xl bg-slate-50 p-3 text-xs leading-5 text-slate-600">

                <ShieldCheck
                  size={18}
                  className="shrink-0 text-blue-700"
                  aria-hidden="true"
                />

                <span>
                  Используйте надёжный пароль длиной
                  не менее 8 символов. Новый пароль
                  будет действовать во всём ОбрПортале.
                </span>

              </p>

            </>

          ) : (

            <label className="block">

              <span className="mb-2 block text-sm font-bold text-slate-700">
                Электронная почта
              </span>

              <input
                type="email"
                name="email"
                autoComplete="email"
                inputMode="email"
                maxLength={320}
                required
                disabled={loading}
                placeholder="name@example.com"
                className={INPUT}
                value={email}
                onChange={
                  event => setEmail(event.target.value)
                }
              />

            </label>

          )}

          <button
            type="submit"
            disabled={loading || (reset && !token)}
            className={PRIMARY}
          >

            {loading
              ? "Выполняем запрос..."
              : reset
                ? "Сохранить новый пароль"
                : "Отправить ссылку"}

          </button>

          {reset && (

            <div className="text-center">

              <Link
                to={FORGOT}
                className={`text-sm ${LINK}`}
              >
                Запросить другую ссылку
              </Link>

            </div>

          )}

        </form>

      )}

    </RecoveryLayout>
  );
}

export function CompetitionForgotPasswordPage({
  user = null,
}) {

  return (
    <RecoveryForm
      key={`forgot:${user?.id ?? "guest"}`}
      reset={false}
      user={user}
    />
  );
}

export function CompetitionResetPasswordPage({
  user = null,
}) {

  return (
    <RecoveryForm
      key={`reset:${user?.id ?? "guest"}`}
      reset={true}
      user={user}
    />
  );
}
