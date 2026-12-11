import { PUBLIC_COURSES } from "../data/publicCourses";

export const PUBLIC_ROUTE_MAP = {
  home: "/",
  catalog: "/catalog",
  "organization-info": "/organization-info",
  organization: "/organization",
  ministry: "/ministry",
  "verify-document": "/verify-document",
  contacts: "/contacts",
  faq: "/faq",
  privacy: "/privacy",
  offer: "/offer",
  login: "/login",
  register: "/register",
  "set-password": "/set-password",
  account: "/account",
  "distant-teacher": "/distant-teacher",
};

export function getPublicPageFromPathname(pathname) {
  if (pathname === "/") return "home";
  if (pathname === "/distant-teacher" || pathname.startsWith("/distant-teacher/")) return "distant-teacher";
  if (pathname === "/catalog" || pathname === "/programs") return "catalog";
  if (pathname.startsWith("/courses/")) return "course-detail";
  if (pathname === "/organization-info") return "organization-info";
  if (pathname === "/organization") return "organization";
  if (pathname === "/ministry") return "ministry";
  if (pathname === "/verify-document") return "verify-document";
  if (pathname.startsWith("/verify/")) return "verify-document";
  if (pathname === "/contacts") return "contacts";
  if (pathname === "/faq") return "faq";
  if (pathname === "/privacy") return "privacy";
  if (pathname === "/offer") return "offer";
  if (pathname === "/login") return "login";
  if (pathname === "/register") return "register";
  if (pathname === "/set-password") return "set-password";
  if (pathname.startsWith("/account/courses/")) return "account";
  if (pathname === "/account") return "account";
  return "not-found";
}

export function ensureMetaDescriptionTag() {
  let element = document.querySelector('meta[name="description"]');

  if (!element) {
    element = document.createElement("meta");
    element.setAttribute("name", "description");
    document.head.appendChild(element);
  }

  return element;
}

