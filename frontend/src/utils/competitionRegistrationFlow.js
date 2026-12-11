// Match the existing server normalization; no separate registration policy.
export const normalizeRegistrationText = value => String(value ?? "").trim().replace(/\s+/gu, " ");

export function normalizeRegistrationPhone(value) {
  const compact = String(value ?? "").trim().replace(/[\s()\-]+/gu, "");
  if (!compact) return null;
  const digits = compact.replace(/[^0-9]/g, "");
  if (digits.length === 11 && ["7", "8"].includes(digits[0])) return `+7${digits.slice(1)}`;
  if (compact.startsWith("+") && digits) return `+${digits}`;
  return compact;
}

export function registrationMembershipMessage(state) {
  switch (state) {
    case "pending": return "Регистрационная заявка ожидает рассмотрения оргкомитетом.";
    case "approved": return "Регистрационная заявка одобрена. Это не означает окончательную проверку полного комплекта конкурсных материалов.";
    case "rejected": return "Регистрационная заявка отклонена. Для уточнения причин обратитесь в оргкомитет.";
    case "revoked": return "Ранее предоставленный доступ к конкурсу отозван. Обратитесь в оргкомитет.";
    case undefined: case null: return "Регистрационная заявка ещё не подана.";
    default: return "Не удалось определить состояние регистрационной заявки. Обновите данные.";
  }
}
