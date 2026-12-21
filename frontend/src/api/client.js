import { createCompetitionWorkspaceApi } from "./competitionWorkspace.mjs";
import { createCompetitionDraftApi } from "./competitionDraft.mjs";
import { createCompetitionEntryApi } from "./competitionEntry.mjs";
import { COMPETITION_CABINET_ENABLED } from "./competitionActivation.mjs";
const RAW_API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ??
  import.meta.env.VITE_API_URL ??
  (import.meta.env.PROD ? "" : "http://localhost:8000")
);

const API_BASE_URL = `${RAW_API_BASE_URL || ""}`.trim().replace(/\/+$/, "");

export function buildApiUrl(path) {
  if (!path.startsWith("/")) {
    throw new Error(`API path must start with "/": ${path}`);
  }

  return API_BASE_URL ? `${API_BASE_URL}${path}` : path;
}

const ACCESS_TOKEN_STORAGE_KEY = "obrportal_access_token";

export function getStoredToken() {
  return (
    sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY) ||
    localStorage.getItem(ACCESS_TOKEN_STORAGE_KEY)
  );
}

function clearSignatureAttempts() {
  for (let i = sessionStorage.length - 1; i >= 0; --i) {
    const key = sessionStorage.key(i);
    if (key?.startsWith("obrportal_signature_attempt_v1:")) sessionStorage.removeItem(key);
  }
}
export function storeToken(token, { persist = false } = {}) {
  clearSignatureAttempts();
  if (persist) {
    localStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, token);
    sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
  } else {
    sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, token);
    localStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
  }
  notifyAuthChange();
}
export function clearToken() {
  clearSignatureAttempts();
  sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
  localStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
  notifyAuthChange();
}

async function request(path, options = {}) {
  const token = getStoredToken();
  const isFormDataBody = typeof FormData !== "undefined" && options.body instanceof FormData;

  const headers = {
    "Accept": "application/json",
    ...(options.body && !isFormDataBody ? { "Content-Type": "application/json" } : {}),
    ...(token ? { "Authorization": `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };

  const response = await fetch(buildApiUrl(path), {
    ...options,
    headers,
  });

  const text = await response.text();
  let data;
  try { data = text ? JSON.parse(text) : null; }
  catch (error) {
    // Proxies can return an HTML 413 before the API sees the request.
    // Preserve its definitive status for upload retry classification.
    if (!response.ok) error.status = response.status;
    throw error;
  }

  if (!response.ok) {
    const message = data?.detail || `HTTP ${response.status}`;
    const error = new Error(typeof message === "string" ? message : (message?.message || JSON.stringify(message)));
    error.status = response.status;
    error.payload = data;
    throw error;
  }

  return data;
}

export async function login(
  email,
  password,
  { persist = false } = {}
) {
  const data = await request("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });

  storeToken(data.access_token, { persist });

  return data;
}

export async function registerUser(payload) {
  return request("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function resendPublicRegistration(email) {
  return request("/api/v1/auth/resend-registration", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function getPublicRegistrationStatus() {
  return request("/api/v1/auth/registration-status");
}

export async function setPasswordWithToken(token, password) {
  return request("/api/v1/auth/set-password", {
    method: "POST",
    body: JSON.stringify({ token, password }),
  });
}

export async function requestPasswordReset(email) {
  return request("/api/v1/auth/forgot-password", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function resetPasswordWithToken(token, password) {
  return request("/api/v1/auth/reset-password", {
    method: "POST",
    body: JSON.stringify({ token, password }),
  });
}

export async function getCurrentUser() {
  return request("/api/v1/auth/me");
}

export async function getAccountSummary() {
  return request("/api/v1/account/summary");
}

export async function getAccountLearnerProfile() {
  return request("/api/v1/account/profile");
}

export function getAccountCitizenshipOptions() {
  return request("/api/v1/account/profile/citizenship-options");
}

export async function updateAccountLearnerProfile(payload) {
  return request("/api/v1/account/profile", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function getAccountCourses() {
  return request("/api/v1/account/courses");
}

export async function getAccountActivities() {
  return request("/api/v1/account/activities");
}

export async function getAccountCourseDetail(enrollmentId) {
  return request(`/api/v1/account/courses/${enrollmentId}`);
}

export function getAccountCompletionReadiness(enrollmentId) {
  return request(`/api/v1/account/courses/${encodeURIComponent(enrollmentId)}/completion-readiness`);
}

export function getAccountEnrollmentEmployment(enrollmentId) {
  return request(`/api/v1/account/courses/${encodeURIComponent(enrollmentId)}/employment`);
}

export function updateAccountEnrollmentEmployment(enrollmentId, payload) {
  return request(`/api/v1/account/courses/${encodeURIComponent(enrollmentId)}/employment`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function completeAccountCourseLesson(enrollmentId, lessonId) {
  return request(`/api/v1/account/courses/${enrollmentId}/lessons/${lessonId}/complete`, {
    method: "POST",
  });
}

export async function submitAccountCourseLessonQuizAttempt(enrollmentId, lessonId, blockId, answers = {}) {
  return request(`/api/v1/account/courses/${enrollmentId}/lessons/${lessonId}/quiz-attempts/${blockId}`, {
    method: "POST",
    body: JSON.stringify({ answers }),
  });
}

export async function getAccountCourseLessonQuizAttempts(enrollmentId, lessonId, blockId) {
  return request(`/api/v1/account/courses/${enrollmentId}/lessons/${lessonId}/quiz-attempts/${blockId}`);
}

export async function getAccountCourseLessonAssignmentSubmission(enrollmentId, lessonId, blockId) {
  return request(`/api/v1/account/courses/${enrollmentId}/lessons/${lessonId}/assignment-submissions/${blockId}`);
}

export async function completeAccountCourseLessonAssignment(enrollmentId, lessonId, blockId) {
  return request(`/api/v1/account/courses/${enrollmentId}/lessons/${lessonId}/assignment-submissions/${blockId}/complete`, {
    method: "POST",
  });
}

export async function submitAccountCourseLessonAssignmentAnswer(enrollmentId, lessonId, blockId, answerText) {
  return request(`/api/v1/account/courses/${enrollmentId}/lessons/${lessonId}/assignment-submissions/${blockId}/submit`, {
    method: "POST",
    body: JSON.stringify({
      answer_text: answerText || "",
    }),
  });
}

export async function enrollAccountCourse(courseId) {
  return request(`/api/v1/account/courses/${courseId}/enroll`, {
    method: "POST",
  });
}

export async function startAccountCourse(enrollmentId) {
  return request(`/api/v1/account/courses/${enrollmentId}/start`, {
    method: "POST",
  });
}

export async function completeAccountCourse(enrollmentId) {
  return request(`/api/v1/account/courses/${enrollmentId}/complete`, {
    method: "POST",
  });
}

// Legacy CI smoke compatibility marker: export async function getAccountDocuments()
export async function getAccountDocuments(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  if (!query) {
    return request("/api/v1/account/documents");
  }

  return request(`/api/v1/account/documents?${query}`);
}

function extractDownloadFilename(response, fallback = "document.bin") {
  const disposition = response.headers.get("Content-Disposition") || "";
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);

  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch {
      return utf8Match[1];
    }
  }

  const plainMatch = disposition.match(/filename="([^"]+)"/i) || disposition.match(/filename=([^;]+)/i);

  if (plainMatch?.[1]) {
    return plainMatch[1].trim().replace(/^"|"$/g, "");
  }

  return fallback;
}

function normalizeDownloadedFilename(filename, blob) {
  const safeFilename = filename || "document.bin";

  if (blob?.type === "application/pdf" && !safeFilename.toLowerCase().endsWith(".pdf")) {
    return safeFilename.replace(/\.[^./\\]+$/, "") + ".pdf";
  }

  return safeFilename;
}

export async function downloadAccountDocument(documentId) {
  const token = getStoredToken();

  const response = await fetch(buildApiUrl(`/api/v1/account/documents/${documentId}/download`), {
    method: "GET",
    headers: {
      "Accept": "application/pdf, application/octet-stream",
      ...(token ? { "Authorization": `Bearer ${token}` } : {}),
    },
  });

  if (!response.ok) {
    const text = await response.text();
    let data = null;

    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }

    const message = data?.detail || `HTTP ${response.status}`;
    const error = new Error(typeof message === "string" ? message : (message?.message || JSON.stringify(message)));
    error.status = response.status;
    error.payload = data;
    throw error;
  }

  const blob = await response.blob();
  const filename = normalizeDownloadedFilename(
    extractDownloadFilename(response, `document-${documentId}.bin`),
    blob
  );
  const objectUrl = window.URL.createObjectURL(blob);

  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.setTimeout(() => {
      window.URL.revokeObjectURL(objectUrl);
    }, 0);
  }
}

export async function verifyPublicDocument(number) {
  const query = new URLSearchParams({ number });
  return request(`/api/v1/public/documents/verify?${query.toString()}`);
}

export async function checkAdminRbac() {
  return request("/api/v1/admin/rbac-check");
}

export async function getAdminDashboardSummary() {
  return request("/api/v1/admin/dashboard-summary");
}

export async function getAdminWorklistSummary(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/worklist-summary${query ? `?${query}` : ""}`);
}


export async function getAdminLearnerImports(filters = {}) {
  const query = buildQueryString(filters);

  return request(`/api/v1/admin/learner-imports${query}`);
}

export async function getAdminLearnerImportDetail(batchId) {
  return request(`/api/v1/admin/learner-imports/${batchId}`);
}


export async function applyAdminLearnerImport(batchId) {
  return request(`/api/v1/admin/learner-imports/${batchId}/apply`, {
    method: "POST",
  });
}

export async function uploadAdminLearnerImport(file, fields = {}) {
  const formData = new FormData();
  formData.append("file", file);

  Object.entries(fields).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    formData.append(key, value);
  });

  return request("/api/v1/admin/learner-imports", {
    method: "POST",
    body: formData,
  });
}