export function buildPublicMeta(pathname) {
  if (/^\/distant-teacher\/forgot-password\/?$/.test(pathname)) {
    return {
      title: "Восстановление пароля — Учитель дистанционного образования",
      description: "Восстановление пароля единой учётной записи участника конкурса.",
    };
  }

  if (/^\/distant-teacher\/reset-password\/?$/.test(pathname)) {
    return {
      title: "Новый пароль — Учитель дистанционного образования",
      description: "Установка нового пароля по одноразовой ссылке восстановления.",
    };
  }

  if (/^\/distant-teacher\/set-password\/?$/.test(pathname)) {
    return {
      title: "Установка пароля — Учитель дистанционного образования",
      description: "Подтверждение электронной почты участника конкурса.",
    };
  }
  if (/^\/distant-teacher\/register\/?$/.test(pathname)) {
    return {
      title: "Регистрация участника — Учитель дистанционного образования",
      description: "Регистрация участника республиканского конкурса.",
    };
  }
  if (/^\/distant-teacher\/login\/?$/.test(pathname)) {
    return {
      title: "Вход в личный кабинет конкурса — Учитель дистанционного образования",
      description: "Вход в личный кабинет участника республиканского конкурса.",
    };
  }
  if (pathname === "/distant-teacher" || pathname === "/distant-teacher/") {
    return {
      title: "Учитель дистанционного образования — Республиканский конкурс",
      description: "Республиканский конкурс инновационного опыта педагогических работников. Условия участия, сроки, документы и личный кабинет конкурса.",
    };
  }
  if (pathname === "/distant-teacher" || pathname.startsWith("/distant-teacher/")) {
    return {
      title: "Учитель дистанционного образования — ОбрПортал",
      description: "Республиканский конкурс. Подача заявок пока недоступна.",
    };
  }

  if (pathname === "/") {
    return {
      title: "ОбрПортал — Единый образовательный портал",
      description:
        "Публичный сайт образовательной платформы: каталог программ, сведения об организации, проверка документов и правовые страницы.",
    };
  }

  if (pathname === "/catalog" || pathname === "/programs") {
    return {
      title: "Каталог программ — ОбрПортал",
      description:
        "Публичный каталог образовательных программ с карточками курсов, стоимостью, форматом обучения и итоговыми документами.",
    };
  }

  if (pathname.startsWith("/courses/")) {
    const slug = pathname.replace(/^\/courses\//, "").replace(/\/$/, "");
    const course = PUBLIC_COURSES.find((item) => item.slug === slug);

    if (course) {
      return {
        title: `${course.title} — ОбрПортал`,
        description: `${course.title}. Формат: ${course.format}. Объем: ${course.hours} часов. Итоговый документ: ${course.document}.`,
      };
    }

    return {
      title: "Карточка курса — ОбрПортал",
      description:
        "Описание образовательной программы, условий обучения, итоговой аттестации и итогового документа.",
    };
  }

  if (pathname === "/organization-info") {
    return {
      title: "Сведения об образовательной организации — ОбрПортал",
      description:
        "Официальный публичный раздел со сведениями об образовательной организации, документах, программах и контактных данных.",
    };
  }

  if (pathname === "/verify-document" || pathname.startsWith("/verify/")) {
    return {
      title: "Проверка документа — ОбрПортал",
      description:
        "Публичная проверка подлинности итогового документа по номеру или безопасному идентификатору.",
    };
  }

  if (pathname === "/organization") {
    return {
      title: "Кабинет организации — ОбрПортал",
      description:
        "Кабинет представителя юридического лица для просмотра учебных групп, участников и корпоративного обучения.",
    };
  }

  if (pathname === "/ministry") {
    return {
      title: "Кабинет ведомства — ОбрПортал",
      description:
        "Кабинет администратора ведомства для просмотра профилей закреплённых подведомственных организаций.",
    };
  }

  if (pathname === "/contacts") {
    return {
      title: "Контакты — ОбрПортал",
      description:
        "Публичные контакты образовательной платформы для физических лиц, юридических лиц и обращений по документам.",
    };
  }

  if (pathname === "/faq") {
    return {
      title: "FAQ — ОбрПортал",
      description:
        "Частые вопросы по курсам, обучению, итоговым документам, проверке подлинности и работе платформы.",
    };
  }

  if (pathname === "/privacy") {
    return {
      title: "Политика обработки персональных данных — ОбрПортал",
      description:
        "Публичная политика обработки персональных данных: цели, состав данных, правовые основания и права субъекта.",
    };
  }

  if (pathname === "/offer") {
    return {
      title: "Условия использования портала — ОбрПортал",
      description:
        "Публичные условия использования образовательного портала: назначение сервиса, регистрация, доступ к обучению, итоговые документы и обращения пользователей.",
    };
  }

  if (pathname === "/login") {
    return {
      title: "Вход — ОбрПортал",
      description:
        "Публичная точка входа в образовательную платформу для пользователей и административных ролей.",
    };
  }

  if (pathname === "/register") {
    return {
      title: "Регистрация — ОбрПортал",
      description:
        "Публичная страница регистрации пользователя. На текущем этапе это UX-экран для будущего signup flow.",
    };
  }

  if (pathname === "/set-password") {
    return {
      title: "Установка пароля — ОбрПортал",
      description:
        "Страница установки пароля по одноразовой ссылке приглашения пользователя ОбрПортала.",
    };
  }

  if (pathname.startsWith("/account/courses/")) {
    return {
      title: "Обучение — ОбрПортал",
      description:
        "Учебное пространство программы: содержание курса, уроки, прогресс и учебные материалы.",
    };
  }

  if (pathname === "/account") {
    return {
      title: "Личный кабинет — ОбрПортал",
      description:
        "Личный кабинет пользователя образовательной платформы с будущими разделами программ, обучения и документов.",
    };
  }

  return {
    title: "Страница не найдена — ОбрПортал",
    description:
      "Запрошенная страница не найдена. Вернитесь на главную, в каталог программ или в обязательные публичные разделы.",
  };
}

export const PUBLIC_ROUTE_META_DIAGNOSTIC_CASES = [
  { pathname: "/distant-teacher", expectedPage: "distant-teacher", expectedTitle: "Учитель дистанционного образования — Республиканский конкурс" },
  { pathname: "/distant-teacher/about", expectedPage: "distant-teacher", expectedTitle: "Учитель дистанционного образования — ОбрПортал" },
  { pathname: "/distant-teacher/rules", expectedPage: "distant-teacher", expectedTitle: "Учитель дистанционного образования — ОбрПортал" },
  { pathname: "/distant-teacher/participant", expectedPage: "distant-teacher", expectedTitle: "Учитель дистанционного образования — ОбрПортал" },
  { pathname: "/distant-teacher/expert", expectedPage: "distant-teacher", expectedTitle: "Учитель дистанционного образования — ОбрПортал" },
  { pathname: "/distant-teacher/committee", expectedPage: "distant-teacher", expectedTitle: "Учитель дистанционного образования — ОбрПортал" },
  { pathname: "/", expectedPage: "home", expectedTitle: "ОбрПортал — Единый образовательный портал" },
  { pathname: "/catalog", expectedPage: "catalog", expectedTitle: "Каталог программ — ОбрПортал" },
  { pathname: "/courses/__missing_routes_meta_course__", expectedPage: "course-detail", expectedTitle: "Карточка курса — ОбрПортал" },
  { pathname: "/organization-info", expectedPage: "organization-info", expectedTitle: "Сведения об образовательной организации — ОбрПортал" },
  { pathname: "/organization", expectedPage: "organization", expectedTitle: "Кабинет организации — ОбрПортал" },
  { pathname: "/ministry", expectedPage: "ministry", expectedTitle: "Кабинет ведомства — ОбрПортал" },
  { pathname: "/verify-document", expectedPage: "verify-document", expectedTitle: "Проверка документа — ОбрПортал" },
  { pathname: "/verify/__missing_routes_meta_code__", expectedPage: "verify-document", expectedTitle: "Проверка документа — ОбрПортал" },
  { pathname: "/contacts", expectedPage: "contacts", expectedTitle: "Контакты — ОбрПортал" },
  { pathname: "/faq", expectedPage: "faq", expectedTitle: "FAQ — ОбрПортал" },
  { pathname: "/privacy", expectedPage: "privacy", expectedTitle: "Политика обработки персональных данных — ОбрПортал" },
  { pathname: "/offer", expectedPage: "offer", expectedTitle: "Условия использования портала — ОбрПортал" },
  { pathname: "/login", expectedPage: "login", expectedTitle: "Вход — ОбрПортал" },
  { pathname: "/register", expectedPage: "register", expectedTitle: "Регистрация — ОбрПортал" },
  { pathname: "/set-password", expectedPage: "set-password", expectedTitle: "Установка пароля — ОбрПортал" },
  { pathname: "/account", expectedPage: "account", expectedTitle: "Личный кабинет — ОбрПортал" },
  { pathname: "/account/courses/__learner_enrollment__", expectedPage: "account", expectedTitle: "Обучение — ОбрПортал" },
  { pathname: "/account/courses/__learner_enrollment__/lessons/__lesson__", expectedPage: "account", expectedTitle: "Обучение — ОбрПортал" },
  { pathname: "/__missing_routes_meta_public__", expectedPage: "not-found", expectedTitle: "Страница не найдена — ОбрПортал" },
];

export function getPublicRoutesMetaDiagnostics() {
  const routeMapEntries = Object.entries(PUBLIC_ROUTE_MAP);
  const duplicatedPaths = routeMapEntries
    .map(([, path]) => path)
    .filter((path, index, paths) => paths.indexOf(path) !== index);
  const brokenMetaCases = PUBLIC_ROUTE_META_DIAGNOSTIC_CASES.filter((item) => {
    const page = getPublicPageFromPathname(item.pathname);
    const meta = buildPublicMeta(item.pathname);

    return page !== item.expectedPage || meta.title !== item.expectedTitle || !meta.description;
  });

  return {
    routeMapTotal: routeMapEntries.length,
    metaCasesTotal: PUBLIC_ROUTE_META_DIAGNOSTIC_CASES.length,
    duplicatedPaths: [...new Set(duplicatedPaths)],
    brokenMetaCases,
    ok: duplicatedPaths.length === 0 && brokenMetaCases.length === 0,
  };
}


// Smoke guard for legacy public route checks:
// if (pathname === "/catalog") return "catalog";
// if (pathname === "/catalog")
