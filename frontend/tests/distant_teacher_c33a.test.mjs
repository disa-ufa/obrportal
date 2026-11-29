import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
// Structural checks use built-in Node.js modules only.

const testsDir = dirname(fileURLToPath(import.meta.url));
const pages = resolve(testsDir, "../src/pages");

const moduleSource = readFileSync(
  resolve(pages, "DistantTeacherModule.jsx"),
  "utf8"
);

const formSource = readFileSync(
  resolve(pages, "DistantTeacherParticipantForm.jsx"),
  "utf8"
);

test("C3.3A: module structure is preserved", () => {
  assert.match(moduleSource, /export function DistantTeacherModule/);
  assert.match(moduleSource, /<Routes>/);
  assert.match(moduleSource, /<\/Routes>/);
});

test("C3.3A: form structure is present", () => {
  assert.match(
    formSource,
    /export function DistantTeacherParticipantForm/
  );
  assert.match(formSource, /<form/);
  assert.match(formSource, /<\/form>/);
});

test("C3.3A: existing participant route preserved", () => {
  assert.match(moduleSource, /path="participant"/);
  assert.match(moduleSource, /ParticipantPage user=\{user\}/);
  assert.match(
    moduleSource,
    /<DistantTeacherParticipantForm key=\{user.id\} user=\{user\} draftApi=\{competitionDraftApi\} \/>/
  );
});

test("C3.3A: login gate preserved", () => {
  assert.match(moduleSource, /if \(!user\)/);
  assert.match(moduleSource, /to="\/login\?source=distant-teacher&returnTo=%2Fdistant-teacher%2Fparticipant"/);
  assert.ok(moduleSource.indexOf("if (!user)") < moduleSource.indexOf("if (COMPETITION_CABINET_ENABLED)"));
});

test("C3.3A: profile fields read-only", () => {
  assert.match(formSource, /user\?\.full_name/);
  assert.match(formSource, /user\?\.email/);
  assert.match(formSource, /value=\{profileName\}/);
  assert.match(formSource, /value=\{profileEmail\}/);
  assert.equal((formSource.match(/\breadOnly\b/g) || []).length, 2);
});

test("C3.3A: all application fields included", () => {
  for (const field of [
    "position",
    "organization_name",
    "municipality",
  ]) {
    assert.ok(formSource.includes(`name: "${field}"`));
  }
});

test("C3.3A: inputs are controlled", () => {
  assert.match(formSource, /useState/);
  assert.match(formSource, /value=\{draft\[field\.name\]\}/);
  assert.match(formSource, /updateField\(field\.name/);
});

test("C3.3A: persistence remains disabled", () => {
  assert.match(formSource, /Сохранить черновик — пока недоступно/);
  assert.match(formSource, /aria-disabled="true"/);
  assert.doesNotMatch(
    formSource,
    /\b(fetch|axios|localStorage|sessionStorage|indexedDB)\b/
  );
});

test("C3.3A: no false saving confirmation", () => {
  assert.match(formSource, /не сохраняются/);
  assert.doesNotMatch(formSource, /Черновик успешно сохранен/);
});

test("C3.3A: expert and committee routes preserved", () => {
  assert.match(moduleSource, /path="expert"/);
  assert.match(moduleSource, /path="committee"/);
  assert.match(moduleSource, /userHasRole/);
});
