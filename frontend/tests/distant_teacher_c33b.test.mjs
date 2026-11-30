import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  COMPETITION_DRAFT_PATH,
  createCompetitionDraftApi,
  prepareCompetitionDraftPayload,
} from "../src/api/competitionDraft.mjs";

test("C3.3B: endpoint matches backend", () => {
  assert.equal(
    COMPETITION_DRAFT_PATH,
    "/api/v1/competitions/distant-teacher/my-application"
  );
});

test("C3.3B: factory does not send requests", () => {
  let calls = 0;
  createCompetitionDraftApi(() => { calls += 1; });
  assert.equal(calls, 0);
});

test("C3.3B: GET uses own application endpoint", async () => {
  const calls = [];
  const api = createCompetitionDraftApi((path, options) => {
    calls.push({ path, options });
    return Promise.resolve(null);
  });

  assert.equal(await api.getMine(), null);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, COMPETITION_DRAFT_PATH);
  assert.equal(calls[0].options, undefined);
});

test("C3.3B: save uses PUT and version", async () => {
  const calls = [];
  const api = createCompetitionDraftApi((path, options) => {
    calls.push({ path, options });
    return Promise.resolve({ id: "draft-1", version: 3 });
  });

  const result = await api.saveDraft({
    expected_version: 2,
    position: "Учитель",
    municipality: "Уфа",
  });

  assert.equal(result.version, 3);
  assert.equal(calls[0].path, COMPETITION_DRAFT_PATH + "/draft");
  assert.equal(calls[0].options.method, "PUT");
  assert.deepEqual(JSON.parse(calls[0].options.body), {
    expected_version: 2,
    position: "Учитель",
    municipality: "Уфа",
  });
});

test("C3.3B: omitted fields stay omitted", () => {
  assert.deepEqual(
    prepareCompetitionDraftPayload({ position: "Методист" }),
    { position: "Методист" }
  );
});

test("C3.3B: explicit null is preserved", () => {
  assert.deepEqual(
    prepareCompetitionDraftPayload({
      expected_version: 2,
      municipality: null,
    }),
    { expected_version: 2, municipality: null }
  );
});

test("C3.3B: new draft can omit version", () => {
  assert.deepEqual(prepareCompetitionDraftPayload({}), {});
  assert.deepEqual(
    prepareCompetitionDraftPayload({ expected_version: null }),
    { expected_version: null }
  );
});

test("C3.3B: cannot inject another user_id", () => {
  assert.throws(
    () => prepareCompetitionDraftPayload({ user_id: "user-2" }),
    /Unexpected draft field/
  );
});

test("C3.3B: unexpected fields are rejected", () => {
  assert.throws(
    () => prepareCompetitionDraftPayload({ status: "admitted" }),
    /Unexpected draft field/
  );
});

test("C3.3B: invalid versions are rejected", () => {
  for (const version of [0, -1, 1.5, "2", true]) {
    assert.throws(
      () => prepareCompetitionDraftPayload({
        expected_version: version,
      }),
      /Invalid expected_version/
    );
  }
});

test("C3.3B: field length is checked", () => {
  assert.throws(
    () => prepareCompetitionDraftPayload({
      position: "x".repeat(256),
    }),
    /Invalid draft field/
  );
});

test("C3.3B: invalid input types are rejected", () => {
  assert.throws(
    () => prepareCompetitionDraftPayload(null),
    /Draft payload must be an object/
  );
  assert.throws(
    () => prepareCompetitionDraftPayload({
      municipality: 123,
    }),
    /Invalid draft field/
  );
});

test("C3.3B: input object is not mutated", () => {
  const original = Object.freeze({
    position: "Учитель",
    organization_name: "Школа",
  });

  prepareCompetitionDraftPayload(original);

  assert.deepEqual(original, {
    position: "Учитель",
    organization_name: "Школа",
  });
});

test("C3.3B: server errors are propagated", async () => {
  const api = createCompetitionDraftApi(() =>
    Promise.reject(new Error("HTTP 409"))
  );

  await assert.rejects(api.getMine(), /HTTP 409/);
});

test("C3.3B: module has no direct network or storage access", () => {
  const source = readFileSync(
    new URL("../src/api/competitionDraft.mjs", import.meta.url),
    "utf8"
  );

  assert.doesNotMatch(source, /\bfetch\s*\(/);
  assert.doesNotMatch(source, /\blocalStorage\b/);
  assert.doesNotMatch(source, /\bsessionStorage\b/);
});
