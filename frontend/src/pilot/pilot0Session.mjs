import { createCompetitionDraftApi, COMPETITION_DRAFT_PATH } from "../api/competitionDraft.mjs";

export function isPilot0Location(dev, location) {
  return dev === true && ["localhost", "127.0.0.1"].includes(location.hostname) &&
    (location.pathname === "/distant-teacher" || location.pathname.startsWith("/distant-teacher/")) &&
    new URLSearchParams(location.search).get("demo") === "pilot-0";
}

const copy = (value) => JSON.parse(JSON.stringify(value));
const conflict = () => Object.assign(new Error("pilot_version_conflict"), { status: 409 });

export function createPilot0Session() {
  let draft = null, accepted = null, materials = [], sequence = 0;
  const listeners = new Set();
  const notify = () => listeners.forEach((listener) => listener());
  const revision = "pilot-0-synthetic-consent";
  const text = "ДЕМОНСТРАЦИОННЫЙ ДОКУМЕНТ PILOT-0\n\n" +
    "Это синтетический текст для проверки интерфейса конкурса. Он не является юридическим документом.\n\n" +
    "Можно проверить отображение текста и работу тестового подтверждения. Нажатие кнопки не оформляет юридически действительное согласие.\n\n" +
    "Данные остаются только в памяти этой вкладки. Реальная подача заявки и отправка данных в OBRPORTAL отключены.";

  const draftApi = createCompetitionDraftApi(async (path, options) => {
    if (path === COMPETITION_DRAFT_PATH && !options) return copy(draft);
    if (path !== `${COMPETITION_DRAFT_PATH}/draft` || options?.method !== "PUT") throw Error("pilot_transport_only");
    const payload = JSON.parse(options.body);
    if (draft ? payload.expected_version !== draft.version : payload.expected_version !== undefined) throw conflict();
    draft = { id: "pilot-0-application", status: "draft", version: (draft?.version ?? 0) + 1,
      position: draft?.position ?? null, organization_name: draft?.organization_name ?? null,
      municipality: draft?.municipality ?? null,
      ...Object.fromEntries(Object.entries(payload).filter(([key]) => key !== "expected_version")) };
    notify();
    return copy(draft);
  });

  const consentApi = {
    async getConsent() {
      const bytes = new TextEncoder().encode(text);
      const digest = await crypto.subtle.digest("SHA-256", bytes);
      return { revision_id: revision, document_id: "PILOT-0 · демонстрационный текст",
        version: "DEMO-ONLY", content_type: "text/plain", content_encoding: "base64",
        content_base64: btoa(Array.from(bytes, (byte) => String.fromCharCode(byte)).join("")),
        content_sha256: Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join(""),
        effective_at: "2020-01-01T00:00:00Z" };
    },
    async acceptConsent(payload) {
      if (Object.keys(payload).sort().join(",") !== "accepted,revision_id" ||
          payload.accepted !== true || payload.revision_id !== revision) throw conflict();
      accepted ??= { consent_id: "pilot-0-demonstration", revision_id: revision, consented_at: new Date().toISOString() };
      notify();
      return copy(accepted);
    },
  };

  return {
    user: Object.freeze({ id: "pilot-0-user", full_name: "Тестовый участник PILOT-0", email: "pilot-0@example.invalid" }),
    draftApi, consentApi,
    subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); },
    snapshot() { return copy({ draft, accepted, materials }); },
    addMaterial() {
      const id = crypto.randomUUID();
      // C3.8B-shaped logical/physical metadata only. No object or file is created.
      materials = [...materials, { id, application_id: "pilot-0-application", slot_key: `pilot-${++sequence}`,
        material_type: "PILOT-ONLY", version: 1,
        current_version_id: null, physical_version: { id: crypto.randomUUID(), material_id: id,
          version_number: 1, technical_status: "reserved", original_filename: `Демонстрационный материал ${sequence}.txt`,
          size_bytes: null, sha256: null, storage_key: null },
        description: "Синтетический пример конкурсной работы. Файл не загружался, объект в хранилище не создавался." }];
      notify();
    },
    removeMaterial(id) { materials = materials.filter((material) => material.id !== id); notify(); },
  };
}
