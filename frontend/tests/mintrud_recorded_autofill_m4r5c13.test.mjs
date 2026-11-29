import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { deriveRecordedMintrudFields } from "../src/utils/mintrudRecordedStage.js";
import { buildMintrudContextPayload } from "../src/utils/registryPresentation.js";

const protocol = {
  status: "recorded",
  recorded_snapshot_verified: true,
  sync_provenance: { ever_synced: false, applied: false },
  structural_issues: [],
  history_reasons: [],
  conflict_fields: [],
  fields: {
    protocol_number: {
      source: "888", existing: null, verdict: "target_empty"
    },
    knowledge_check_date: {
      source: "2026-11-19", existing: null, verdict: "target_empty"
    },
    knowledge_check_result: {
      source: "satisfactory", existing: null, verdict: "target_empty"
    }
  }
};

test("Recorded protocol prepares all three fields automatically", () => {
  assert.deepEqual(deriveRecordedMintrudFields([protocol], {}), {
    protocol_number: "888",
    knowledge_check_date: "2026-11-19",
    knowledge_check_result: "satisfactory"
  });
});

test("Unsigned draft cannot become recorded source", () => {
  assert.equal(
    deriveRecordedMintrudFields([{ ...protocol, status: "draft" }], {}),
    null
  );
});

test("Unverified snapshot and multiple sources are blocked", () => {
  assert.equal(
    deriveRecordedMintrudFields([
      { ...protocol, recorded_snapshot_verified: false }
    ], {}),
    null
  );
  assert.equal(deriveRecordedMintrudFields([protocol, protocol], {}), null);
});

test("Conflicts, protected history and stale sync block autofill", () => {
  for (const change of [
    { conflict_fields: ["protocol_number"] },
    { history_reasons: ["approval"] },
    { structural_issues: ["mintrud_not_required_decision"] },
    { sync_provenance: { ever_synced: true, applied: false } }
  ]) {
    assert.equal(
      deriveRecordedMintrudFields([{ ...protocol, ...change }], {}),
      null
    );
  }
});

test("Existing matching values do not need to be overwritten", () => {
  assert.deepEqual(
    deriveRecordedMintrudFields([protocol], { protocol_number: "888" }),
    {
      protocol_number: "888",
      knowledge_check_date: "2026-11-19",
      knowledge_check_result: "satisfactory"
    }
  );

  assert.equal(
    deriveRecordedMintrudFields(
      [protocol], { protocol_number: "DIFFERENT" }
    ),
    null
  );
});

test("Official registry payload excludes preliminary fields", () => {
  const payload = buildMintrudContextPayload({
    reporting_scenario: "employer_self_training",
    profession_or_position: "Учитель",
    employer_name: "",
    employer_inn: "",
    protocol_number: "",
    knowledge_check_date: "",
    knowledge_check_result: ""
  }, true);

  for (const key of [
    "protocol_number",
    "knowledge_check_date",
    "knowledge_check_result"
  ]) {
    assert.equal(Object.hasOwn(payload, key), false);
  }
});

test("Frontend uses preliminary values only as guarded projection", () => {
  const page = readFileSync(
    new URL("../src/pages/MainMintrudRegistriesPage.jsx", import.meta.url),
    "utf8"
  );

  assert.match(page, /deriveRecordedMintrudFields/);
  assert.match(page, /Boolean\(recordedAutoFields\)/);
  assert.match(page, /mintrud-recorded-auto-fields/);
  assert.match(page, /buildMintrudContextPayload\(form, sourceFieldsLocked\)/);
});