import { intakeServerNow, intakeWindowOpen } from './competitionIntake.mjs';
export const HERO_TEXT = {
  unavailable: "\u0421\u0432\u0435\u0434\u0435\u043d\u0438\u044f \u043e \u043a\u043e\u043d\u043a\u0443\u0440\u0441\u0435 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u044b",
  loading: "\u0423\u0442\u043e\u0447\u043d\u044f\u0435\u043c \u0441\u0442\u0430\u0442\u0443\u0441 \u043a\u043e\u043d\u043a\u0443\u0440\u0441\u0430\u2026",
  unconfigured: "\u041a\u043e\u043d\u043a\u0443\u0440\u0441 \u043f\u043e\u043a\u0430 \u043d\u0435 \u043d\u0430\u0441\u0442\u0440\u043e\u0435\u043d",
  draft: "\u041f\u043e\u0434\u0433\u043e\u0442\u043e\u0432\u043a\u0430 \u043a\u043e\u043d\u043a\u0443\u0440\u0441\u0430",
  review: "\u0420\u0430\u0441\u0441\u043c\u043e\u0442\u0440\u0435\u043d\u0438\u0435 \u043a\u043e\u043d\u043a\u0443\u0440\u0441\u043d\u044b\u0445 \u0440\u0430\u0431\u043e\u0442",
  final: "\u0424\u0438\u043d\u0430\u043b\u044c\u043d\u044b\u0439 \u044d\u0442\u0430\u043f",
  closed: "\u041a\u043e\u043d\u043a\u0443\u0440\u0441 \u0437\u0430\u0432\u0435\u0440\u0448\u0451\u043d",
  archived: "\u041a\u043e\u043d\u043a\u0443\u0440\u0441 \u0432 \u0430\u0440\u0445\u0438\u0432\u0435",
  missing: "\u0421\u0440\u043e\u043a\u0438 \u0440\u0435\u0433\u0438\u0441\u0442\u0440\u0430\u0446\u0438\u0438 \u043d\u0435 \u0443\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u044b",
  before: "\u041f\u0440\u0438\u0451\u043c \u0437\u0430\u044f\u0432\u043e\u043a \u0435\u0449\u0451 \u043d\u0435 \u043d\u0430\u0447\u0430\u043b\u0441\u044f",
  after: "\u041f\u0440\u0438\u0451\u043c \u0437\u0430\u044f\u0432\u043e\u043a \u0437\u0430\u0432\u0435\u0440\u0448\u0451\u043d",
  open: "\u041f\u0440\u0438\u0451\u043c \u0437\u0430\u044f\u0432\u043e\u043a \u043e\u0442\u043a\u0440\u044b\u0442",
  tz: "\u0415\u043a\u0430\u0442\u0435\u0440\u0438\u043d\u0431\u0443\u0440\u0433",
  period: "\u0421\u0440\u043e\u043a \u043f\u043e\u0434\u0430\u0447\u0438 \u043a\u043e\u043d\u043a\u0443\u0440\u0441\u043d\u044b\u0445 \u0437\u0430\u044f\u0432\u043e\u043a",
  tzLabel: "\u0427\u0430\u0441\u043e\u0432\u043e\u0439 \u043f\u043e\u044f\u0441:",
  participate: "\u041f\u0440\u0438\u043d\u044f\u0442\u044c \u0443\u0447\u0430\u0441\u0442\u0438\u0435",
  login: "\u0412\u043e\u0439\u0442\u0438 \u0432 \u043b\u0438\u0447\u043d\u044b\u0439 \u043a\u0430\u0431\u0438\u043d\u0435\u0442",
  disabled: "\u041f\u0440\u0438\u0451\u043c \u0437\u0430\u044f\u0432\u043e\u043a \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u0435\u043d",
  demo: "\u0414\u0435\u043c\u043e\u043d\u0441\u0442\u0440\u0430\u0446\u0438\u043e\u043d\u043d\u044b\u0439 \u0440\u0435\u0436\u0438\u043c \u00b7 \u043d\u0435 \u043e\u0444\u0438\u0446\u0438\u0430\u043b\u044c\u043d\u044b\u0439 \u043f\u0440\u0438\u0451\u043c \u0437\u0430\u044f\u0432\u043e\u043a",
  note: "\u0421\u0442\u0430\u0442\u0443\u0441 \u0443\u0447\u0430\u0441\u0442\u0438\u044f \u0438 \u0434\u043e\u0441\u0442\u0443\u043f\u043d\u044b\u0435 \u0434\u0435\u0439\u0441\u0442\u0432\u0438\u044f \u043c\u043e\u0436\u043d\u043e \u043f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0432 \u043a\u043e\u043d\u043a\u0443\u0440\u0441\u043d\u043e\u043c \u043a\u0430\u0431\u0438\u043d\u0435\u0442\u0435."
};

