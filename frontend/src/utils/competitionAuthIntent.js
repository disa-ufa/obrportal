// AUTH-1: contest source is a navigation hint, never an authorization grant.
import { userHasRole } from "./adminState";

export const COMPETITION_AUTH_SOURCE = "distant-teacher";
export const COMPETITION_PARTICIPANT_PATH = "/distant-teacher/participant";
const COMPETITION_EXPERT_PATH = "/distant-teacher/expert";
const STORAGE_KEY = "obrportal_competition_signup_intent_v1";
const INTENT_LIFETIME_MS = 24 * 60 * 60 * 1000;
const AUTH_PAGES = new Set(["login", "register", "forgot-password"]);

export function isCompetitionAuthIntent(search = "") {
  const params = new URLSearchParams(search);
  const sources = params.getAll("source");
  const paths = params.getAll("returnTo");
  return sources.length === 1 && sources[0] === COMPETITION_AUTH_SOURCE &&
    paths.length === 1 && paths[0] === COMPETITION_PARTICIPANT_PATH;
}

export function competitionAuthQuery() {
  return `?source=${COMPETITION_AUTH_SOURCE}&returnTo=${encodeURIComponent(COMPETITION_PARTICIPANT_PATH)}`;
}

export function authPathWithContext(page, search = "") {
  if (!AUTH_PAGES.has(page)) throw new Error("Unsupported auth page");
  return `/${page}${isCompetitionAuthIntent(search) ? competitionAuthQuery() : ""}`;
}

// Navigation only: the workspace still verifies the contest-scoped membership.
export function competitionCabinetAfterLogin(user) {
  if (userHasRole(user, "competition_committee")) return "/distant-teacher/committee";
  if (userHasRole(user, "competition_expert")) return COMPETITION_EXPERT_PATH;
  if (userHasRole(user, "competition_participant")) return COMPETITION_PARTICIPANT_PATH;
  if (userHasRole(user, "admin")) return "/distant-teacher";
  // Pending participant/expert registrations have no approved role yet.
  return COMPETITION_PARTICIPANT_PATH;
}

export function contestDestinationAfterLogin(user, search = "") {
  if (!isCompetitionAuthIntent(search)) return null;
  // Existing privileged accounts retain their standard destinations.
  if (userHasRole(user, "admin")) return null;
  if (userHasRole(user, "competition_expert")) return COMPETITION_EXPERT_PATH;
  if (userHasRole(user, "org_rep") || userHasRole(user, "ministry_admin")) return null;
  return COMPETITION_PARTICIPANT_PATH;
}

// This marker contains only a fixed page intent, never an identity, token or role.
// It helps same-browser password setup return to the competition; it is not
// guaranteed across devices or mail clients.
export function rememberCompetitionSignupIntent(search, storage = globalThis.sessionStorage) {
  if (!isCompetitionAuthIntent(search)) return;
  try {
    storage.setItem(STORAGE_KEY, JSON.stringify({
      source: COMPETITION_AUTH_SOURCE,
      expiresAt: Date.now() + INTENT_LIFETIME_MS,
    }));
  } catch { /* Browsers may block storage. */ }
}

export function pendingCompetitionSignupQuery(storage = globalThis.sessionStorage) {
  try {
    const value = JSON.parse(storage.getItem(STORAGE_KEY) || "null");
    if (value?.source === COMPETITION_AUTH_SOURCE &&
        Number.isFinite(value.expiresAt) && value.expiresAt > Date.now()) {
      return competitionAuthQuery();
    }
  } catch { /* Invalid or unavailable storage means no pending intent. */ }
  return "";
}

export function clearCompetitionSignupIntent(storage = globalThis.sessionStorage) {
  try { storage.removeItem(STORAGE_KEY); } catch { /* ignore */ }
}
