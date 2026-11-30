import assert from "node:assert/strict";
import { join } from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { preview } from "vite";
import { chromium, browserPath } from "./frdo_browser_runtime.mjs";

const protocolId = "10000000-0000-4000-8000-000000000888";
const obligationId = "20000000-0000-4000-8000-000000000888";
const enrollmentId = "30000000-0000-4000-8000-000000000888";
const courseId = "40000000-0000-4000-8000-000000000888";

const output = process.env.M4R6_BROWSER_EVIDENCE;
await mkdir(output, { recursive: true });

const server = await preview({
  build: { outDir: "dist" },
  preview: {
    host: "127.0.0.1",
    port: 0,
  },
});

const origin =
  `http://127.0.0.1:${server.httpServer.address().port}`;

const state = {
  mode: "ok",
  requests: [],
  writes: [],
  blockedOrigins: [],
  errors: [],
  checks: 0,
};

const protocol = {
  id: protocolId,
  status: "recorded",
  is_signed: false,
  course_id: courseId,
  protocol_number: "888",
  protocol_date: "2026-11-19",
  updated_at: "2026-11-19T12:00:00Z",
  participant_count: 1,
  participants: [{
    enrollment_id: enrollmentId,
    obligation_id: obligationId,
    learner_name: "Синтетический слушатель",
    knowledge_check_date: "2026-11-19",
    knowledge_check_result: "satisfactory",
  }],
  commission_chair: "Тестовый председатель",
  commission_members: ["Тестовый член 1", "Тестовый член 2"],
  commission_order_number: "TEST-666",
  commission_order_date: "2026-11-18",
  signed_scan_available: false,
};

const fields = {
  protocol_number: {
    source: "888", existing: null, verdict: "target_empty",
  },
  knowledge_check_date: {
    source: "2026-11-19", existing: null,
    verdict: "target_empty",
  },
  knowledge_check_result: {
    source: "satisfactory", existing: null,
    verdict: "target_empty",
  },
};

const plan = {
  mode: "READ_ONLY_NO_REGISTRY_WRITES",
  protocol_id: protocolId,
  protocol_status: "recorded",
  recorded_snapshot_verified: true,
  participant_count: 1,
  is_signed: false,
  not_authorization_for_sync_or_export: true,
  sync_requires_explicit_confirmation: true,
  sync_changes_only: [
    "protocol_number",
    "knowledge_check_date",
    "knowledge_check_result",
  ],
  sync_plan_token: "a".repeat(64),
  sync_eligible_obligation_ids: [],
  sync_already_matching_ids: [],
  members: [{
    enrollment_id: enrollmentId,
    obligation_id: obligationId,
    learner_name: "Синтетический слушатель",
    registry_status: "pending_data",
    verdict: "missing_target_fields",
    history_reasons: [],
    structural_issues: [],
    conflict_fields: [],
    empty_target_fields: Object.keys(fields),
    fields,
    sync_allowed: false,
    sync_reason: "protocol_not_signed",
  }],
};

const review = {
  obligation_id: obligationId,
  read_only: true,
  not_authorization_for_export: true,
  calculated_decision: "required",
  decision_state: "missing",
  rule_reason: "Синтетическое правило",
  can_save: true,
  approval_current: false,
  batch_eligible: false,
  data_eligible: false,
  historical_export: false,
  issues: [
    { code: "mintrud.protocol_number_missing",
      message: "Не заполнен номер протокола" },
    { code: "mintrud.knowledge_check_date_missing",
      message: "Не заполнена дата проверки" },
    { code: "mintrud.knowledge_check_result_missing",
      message: "Не заполнен результат проверки" },
    { code: "xml.inputs_invalid",
      message: "XML не готов" },
  ],
};

function check(value, label) {
  assert.ok(value, label);
  state.checks += 1;
  console.log(label + "=PASS");
}

let browser, context, page;

