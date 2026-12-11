export function entryFixture(mode = "none") {
  const data = {
    competition_exists: true, competition_status: "registration", timezone: "Asia/Yekaterinburg",
    applications_open_at: "2026-11-29T12:00:00Z", applications_close_at: "2026-12-01T12:00:00Z",
    evaluated_at: "2026-11-30T12:00:00Z", memberships: [], admission_verified: false,
    role_scope_state: "membership_unverified", application_status: null,
    ui: { state: "admission_not_verified", reason: "competition.admission_not_verified", registration_open: true,
      can_view_own_application: false, can_start_application: false, can_update_draft: false,
      can_upload_materials: false, can_submit_application: false },
  };
  if (["pending", "approved", "rejected", "revoked", "unconfirmed", "existing", "closed"].includes(mode)) {
    data.memberships = [{ role_code: "competition_participant", state: ["existing", "closed", "unconfirmed"].includes(mode) ? "approved" : mode }];
  }
  if (["approved", "existing", "closed"].includes(mode)) {
    data.admission_verified = true; data.role_scope_state = "roles_confirmed_read_only";
    data.ui.state = "eligible_read_only"; data.ui.reason = "competition.backend_not_qualified";
  }
  if (mode === "unconfirmed") data.role_scope_state = "no_competition_role";
  if (mode === "existing") { data.application_status = "submitted"; data.ui.state = "existing_application_read_only"; data.ui.can_view_own_application = true; }
  if (mode === "closed") { data.competition_status = "review"; data.ui.registration_open = false; data.ui.state = "registration_closed"; }
  if (mode === "unconfigured") {
    Object.assign(data, { competition_exists: false, competition_status: null, timezone: null,
      applications_open_at: null, applications_close_at: null, role_scope_state: null });
    data.ui.state = "competition_unconfigured"; data.ui.reason = "competition.not_configured"; data.ui.registration_open = false;
  }
  return data;
}
