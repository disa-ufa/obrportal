import { useContext, useEffect, useState } from "react";
import { CompetitionLandingContext } from "../components/layout/CompetitionLandingContext";
import { PortalPrimaryNavigation } from "../components/layout/PublicShell";
import { CompetitionBrandMark } from "../components/auth/CompetitionBrandMark";
import { Phone, Building2, BookOpen, MapPin, HelpCircle } from "lucide-react";
import { Link } from "react-router-dom";
import {
  HERO_TEXT as T,
  competitionHero,
  unavailableHero,
  LOADING_HERO,
} from "../api/competitionHero.mjs";
import { userHasRole } from "../utils/adminState";
import { FileText, ClipboardCheck, ShieldCheck, UserRound, UserRoundPlus, Laptop, CircleCheck, Download, Target, ChevronRight, CalendarDays, LogIn } from "lucide-react";
import "./DistantTeacherLanding.css";

// Published documents can be connected here once their official URLs are verified.
const DOCUMENTS = [
  { title: "Положение о конкурсе", Icon: FileText, href: null },
  { title: "Регламент", Icon: FileText, href: null },
  { title: "Критерии оценки", Icon: ClipboardCheck, href: null },
  { title: "Согласие на обработку персональных данных", Icon: ShieldCheck, href: null },
];
const STEPS = [
  { title: "Войдите или зарегистрируйтесь", text: "Создайте личный кабинет на ОбрПортале.", Icon: UserRoundPlus },
  { title: "Подайте заявку", text: "Заполните форму участника и прикрепите конкурсные материалы.", Icon: Laptop },
  { title: "Дождитесь результатов", text: "Пройдите экспертную оценку и узнайте итоги конкурса.", Icon: CircleCheck },
];

function HeroIllustration() {
  return <svg className="dt-landing-art" viewBox="0 0 560 390" role="img" aria-label="Фирменный знак конкурса и голубой ноутбук">
    <defs>
      <linearGradient id="dt-screen" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#d9ebff"/><stop offset="1" stopColor="#3d87f8"/></linearGradient>
      <linearGradient id="dt-person" x2="0" y2="1"><stop stopColor="#ff890d"/><stop offset="1" stopColor="#ff5e00"/></linearGradient>
      <linearGradient id="dt-base" x2="0" y2="1"><stop stopColor="#f5fbff"/><stop offset="1" stopColor="#92c8ff"/></linearGradient>
      <filter id="dt-shadow" x="-30%" y="-40%" width="180%" height="210%"><feDropShadow dx="0" dy="12" stdDeviation="12" floodColor="#3689e8" floodOpacity=".22"/></filter>
    </defs>
    <ellipse cx="355" cy="351" rx="247" ry="30" fill="#acd5ff" opacity=".5"/>
    <path d="M88 342 Q280 296 559 320 L560 390 H88Z" fill="url(#dt-base)" opacity=".8"/>
    <ellipse cx="335" cy="331" rx="247" ry="29" fill="#e8f5ff"/>
    <g data-brand-mark="true" strokeLinejoin="round">
      <path d="M226 122 Q235 107 244 123 L314 241 Q322 255 306 255 H165 Q149 255 158 241Z" fill="none" stroke="#0097bd" strokeWidth="17"/>
      <path d="M233 199 H387 L310 326Z" fill="none" stroke="#ffce00" strokeWidth="17"/>
      <circle cx="310" cy="109" r="21" fill="#ff7c0a"/>
      <path d="M284 142 H337 Q366 142 352 166 L314 232 L273 163 Q260 142 284 142Z" fill="url(#dt-person)"/>
    </g>
    <g filter="url(#dt-shadow)">
      <path d="M241 324 L402 299 L505 319 L373 352 L241 337Z" fill="url(#dt-base)" stroke="#fff" strokeWidth="3"/>
      <path d="M275 326 L398 309 L462 320 L366 342Z" fill="#72aef9"/>
      <path d="M298 327 L398 313 L443 321 L367 337Z" fill="#a4ccff"/>
      <path d="M373 352 L414 207 Q416 201 422 200 L546 184 Q552 183 550 191 L506 328Z" fill="url(#dt-screen)" stroke="#f5fbff" strokeWidth="4"/>
      <path d="M243 339 L372 355 L507 330" fill="none" stroke="#7eb7f6" strokeWidth="2"/>
    </g>
  </svg>;
}