try {
  browser = await chromium.launch({
    headless: true,
    executablePath: browserPath,
    args: [
      "--disable-background-networking",
      "--proxy-server=http://127.0.0.1:1",
    ],
  });

  context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    serviceWorkers: "block",
  });

  await context.addInitScript(() => {
    sessionStorage.setItem(
      "obrportal_access_token",
      "synthetic-m4r6-browser-session"
    );
  });

  await context.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;

    if (url.origin !== origin) {
      state.blockedOrigins.push(url.origin);
      return route.abort();
    }

    if (!path.startsWith("/api/")) {
      return route.continue();
    }

    state.requests.push({
      method: request.method(),
      path,
    });

    const json = (body, status = 200) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(body),
      });

    if (request.method() !== "GET") {
      state.writes.push(path);
      return json({
        detail: "Synthetic test rejects writes",
      }, 405);
    }

    if (path === "/api/v1/auth/me") {
      return json({
        id: "synthetic-admin",
        email: "test@example.invalid",
        roles: [{ code: "admin" }],
      });
    }

    if (path === "/api/v1/auth/me/permissions") {
      return json({
        mintrud: { read: true, write: true },
      });
    }

    if (path === "/api/v1/admin/courses") {
      return json([{
        id: courseId,
        title: "Синтетический курс охраны труда",
      }]);
    }

    if (path ===
        "/api/v1/admin/mintrud/protocol-drafts") {
      return json([protocol]);
    }

    if (path.endsWith("/protocol-candidates")) {
      return json([]);
    }

    if (path ===
        `/api/v1/admin/mintrud/protocol-drafts/${protocolId}`) {
      return json(protocol);
    }

    if (path ===
        `/api/v1/admin/mintrud/protocol-drafts/${protocolId}/registry-reconciliation`) {
      return json(plan);
    }

    if (path ===
        `/api/v1/admin/mintrud/local-workflow/obligations/${obligationId}`) {
      if (state.mode === "error") {
        return json({ detail: "Synthetic unavailable" }, 503);
      }

      if (state.mode === "incomplete") {
        const { obligation_id, ...partial } = review;
        return json(partial);
      }

      return json(review);
    }

    return json({ detail: "Unmocked GET: " + path }, 404);
  });

  page = await context.newPage();
  page.setDefaultTimeout(12000);

  page.on("pageerror", error => {
    state.errors.push(error.message);
  });

  await page.goto(
    origin + "/admin/knowledge-protocols/" + protocolId
  );

  const card = page.getByTestId(
    "m4r6-unified-status-card"
  );

  await card.waitFor();

  const primary = card.getByTestId("m4r6-priority-action");

  check(
    await primary.getAttribute("data-next-action") === "signing",
    "UNSIGNED_PRIMARY_ACTION"
  );

  check(
    await primary.getByRole("button", {
      name: "Открыть подписание",
    }).count() === 1,
    "PRIMARY_ACTION_OPENS_SIGNING_ONLY"
  );

  check(
    await card.getByTestId("m4r6-additional-actions")
      .evaluate(element => element.open) === false,
    "ADDITIONAL_ACTIONS_COLLAPSED"
  );

  check(
    await card.getByText(
      "Состояние реестра ещё не проверено.",
      { exact: false }
    ).count() > 0,
    "INITIAL_STATUS_NOT_INFERRED"
  );

  check(
    await card.getByText(
      "Официальный перенос реквизитов заблокирован.",
      { exact: false }
    ).count() > 0,
    "UNSIGNED_PROTOCOL_WARNING"
  );

  check(
    await page.getByTestId(
      "m4r6-mintrud-next-steps"
    ).count() === 0,
    "SIGNED_ONLY_ACTION_HIDDEN"
  );

  const refresh = card.getByRole("button", {
    name: "Обновить состояние",
    exact: true,
  });

  // 1. Successful read-only server assessment.
  await refresh.click();

  await card.getByText(
    "Совпадают: 0 из 1. Не заполнены: 1.",
    { exact: false }
  ).waitFor();

  check(
    (await card.innerText()).includes(
      "Не подтверждено"
    ),
    "SIGNATURE_STATUS"
  );

  check(
    (await card.innerText()).includes(
      "Требуется подтверждение или проверка: 1"
    ),
    "APPLICABILITY_PENDING"
  );

  check(
    (await card.innerText()).includes(
      "Есть замечания у 1 записей"
    ),
    "READINESS_ISSUES"
  );

  check(
    (await card.innerText()).includes(
      "Нет актуального утверждения у 1 записей"
    ),
    "APPROVAL_NOT_INFERRED"
  );

  check(
    (await card.innerText()).includes(
      "0 из 1"
    ),
    "XML_NOT_AUTHORIZED"
  );

  await page.screenshot({
    path: join(output, "01-unified-status.png"),
    fullPage: true,
  });

  // 2. Server becomes unavailable: clear previous summary.
  state.mode = "error";
  await refresh.click();

  await card.getByRole("alert").waitFor();

  check(
    !(await card.innerText()).includes(
      "Совпадают: 0 из 1."
    ),
    "STALE_SUMMARY_CLEARED_ON_ERROR"
  );

  // 3. Incomplete server response must fail closed.
  state.mode = "incomplete";
  await refresh.click();

  await card.getByRole("alert").waitFor();

  check(
    !(await card.innerText()).includes(
      "Разрешение на подготовку XML по текущей"
    ),
    "INCOMPLETE_RESPONSE_REJECTED"
  );

  // 4. Recovery by explicit refresh.
  state.mode = "ok";
  await refresh.click();

  await card.getByText(
    "Совпадают: 0 из 1. Не заполнены: 1.",
    { exact: false }
  ).waitFor();

  check(true, "EXPLICIT_REFRESH_RECOVERS");

  // 5. Existing reconciliation navigation remains working.
  await card.getByTestId("m4r6-additional-actions").locator("summary").click();

  await card.getByRole("button", {
    name: "Открыть сверку с протоколом",
  }).click();

  await page.getByTestId(
    "mintrud-protocol-reconciliation"
  ).waitFor();

  check(
    state.requests.some(item =>
      item.path.endsWith("/registry-reconciliation")
    ),
    "EXISTING_RECONCILIATION_ROUTE"
  );

  // 6. Mobile layout.
  await page.setViewportSize({
    width: 390,
    height: 844,
  });

  await card.screenshot({
    path: join(output, "02-unified-status-mobile.png"),
  });

  check(
    await card.isVisible(),
    "MOBILE_CARD_VISIBLE"
  );

  // Every API request was intercepted; none reached backend.
  check(
    state.writes.length === 0,
    "NO_API_MUTATIONS"
  );

  check(
    state.requests.every(item => item.method === "GET"),
    "GET_ONLY_API_TRAFFIC"
  );

  check(
    state.errors.length === 0,
    "NO_JAVASCRIPT_ERRORS"
  );

  console.log(
    "M4_R6_3_BROWSER_ACCEPTANCE=PASS"
  );

} finally {
  await writeFile(
    join(output, "browser-evidence.json"),
    JSON.stringify({
      checks: state.checks,
      requests: state.requests,
      writes: state.writes,
      blockedOrigins: state.blockedOrigins,
      pageErrors: state.errors,
    }, null, 2)
  );

  if (context) await context.close();
  if (browser) await browser.close();

  await new Promise((resolve, reject) => {
    server.httpServer.close(error =>
      error ? reject(error) : resolve()
    );
  });
}