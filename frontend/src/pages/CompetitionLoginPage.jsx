import { useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowLeft, LogIn, Mail, Lock, UserRound
} from "lucide-react";

import { CompetitionBrandMark } from "../components/auth/CompetitionBrandMark";
import { AuthField } from "../components/auth/AuthField";
import { PasswordField } from "../components/auth/PasswordField";
import { Alert } from "../components/ui/Alert";

export function CompetitionLoginPage({
  email,
  password,
  loading,
  error,
  onEmailChange,
  onPasswordChange,
  onLogin,
}) {
  const [rememberMe, setRememberMe] = useState(false);

  return (
    <section
      data-testid="competition-login-page"
      className="min-h-screen bg-gradient-to-br from-blue-50 via-slate-50 to-indigo-50 px-4 py-8 sm:px-6 sm:py-12"
      aria-labelledby="competition-login-title"
    >
      <div className="mx-auto max-w-[500px]">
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
              <UserRound size={28} aria-hidden="true"/>
            </div>

            <h1
              id="competition-login-title"
              className="text-2xl font-black leading-tight tracking-tight text-slate-900"
            >
              Вход в личный кабинет конкурса
            </h1>

            <p className="mt-3 text-sm leading-6 text-slate-600">
              Войдите, чтобы продолжить участие в конкурсе.
            </p>
          </div>

          {error && (
            <div className="mb-5">
              <Alert title="Не удалось выполнить вход" tone="red">
                {error}
              </Alert>
            </div>
          )}

          <form
            className="space-y-5"
            aria-busy={loading}
            onSubmit={(event) => {
              event.preventDefault();
              if (!loading) onLogin(event, rememberMe);
            }}
          >
            <AuthField
              id="competition-login-email"
              label="Электронная почта"
              type="email"
              autoComplete="username"
              inputMode="email"
              placeholder="Введите электронную почту"
              icon={Mail}
              value={email}
              onChange={(event) => onEmailChange(event.target.value)}
              disabled={loading}
              required
            />

            <PasswordField
              id="competition-login-password"
              label="Пароль"
              autoComplete="current-password"
              placeholder="Введите пароль"
              icon={Lock}
              value={password}
              onChange={(event) => onPasswordChange(event.target.value)}
              disabled={loading}
              required
            />

            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-600">
                <input
                  type="checkbox"
                  checked={rememberMe}
                  disabled={loading}
                  onChange={(event) => setRememberMe(event.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                />
                Запомнить меня
              </label>

              <Link
                to="/distant-teacher/forgot-password"
                className="text-sm font-bold text-blue-700 hover:text-blue-900"
              >
                Забыли пароль?
              </Link>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-blue-800 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-200 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <LogIn size={19} aria-hidden="true"/>
              {loading ? "Выполняем вход…" : "Войти в кабинет конкурса"}
            </button>
          </form>

          <div className="mt-6 space-y-3 text-center">
            <p className="text-sm text-slate-600">
              Хотите принять участие в конкурсе?
            </p>
            <Link
              to="/distant-teacher/register"
              className="inline-flex min-h-12 w-full items-center justify-center rounded-xl border border-blue-200 bg-white px-5 py-3 text-sm font-bold text-blue-700 transition hover:bg-blue-50"
            >
              Зарегистрироваться
            </Link>
          </div>

          <div className="mt-7 border-t border-slate-200 pt-5 text-center text-sm leading-6 text-slate-600">
            Если у вас уже есть учётная запись ОбрПортала,
            используйте существующую электронную почту и пароль.
          </div>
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