function useHeroConfiguration(pilotSession) {
  const [hero, setHero] = useState(LOADING_HERO);

  useEffect(() => {
    if (pilotSession) return undefined;

    let active = true;
    let controller = null;
    let snapshot = null;

    function publish() {
      if (!active || !snapshot) return;

      const next = competitionHero(snapshot, Date.now());

      setHero(previous =>
        JSON.stringify(previous) === JSON.stringify(next)
          ? previous : next
      );
    }

    async function load() {
      controller?.abort();

      const current = new AbortController();
      controller = current;

      const timeout = setTimeout(
        () => current.abort(), 10000
      );

      try {
        const response = await fetch(
          "/api/v1/competitions/distant-teacher/public-configuration",
          {
            method: "GET",
            credentials: "omit",
            cache: "no-store",
            redirect: "error",
            signal: current.signal,
          }
        );

        if (!response.ok) {
          throw new Error("Public configuration unavailable");
        }

        const data = await response.json();

        if (active && controller === current) {
          snapshot = data;
          publish();
        }
      } catch {
        if (active && controller === current) {
          snapshot = null;

          setHero(previous => ({
            ...unavailableHero(),
            synthetic: previous.synthetic,
          }));
        }
      } finally {
        clearTimeout(timeout);
      }
    }

    void load();

    const poll = setInterval(
      () => { void load(); }, 30000
    );

    const clock = setInterval(publish, 1000);

    return () => {
      active = false;
      controller?.abort();
      clearInterval(poll);
      clearInterval(clock);
    };

  }, [pilotSession]);

  return hero;
}

const COMPETITION_LOGIN = "/distant-teacher/login";

const COMPETITION_REGISTER = "/distant-teacher/register";



function CompetitionCabinetDestination({
  user,
  isAdmin,
  workspaceMode,
  workspaceAccess,
}) {
  if (!user) return COMPETITION_LOGIN;

  const committee = workspaceMode
    ? workspaceAccess?.can_manage === true
    : Boolean(isAdmin);

  const expert = workspaceMode
    ? workspaceAccess?.can_assess === true
    : userHasRole(user, "competition_expert");

  if (committee) return "/distant-teacher/committee";
  if (expert) return "/distant-teacher/expert";
  return "/distant-teacher/participant";
}

function CompetitionLandingHeader({ props, registrationEnabled }) {
  const { onPageChange } = useContext(CompetitionLandingContext);
  const { user, initializingAuth } = props;

  return (
    <header className="dt-site-header">
      <div className="dt-site-header-inner">
        <a
          className="dt-site-brand"
          href="#dt-site-top"
          aria-label="Главная страница конкурса"
        >
          <CompetitionBrandMark/>
          <span>
            <strong>Учитель дистанционного<br/>образования</strong>
            <small>Республиканский конкурс</small>
          </span>
        </a>

        <PortalPrimaryNavigation
          currentPage="distant-teacher"
          onPageChange={onPageChange}
          className="dt-site-portal-nav"
        />

        <div className="dt-site-header-actions">
          {initializingAuth ? (
            <span className="dt-site-auth-loading" role="status">
              Проверяем авторизацию…
            </span>
          ) : user ? (
            <Link
              className="dt-site-button dt-site-button-primary"
              to={CompetitionCabinetDestination(props)}
            >
              <UserRound size={18} aria-hidden="true"/>
              Личный кабинет
            </Link>
          ) : (
            <>
              <Link
                className="dt-site-button dt-site-button-outline"
                to={COMPETITION_LOGIN}
              >
                <LogIn size={18} aria-hidden="true"/>
                Войти в кабинет
              </Link>
              {registrationEnabled && (
                <Link
                  className="dt-site-button dt-site-button-primary"
                  to={COMPETITION_REGISTER}
                >
                  <UserRoundPlus size={18} aria-hidden="true"/>
                  Зарегистрироваться
                </Link>
              )}
            </>
          )}
        </div>
      </div>

      <PortalPrimaryNavigation
        currentPage="distant-teacher"
        onPageChange={onPageChange}
        mobile
      />
    </header>
  );
}

function CompetitionLandingFooter() {
  return (
    <footer
      id="dt-site-contacts"
      className="dt-site-footer"
      aria-label="Организатор и контакты конкурса"
    >
      <div className="dt-site-footer-inner">
        <div className="dt-site-organizer">
          <Building2 size={32} aria-hidden="true"/>
          <div>
            <small>Организатор конкурса</small>
            <strong>
              Республиканский центр дистанционного образования (РЦДО)
            </strong>
            <a href="https://rcdo02.ru">
              Официальный сайт организатора
            </a>
          </div>
        </div>

        <div className="dt-site-contact-links">
          <a href="tel:+73472001017">
            <Phone size={19} aria-hidden="true"/>
            +7 (347) 200 10 17
          </a>
          <Link to="/contacts">
            <HelpCircle size={19} aria-hidden="true"/>
            Контакты и поддержка РЦДО
          </Link>
          <Link to="/privacy">
            Политика конфиденциальности
          </Link>
        </div>

        <div className="dt-site-platform">
          <span>
            Конкурс проводится на технической платформе
          </span>
          <span className="dt-site-platform-brand">
            <BookOpen size={23} aria-hidden="true"/>
            ОбрПортал
          </span>
        </div>
      </div>
    </footer>
  );
}

