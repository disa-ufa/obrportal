const COMPETITION_STATES = new Set(["draft", "registration", "review", "final", "closed", "archived"]);
const APPLICATION_STATES = new Set(["draft", "submitted", "under_review", "correction_requested", "admitted", "rejected", "withdrawn"]);
const ROLES = new Set(["competition_participant", "competition_expert", "competition_committee"]);
const MEMBERSHIP_STATES = new Set(["pending", "approved", "rejected", "revoked"]);
const ENTRY_STATES = new Set(["sign_in_required", "account_inactive", "email_verification_required", "existing_application_read_only", "data_inconsistent", "ownership_unverified", "competition_unconfigured", "admission_not_verified", "registration_closed", "eligible_read_only"]);
const SCOPE_STATES = new Set(["invalid_evidence", "not_authenticated", "email_verification_required", "competition_scope_missing", "no_competition_role", "membership_unverified", "role_scope_mismatch", "roles_confirmed_read_only"]);
const WRITE_FLAGS = ["can_start_application", "can_update_draft", "can_upload_materials", "can_submit_application"];
export const COMPETITION_ENTRY_PATH = "/api/v1/competitions/distant-teacher/entry-status";

export class EntryStatusFormatError extends Error {
  constructor() { super("Invalid competition entry response"); this.name = "EntryStatusFormatError"; }
}
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const date = value => typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));

export function readCompetitionEntry(value) {
  const fail = () => { throw new EntryStatusFormatError(); };
  if (!object(value) || typeof value.competition_exists !== "boolean" ||
      typeof value.admission_verified !== "boolean" || !date(value.evaluated_at) ||
      !Array.isArray(value.memberships) || !object(value.ui)) fail();
  if (value.competition_status !== null && !COMPETITION_STATES.has(value.competition_status)) fail();
  if (value.application_status !== null && !APPLICATION_STATES.has(value.application_status)) fail();
  if (value.role_scope_state !== null && !SCOPE_STATES.has(value.role_scope_state)) fail();
  for (const key of ["applications_open_at", "applications_close_at"]) {
    if (value[key] !== null && !date(value[key])) fail();
  }
  if (value.timezone !== null) {
    if (typeof value.timezone !== "string" || !value.timezone || value.timezone.length > 64) fail();
    try { new Intl.DateTimeFormat("ru-RU", { timeZone: value.timezone }); } catch { fail(); }
  }
  const seen = new Set();
  const memberships = value.memberships.map(row => {
    if (!object(row) || !ROLES.has(row.role_code) || !MEMBERSHIP_STATES.has(row.state) || seen.has(row.role_code)) fail();
    seen.add(row.role_code);
    return { role_code: row.role_code, state: row.state };
  });
  const ui = value.ui;
  if (!ENTRY_STATES.has(ui.state) || typeof ui.reason !== "string" || !ui.reason || ui.reason.length > 128 ||
      typeof ui.registration_open !== "boolean" || typeof ui.can_view_own_application !== "boolean" ||
      WRITE_FLAGS.some(key => ui[key] !== false)) fail();
  const approved = memberships.some(row => row.role_code === "competition_participant" && row.state === "approved");
  if (value.admission_verified && (!approved || value.role_scope_state !== "roles_confirmed_read_only")) fail();
  if (ui.can_view_own_application && (!value.admission_verified || value.application_status === null)) fail();
  if (value.admission_verified && !["eligible_read_only", "registration_closed", "existing_application_read_only"].includes(ui.state)) fail();
  if (ui.state === "eligible_read_only" && (!value.admission_verified || !ui.registration_open)) fail();
  if (ui.state === "existing_application_read_only" && !ui.can_view_own_application) fail();
  if (ui.state === "registration_closed" && ui.registration_open) fail();
  if (ui.registration_open && (!["registration", "review"].includes(value.competition_status) ||
      !date(value.applications_open_at) || !date(value.applications_close_at) ||
      !(Date.parse(value.applications_open_at) <= Date.parse(value.evaluated_at) &&
        Date.parse(value.evaluated_at) < Date.parse(value.applications_close_at)))) fail();
  if (!value.competition_exists) {
    if (value.competition_status !== null || value.timezone !== null ||
        value.applications_open_at !== null || value.applications_close_at !== null ||
        memberships.length || value.admission_verified || value.application_status !== null ||
        value.role_scope_state !== null || ui.registration_open || ui.can_view_own_application) fail();
  } else if (value.competition_status === null || value.timezone === null) fail();
  // Keep only this endpoint's fields. Extra fields (including possible PII) are
  // never reflected, logged or persisted by the status UI.
  return {
    competition_exists: value.competition_exists, competition_status: value.competition_status,
    timezone: value.timezone, applications_open_at: value.applications_open_at,
    applications_close_at: value.applications_close_at, evaluated_at: value.evaluated_at,
    memberships, admission_verified: value.admission_verified,
    role_scope_state: value.role_scope_state, application_status: value.application_status,
    ui: { state: ui.state, reason: ui.reason, registration_open: ui.registration_open,
      can_view_own_application: ui.can_view_own_application,
      ...Object.fromEntries(WRITE_FLAGS.map(key => [key, false])) },
  };
}

export function createCompetitionEntryApi(request) {
  if (typeof request !== "function") throw new TypeError("Authenticated request is required");
  return Object.freeze({
    async getStatus({ signal } = {}) {
      return readCompetitionEntry(await request(COMPETITION_ENTRY_PATH, { method: "GET", cache: "no-store", signal }));
    },
  });
}

export function competitionEntryError(error) {
  if (error?.status === 401) return { code: "unauthorized", message: "Сеанс завершён. Войдите в ОбрПортал повторно." };
  if (error?.status === 403) return { code: "forbidden", message: "Сервер запретил просмотр статуса. Допуск к конкурсу не определён." };
  if (error?.status === 404) return { code: "not_found", message: "Сервис статуса участия не найден. Состояние конкурса пока неизвестно." };
  if (error?.status >= 500) return { code: "server", message: "Сервер временно недоступен. Не удалось проверить участие." };
  if (error instanceof EntryStatusFormatError || error instanceof SyntaxError) return { code: "format", message: "Не удалось проверить ответ сервера. Статус участия неизвестен." };
  return { code: "network", message: "Не удалось связаться с сервером. Проверьте соединение и повторите загрузку." };
}

export function createCompetitionEntryController(api, onChange, isCurrent = () => true) {
  let active = true, loading = false, generation = 0, controller;
  return {
    async load() {
      if (!active || loading || !isCurrent()) return false;
      const ticket = ++generation;
      loading = true;
      controller = new AbortController();
      const current = () => active && ticket === generation && isCurrent();
      onChange({ phase: "loading", data: null, error: null });
      try {
        const data = await api.getStatus({ signal: controller.signal });
        if (!current()) return false;
        onChange({ phase: "ready", data, error: null });
        return true;
      } catch (error) {
        if (!current()) return false;
        onChange({ phase: "error", data: null, error: competitionEntryError(error) });
        return false;
      } finally { if (ticket === generation) loading = false; }
    },
    dispose() { active = false; loading = false; generation += 1; controller?.abort(); },
  };
}
