import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { createCompetitionDraftApi } from "../src/api/competitionDraft.mjs";
import {
  readCompetitionDraft,
  makeCompetitionSavePayload,
  competitionDraftErrorMessage,
} from "../src/api/competitionDraftUi.mjs";

const formSource = readFileSync(
  new URL("../src/pages/DistantTeacherParticipantForm.jsx", import.meta.url),
  "utf8"
);

const moduleSource = readFileSync(
  new URL("../src/pages/DistantTeacherModule.jsx", import.meta.url),
  "utf8"
);

test("C3.3C: empty server response produces blank draft", () => {
  const result = readCompetitionDraft(null);
  assert.equal(result.version, null);
  assert.equal(result.status, "draft");
  assert.equal(result.draft.position, "");
});

test("C3.3C: existing fields are loaded", () => {
  const result = readCompetitionDraft({
    version: 2,
    status: "draft",
    position: "Учитель",
    organization_name: "Школа",
    municipality: "Уфа",
  });
  assert.equal(result.draft.organization_name, "Школа");
  assert.equal(result.version, 2);
});

test("C3.3C: missing fields become empty strings", () => {
  const result = readCompetitionDraft({
    version: 1,
    status: "draft",
  });
  assert.equal(result.draft.municipality, "");
});

test("C3.3C: submitted status remains locked", () => {
  const result = readCompetitionDraft({
    version: 3,
    status: "submitted",
  });
  assert.equal(result.status, "submitted");
});

test("C3.3C: invalid response is rejected", () => {
  assert.throws(() => readCompetitionDraft({ version: 0 }));
  assert.throws(() => readCompetitionDraft([]));
});

test("C3.3C: new application omits expected_version", () => {
  const payload = makeCompetitionSavePayload(
    { position: "Учитель" },
    null
  );
  assert.deepEqual(payload, { position: "Учитель" });
});

test("C3.3C: existing application includes version", () => {
  const payload = makeCompetitionSavePayload(
    { position: "Методист" },
    2
  );
  assert.equal(payload.expected_version, 2);
});

test("C3.3C: another user's ID cannot be submitted", () => {
  assert.throws(() =>
    makeCompetitionSavePayload({ user_id: "another" }, null)
  );
});

test("C3.3C: server validation rules still apply", () => {
  assert.throws(() =>
    makeCompetitionSavePayload(
      { position: "x".repeat(256) },
      null
    )
  );
});

test("C3.3C: unauthorized error has safe message", () => {
  assert.match(
    competitionDraftErrorMessage({ status: 401 }),
    /Войдите/
  );
});

test("C3.3C: conflict has safe message", () => {
  assert.match(
    competitionDraftErrorMessage({ status: 409 }),
    /Конфликт/
  );
});

test("C3.3C: validation error has safe message", () => {
  assert.match(
    competitionDraftErrorMessage({ status: 422 }),
    /Проверьте/
  );
});

test("C3.3C: mocked GET and PUT round-trip", async () => {
  let stored = null;

  const api = createCompetitionDraftApi((path, options) => {
    if (!options) return Promise.resolve(stored);

    const payload = JSON.parse(options.body);
    stored = {
      id: "draft-1",
      version: (stored?.version ?? 0) + 1,
      status: "draft",
      ...payload,
    };

    return Promise.resolve(stored);
  });

  assert.equal(await api.getMine(), null);

  const first = await api.saveDraft(
    makeCompetitionSavePayload({
      position: "Учитель",
      organization_name: "Школа",
      municipality: "Уфа",
    }, null)
  );

  assert.equal(first.version, 1);
  assert.equal((await api.getMine()).position, "Учитель");

  const second = await api.saveDraft(
    makeCompetitionSavePayload({
      position: "Методист",
      organization_name: "Школа",
      municipality: "Уфа",
    }, first.version)
  );

  assert.equal(second.version, 2);
  assert.equal(second.organization_name, "Школа");
});

test("C3.3C: mocked conflict reaches client", async () => {
  const api = createCompetitionDraftApi(() =>
    Promise.reject(
      Object.assign(new Error("conflict"), { status: 409 })
    )
  );
  await assert.rejects(api.saveDraft({}), { status: 409 });
});

test("C3.3C: form accepts an optional API adapter", () => {
  assert.match(formSource, /draftApi = null/);
  assert.match(formSource, /draftApi\.getMine\(\)/);
  assert.match(formSource, /draftApi\.saveDraft\(/);
});

test("C3.3C: production participant API stays behind closed release gate", () => {
  const gate = readFileSync(new URL("../src/api/competitionActivation.mjs", import.meta.url), "utf8");
  const client = readFileSync(new URL("../src/api/client.js", import.meta.url), "utf8");
  assert.match(gate, /export const COMPETITION_CABINET_ENABLED = false/);
  assert.match(moduleSource, /if \(pilotSession\)/);
  assert.match(moduleSource, /if \(COMPETITION_CABINET_ENABLED\) \{[\s\S]*?<DistantTeacherParticipantForm[^>]+draftApi=\{competitionDraftApi\}/);
  assert.match(client, /if \(!COMPETITION_CABINET_ENABLED\)[\s\S]*?Promise.reject/);
  assert.doesNotMatch(moduleSource, /fetch\s*\(/);
});

test("C3.3C: preview saving remains disabled", () => {
  assert.match(
    formSource,
    /Сохранить черновик — пока недоступно/
  );
  assert.match(formSource, /aria-disabled="true"/);
  assert.doesNotMatch(formSource, /\bfetch\s*\(/);
});
