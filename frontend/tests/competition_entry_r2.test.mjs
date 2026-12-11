import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";
import { COMPETITION_ENTRY_PATH, EntryStatusFormatError, readCompetitionEntry,
  createCompetitionEntryApi, competitionEntryError, createCompetitionEntryController } from "../src/api/competitionEntry.mjs";
import { entryFixture } from "./competition_entry_r2.fixtures.mjs";

for (const mode of ["none", "pending", "approved", "rejected", "revoked", "unconfirmed", "existing", "closed", "unconfigured"]) {
  test(`entry contract: ${mode}`, () => {
    const data = entryFixture(mode);
    assert.deepEqual(readCompetitionEntry(data), data);
    assert.equal(data.ui.can_submit_application, false);
  });
}

test("GET-only adapter is lazy, forwards cancellation and disables caching", async () => {
  const calls = [], controller = new AbortController();
  const api = createCompetitionEntryApi(async (...args) => { calls.push(args); return entryFixture(); });
  assert.deepEqual(Object.keys(api), ["getStatus"]); assert.equal(calls.length, 0);
  await api.getStatus({ signal: controller.signal, method: "POST", body: "ignored" });
  assert.deepEqual(calls, [[COMPETITION_ENTRY_PATH, { method: "GET", cache: "no-store", signal: controller.signal }]]);
});

const invalid = [
  ["null", () => null], ["array", () => []], ["missing UI", d => { delete d.ui; return d; }],
  ["unknown contest", d => ({ ...d, competition_status: "future" })],
  ["unknown app", d => ({ ...d, application_status: "future" })],
  ["unknown scope", d => ({ ...d, role_scope_state: "future" })],
  ["unknown UI", d => ({ ...d, ui: { ...d.ui, state: "future" } })],
  ["unknown membership", d => ({ ...d, memberships: [{ role_code: "competition_participant", state: "future" }] })],
  ["global admin as member", d => ({ ...d, memberships: [{ role_code: "admin", state: "approved" }] })],
  ["truthy admission", d => ({ ...d, admission_verified: "true" })],
  ["unproven admission", d => ({ ...d, admission_verified: true })],
  ["contradictory verified UI", () => { const d = entryFixture("approved"); d.ui.state = "admission_not_verified"; return d; }],
  ["eligible with closed period", () => { const d = entryFixture("approved"); d.ui.registration_open = false; return d; }],
  ["existing view without access", () => { const d = entryFixture("existing"); d.ui.can_view_own_application = false; return d; }],
  ["duplicate memberships", d => ({ ...d, memberships: [{ role_code: "competition_participant", state: "pending" }, { role_code: "competition_participant", state: "approved" }] })],
  ["timezone", d => ({ ...d, timezone: "invalid/timezone" })],
  ["naive date", d => ({ ...d, applications_open_at: "2026-01-01T00:00:00" })],
  ["inconsistent window", d => ({ ...d, applications_close_at: "2026-11-30T12:00:00Z" })],
  ["write flag true", d => ({ ...d, ui: { ...d.ui, can_update_draft: true } })],
  ["missing write flag", d => { delete d.ui.can_submit_application; return d; }],
  ["inconsistent own access", d => ({ ...d, ui: { ...d.ui, can_view_own_application: true } })],
  ["unconfigured with status", d => ({ ...d, competition_exists: false })],
];
for (const [name, mutate] of invalid) test(`invalid contract fails closed: ${name}`, () => {
  assert.throws(() => readCompetitionEntry(mutate(entryFixture())), EntryStatusFormatError);
});

test("unexpected personal fields are not kept", () => {
  const data = entryFixture("approved"); data.email = "synthetic@example.invalid";
  data.memberships[0].user_id = "other"; data.ui.token = "synthetic";
  const result = readCompetitionEntry(data);
  assert.equal(result.email, undefined); assert.equal(result.memberships[0].user_id, undefined); assert.equal(result.ui.token, undefined);
});

