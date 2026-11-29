import test from "node:test";
import assert from "node:assert/strict";

import {
  summarizeWorkflow,
  validateWorkflowPlan,
} from "../src/utils/mintrudWorkflowStatus.js";

const id = "00000000-0000-4000-8000-000000000001";
const pid = "00000000-0000-4000-8000-000000000002";
const fields = [
  "protocol_number",
  "knowledge_check_date",
  "knowledge_check_result",
];

const protocol = {
  id: pid,
  status: "recorded",
  is_signed: false,
};

const plan = {
  mode: "READ_ONLY_NO_REGISTRY_WRITES",
  not_authorization_for_sync_or_export: true,
  sync_requires_explicit_confirmation: true,
  protocol_id: pid,
  protocol_status: "recorded",
  is_signed: false,
  sync_changes_only: fields,
  sync_eligible_obligation_ids: [],
  members: [{
    obligation_id: id,
    verdict: "missing_target_fields",
    history_reasons: [],
    structural_issues: [],
    conflict_fields: [],
  }],
};

const review = {
  obligation_id: id,
  read_only: true,
  not_authorization_for_export: true,
  calculated_decision: "required",
  decision_state: "missing",
  issues: [
    { code: "mintrud.protocol_number_missing" },
  ],
  approval_current: false,
  batch_eligible: false,
};

test("unsigned protocol remains blocked", () => {
  const status = summarizeWorkflow(protocol, plan, [review]);
  assert.equal(status.signed, false);
  assert.equal(status.missing, 1);
  assert.equal(status.applicabilityPending, 1);
  assert.equal(status.issues, 1);
  assert.equal(status.exportEligible, 0);
});

test("signed state must agree with the server", () => {
  assert.throws(() =>
    validateWorkflowPlan(
      { ...protocol, is_signed: true },
      plan
    )
  );
});

test("a partial review cannot report readiness", () => {
  assert.throws(() => summarizeWorkflow(protocol, plan, []));
  assert.throws(() => summarizeWorkflow(protocol, plan, [{
    ...review,
    read_only: false,
    batch_eligible: true,
  }]));
});

test("unexpected or duplicate obligation links fail closed", () => {
  assert.throws(() => validateWorkflowPlan(protocol, {
    ...plan,
    members: [plan.members[0], plan.members[0]],
  }));

  assert.throws(() => validateWorkflowPlan(protocol, {
    ...plan,
    members: [{ ...plan.members[0], obligation_id: "../bad" }],
  }));
});

test("signed matching data does not automatically grant XML", () => {
  const signed = { ...protocol, is_signed: true };
  const signedPlan = {
    ...plan,
    is_signed: true,
    members: [{ ...plan.members[0], verdict: "matches" }],
  };

  const result = summarizeWorkflow(signed, signedPlan, [{
    ...review,
    issues: [],
    decision_state: "current",
    approval_current: false,
  }]);

  assert.equal(result.signed, true);
  assert.equal(result.matching, 1);
  assert.equal(result.exportEligible, 0);
  assert.equal(result.approvalPending, 1);
});

test("server-confirmed export eligibility is counted separately", () => {
  const status = summarizeWorkflow(protocol, plan, [{
    ...review,
    decision_state: "current",
    issues: [],
    approval_current: true,
    batch_eligible: true,
  }]);

  assert.equal(status.exportEligible, 1);
  assert.equal(status.applicabilityPending, 0);
});