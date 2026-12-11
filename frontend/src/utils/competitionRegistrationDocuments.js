export function registrationDocument(documents, kind) {
  if (!documents || typeof documents !== "object" || !["rules", "consent"].includes(kind)) return null;
  const id = documents[kind === "rules" ? "rules_reference" : "consent_revision_id"];
  const sha256 = documents[`${kind}_sha256`];
  const text = documents[`${kind}_text`];
  if (typeof id !== "string" || !id.trim() || typeof sha256 !== "string" || !/^[0-9a-f]{64}$/.test(sha256) || typeof text !== "string" || !text.trim() || text.includes("\0")) return null;
  const version = documents[`${kind}_version`];
  return {
    id, sha256, text,
    testOnly: documents.test_only === true,
    sourceFiles: kind === "rules" && documents.test_only === true ? [
      ["rules-source.docx", "Положение — исходный DOCX"],
      ["schedule-source.docx", "Циклограмма — исходный DOCX"],
      ["committee-source.docx", "Оргкомитет и жюри — исходный DOCX"],
    ] : [],
    identity: JSON.stringify([id, sha256, typeof version === "string" && version.trim() ? version : null]),
    title: kind === "rules" ? "Положение о конкурсе" : "Согласие на обработку персональных данных",
    version: typeof version === "string" && version.trim() ? version : null,
  };
}
