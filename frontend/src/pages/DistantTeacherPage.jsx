import { Link } from "react-router-dom";
import { userHasRole } from "../utils/adminState";
import { FileText, ClipboardCheck, ShieldCheck, UserRound, UserRoundPlus, Laptop, CircleCheck, Download, Target, ChevronRight } from "lucide-react";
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

export function DistantTeacherPage({ user = null, isAdmin = false, initializingAuth = false, pilotSession = null }) {
  const isSignedIn = Boolean(user);
  const isExpert = isSignedIn && userHasRole(user, "competition_expert");
  const participantPath = pilotSession ? "/distant-teacher/participant?demo=pilot-0" : "/distant-teacher/participant";
  const destination = isAdmin ? "/distant-teacher/committee" : isExpert ? "/distant-teacher/expert" : participantPath;
  const actionText = pilotSession
    ? "Открыть тестовую анкету"
    : isAdmin ? "Перейти в раздел оргкомитета"
    : isExpert ? "Перейти в кабинет эксперта"
    : "Перейти в раздел конкурсной заявки";

  return <div className="dt-landing">
    <section className="dt-landing-hero" aria-labelledby="dt-landing-title">
      <svg className="dt-landing-waves" viewBox="0 0 1280 420" preserveAspectRatio="none" aria-hidden="true"><path d="M460 420 C680 380 700 225 890 290 S1120 -30 1280 40 V420Z" fill="#b4d9ff" opacity=".45"/><path d="M380 420 C660 335 720 190 935 274 S1160 272 1280 170 V420Z" fill="#b3d9ff" opacity=".35"/></svg>
      <div className="dt-landing-copy">
        <span className="dt-landing-eyebrow"><span/>РЕСПУБЛИКАНСКИЙ КОНКУРС</span>
        <h1 id="dt-landing-title">Дистанционный<span>учитель</span></h1>
        <p className="dt-landing-subtitle">Республиканский конкурс инновационного опыта педагогических работников</p>
        <p className="dt-landing-description">Площадка для представления и профессионального обсуждения опыта применения дистанционных образовательных технологий, обмена эффективными практиками, экспертной оценки и распространения лучших решений в образовании.</p>
        {initializingAuth ? (
          <span role="status" className="dt-landing-auth" aria-disabled="true">Проверяем авторизацию…</span>
        ) : isSignedIn ? (
          <>
            <Link className="dt-landing-auth" to={destination}><UserRound size={20} aria-hidden="true"/>{actionText}</Link>
            {!pilotSession && <p className="mt-3 max-w-xl text-sm leading-6 text-slate-700">
              Вы авторизованы в ОбрПортале. Участие не оформляется автоматически.
              Пока конкурсный сервер не подключён, подача и сохранение заявки недоступны.
            </p>}
          </>
        ) : (
          <Link className="dt-landing-auth" to="/register?source=distant-teacher&returnTo=%2Fdistant-teacher%2Fparticipant"><UserRound size={20} aria-hidden="true"/>Зарегистрироваться / войти</Link>
        )}
      </div>
      <HeroIllustration/>
    </section>

    <section className="dt-landing-strip" aria-labelledby="dt-documents-title">
      <div className="dt-landing-section-title"><FileText aria-hidden="true"/><div><h2 id="dt-documents-title">Официальные документы</h2><p>Основные документы конкурса, определяющие порядок его проведения.</p></div></div>
      <div className="dt-landing-documents">{DOCUMENTS.map(({title,Icon,href}) => href ? <a className="dt-landing-document" key={title} href={href}><Icon aria-hidden="true"/><span>{title}<small>Опубликован</small></span><Download size={16} aria-hidden="true"/></a> : <button type="button" className="dt-landing-document" key={title} disabled><Icon aria-hidden="true"/><span>{title}<small>Ожидает публикации</small></span><ChevronRight size={16} aria-hidden="true"/></button>)}</div>
    </section>

    <section className="dt-landing-strip dt-landing-participation" aria-labelledby="dt-participation-title">
      <div className="dt-landing-section-title"><Target aria-hidden="true"/><div><h2 id="dt-participation-title">Как принять участие</h2><p>Три простых шага, чтобы стать участником конкурса.</p></div></div>
      <ol className="dt-landing-steps">{STEPS.map(({title,text,Icon},index)=><li key={title}><div className="dt-landing-step-icon"><span>{index+1}</span><Icon aria-hidden="true"/></div><div><h3>{title}</h3><p>{text}</p></div></li>)}</ol>
    </section>
    <p className="dt-landing-expert-note">Эксперты регистрируются отдельно. Вход для зарегистрированных экспертов осуществляется через общую авторизацию.</p>
  </div>;
}