export function DistantTeacherHero({
  user = null,
  isAdmin = false,
  initializingAuth = false,
  pilotSession = null,
  workspaceMode = false,
  workspaceAccess = null,
  standaloneLanding = false,
  registrationEnabled = true,
}) {
  const hero = useHeroConfiguration(pilotSession);
  const isSignedIn = Boolean(user);
  const isCommittee = isSignedIn && (
    workspaceMode
      ? workspaceAccess?.can_manage === true
      : isAdmin
  );

  const isExpert = isSignedIn && (
    workspaceMode
      ? workspaceAccess?.can_assess === true
      : userHasRole(user, "competition_expert")
  );
  const participantPath = pilotSession ? "/distant-teacher/participant?demo=pilot-0" : "/distant-teacher/participant";
  const destination = isCommittee ? "/distant-teacher/committee" : isExpert ? "/distant-teacher/expert" : participantPath;
  const actionText = pilotSession
    ? "Открыть тестовую анкету"
    : isCommittee ? "Перейти в раздел оргкомитета"
    : isExpert ? "Перейти в кабинет эксперта"
    : "Перейти в раздел конкурсной заявки";

  return <section className="dt-landing-hero" aria-labelledby="dt-landing-title">
      <svg className="dt-landing-waves" viewBox="0 0 1280 420" preserveAspectRatio="none" aria-hidden="true"><path d="M460 420 C680 380 700 225 890 290 S1120 -30 1280 40 V420Z" fill="#b4d9ff" opacity=".45"/><path d="M380 420 C660 335 720 190 935 274 S1160 272 1280 170 V420Z" fill="#b3d9ff" opacity=".35"/></svg>
      <div className="dt-landing-copy">
        <div className="dt-hero-labels">
          <span className="dt-landing-eyebrow"><span/>РЕСПУБЛИКАНСКИЙ КОНКУРС</span>
          {!pilotSession && (
            <span
              role="status"
              className={`dt-hero-status dt-hero-status--${hero.tone}`}
            >
              <span aria-hidden="true"/>
              {hero.status}
            </span>
          )}
        </div>
        <h1 id="dt-landing-title">Учитель{" "}<span style={{ fontSize: "0.72em", whiteSpace: "normal" }}>дистанционного образования</span></h1>
        <p className="dt-landing-subtitle">Республиканский конкурс инновационного опыта педагогических работников</p>
        <p className="dt-landing-description">Площадка для представления и профессионального обсуждения опыта применения дистанционных образовательных технологий, обмена эффективными практиками, экспертной оценки и распространения лучших решений в образовании.</p>
        {!pilotSession && hero.period && (
          <div className="dt-hero-period">
            <CalendarDays size={24} aria-hidden="true"/>
            <div>
              <span>{T.period}</span>
              <strong>{hero.period}</strong>
              {!standaloneLanding && <small>{T.tzLabel} {hero.timezone}</small>}
            </div>
            {standaloneLanding && (
              <div className="dt-site-period-zone">
                <MapPin size={22} aria-hidden="true"/>
                <div>
                  <span>{T.tzLabel}</span>
                  <strong>{hero.timezone}</strong>
                </div>
              </div>
            )}
          </div>
        )}
        {initializingAuth ? (
          <span role="status" className="dt-landing-auth" aria-disabled="true">Проверяем авторизацию…</span>
        ) : isSignedIn && standaloneLanding && !pilotSession ? (
          isCommittee || isExpert ? null : hero.open ? (
            <Link className="dt-landing-auth" to={COMPETITION_REGISTER}>
              <UserRoundPlus size={20} aria-hidden="true"/>
              Участие в конкурсе — заявка и допуск
            </Link>
          ) : (
            <span
              className="dt-landing-auth dt-hero-disabled"
              aria-disabled="true"
            >
              {T.disabled}
            </span>
          )
        ) : isSignedIn ? (
          <>
            <Link className="dt-landing-auth" to={destination}><UserRound size={20} aria-hidden="true"/>{actionText}</Link>
            {!pilotSession && <p className="mt-3 max-w-xl text-sm leading-6 text-slate-700">
              Вы авторизованы в ОбрПортале. Участие не оформляется автоматически.
              {workspaceMode ? T.note : "\u0421\u0442\u0430\u0442\u0443\u0441 \u0443\u0447\u0430\u0441\u0442\u0438\u044f \u043c\u043e\u0436\u043d\u043e \u043f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0432 \u0440\u0430\u0437\u0434\u0435\u043b\u0435 \u0443\u0447\u0430\u0441\u0442\u043d\u0438\u043a\u0430. \u041f\u043e\u0434\u0430\u0447\u0430 \u0438 \u0441\u043e\u0445\u0440\u0430\u043d\u0435\u043d\u0438\u0435 \u0437\u0430\u044f\u0432\u043a\u0438 \u043f\u043e\u043a\u0430 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u044b."}
            </p>}
          </>
        ) : (
          pilotSession ? (
            <Link className="dt-landing-auth" to="/register?source=distant-teacher&returnTo=%2Fdistant-teacher%2Fparticipant"><UserRound size={20} aria-hidden="true"/>Зарегистрироваться / войти</Link>
          ) : (
            <div className="dt-hero-actions">
              {hero.open ? (
                <Link
                  className="dt-landing-auth"
                  to={standaloneLanding && !registrationEnabled
                    ? COMPETITION_LOGIN
                    : COMPETITION_REGISTER}
                >
                  <UserRoundPlus size={20} aria-hidden="true"/>
                  {standaloneLanding ? "Принять участие в конкурсе" : T.participate}
                </Link>
              ) : (
                <span
                  className="dt-landing-auth dt-hero-disabled"
                  aria-disabled="true"
                >
                  {T.disabled}
                </span>
              )}
              {!standaloneLanding && (
                <Link
                  className="dt-hero-login"
                  to={COMPETITION_LOGIN}
                >
                  <LogIn size={19} aria-hidden="true"/>
                  {T.login}
                </Link>
              )}
            </div>
          )
        )}
      </div>
      <HeroIllustration/>
    </section>;
}

