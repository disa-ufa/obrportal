const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const FIELDS = [
  "protocol_number",
  "knowledge_check_date",
  "knowledge_check_result",
];

export function validateWorkflowPlan(protocol, plan) {
  if (!protocol || !plan ||
      protocol.id !== plan.protocol_id ||
      protocol.status !== plan.protocol_status ||
      !["draft", "recorded"].includes(protocol.status) ||
      plan.mode !== "READ_ONLY_NO_REGISTRY_WRITES" ||
      plan.not_authorization_for_sync_or_export !== true ||
      plan.sync_requires_explicit_confirmation !== true ||
      !Array.isArray(plan.sync_changes_only) ||
      plan.sync_changes_only.join("|") !== FIELDS.join("|") ||
      !Array.isArray(plan.members) ||
      plan.members.length < 1 ||
      plan.members.length > 100 ||
      typeof plan.is_signed !== "boolean" ||
      plan.is_signed !== (
        protocol.status === "recorded" &&
        protocol.is_signed === true
      )) {
    throw new Error("WORKFLOW_PLAN_UNVERIFIED");
  }

  const ids = plan.members.map(member => member?.obligation_id);

  if (ids.some(id => typeof id !== "string" || !UUID.test(id)) ||
      new Set(ids).size !== ids.length) {
    throw new Error("WORKFLOW_MEMBERS_INVALID");
  }

  if (!Array.isArray(plan.sync_eligible_obligation_ids) ||
      plan.sync_eligible_obligation_ids.some(id => !ids.includes(id)) ||
      new Set(plan.sync_eligible_obligation_ids).size !==
        plan.sync_eligible_obligation_ids.length) {
    throw new Error("WORKFLOW_SELECTION_INVALID");
  }

  return ids;
}

export function summarizeWorkflow(protocol, plan, reviews) {
  const ids = validateWorkflowPlan(protocol, plan);

  if (!Array.isArray(reviews) || reviews.length !== ids.length) {
    throw new Error("WORKFLOW_REVIEWS_INCOMPLETE");
  }

  const byId = new Map();

  for (const review of reviews) {
    if (!review ||
        !ids.includes(review.obligation_id) ||
        byId.has(review.obligation_id) ||
        review.read_only !== true ||
        review.not_authorization_for_export !== true ||
        !Array.isArray(review.issues) ||
        !["required", "not_required", "needs_review"].includes(
          review.calculated_decision
        )) {
      throw new Error("WORKFLOW_REVIEW_UNVERIFIED");
    }
    byId.set(review.obligation_id, review);
  }

  return {
    total: ids.length,
    signed: plan.is_signed,
    matching: plan.members.filter(m => m.verdict === "matches").length,
    missing: plan.members.filter(
      m => m.verdict === "missing_target_fields"
    ).length,
    conflicts: plan.members.filter(m =>
      (m.conflict_fields || []).length > 0 ||
      (m.history_reasons || []).length > 0 ||
      (m.structural_issues || []).length > 0
    ).length,
    eligibleToFill: plan.sync_eligible_obligation_ids.length,
    applicabilityPending: reviews.filter(r =>
      r.decision_state !== "current" ||
      r.calculated_decision === "needs_review"
    ).length,
    issues: reviews.filter(r => r.issues.length > 0).length,
    approvalPending: reviews.filter(
      r => r.approval_current !== true
    ).length,
    notRequired: reviews.filter(r =>
      r.calculated_decision === "not_required" &&
      r.decision_state === "current"
    ).length,
    exportEligible: reviews.filter(
      r => r.batch_eligible === true
    ).length,
  };
}
export function nextMintrudWorkflowAction(protocol, summary = null) {
  const action = (key, target, label, reason) => ({
    key, target, label, reason,
  });

  if (protocol?.status === "draft") {
    return action(
      "draft", "draft",
      "Продолжить оформление протокола",
      "Завершите состав комиссии и результаты. Сначала требуется серверная проверка перед фиксацией."
    );
  }

  if (protocol?.status !== "recorded") {
    return action(
      "unknown", "reload",
      "Обновить протокол",
      "Состояние протокола не подтверждено. Сначала повторно прочитайте его с сервера."
    );
  }

  if (protocol.is_signed !== true) {
    return action(
      "signing", "signing",
      "Открыть подписание",
      "Подтверждайте подписание только после фактического подписания бумажного оригинала. Этот переход ничего не подписывает."
    );
  }

  const counts = [
    "total", "matching", "missing", "conflicts",
    "eligibleToFill", "applicabilityPending",
    "issues", "approvalPending", "exportEligible",
    "notRequired",
  ];

  const confirmed = summary?.signed === true &&
    counts.every(key =>
      Number.isInteger(summary[key]) &&
      summary[key] >= 0
    ) &&
    summary.total > 0;

  if (!confirmed) {
    return action(
      "refresh", "refresh",
      "Проверить состояние Минтруда",
      "Подписание подтверждено, но полной актуальной сверки реестра ещё нет."
    );
  }

  if (summary.conflicts > 0) {
    return action(
      "conflict", "sync",
      "Открыть сверку с протоколом",
      "Есть расхождения или защищённая история. Автоматическая перезапись запрещена."
    );
  }

  if (summary.notRequired > 0) {
    return action(
      "not_required", "registry",
      "Проверить решения о применимости",
      "Есть записи, для которых передача не требуется. Не включайте их в XML без отдельной проверки."
    );
  }

  if (summary.missing > 0 || summary.eligibleToFill > 0) {
    return action(
      "transfer", "sync",
      "Проверить перенос реквизитов",
      "Не все реквизиты совпадают с протоколом. Проверьте результат автоматической синхронизации."
    );
  }

  if (summary.applicabilityPending > 0) {
    return action(
      "applicability", "registry",
      "Проверить применимость",
      "Сохранённые решения о применимости отсутствуют, устарели или требуют рассмотрения."
    );
  }

  if (summary.issues > 0) {
    return action(
      "readiness", "registry",
      "Исправить замечания к готовности",
      "Сервер обнаружил незаполненные или некорректные сведения."
    );
  }

  if (summary.approvalPending > 0) {
    return action(
      "approval", "registry",
      "Перейти к утверждению",
      "Для части записей нет актуального утверждения. Утверждение выполняется отдельно."
    );
  }

  if (summary.exportEligible === summary.total) {
    return action(
      "export", "registry",
      "Перейти к оформлению XML",
      "По последнему чтению записи допускают подготовку XML. Перед созданием пакета сервер выполнит повторные проверки."
    );
  }

  return action(
    "review", "registry",
    "Проверить историю записей Минтруда",
    "Не все записи допущены к следующему этапу. Уточните их состояние и историю."
  );
}