const T = HERO_TEXT;

export function unavailableHero() {
  return {
    status: T.unavailable,
    tone: "neutral",
    open: false,
    synthetic: false,
    period: null,
    timezone: null,
  };
}

export const LOADING_HERO = {
  ...unavailableHero(),
  status: T.loading,
};

const STAGES = [
  "draft", "registration", "review",
  "final", "closed", "archived"
];

function midnight(date, timezone) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);

  const get = type =>
    parts.find(p => p.type === type)?.value;

  return get("hour") === "00"
    && get("minute") === "00"
    && get("second") === "00"
    && date.getUTCMilliseconds() === 0;
}

export function competitionHero(data, now) {
  const result = unavailableHero();

  if (data?.configured === false) {
    return {
      ...result,
      status: T.unconfigured,
      synthetic: data.synthetic === true,
    };
  }

  const cfg = data?.configuration;

  if (data?.configured !== true
      || typeof data.synthetic !== "boolean"
      || !Number.isFinite(now)
      || cfg?.slug !== "distant-teacher"
      || !STAGES.includes(cfg.status)
      || typeof cfg.timezone !== "string") {
    return result;
  }

  result.synthetic = data.synthetic;
  result.timezone = cfg.timezone === "Asia/Yekaterinburg"
    ? T.tz : cfg.timezone;

  result.status = cfg.status === "registration"
    ? T.missing : T[cfg.status];

  const start = typeof cfg.applications_open_at === "string"
    ? Date.parse(cfg.applications_open_at) : NaN;

  const end = typeof cfg.applications_close_at === "string"
    ? Date.parse(cfg.applications_close_at) : NaN;

  if (!Number.isFinite(start)
      || !Number.isFinite(end)
      || start >= end) {
    return result;
  }

  try {
    const first = new Date(start);
    const last = new Date(end);

    const dates = new Intl.DateTimeFormat("ru-RU", {
      dateStyle: "long",
      timeZone: cfg.timezone,
    });

    if (midnight(first, cfg.timezone)
        && midnight(last, cfg.timezone)) {
      const inclusiveLast = new Date(end - 1);

      result.period = dates.formatRange
        ? dates.formatRange(first, inclusiveLast)
        : `${dates.format(first)} \u2014 ${dates.format(inclusiveLast)}`;
    } else {
      const dt = new Intl.DateTimeFormat("ru-RU", {
        dateStyle: "long",
        timeStyle: "short",
        timeZone: cfg.timezone,
      });

      result.period =
        `${dt.format(first)} \u2014 ${dt.format(last)}`;
    }
  } catch {
    return {
      ...unavailableHero(),
      synthetic: data.synthetic,
    };
  }

  if (["registration", "review"].includes(cfg.status)) {
    const clock = intakeServerNow(cfg, now);
    result.open = intakeWindowOpen(cfg, now);
    result.status = !Number.isFinite(clock) || cfg.applications_enabled !== true
      ? T.disabled : clock < start ? T.before : clock >= end ? T.after : T.open;
    result.tone = result.open ? "open" : "neutral";
  }

  return result;
}