export function DistantTeacherPage(props) {
  const landing = useContext(CompetitionLandingContext);

  return <>
    {landing && (
      <CompetitionLandingHeader
        props={props}
        registrationEnabled={landing.registrationEnabled}
      />
    )}

    <div className={landing ? "dt-landing dt-site-content" : "dt-landing"}>
    <DistantTeacherHero
      {...props}
      standaloneLanding={Boolean(landing)}
      registrationEnabled={landing?.registrationEnabled ?? true}
    />

    <section className="dt-landing-strip" aria-labelledby="dt-documents-title">
      <div className="dt-landing-section-title"><FileText aria-hidden="true"/><div><h2 id="dt-documents-title">{landing ? "Документы конкурса" : "Официальные документы"}</h2><p>Основные документы конкурса, определяющие порядок его проведения.</p></div></div>
      <div className="dt-landing-documents">{DOCUMENTS.map(({title,Icon,href}) => href ? <a className="dt-landing-document" key={title} href={href}><Icon aria-hidden="true"/><span>{title}<small>Опубликован</small></span><Download size={16} aria-hidden="true"/></a> : <button type="button" className="dt-landing-document" key={title} disabled><Icon aria-hidden="true"/><span>{title}<small>Ожидает публикации</small></span><ChevronRight size={16} aria-hidden="true"/></button>)}</div>
    </section>

    <section className="dt-landing-strip dt-landing-participation" aria-labelledby="dt-participation-title">
      <div className="dt-landing-section-title"><Target aria-hidden="true"/><div><h2 id="dt-participation-title">Как принять участие</h2><p>Три простых шага, чтобы стать участником конкурса.</p></div></div>
      <ol className="dt-landing-steps">{STEPS.map(({title,text,Icon},index)=><li key={title}><div className="dt-landing-step-icon"><span>{index+1}</span><Icon aria-hidden="true"/></div><div><h3>{title}</h3><p>{landing && index === 0 ? "Войдите в ОбрПортал или зарегистрируйтесь и заполните анкету участника." : text}</p></div></li>)}</ol>
    </section>
    {!landing && (
      <p className="dt-landing-expert-note">
        Эксперты регистрируются отдельно. Вход для зарегистрированных экспертов осуществляется через общую авторизацию.
      </p>
    )}
    </div>

    {landing && <CompetitionLandingFooter/>}
  </>;
}
