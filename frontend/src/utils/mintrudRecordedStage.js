export const RECORDED_MINTRUD_FIELDS = [
  "protocol_number",
  "knowledge_check_date",
  "knowledge_check_result"
];

const present = value =>
  value !== null &&
  value !== undefined &&
  String(value).trim() !== "";

export function deriveRecordedMintrudFields(protocols, context = {}) {
  // Only one unambiguous, verified recorded protocol is accepted.
  if (!Array.isArray(protocols) || protocols.length !== 1) return null;

  const protocol = protocols[0];
  if (protocol?.status !== "recorded" ||
      protocol.recorded_snapshot_verified !== true ||
      protocol.sync_provenance?.applied === true) return null;

  // A stale previous synchronization needs separate reconciliation.
  if (protocol.sync_provenance?.ever_synced === true) return null;

  for (const key of [
    "structural_issues",
    "history_reasons",
    "conflict_fields"
  ]) {
    if (!Array.isArray(protocol[key]) || protocol[key].length) {
      return null;
    }
  }

  const values = {};

  for (const key of RECORDED_MINTRUD_FIELDS) {
    const field = protocol.fields?.[key];
    if (!present(field?.source)) return null;

    // The server already compared the recorded source and stored target.
    if (!["target_empty", "match"].includes(field.verdict)) {
      return null;
    }

    const source = String(field.source).trim();

    for (const existing of [field.existing, context?.[key]]) {
      if (present(existing) && String(existing).trim() !== source) {
        return null;
      }
    }

    values[key] = source;
  }

  if (!/^\d{4}-\d{2}-\d{2}$/.test(values.knowledge_check_date)) {
    return null;
  }

  if (!["satisfactory", "unsatisfactory"].includes(
    values.knowledge_check_result
  )) {
    return null;
  }

  // If all official fields already exist, no preliminary display is needed.
  if (RECORDED_MINTRUD_FIELDS.every(key => present(context?.[key]))) {
    return null;
  }

  // Read-only projection: never writes to the registry.
  return values;
}