for (const [error, code] of [[{ status: 401 }, "unauthorized"], [{ status: 403 }, "forbidden"],
  [{ status: 404 }, "not_found"], [{ status: 503 }, "server"], [new SyntaxError(), "format"],
  [new EntryStatusFormatError(), "format"], [new TypeError("fetch failed"), "network"]]) {
  test(`request error is not membership state: ${code}`, () => {
    const message = competitionEntryError(error);
    assert.equal(message.code, code); assert.doesNotMatch(message.message, /Членство участника отсутствует/);
  });
}

const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
test("controller loading, duplicate clicks, error and safe retry", async () => {
  const events = [], wait = deferred(); let calls = 0;
  const api = { getStatus: async () => { if (++calls === 1) { await wait.promise; throw { status: 503 }; } return entryFixture("approved"); } };
  const c = createCompetitionEntryController(api, state => events.push(state));
  const first = c.load(); assert.equal(await c.load(), false); assert.equal(calls, 1);
  assert.deepEqual(events.map(s => s.phase), ["loading"]);
  wait.resolve(); assert.equal(await first, false); assert.equal(events.at(-1).phase, "error"); assert.equal(events.at(-1).data, null);
  assert.equal(await c.load(), true); assert.equal(events.at(-1).data.admission_verified, true); c.dispose();
});

test("dispose aborts and late responses cannot update an unmounted user", async () => {
  const wait = deferred(), events = []; let signal;
  const c = createCompetitionEntryController({ getStatus: options => { signal = options.signal; return wait.promise; } }, s => events.push(s));
  const request = c.load(); c.dispose(); assert.equal(signal.aborted, true);
  wait.resolve(entryFixture("approved")); assert.equal(await request, false);
  assert.deepEqual(events.map(s => s.phase), ["loading"]); assert.equal(await c.load(), false);
});

test("session fence rejects stale response even if cancellation is ignored", async () => {
  const wait = deferred(), events = []; let current = true;
  const c = createCompetitionEntryController({ getStatus: () => wait.promise }, s => events.push(s), () => current);
  const request = c.load(); current = false; wait.resolve(entryFixture("approved"));
  assert.equal(await request, false); assert.deepEqual(events.map(s => s.phase), ["loading"]); c.dispose();
});

test("shared auth GET transport refuses guest and attaches existing Bearer", async () => {
  const server = await createServer({ root: fileURLToPath(new URL("../", import.meta.url)),
    server: { middlewareMode: true, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] } });
  const original = { fetch: globalThis.fetch, sessionStorage: globalThis.sessionStorage, localStorage: globalThis.localStorage };
  let token = null; const calls = [];
  globalThis.sessionStorage = { getItem: () => token };
  globalThis.localStorage = { getItem: () => null };
  globalThis.fetch = async (path, options) => { calls.push({ path, options }); return new Response(JSON.stringify(entryFixture()), { status: 200 }); };
  try {
    const client = await server.ssrLoadModule("/src/api/client.js");
    await assert.rejects(client.competitionEntryApi.getStatus(), { status: 401 }); assert.equal(calls.length, 0);
    token = "synthetic-token"; await client.competitionEntryApi.getStatus();
    assert.equal(calls.length, 1); assert.equal(calls[0].options.method, "GET");
    assert.equal(calls[0].options.headers.Authorization, "Bearer synthetic-token");
    await assert.rejects(client.competitionDraftApi.getMine(), { status: 503 }); assert.equal(calls.length, 1);
  } finally {
    for (const [key, value] of Object.entries(original)) { if (value === undefined) delete globalThis[key]; else globalThis[key] = value; }
    await server.close();
  }
});

test("R2 never changes draft activation or adds persistence and write UI", () => {
  const read = name => readFileSync(new URL("../src/"+name, import.meta.url), "utf8");
  assert.match(read("api/competitionActivation.mjs"), /COMPETITION_CABINET_ENABLED = false/);
  const source = read("pages/DistantTeacherEntryStatus.jsx") + read("api/competitionEntry.mjs");
  assert.doesNotMatch(source, /localStorage|sessionStorage|method:\s*["'](?:POST|PUT|PATCH|DELETE)/);
  assert.doesNotMatch(source, /type=["']file|acceptConsent|saveDraft\s*\(/);
});
