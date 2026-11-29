import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync(
  new URL("../src/pages/MainMintrudRegistriesPage.jsx", import.meta.url),
  "utf8"
);

const review = readFileSync(
  new URL("../src/components/admin/MintrudApplicabilityReview.jsx", import.meta.url),
  "utf8"
);

test("Local Mintrud editor exposes applicability review", () => {
  assert.match(page, /data-testid="mintrud-context-applicability-review"/);
  assert.match(page, /<MintrudApplicabilityReview/);
  assert.match(page, /obligationId=\{obligation\.id\}/);
});

test("All three editor entry points are wired", () => {
  assert.equal(
    (page.match(/applicabilityApi=\{ownedApi\}/g) || []).length,
    3
  );
  assert.equal(
    (page.match(/onApplicabilityRefresh=\{refreshMintrudReadiness\}/g) || []).length,
    3
  );
});

test("Review uses existing guarded backend methods", () => {
  assert.match(review, /getAdminMintrudLocalReview/);
  assert.match(review, /confirmAdminMintrudLocalReview/);
  assert.match(page, /onBusy=\{setApplicabilityBusy\}/);
});

test("Editor does not equate review with signing or export", () => {
  assert.match(page, /не подписывает протокол/);
  assert.match(page, /не утверждает запись и не создаёт XML/);
});