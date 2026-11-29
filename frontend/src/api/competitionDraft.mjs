export const COMPETITION_DRAFT_PATH =
  "/api/v1/competitions/distant-teacher/my-application";

const FIELD_LIMITS = Object.freeze({
  position: 255,
  organization_name: 512,
  municipality: 255,
});

const ALLOWED_KEYS = new Set([
  "expected_version",
  ...Object.keys(FIELD_LIMITS),
]);

export function prepareCompetitionDraftPayload(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    throw new TypeError("Draft payload must be an object");
  }

  for (const key of Object.keys(input)) {
    if (!ALLOWED_KEYS.has(key)) {
      throw new TypeError(`Unexpected draft field: ${key}`);
    }
  }

  const payload = {};

  if (Object.hasOwn(input, "expected_version")) {
    const version = input.expected_version;

    if (
      version !== null &&
      (!Number.isSafeInteger(version) || version < 1)
    ) {
      throw new TypeError("Invalid expected_version");
    }

    payload.expected_version = version;
  }

  for (const [field, limit] of Object.entries(FIELD_LIMITS)) {
    if (!Object.hasOwn(input, field)) {
      continue;
    }

    const value = input[field];

    if (
      value !== null &&
      (typeof value !== "string" || value.length > limit)
    ) {
      throw new TypeError(`Invalid draft field: ${field}`);
    }

    payload[field] = value;
  }

  return payload;
}

export function createCompetitionDraftApi(request) {
  if (typeof request !== "function") {
    throw new TypeError("An authenticated request function is required");
  }

  return Object.freeze({
    getMine() {
      return request(COMPETITION_DRAFT_PATH);
    },

    saveDraft(input, idempotencyKey = crypto.randomUUID()) {
      if (!/^[A-Za-z0-9_-]{16,128}$/.test(idempotencyKey ?? "")) {
        throw new TypeError("A stable idempotency key is required");
      }
      const payload = prepareCompetitionDraftPayload(input);

      return request(`${COMPETITION_DRAFT_PATH}/draft`, {
        method: "PUT",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify(payload),
      });
    },
  });
}
