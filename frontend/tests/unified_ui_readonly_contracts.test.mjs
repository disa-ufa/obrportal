import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const source = name => readFileSync(new URL("../src/" + name, import.meta.url), "utf8");
const compact = value => value.replace(/\s+/g, " ");

test("applicability preview contract remains read-only and checks server evidence", () => {
  const text = compact(source("components/admin/MintrudApplicabilityOverview.jsx"));
  assert.ok(text.includes("getAdminMintrudMissingApplicabilityPreview({ after_id: cursor || undefined })"));
  assert.ok(text.includes("result?.read_only !== true || result?.database_writes !== 0 || !Array.isArray(result.items)"));
  assert.ok(text.includes("if (!active) return;"));
  assert.ok(text.includes("return () => { active = false; };"));
  assert.ok(text.includes("disabled={!data}"));
  assert.ok(text.includes("disabled={!data.next_cursor}"));
  assert.doesNotMatch(text, /api\.(?:reconcile|save|approve|export|create|submit)\w*\s*\(/i);
});

test("workflow status card keeps the session fence and read-only review batching", () => {
  const text = compact(source("components/admin/MintrudWorkflowStatusCard.jsx"));
  assert.ok(text.includes("ticket === generation.current && isCurrentAuthSession(owner)"));
  assert.ok(text.includes("generation.current += 1"));
  assert.ok(text.includes("getAdminMintrudProtocolRegistryReconciliation(protocol.id)"));
  assert.ok(text.includes("validateWorkflowPlan(protocol, plan)"));
  assert.ok(text.includes("index += 4"));
  assert.ok(text.includes("group.map(id => getAdminMintrudLocalReview(id))"));
  assert.ok(text.includes("if (!current()) return;"));
  assert.ok(text.includes("setSummary(null)"));
  assert.ok(text.includes('disabled={busy || typeof primaryHandler !== "function"}'));
});

test("competition pilot root requires development location and injected synthetic session", () => {
  const text = compact(source("pages/DistantTeacherPilot0.jsx"));
  assert.ok(text.includes("useState(createPilot0Session)"));
  assert.ok(text.includes("if (!isPilot0Location(import.meta.env.DEV, { ...location, hostname: window.location.hostname }))"));
  assert.ok(text.includes('href="/distant-teacher"'));
  assert.ok(text.includes("user={session.user} isAdmin={false} pilotSession={session}"));
  assert.doesNotMatch(text, /\b(?:fetch|localStorage|sessionStorage)\s*\(/);
});

test("pilot participant uses memory session adapters and synthetic materials", () => {
  const text = compact(source("pages/DistantTeacherPilotParticipant.jsx"));
  assert.ok(text.includes("session.snapshot()"));
  assert.ok(text.includes("session.subscribe(() => setSnapshot(session.snapshot()))"));
  assert.ok(text.includes("draftApi={session.draftApi} consentApi={session.consentApi}"));
  assert.ok(text.includes("onClick={() => session.addMaterial()}"));
  assert.ok(text.includes("onClick={() => session.removeMaterial(material.id)}"));
  assert.ok(text.includes('/distant-teacher/review?demo=pilot-0'));
  assert.doesNotMatch(text, /\bfetch\s*\(|\b(?:localStorage|sessionStorage)\.|type=["']file["']/);
});

import { createConsentController } from "../src/api/competitionConsentUi.mjs";

test("consent controller ignores a late response after disposal", async () => {
  let resolve;
  const pending = new Promise(done => { resolve = done; });
  const events = [];
  let sends = 0;
  const controller = createConsentController({
    getConsent: () => pending,
    acceptConsent: async () => { sends += 1; },
  }, state => events.push(state.phase));
  const loading = controller.load();
  assert.deepEqual(events, ["loading"]);
  assert.equal(await controller.load(), false);
  controller.dispose();
  resolve(null);
  assert.equal(await loading, false);
  assert.deepEqual(events, ["loading"]);
  assert.equal(await controller.accept(), false);
  assert.equal(sends, 0);
});

test("consent controller verifies document and accepts only explicit confirmation", async () => {
  const bytes = new TextEncoder().encode("synthetic document");
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    byte => byte.toString(16).padStart(2, "0")).join("");
  const doc = {
    revision_id: "synthetic-revision", document_id: "synthetic-document",
    version: "1", effective_at: "2026-01-01T00:00:00Z",
    content_type: "text/plain", content_encoding: "base64",
    content_base64: Buffer.from(bytes).toString("base64"), content_sha256: hash,
  };
  const sent = [];
  const controller = createConsentController({
    getConsent: async () => doc,
    acceptConsent: async payload => {
      sent.push(payload);
      return {consent_id: "synthetic-receipt", revision_id: doc.revision_id,
        consented_at: "2026-01-01T00:00:00Z"};
    },
  }, () => {});
  assert.equal(await controller.load(), true);
  assert.equal(controller.state.phase, "ready");
  assert.equal(await controller.accept(), false);
  assert.equal(sent.length, 0);
  controller.setChecked(true);
  assert.equal(await controller.accept(), true);
  assert.deepEqual(sent, [{accepted:true, revision_id:doc.revision_id}]);
  assert.equal(controller.state.phase, "accepted");
  controller.dispose();
});
