import { prepareCompetitionDraftPayload } from "./competitionDraft.mjs";

const FIELDS = ["position", "organization_name", "municipality"];

export function readCompetitionDraft(application) {
  if (application === null) {
    return {
      draft: {
        position: "",
        organization_name: "",
        municipality: "",
      },
      version: null,
      status: "draft",
    };
  }

  if (!application || typeof application !== "object" ||
      Array.isArray(application)) {
    throw new TypeError("Invalid application response");
  }

  if (!Number.isSafeInteger(application.version) ||
      application.version < 1) {
    throw new TypeError("Invalid application version");
  }

  const draft = {};

  for (const field of FIELDS) {
    const value = application[field];
    if (value !== null && value !== undefined &&
        typeof value !== "string") {
      throw new TypeError(`Invalid application field: ${field}`);
    }
    draft[field] = value ?? "";
  }

  return {
    draft,
    version: application.version,
    status: typeof application.status === "string"
      ? application.status : "unknown",
  };
}

export function makeCompetitionSavePayload(draft, version) {
  if (!draft || typeof draft !== "object" ||
      Array.isArray(draft)) {
    throw new TypeError("Invalid form draft");
  }

  for (const key of Object.keys(draft)) {
    if (!FIELDS.includes(key)) {
      throw new TypeError(`Unexpected form field: ${key}`);
    }
  }

  return prepareCompetitionDraftPayload({
    ...(version === null ? {} : { expected_version: version }),
    ...draft,
  });
}

export function competitionDraftErrorMessage(error) {
  switch (error?.status) {
    case 401:
      return "Сеанс завершен. Войдите в ОбрПортал повторно.";
    case 404:
      return "Конкурс пока не настроен на сервере.";
    case 409:
      return "Конфликт версии или регистрация закрыта. Скопируйте введенные данные перед обновлением страницы.";
    case 422:
      return "Проверьте правильность заполнения анкеты.";
    default:
      return "Не удалось выполнить операцию с черновиком.";
  }
}
