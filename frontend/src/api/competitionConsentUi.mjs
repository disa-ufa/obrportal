export const MAX_CONSENT_BYTES = 262144;

function invalidDocument() {
  return Object.assign(new Error("consent_integrity"), { integrity: true });
}

export async function readConsentDocument(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw invalidDocument();
  for (const [field, limit] of Object.entries({ revision_id: 128, document_id: 120, version: 64 })) {
    if (typeof value[field] !== "string" || !value[field].trim() || value[field].length > limit) throw invalidDocument();
  }
  if (value.content_type !== "text/plain" || value.content_encoding !== "base64" ||
      typeof value.content_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(value.content_sha256) ||
      typeof value.effective_at !== "string" || !/(Z|[+-]\d{2}:\d{2})$/.test(value.effective_at) ||
      !Number.isFinite(Date.parse(value.effective_at)) || Date.parse(value.effective_at) > Date.now()) throw invalidDocument();
  const encoded = value.content_base64;
  if (typeof encoded !== "string" || !encoded || encoded.length > Math.ceil(MAX_CONSENT_BYTES / 3) * 4 ||
      !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(encoded)) throw invalidDocument();
  let bytes, text;
  try {
    const binary = atob(encoded);
    if (btoa(binary) !== encoded) throw invalidDocument();
    bytes = Uint8Array.from(binary, (letter) => letter.charCodeAt(0));
    if (!bytes.length || bytes.length > MAX_CONSENT_BYTES) throw invalidDocument();
    text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    if (!globalThis.crypto?.subtle) throw invalidDocument();
    const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    const hex = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    if (hex !== value.content_sha256) throw invalidDocument();
  } catch { throw invalidDocument(); }
  return Object.freeze({ revision_id: value.revision_id, document_id: value.document_id,
    version: value.version, effective_at: value.effective_at, text });
}

export function consentErrorMessage(error) {
  if (error?.integrity) return "Не удалось проверить целостность документа. Подтверждение заблокировано.";
  switch (error?.status) {
    case 401: return "Сеанс завершён. Войдите в ОбрПортал повторно.";
    case 404: return "Утверждённый документ пока недоступен.";
    case 409: return "Редакция недоступна или изменилась. Загрузите актуальный документ заново.";
    case 422: return "Подтверждение отклонено. Загрузите документ и проверьте действие.";
    default: return "Не удалось получить подтверждение от тестового адаптера. Проверьте соединение и загрузите документ заново.";
  }
}

// No transport or persistent storage. Only an explicitly injected test adapter can act.
export function createConsentController(consentApi, onChange) {
  let state = { phase: consentApi ? "idle" : "unavailable", document: null, checked: false, message: "" };
  let generation = 0, disposed = false, busy = false;
  const emit = (next) => { if (!disposed) { state = Object.freeze(next); onChange(state); } };
  const current = (operationGeneration) => !disposed && operationGeneration === generation;
  return {
    get state() { return state; },
    setChecked(checked) {
      if (!disposed && !busy && state.phase === "ready") emit({ ...state, checked: checked === true });
    },
    async load() {
      if (disposed || !consentApi || busy) return false;
      busy = true;
      const operationGeneration = ++generation;
      emit({ phase: "loading", document: null, checked: false, message: "" });
      try {
        const value = await consentApi.getConsent();
        if (!current(operationGeneration)) return false;
        const document = await readConsentDocument(value);
        if (!current(operationGeneration)) return false;
        emit({ phase: "ready", document, checked: false, message: "" });
        return true;
      } catch (error) {
        if (current(operationGeneration)) emit({ phase: "error", document: null, checked: false, message: consentErrorMessage(error) });
        return false;
      } finally { if (current(operationGeneration)) busy = false; }
    },
    async accept() {
      if (disposed || !consentApi || busy || state.phase !== "ready" || !state.checked || !state.document) return false;
      busy = true;
      const operationGeneration = ++generation, document = state.document;
      emit({ ...state, phase: "sending" });
      try {
        const receipt = await consentApi.acceptConsent({ accepted: true, revision_id: document.revision_id });
        if (!current(operationGeneration)) return false;
        if (!receipt || typeof receipt.consent_id !== "string" || !receipt.consent_id.trim() ||
            receipt.revision_id !== document.revision_id || typeof receipt.consented_at !== "string" ||
            !/(Z|[+-]\d{2}:\d{2})$/.test(receipt.consented_at) || !Number.isFinite(Date.parse(receipt.consented_at))) throw invalidDocument();
        emit({ phase: "accepted", document, checked: false, message: "Тестовое подтверждение принято. Реальное согласие в ОбрПортале не оформлено." });
        return true;
      } catch (error) {
        if (current(operationGeneration)) emit({ phase: "error", document: null, checked: false, message: consentErrorMessage(error) });
        return false;
      } finally { if (current(operationGeneration)) busy = false; }
    },
    dispose() { disposed = true; generation += 1; busy = false; },
  };
}
