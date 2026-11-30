import test from "node:test";
import assert from "node:assert/strict";
import { nextMintrudWorkflowAction } from "../src/utils/mintrudWorkflowStatus.js";

const draft = { status: "draft", is_signed: false };
const recorded = { status: "recorded", is_signed: false };
const signed = { status: "recorded", is_signed: true };

const ready = {
  total: 1,
  signed: true,
  matching: 1,
  missing: 0,
  conflicts: 0,
  eligibleToFill: 0,
  applicabilityPending: 0,
  issues: 0,
  approvalPending: 0,
  exportEligible: 1,
  notRequired: 0,
};

const decide = (changes = {}) =>
  nextMintrudWorkflowAction(signed, { ...ready, ...changes });

test("draft requires completion rather than signing", () => {
  assert.equal(nextMintrudWorkflowAction(draft).key, "draft");
});

test("recorded but unsigned always opens signing, never exports", () => {
  const result = nextMintrudWorkflowAction(recorded, ready);
  assert.equal(result.key, "signing");
  assert.equal(result.target, "signing");
});

test("unknown state does not open signing", () => {
  assert.equal(
    nextMintrudWorkflowAction({ status: "unknown", is_signed: true }).key,
    "unknown"
  );
});

test("signed record without verified summary requires fresh read", () => {
  assert.equal(nextMintrudWorkflowAction(signed).key, "refresh");
  assert.equal(decide({ signed: false }).key, "refresh");
  assert.equal(decide({ total: -1 }).key, "refresh");
});

test("conflict outranks other actions", () => {
  assert.equal(decide({
    conflicts: 1,
    missing: 1,
    applicabilityPending: 1,
    approvalPending: 1,
  }).key, "conflict");
});

test("current not-required decision never authorizes XML", () => {
  assert.equal(decide({
    notRequired: 1,
    exportEligible: 0,
  }).key, "not_required");
});

test("incomplete transferred fields trigger reconciliation", () => {
  assert.equal(decide({
    missing: 1,
    exportEligible: 0,
  }).key, "transfer");
});

test("applicability is checked before readiness and approval", () => {
  assert.equal(decide({
    applicabilityPending: 1,
    issues: 1,
    approvalPending: 1,
    exportEligible: 0,
  }).key, "applicability");
});

test("readiness errors outrank approval", () => {
  assert.equal(decide({
    issues: 1,
    approvalPending: 1,
    exportEligible: 0,
  }).key, "readiness");
});

test("separate approval required before export", () => {
  assert.equal(decide({
    approvalPending: 1,
    exportEligible: 0,
  }).key, "approval");
});

test("only fully eligible signed summary displays XML navigation", () => {
  const result = decide();
  assert.equal(result.key, "export");
  assert.equal(result.target, "registry");
});

test("partial export eligibility falls back to review", () => {
  assert.equal(decide({
    total: 2,
    matching: 2,
    exportEligible: 1,
  }).key, "review");
});