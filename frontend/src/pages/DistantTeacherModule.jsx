import { DistantTeacherParticipantForm } from "./DistantTeacherParticipantForm";
import { competitionDraftApi } from "../api/client";
import { COMPETITION_CABINET_ENABLED } from "../api/competitionActivation.mjs";
import { Link, Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { userHasRole } from "../utils/adminState";
import { DistantTeacherPage } from "./DistantTeacherPage";
import { DistantTeacherPilotParticipant, DistantTeacherPilotReview } from "./DistantTeacherPilotParticipant";

const NAV_ITEMS = [
  { label: "Главная", path: "/distant-teacher", end: true },
  { label: "Положение", path: "/distant-teacher/rules" },
  { label: "Участнику", path: "/distant-teacher/participant" },
  { label: "Эксперту", path: "/distant-teacher/expert" },
  { label: "Оргкомитет", path: "/distant-teacher/committee" },
];

function Section({ title, description, children }) {
  return (
    <section className="rounded-3xl bg-white p-6 shadow-sm ring-1 ring-slate-200 md:p-8">
      <h1 className="text-2xl font-black text-slate-900 md:text-3xl">
        {title}
      </h1>
      <p className="mt-3 max-w-3xl text-sm leading-7 text-slate-600">
        {description}
      </p>
      {children}
    </section>
  );
}

function Notice({ title, description, children }) {
  return (
    <div className="mt-6 rounded-2xl bg-blue-50 p-5 ring-1 ring-blue-100">
      <h2 className="text-lg font-bold text-slate-900">{title}</h2>
      <p className="mt-2 text-sm leading-7 text-slate-600">
        {description}
      </p>
      {children}
    </div>
  );
}

function RulesPage() {
  return (
    <Section
      title="Положение о конкурсе"
      description="Документы, правила участия, требования к материалам и сроки проведения."
    >
      <Notice
        title="Документы пока не опубликованы"
        description="Положение и регламент появятся после утверждения оргкомитетом."
      />
      <div className="mt-6 grid gap-4 md:grid-cols-2">
        {[
          "Положение о конкурсе",
          "Сроки проведения",
          "Требования к материалам",
          "Критерии оценивания",
        ].map((label) => (
          <div key={label} className="rounded-xl bg-slate-50 p-5 text-sm font-semibold text-slate-700 ring-1 ring-slate-200">
            {label}
          </div>
        ))}
      </div>
    </Section>
  );
}

function ParticipantPage({ user, pilotSession }) {
  if (pilotSession) {
    return (
      <Section
        title="Тестовый кабинет участника"
        description="Только демонстрационный сценарий. Реальная конкурсная заявка не создается."
      >
        <DistantTeacherPilotParticipant session={pilotSession} />
      </Section>
    );
  }

  if (!user) {
    return (
      <Section
        title="Участие в конкурсе"
        description="Для продолжения войдите в общую учетную запись ОбрПортала."
      >
        <Notice
          title="Требуется авторизация"
          description="Вход в портал не означает автоматической подачи конкурсной заявки."
        >
          <Link
            to="/login?source=distant-teacher&returnTo=%2Fdistant-teacher%2Fparticipant"
            className="mt-4 inline-flex rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white hover:bg-blue-800"
          >
            Войти в ОбрПортал
          </Link>
        </Notice>
      </Section>
    );
  }

  if (COMPETITION_CABINET_ENABLED) {
    return <Section title="Кабинет участника" description="Анкета и состояние конкурсной заявки.">
      <DistantTeacherParticipantForm key={user.id} user={user} draftApi={competitionDraftApi} />
    </Section>;
  }

  const profileName = String(user.full_name ?? user.fullName ?? user.name ?? "").trim();
  const profileEmail = String(user.email ?? "").trim();

  return (
    <Section
      title="Участие в конкурсе"
      description="Вы вошли в ОбрПортал. Учетная запись и конкурсная заявка — разные сущности."
    >
      <Notice
        title="Оформление конкурсных заявок пока недоступно"
        description="Проверка заявок и их сохранение пока не подключены к работающему интерфейсу конкурса. Статус вашей возможной заявки неизвестен: вход в портал не подтверждает участие."
      >
        <p className="mt-3 text-sm leading-7 text-slate-600">
          Анкета, согласия и загрузка конкурсных материалов пока отключены. Никакие данные заявки на этой странице не отправляются.
        </p>
      </Notice>
      <div className="mt-6 rounded-2xl border border-slate-200 p-5">
        <h2 className="text-lg font-bold text-slate-900">Ваша учетная запись ОбрПортала</h2>
        <dl className="mt-4 grid gap-4 sm:grid-cols-2">
          <div className="min-w-0">
            <dt className="text-sm text-slate-500">Фамилия, имя, отчество</dt>
            <dd className="mt-2 break-words font-semibold text-slate-900">{profileName || "Не указано"}</dd>
          </div>
          <div className="min-w-0">
            <dt className="text-sm text-slate-500">Электронная почта</dt>
            <dd className="mt-2 break-all font-semibold text-slate-900">{profileEmail || "Не указана"}</dd>
          </div>
        </dl>
        <p className="mt-4 text-sm leading-6 text-slate-600">
          Эти сведения относятся к учетной записи портала, а не к подтвержденной конкурсной заявке.
        </p>
      </div>
      <div className="mt-6 flex flex-wrap gap-3">
        <Link
          to="/distant-teacher/about"
          className="inline-flex rounded-xl border border-slate-200 bg-white px-5 py-3 text-sm font-bold text-blue-700 hover:bg-blue-50"
        >
          О конкурсе
        </Link>
        <Link
          to="/distant-teacher/rules"
          className="inline-flex rounded-xl border border-slate-200 bg-white px-5 py-3 text-sm font-bold text-blue-700 hover:bg-blue-50"
        >
          Документы и положение
        </Link>
      </div>
    </Section>
  );
}

function ExpertPage({ user }) {
  const hasExpertRole = userHasRole(user, "competition_expert");

  return (
    <Section
      title="Кабинет эксперта"
      description="Работы назначенных конкурсантов и электронные оценочные листы."
    >
      {hasExpertRole ? (
        <Notice
          title="Кабинет находится в разработке"
          description="Формы экспертного оценивания пока не подключены."
        />
      ) : (
        <Notice
          title="Доступ ограничен"
          description="Для доступа потребуется конкурсная роль эксперта и назначение оргкомитетом. Сейчас эти полномочия еще не настроены."
        />
      )}
    </Section>
  );
}

function CommitteePage({ isAdmin }) {
  return (
    <Section
      title="Кабинет оргкомитета"
      description="Управление конкурсом, участниками, экспертами и результатами."
    >
      {isAdmin ? (
        <>
          <Notice
            title="Административные функции в разработке"
            description="На следующем этапе появится управление конкурсными заявками и этапами."
          />
          <div className="mt-6 grid gap-4 md:grid-cols-2">
            {[
              "Настройки конкурса",
              "Участники и заявки",
              "Эксперты и назначения",
              "Результаты и протоколы",
            ].map((label) => (
              <div key={label} className="rounded-xl bg-slate-50 p-5 text-sm font-semibold text-slate-700 ring-1 ring-slate-200">
                {label}
              </div>
            ))}
          </div>
        </>
      ) : (
        <Notice
          title="Доступ ограничен"
          description="Раздел предназначен для уполномоченного оргкомитета. Сейчас административная часть еще не подключена."
        />
      )}
    </Section>
  );
}

function CompetitionNotFound() {
  return (
    <Section
      title="Раздел конкурса не найден"
      description="Запрошенная страница отсутствует."
    >
      <Link
        to="/distant-teacher"
        className="mt-5 inline-flex rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white hover:bg-blue-800"
      >
        На главную страницу конкурса
      </Link>
    </Section>
  );
}

export function DistantTeacherModule({ user, isAdmin, initializingAuth = false, pilotSession = null }) {
  const { pathname } = useLocation();
  const isLanding = /^\/distant-teacher\/?$/.test(pathname);
  return (
    <div className="space-y-6">
      {!isLanding && <nav
        aria-label="Навигация конкурса Дистанционный учитель"
        className="flex gap-2 overflow-x-auto rounded-2xl bg-white p-3 shadow-sm ring-1 ring-slate-200"
      >
        {NAV_ITEMS.filter((item) =>
          (item.path !== "/distant-teacher/expert" || userHasRole(user, "competition_expert")) &&
          (item.path !== "/distant-teacher/committee" || isAdmin)
        ).map((item) => (
          <NavLink
            key={item.path}
            to={pilotSession ? `${item.path}?demo=pilot-0` : item.path}
            end={item.end}
            className={({ isActive }) =>
              `shrink-0 rounded-xl px-4 py-3 text-sm font-bold transition ${
                isActive
                  ? "bg-blue-700 text-white"
                  : "bg-slate-50 text-slate-700 hover:bg-blue-50 hover:text-blue-700"
              }`
            }
          >
            {item.label}
          </NavLink>
        ))}
      </nav>}

      <Routes>
        <Route index element={
          pilotSession || initializingAuth || !user ? (
            <DistantTeacherPage user={user} isAdmin={isAdmin} initializingAuth={initializingAuth} pilotSession={pilotSession} />
          ) : (
            <Navigate
              replace
              to={isAdmin ? "/distant-teacher/committee" : userHasRole(user, "competition_expert") ? "/distant-teacher/expert" : "/distant-teacher/participant"}
            />
          )
        } />
        <Route path="about" element={<DistantTeacherPage user={user} isAdmin={isAdmin} pilotSession={pilotSession} />} />
        <Route path="rules" element={<RulesPage />} />
        <Route
          path="participant"
          element={<ParticipantPage user={user} pilotSession={pilotSession} />}
        />
        <Route
          path="expert"
          element={<ExpertPage user={user} />}
        />
        <Route
          path="committee"
          element={<CommitteePage isAdmin={isAdmin} />}
        />
        {pilotSession && <Route path="review" element={<DistantTeacherPilotReview session={pilotSession} />} />}
        <Route path="*" element={<CompetitionNotFound />} />
      </Routes>
    </div>
  );
}