export async function getHealth() {
  return request("/health");
}

export async function getReady() {
  return request("/api/v1/ready");
}

export function buildQueryString(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return query ? `?${query}` : "";
}

export async function getAdminUsers(filters = {}) {
  const query = buildQueryString(filters);

  return request(`/api/v1/admin/users${query}`);
}

// Pilot D1-D3: administrative learner profile, not the login account.
export async function getAdminLearnerProfile(userId) {
  return request(`/api/v1/admin/users/${encodeURIComponent(userId)}/learner-profile`);
}

export async function updateAdminLearnerProfile(userId, payload) {
  return request(`/api/v1/admin/users/${encodeURIComponent(userId)}/learner-profile`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function getAdminUserDetail(userId) {
  return request(`/api/v1/admin/users/${userId}`);
}

export async function createAdminUser(payload) {
  return request("/api/v1/admin/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminUser(userId, payload) {
  return request(`/api/v1/admin/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function resetAdminUserPassword(userId, password) {
  return request(`/api/v1/admin/users/${userId}/password`, {
    method: "POST",
    body: JSON.stringify({ password }),
  });
}

export async function inviteAdminUser(userId) {
  return request(`/api/v1/admin/users/${userId}/invite`, {
    method: "POST",
  });
}

export async function activateAdminUser(userId) {
  return request(`/api/v1/admin/users/${userId}/activate`, {
    method: "POST",
  });
}

export async function deactivateAdminUser(userId) {
  return request(`/api/v1/admin/users/${userId}/deactivate`, {
    method: "POST",
  });
}

export async function assignAdminUserRole(userId, payload) {
  return request(`/api/v1/admin/users/${userId}/roles`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function removeAdminUserRole(userId, userRoleId) {
  return request(`/api/v1/admin/users/${userId}/roles/${userRoleId}`, {
    method: "DELETE",
  });
}

export async function getAdminOrganizations() {
  return request("/api/v1/admin/organizations");
}

export async function getAdminOrganizationDetail(organizationId) {
  return request(`/api/v1/admin/organizations/${organizationId}`);
}

export async function createAdminOrganization(payload) {
  return request("/api/v1/admin/organizations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminOrganization(organizationId, payload) {
  return request(`/api/v1/admin/organizations/${organizationId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteAdminOrganization(organizationId) {
  return request(`/api/v1/admin/organizations/${organizationId}`, {
    method: "DELETE",
  });
}

export async function getOrgProfile() {
  return request("/api/v1/org/profile");
}

export async function searchOrgUsers(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();
  return request(`/api/v1/org/users${query ? `?${query}` : ""}`);
}


export async function createOrgGroupEnrollments(payload) {
  return request("/api/v1/org/enrollments/group", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getOrgGroupEnrollments(groupId) {
  return request(`/api/v1/org/groups/${groupId}/enrollments`);
}

export async function getOrgEnrollments(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/org/enrollments${query ? `?${query}` : ""}`);
}

export async function deleteOrgGroupEnrollment(groupId, enrollmentId) {
  return request(`/api/v1/org/groups/${groupId}/enrollments/${enrollmentId}`, {
    method: "DELETE",
  });
}

export async function updateOrgProfile(organizationId, payload) {
  return request(`/api/v1/org/profile/${organizationId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function replaceOrgProfileOfferings(organizationId, payload) {
  return request(`/api/v1/org/profile/${organizationId}/offerings`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function replaceOrgProfileSpecialists(organizationId, payload) {
  return request(`/api/v1/org/profile/${organizationId}/specialists`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function replaceOrgProfileRecipientCategories(organizationId, payload) {
  return request(`/api/v1/org/profile/${organizationId}/recipient-categories`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function getOrgLearningGroups(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/org/groups${query ? `?${query}` : ""}`);
}

export async function getOrgLearningGroupDetail(groupId) {
  return request(`/api/v1/org/groups/${groupId}`);
}

export async function createOrgLearningGroup(payload) {
  return request("/api/v1/org/groups", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateOrgLearningGroup(groupId, payload) {
  return request(`/api/v1/org/groups/${groupId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteOrgLearningGroup(groupId) {
  return request(`/api/v1/org/groups/${groupId}`, {
    method: "DELETE",
  });
}

export async function getOrgLearningGroupMembers(groupId) {
  return request(`/api/v1/org/groups/${groupId}/members`);
}

export async function addOrgLearningGroupMember(groupId, payload) {
  return request(`/api/v1/org/groups/${groupId}/members`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function removeOrgLearningGroupMember(groupId, userId) {
  return request(`/api/v1/org/groups/${groupId}/members/${userId}`, {
    method: "DELETE",
  });
}

export async function getAdminRoles() {
  return request("/api/v1/admin/roles");
}

export async function getAdminRoleDetail(roleId) {
  return request(`/api/v1/admin/roles/${roleId}`);
}

export async function createAdminRole(payload) {
  return request("/api/v1/admin/roles", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminRole(roleId, payload) {
  return request(`/api/v1/admin/roles/${roleId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteAdminRole(roleId) {
  return request(`/api/v1/admin/roles/${roleId}`, {
    method: "DELETE",
  });
}

export async function assignAdminRolePermission(roleId, payload) {
  return request(`/api/v1/admin/roles/${roleId}/permissions`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function removeAdminRolePermission(roleId, rolePermissionId) {
  return request(`/api/v1/admin/roles/${roleId}/permissions/${rolePermissionId}`, {
    method: "DELETE",
  });
}

export async function getAdminPermissions() {
  return request("/api/v1/admin/permissions");
}

export async function getAdminPermissionDetail(permissionId) {
  return request(`/api/v1/admin/permissions/${permissionId}`);
}

export async function getAdminAuditEvents(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/audit-events${query ? `?${query}` : ""}`);
}

export async function getAdminAuditEventDetail(auditEventId) {
  return request(`/api/v1/admin/audit-events/${auditEventId}`);
}


export async function getAdminDocuments(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/documents${query ? `?${query}` : ""}`);
}

export async function createAdminDocument(payload) {
  return request("/api/v1/admin/documents", {
    method: "POST",
    body: payload,
  });
}


export async function updateAdminDocument(documentId, payload) {
  return request(`/api/v1/admin/documents/${documentId}`, {
    method: "PATCH",
    body: payload,
  });
}


export async function regenerateAdminDocument(documentId) {
  return request(`/api/v1/admin/documents/${documentId}/regenerate`, {
    method: "POST",
  });
}


export async function getAdminDocumentGenerationEvents(documentId, filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/documents/${documentId}/generation-events${query ? `?${query}` : ""}`);
}


export async function deleteAdminDocument(documentId) {
  return request(`/api/v1/admin/documents/${documentId}`, {
    method: "DELETE",
  });
}


export async function downloadAdminDocumentGenerationEvent(documentId, eventId) {
  const token = getStoredToken();

  const response = await fetch(buildApiUrl(`/api/v1/admin/documents/${documentId}/generation-events/${eventId}/download`), {
    method: "GET",
    headers: {
      "Accept": "application/pdf, application/octet-stream",
      ...(token ? { "Authorization": `Bearer ${token}` } : {}),
    },
  });

  if (!response.ok) {
    const text = await response.text();
    let data = null;

    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }

    const message = data?.detail || `HTTP ${response.status}`;
    const error = new Error(typeof message === "string" ? message : (message?.message || JSON.stringify(message)));
    error.status = response.status;
    error.payload = data;
    throw error;
  }

  const blob = await response.blob();
  const filename = normalizeDownloadedFilename(
    extractDownloadFilename(response, `admin-document-generation-${eventId}.bin`),
    blob
  );
  const objectUrl = window.URL.createObjectURL(blob);

  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.URL.revokeObjectURL(objectUrl);
  }
}


export async function downloadAdminDocument(documentId) {
  const token = getStoredToken();

  const response = await fetch(buildApiUrl(`/api/v1/admin/documents/${documentId}/download`), {
    method: "GET",
    headers: {
      "Accept": "application/pdf, application/octet-stream",
      ...(token ? { "Authorization": `Bearer ${token}` } : {}),
    },
  });

  if (!response.ok) {
    const text = await response.text();
    let data = null;

    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }

    const message = data?.detail || `HTTP ${response.status}`;
    const error = new Error(typeof message === "string" ? message : (message?.message || JSON.stringify(message)));
    error.status = response.status;
    error.payload = data;
    throw error;
  }

  const blob = await response.blob();
  const filename = normalizeDownloadedFilename(
    extractDownloadFilename(response, `admin-document-${documentId}.bin`),
    blob
  );
  const objectUrl = window.URL.createObjectURL(blob);

  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.setTimeout(() => {
      window.URL.revokeObjectURL(objectUrl);
    }, 0);
  }
}


export async function getAdminMintrudLearnPrograms() {
  return request("/api/v1/admin/mintrud/learn-programs");
}


export async function getAdminCourseMintrudPrograms(courseId) {
  return request(
    `/api/v1/admin/courses/${courseId}/mintrud-programs`
  );
}


export async function updateAdminCourseMintrudPrograms(
  courseId,
  mintrudLearnProgramIds
) {
  return request(
    `/api/v1/admin/courses/${courseId}/mintrud-programs`,
    {
      method: "PUT",
      body: JSON.stringify({
        mintrud_learn_program_ids: mintrudLearnProgramIds,
      }),
    }
  );
}


export async function getAdminCourses(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/courses${query ? `?${query}` : ""}`);
}

export async function getAdminCourseDetail(courseId) {
  return request(`/api/v1/admin/courses/${courseId}`);
}

export async function createAdminCourse(payload) {
  return request("/api/v1/admin/courses", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminCourse(courseId, payload) {
  return request(`/api/v1/admin/courses/${courseId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function uploadAdminCourseCover(courseId, file) {
  const body = new FormData();
  body.append("file", file);

  return request(`/api/v1/admin/courses/${courseId}/cover`, {
    method: "POST",
    body,
  });
}

export async function deleteAdminCourseCover(courseId) {
  return request(`/api/v1/admin/courses/${courseId}/cover`, {
    method: "DELETE",
  });
}

export async function activateAdminCourse(courseId) {
  return request(`/api/v1/admin/courses/${courseId}/activate`, {
    method: "POST",
  });
}

export async function deactivateAdminCourse(courseId) {
  return request(`/api/v1/admin/courses/${courseId}/deactivate`, {
    method: "POST",
  });
}

export async function deleteAdminCourse(courseId) {
  return request(`/api/v1/admin/courses/${courseId}`, {
    method: "DELETE",
  });
}

export async function getAdminCourseModules(courseId, filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/courses/${courseId}/modules${query ? `?${query}` : ""}`);
}

export async function createAdminCourseModule(courseId, payload) {
  return request(`/api/v1/admin/courses/${courseId}/modules`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getAdminCourseModuleDetail(moduleId) {
  return request(`/api/v1/admin/course-modules/${moduleId}`);
}

export async function updateAdminCourseModule(moduleId, payload) {
  return request(`/api/v1/admin/course-modules/${moduleId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteAdminCourseModule(moduleId) {
  return request(`/api/v1/admin/course-modules/${moduleId}`, {
    method: "DELETE",
  });
}

export async function getAdminCourseLessons(moduleId, filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/course-modules/${moduleId}/lessons${query ? `?${query}` : ""}`);
}

export async function createAdminCourseLesson(moduleId, payload) {
  return request(`/api/v1/admin/course-modules/${moduleId}/lessons`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getAdminCourseLessonDetail(lessonId) {
  return request(`/api/v1/admin/course-lessons/${lessonId}`);
}

export async function updateAdminCourseLesson(lessonId, payload) {
  return request(`/api/v1/admin/course-lessons/${lessonId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function publishAdminCourseLesson(lessonId) {
  return request(`/api/v1/admin/course-lessons/${lessonId}/publish`, {
    method: "POST",
  });
}

export async function unpublishAdminCourseLesson(lessonId) {
  return request(`/api/v1/admin/course-lessons/${lessonId}/unpublish`, {
    method: "POST",
  });
}

export async function deleteAdminCourseLesson(lessonId) {
  return request(`/api/v1/admin/course-lessons/${lessonId}`, {
    method: "DELETE",
  });
}


export async function getAdminLessonBlocks(lessonId) {
  return request(`/api/v1/admin/course-lessons/${lessonId}/blocks`);
}

export async function createAdminLessonBlock(lessonId, payload) {
  return request(`/api/v1/admin/course-lessons/${lessonId}/blocks`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminLessonBlock(blockId, payload) {
  return request(`/api/v1/admin/lesson-blocks/${blockId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteAdminLessonBlock(blockId) {
  return request(`/api/v1/admin/lesson-blocks/${blockId}`, {
    method: "DELETE",
  });
}

export async function reorderAdminLessonBlocks(lessonId, blocks) {
  return request(`/api/v1/admin/course-lessons/${lessonId}/blocks/reorder`, {
    method: "POST",
    body: JSON.stringify({ blocks }),
  });
}

export async function uploadAdminLessonPresentationAsset(lessonId, file) {
  const formData = new FormData();
  formData.append("file", file);

  return request(`/api/v1/admin/course-lessons/${lessonId}/presentation-assets`, {
    method: "POST",
    body: formData,
  });
}


export async function uploadAdminLessonAudioAsset(lessonId, file) {
  const formData = new FormData();
  formData.append("file", file);

  return request(`/api/v1/admin/course-lessons/${lessonId}/audio-assets`, {
    method: "POST",
    body: formData,
  });
}


export async function uploadAdminLessonImageAsset(lessonId, file) {
  const formData = new FormData();
  formData.append("file", file);

  return request(`/api/v1/admin/course-lessons/${lessonId}/image-assets`, {
    method: "POST",
    body: formData,
  });
}



export async function getAdminEnrollments(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/admin/enrollments${query ? `?${query}` : ""}`);
}

export async function getAdminEnrollmentDetail(enrollmentId) {
  return request(`/api/v1/admin/enrollments/${enrollmentId}`);
}

export async function getAdminEnrollmentQuizAttempts(enrollmentId) {
  return request(`/api/v1/admin/enrollments/${enrollmentId}/quiz-attempts`);
}

export async function getAdminEnrollmentAssignmentSubmissions(enrollmentId) {
  return request(`/api/v1/admin/enrollments/${enrollmentId}/assignment-submissions`);
}

export async function reviewAdminAssignmentSubmission(submissionId, payload) {
  return request(`/api/v1/admin/assignment-submissions/${submissionId}/review`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function createAdminEnrollment(payload) {
  return request("/api/v1/admin/enrollments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function createAdminGroupEnrollments(payload) {
  return request("/api/v1/admin/enrollments/group", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateAdminEnrollment(enrollmentId, payload) {
  return request(`/api/v1/admin/enrollments/${enrollmentId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteAdminEnrollment(enrollmentId) {
  return request(`/api/v1/admin/enrollments/${enrollmentId}`, {
    method: "DELETE",
  });
}


export async function getPublicCourses(filters = {}) {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || `${value}`.trim() === "") {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return request(`/api/v1/public/courses${query ? `?${query}` : ""}`);
}

export async function getPublicCourseDetail(slug) {
  return request(`/api/v1/public/courses/${slug}`);
}
function buildAdminRegistryObligationsPath(
  registry,
  filters = {}
) {
  const params = new URLSearchParams();

  [
    "user_id",
    "course_id",
    "status",
    "q",
    "limit",
    ...(registry === "frdo" ? ["applicability_scope"] : []),
  ].forEach((key) => {
    const value = filters?.[key];

    if (
      value === undefined
      || value === null
      || `${value}`.trim() === ""
    ) {
      return;
    }

    params.set(key, value);
  });

  const query = params.toString();

  return `/api/v1/admin/${registry}/obligations${query ? `?${query}` : ""}`;
}


async function downloadAdminRegistrySubmissionAttempt(
  registry,
  obligationId,
  attemptId
) {
  const downloadOwner = captureAuthSession();
  const token = getStoredToken();

  const response = await fetch(
    buildApiUrl(
      `/api/v1/admin/${registry}/obligations/${obligationId}/attempts/${attemptId}/download`
    ),
    {
      method: "GET",
      headers: {
        "Accept": "application/json, application/xml, text/xml, application/octet-stream",
        ...(token ? { "Authorization": `Bearer ${token}` } : {}),
      },
    }
  );

  if (!response.ok) {
    const text = await response.text();
    let data = null;

    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }

    const message =
      data?.detail
      || `HTTP ${response.status}`;

    const error = new Error(
      typeof message === "string"
        ? message
        : JSON.stringify(message)
    );

    error.status = response.status;
    error.payload = data;

    throw error;
  }

  if (!isCurrentAuthSession(downloadOwner)) throw new Error("Сессия изменилась. Скачивание отменено.");
  const blob = await response.blob();
  if (!isCurrentAuthSession(downloadOwner)) throw new Error("Сессия изменилась. Скачивание отменено.");

  const filename = normalizeDownloadedFilename(
    extractDownloadFilename(
      response,
      `${registry}-submission-${attemptId}.json`
    ),
    blob
  );

  const objectUrl =
    window.URL.createObjectURL(blob);

  try {
    const link =
      document.createElement("a");

    link.href = objectUrl;
    link.download = filename;

    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.setTimeout(() => {
      window.URL.revokeObjectURL(
        objectUrl
      );
    }, 0);
  }
}


export async function getAdminFrdoObligations(
  filters = {}
) {
  return request(
    buildAdminRegistryObligationsPath(
      "frdo",
      filters
    )
  );
}


export async function getAdminFrdoPoClassifierCatalog() {
  return request(
    "/api/v1/admin/frdo/po/classifiers"
  );
}


export async function searchAdminFrdoPoProfessions(
  query = "",
  limit = 50
) {
  const params = new URLSearchParams();

  if (`${query || ""}`.trim()) {
    params.set(
      "q",
      `${query}`.trim()
    );
  }

  params.set(
    "limit",
    `${limit}`
  );

  return request(
    `/api/v1/admin/frdo/po/professions?${params.toString()}`
  );
}


export async function updateAdminFrdoObligationContext(
  obligationId,
  payload
) {
  return request(
    `/api/v1/admin/frdo/obligations/${obligationId}/context`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}


export async function validateAdminFrdoObligation(
  obligationId
) {
  return request(
    `/api/v1/admin/frdo/obligations/${obligationId}/validate`,
    {
      method: "POST",
    }
  );
}


export async function approveAdminFrdoObligation(
  obligationId
) {
  return request(
    `/api/v1/admin/frdo/obligations/${obligationId}/approve`,
    {
      method: "POST",
    }
  );
}


export async function reopenAdminFrdoObligation(
  obligationId
) {
  return request(
    `/api/v1/admin/frdo/obligations/${obligationId}/reopen`,
    {
      method: "POST",
    }
  );
}








export async function getAdminFrdoSubmissionAttempts(
  obligationId
) {
  return request(
    `/api/v1/admin/frdo/obligations/${obligationId}/attempts`
  );
}


export async function downloadAdminFrdoSubmissionAttempt(
  obligationId,
  attemptId
) {
  return downloadAdminRegistrySubmissionAttempt(
    "frdo",
    obligationId,
    attemptId
  );
}


export async function markAdminFrdoSubmissionAttemptSubmitted(
  obligationId,
  attemptId,
  payload = {}
) {
  return request(
    `/api/v1/admin/frdo/obligations/${obligationId}/attempts/${attemptId}/submitted`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}


export async function recordAdminFrdoSubmissionAttemptResult(
  obligationId,
  attemptId,
  payload
) {
  return request(
    `/api/v1/admin/frdo/obligations/${obligationId}/attempts/${attemptId}/result`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}




// Preliminary list only; no creation or submission of protocols.
export async function getAdminMintrudProtocolCandidates(filters = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== null && `${value}`.trim()) {
      params.set(key, String(value));
    }
  }
  const query = params.toString();
  return request(`/api/v1/admin/mintrud/protocol-candidates${query ? `?${query}` : ""}`);
}

export async function getAdminMintrudObligations(
  filters = {}
) {
  return request(
    buildAdminRegistryObligationsPath(
      "mintrud",
      filters
    )
  );
}


export async function validateAdminMintrudObligation(
  obligationId
) {
  return request(
    `/api/v1/admin/mintrud/obligations/${obligationId}/validate`,
    {
      method: "POST",
    }
  );
}


export async function updateAdminMintrudObligationContext(
  obligationId,
  payload
) {
  return request(
    `/api/v1/admin/mintrud/obligations/${obligationId}/context`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}


export async function approveAdminMintrudObligation(
  obligationId
) {
  return request(
    `/api/v1/admin/mintrud/obligations/${obligationId}/approve`,
    {
      method: "POST",
    }
  );
}


export async function reopenAdminMintrudObligation(
  obligationId
) {
  return request(
    `/api/v1/admin/mintrud/obligations/${obligationId}/reopen`,
    {
      method: "POST",
    }
  );
}









export async function prepareAdminMintrudSubmissionBatch(
  obligationIds
) {
  return request(
    "/api/v1/admin/mintrud/batches",
    {
      method: "POST",
      body: JSON.stringify({
        obligation_ids: obligationIds,
      }),
    }
  );
}


export async function getAdminMintrudSubmissionBatches() {
  return request(
    "/api/v1/admin/mintrud/batches"
  );
}




export async function getAdminMintrudSubmissionBatch(
  batchId
) {
  return request(
    `/api/v1/admin/mintrud/batches/${batchId}`
  );
}


export async function recordAdminMintrudSubmissionBatchResult(
  batchId,
  payload
) {
  return request(
    `/api/v1/admin/mintrud/batches/${batchId}/result`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function markAdminMintrudSubmissionBatchImported(
  batchId
) {
  return request(
    `/api/v1/admin/mintrud/batches/${batchId}/imported`,
    {
      method: "POST",
    }
  );
}


export async function markAdminMintrudSubmissionBatchSubmitted(
  batchId,
  payload = {}
) {
  return request(
    `/api/v1/admin/mintrud/batches/${batchId}/submitted`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}


export async function downloadAdminMintrudSubmissionBatch(
  batchId
) {
  const downloadOwner = captureAuthSession();
  const token = getStoredToken();

  const response = await fetch(
    buildApiUrl(
      `/api/v1/admin/mintrud/batches/${batchId}/download`
    ),
    {
      method: "GET",
      headers: {
        "Accept": "application/xml, text/xml, application/octet-stream",
        ...(token ? { "Authorization": `Bearer ${token}` } : {}),
      },
    }
  );

  if (!response.ok) {
    const text = await response.text();
    let data = null;

    try {
      data = text
        ? JSON.parse(text)
        : null;
    } catch {
      data = null;
    }

    const message = (
      data?.detail
      || text
      || `HTTP ${response.status}`
    );

    const error = new Error(
      typeof message === "string"
        ? message
        : JSON.stringify(message)
    );

    error.status = response.status;
    error.payload = data;

    throw error;
  }

  if (!isCurrentAuthSession(downloadOwner)) throw new Error("Сессия изменилась. Скачивание отменено.");
  const blob = await response.blob();
  if (!isCurrentAuthSession(downloadOwner)) throw new Error("Сессия изменилась. Скачивание отменено.");

  const filename = normalizeDownloadedFilename(
    extractDownloadFilename(
      response,
      `mintrud-eisot-batch-${batchId}.xml`
    ),
    blob
  );

  const objectUrl =
    window.URL.createObjectURL(blob);

  try {
    const link =
      document.createElement("a");

    link.href = objectUrl;
    link.download = filename;

    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.setTimeout(() => {
      window.URL.revokeObjectURL(
        objectUrl
      );
    }, 0);
  }
}


export async function getAdminMintrudSubmissionAttempts(
  obligationId
) {
  return request(
    `/api/v1/admin/mintrud/obligations/${obligationId}/attempts`
  );
}


export async function downloadAdminMintrudSubmissionAttempt(
  obligationId,
  attemptId
) {
  return downloadAdminRegistrySubmissionAttempt(
    "mintrud",
    obligationId,
    attemptId
  );
}


export async function markAdminMintrudSubmissionAttemptSubmitted(
  obligationId,
  attemptId,
  payload = {}
) {
  return request(
    `/api/v1/admin/mintrud/obligations/${obligationId}/attempts/${attemptId}/submitted`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}


export async function recordAdminMintrudSubmissionAttemptResult(
  obligationId,
  attemptId,
  payload
) {
  return request(
    `/api/v1/admin/mintrud/obligations/${obligationId}/attempts/${attemptId}/result`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}


// FRDO PO batches: manual registry submission and result reconciliation.
export async function prepareAdminFrdoSubmissionBatch(obligationIds) {
  return request("/api/v1/admin/frdo/batches", {
    method: "POST",
    body: JSON.stringify({ obligation_ids: obligationIds }),
  });
}

export async function getAdminFrdoSubmissionBatches() {
  return request("/api/v1/admin/frdo/batches");
}

export async function getAdminFrdoSubmissionBatch(batchId) {
  return request(`/api/v1/admin/frdo/batches/${batchId}`);
}

export async function markAdminFrdoSubmissionBatchSubmitted(batchId, payload) {
  return request(`/api/v1/admin/frdo/batches/${batchId}/submitted`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function recordAdminFrdoSubmissionBatchResults(batchId, payload) {
  return request(`/api/v1/admin/frdo/batches/${batchId}/results`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function downloadAdminFrdoSubmissionBatch(batchId) {
  const owner = captureAuthSession();
  const accessToken = getStoredToken();
  const response = await fetch(
    buildApiUrl(`/api/v1/admin/frdo/batches/${batchId}/download`),
    {
      method: "GET",
      headers: {
        Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
    }
  );

  if (!response.ok) {
    const raw = await response.text();
    let payload = null;
    try {
      payload = raw ? JSON.parse(raw) : null;
    } catch {
      payload = null;
    }
    const detail = payload?.detail || raw || `HTTP ${response.status}`;
    const error = new Error(
      typeof detail === "string" ? detail : JSON.stringify(detail)
    );
    error.status = response.status;
    error.payload = payload;
    throw error;
  }

  if (!isCurrentAuthSession(owner)) throw new Error("Сессия изменилась. Скачивание отменено.");
  const blob = await response.blob();
  if (!isCurrentAuthSession(owner)) throw new Error("Сессия изменилась. Скачивание отменено.");
  const filename = normalizeDownloadedFilename(
    extractDownloadFilename(response, `frdo-po-batch-${batchId}.xlsx`),
    blob
  );
  const objectUrl = window.URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.setTimeout(() => window.URL.revokeObjectURL(objectUrl), 0);
  }
}

// P3.3D.3: linked protocol information for a single Mintrud obligation.
// READ ONLY: a draft never populates or authorizes registry context.
export async function getAdminMintrudLinkedProtocols(obligationId) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/by-obligation/${encodeURIComponent(obligationId)}`);
}

// Draft-only protocol planning. Does not approve/export or confirm a commission check.
export async function listAdminMintrudProtocolDrafts(courseId = "") {
  const params = new URLSearchParams();
  if (courseId) params.set("course_id", courseId);
  const query = params.toString();
  return request(`/api/v1/admin/mintrud/protocol-drafts${query ? `?${query}` : ""}`);
}

export async function createAdminMintrudProtocolDraft(payload) {
  return request("/api/v1/admin/mintrud/protocol-drafts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}


// Update unsigned drafts only. Manually entered preliminary results are never exported.
export async function updateAdminMintrudProtocolDraft(draftId, payload) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(draftId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

// Read-only snapshot of the saved project; does not sign or export any data.
export async function getAdminMintrudProtocolDraftPrintPreview(draftId) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(draftId)}/print-preview`);
}


// Server-authoritative completeness check; unlike the client-only preliminary check.
export async function getAdminMintrudProtocolRecordingReadiness(protocolId) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(protocolId)}/recording-readiness`);
}

// Explicit human attestation. Does NOT sign a protocol or publish registry records.
export async function recordAdminMintrudProtocolCommissionCheck(protocolId, payload) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(protocolId)}/record-check`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// P3.3C: read-only comparison. No Mintrud context mutations or exports.
export async function getAdminMintrudProtocolRegistryReconciliation(protocolId) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(protocolId)}/registry-reconciliation`);
}


// P3.3D: guarded filling of missing context fields from a recorded protocol.
// It does not approve, generate XML, or submit anything to EISOT.
export async function syncAdminMintrudProtocolRegistryFields(protocolId, payload) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(protocolId)}/registry-sync`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// Paper-original attestation and private, authenticated scan access.
export const getAdminMintrudProtocol = id => request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(id)}`, { cache: "no-store" });
export const confirmAdminMintrudSignature = (id, payload) => request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(id)}/confirm-signature`, { method: "POST", body: JSON.stringify(payload) });
export function uploadAdminMintrudScan(id, file) {
  const body = new FormData(); body.append("file", file);
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(id)}/signed-scan`, { method: "POST", body });
}
let authGeneration = 0;
let observedAuthToken;
let authEventsInstalled = false;
const pendingPrivateDownloads = new Set();
function invalidateAuthSession() {
  ++authGeneration;
  for (const cancel of [...pendingPrivateDownloads]) cancel();
}
function notifyAuthChange() {
  observedAuthToken = (typeof sessionStorage === "undefined" ? "" : getStoredToken()) || "";
  invalidateAuthSession();
  if (typeof window !== "undefined") window.dispatchEvent(new Event("obrportal-auth-change"));
}
export function captureAuthSession() {
  if (!authEventsInstalled && typeof window !== "undefined") {
    window.addEventListener("storage", () => { captureAuthSession(); });
    authEventsInstalled = true;
  }
  const currentToken = (typeof sessionStorage === "undefined" ? "" : getStoredToken()) || "";
  if (observedAuthToken !== currentToken) { observedAuthToken = currentToken; invalidateAuthSession(); }
  return { generation: authGeneration, accessToken: currentToken, token: currentToken || null };
}
export function isCurrentAuthSession(owner) {
  const current = captureAuthSession();
  return owner?.generation === current.generation && (owner.accessToken ?? owner.token) === current.accessToken;
}
export async function downloadAdminMintrudScan(id) {
  const owner = captureAuthSession(), controller = new AbortController();
  let objectUrl = null, link = null, clicked = false;
  function release() {
    if (objectUrl) { URL.revokeObjectURL(objectUrl); objectUrl = null; }
    link?.remove(); pendingPrivateDownloads.delete(cancel);
  }
  function cancel() { controller.abort(); release(); }
  function ensureCurrent() {
    if (controller.signal.aborted || !isCurrentAuthSession(owner)) {
      cancel(); throw new DOMException("Download session changed", "AbortError");
    }
  }
  pendingPrivateDownloads.add(cancel);
  try {
    ensureCurrent();
    const response = await fetch(buildApiUrl(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(id)}/signed-scan`), {
      signal: controller.signal, headers: { ...(owner.accessToken ? { Authorization: `Bearer ${owner.accessToken}` } : {}) },
    });
    ensureCurrent();
    if (!response.ok) { const error = new Error("Не удалось скачать скан. Проверьте доступ и состояние хранилища."); error.status = response.status; throw error; }
    const blob = await response.blob(); ensureCurrent();
    const suffix = { "application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png" }[blob.type] || "bin";
    objectUrl = URL.createObjectURL(blob); ensureCurrent();
    link = document.createElement("a"); link.href = objectUrl; link.download = `signed-protocol-${id}.${suffix}`;
    document.body.appendChild(link); ensureCurrent(); link.click(); clicked = true;
  } finally {
    if (clicked) setTimeout(release, 1000); else release();
  }
}
export async function getMintrudUiPermissions() {
  const result = await request("/api/v1/auth/me/permissions", { cache: "no-store" });
  return [result?.mintrud?.read === true ? "mintrud.read" : null,
    result?.mintrud?.write === true ? "mintrud.write" : null].filter(Boolean);
}

// P8 GET-only diagnostics; the caller supplies cancellation and a bounded timeout.
export function getAdminMintrudProtocolCatalog(filters = {}, options = {}) {
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== '' && value != null));
  return request(`/api/v1/admin/mintrud/protocol-drafts/catalog?${query}`, { ...options, method: 'GET' });
}
export function getAdminMintrudProtocolComposition(id, options = {}) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(id)}/participants`, { ...options, method: 'GET' });
}
export function getAdminMintrudProtocolExportPreview(id, options = {}) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(id)}/export-preview`, { ...options, method: 'GET' });
}
export function getAdminMintrudProtocolDraft(id, options = {}) {
  return request(`/api/v1/admin/mintrud/protocol-drafts/${encodeURIComponent(id)}`, { ...options, method: 'GET' });
}

export const getAdminMintrudExportReadiness = id => request(`/api/v1/admin/mintrud/obligations/${encodeURIComponent(id)}/export-readiness`, { cache: "no-store" });
export const getAdminMintrudExportStatus = () => request("/api/v1/admin/mintrud/export-status", { cache: "no-store" });
export const getAdminMintrudLocalReview = (id) => request(`/api/v1/admin/mintrud/local-workflow/obligations/${id}`);
export const confirmAdminMintrudLocalReview = (id, payload) => request(`/api/v1/admin/mintrud/local-workflow/obligations/${id}/confirm`, { method: "POST", body: JSON.stringify(payload) });
export const reconcileAdminMintrudMissingApplicability = (id, payload) => request(`/api/v1/admin/mintrud/local-workflow/obligations/${encodeURIComponent(id)}/reconcile-applicability`, { method: "POST", body: JSON.stringify(payload) });
export const getRegistryAutomaticApplicability = (registry, id) => request(
  `/api/v1/admin/${encodeURIComponent(registry)}/obligations/${encodeURIComponent(id)}/applicability`,
  { cache: "no-store" },
);
export const confirmRegistryAutomaticApplicability = (registry, id, payload) => request(
  `/api/v1/admin/${encodeURIComponent(registry)}/obligations/${encodeURIComponent(id)}/applicability/confirm-auto`,
  { method: "POST", body: JSON.stringify(payload) },
);

// Read-only status is independent of the closed draft/write release gate.
export const competitionEntryApi = createCompetitionEntryApi((path, options) => {
  if (!captureAuthSession().token) {
    const error = new Error("Authentication required"); error.status = 401;
    return Promise.reject(error);
  }
  return request(path, options);
});

// Prepared real authenticated transport; closed independently of server gate.
export const competitionDraftApi = createCompetitionDraftApi((path, options) => {
  if (!COMPETITION_CABINET_ENABLED) {
    return Promise.reject(Object.assign(new Error("competition_draft_not_enabled"), { status: 503 }));
  }
  return request(path, options);
});

export const getAdminMintrudMissingApplicabilityPreview = (parameters = {}) => {
  const query = new URLSearchParams(Object.entries(parameters).filter(([, value]) => value !== undefined));
  return request(`/api/v1/admin/mintrud/local-workflow/missing-applicability-preview?${query}`, { cache: 'no-store' });
};

// Registration requests remain bound to the session that loaded consent.
export async function competitionAccountRegistrationRequest(
  owner,
  { method = "GET", data, signal, requestedRole } = {},
) {
  const token = owner?.accessToken;

  function ensureCurrent() {
    if (
      signal?.aborted ||
      !token ||
      !isCurrentAuthSession(owner)
    ) {
      throw Object.assign(
        new Error("Authentication required or changed"),
        { status: 401 },
      );
    }
  }

  ensureCurrent();

  if (!["GET", "POST"].includes(method)) {
    throw new Error("Unsupported registration method");
  }

  let result;

  try {
    result = await request(
      "/api/v1/competitions/distant-teacher/workspace/registration" +
        (method === "GET" && requestedRole ? "?" + new URLSearchParams({ requested_role: requestedRole }) : ""),
      {
        method,
        signal,
        cache: "no-store",
        redirect: "error",
        headers: {
          Authorization: `Bearer ${token}`,
        },
        ...(method === "POST"
          ? { body: JSON.stringify(data) }
          : {}),
      },
    );
  } catch (error) {
    ensureCurrent();
    throw error;
  }

  ensureCurrent();

  return result;
}

// Versioned local competition transport. Authorization stays server-side.
export const competitionWorkspaceApi = createCompetitionWorkspaceApi(request, async (path) => {
  const owner = captureAuthSession();
  const token = owner.accessToken || owner.token;

  function ensureCurrent() {
    if (
      !token ||
      (owner.accessToken && owner.token && owner.accessToken !== owner.token) ||
      !isCurrentAuthSession(owner)
    ) {
      throw Object.assign(new Error("Authentication required or changed"), { status: 401 });
    }
  }

  ensureCurrent();

  const response = await fetch(buildApiUrl(path), {
    method: "GET",
    cache: "no-store",
    redirect: "error",
    headers: { Authorization: `Bearer ${token}` }
  });

  ensureCurrent();

  if (!response.ok) {
    throw Object.assign(new Error("Download unavailable"), {
      status: response.status
    });
  }

  const blob = await response.blob();
  ensureCurrent();

  const fallback = path.endsWith("/document")
    ? "TEST-competition-result.txt"
    : "competition-material.txt";

  const supplied = String(extractDownloadFilename(response, fallback) || fallback);
  const basename = supplied.split(/[\\/]/).pop() || fallback;

  const cleaned = Array.from(basename, ch =>
    ch.charCodeAt(0) < 32 || ch.charCodeAt(0) === 127 ? "_" : ch
  ).join("").replace(/[<>:"|?*]/g, "_").trim();

  const filename = !cleaned || cleaned === "." || cleaned === ".."
    ? fallback
    : cleaned;

  const url = URL.createObjectURL(blob);
  let link;

  try {
    ensureCurrent();
    link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.hidden = true;
    document.body.appendChild(link);
    ensureCurrent();
    link.click();
  } finally {
    link?.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
});

export async function committeeRegistrationRequest(
  owner,
  { kind, id, query, data, key, signal } = {},
) {
  const root =
    "/api/v1/competitions/distant-teacher/workspace";

  const token = owner?.accessToken;

  function ensureCurrent() {
    if (
      signal?.aborted ||
      !token ||
      !isCurrentAuthSession(owner)
    ) {
      throw Object.assign(
        new Error("Authentication session changed"),
        { status: 401 },
      );
    }
  }

  ensureCurrent();

  let path;
  let method = "GET";

  if (kind === "list") {
    const params = new URLSearchParams(query);
    path = root + "/registration-forms?" + params;
  } else if (kind === "detail") {
    if (typeof id !== "string" || !id) {
      throw new Error("Missing registration ID");
    }
    path = root + "/registration-forms/" + encodeURIComponent(id) +
      (query ? "?" + new URLSearchParams(query) : "");
  } else if (kind === "decision") {
    if (typeof id !== "string" || !id || !key) {
      throw new Error("Missing decision identity");
    }
    path = root + "/memberships/" + encodeURIComponent(id);
    method = "PUT";
  } else {
    throw new Error("Unsupported registration operation");
  }

  let result;

  try {
    result = await request(path, {
      method,
      signal,
      cache: "no-store",
      redirect: "error",
      headers: {
        Authorization: `Bearer ${token}`,
        ...(method === "PUT"
          ? { "Idempotency-Key": key }
          : {}),
      },
      ...(method === "PUT"
        ? { body: JSON.stringify(data) }
        : {}),
    });
  } catch (error) {
    ensureCurrent();
    throw error;
  }

  ensureCurrent();

  return result;
}
