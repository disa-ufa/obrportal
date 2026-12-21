-- Run only during WF-2B.2, as the schema owner, on the verified local database.
-- Caller must supply the deployment fence, transaction and backup.
GRANT SELECT (applications_enabled), UPDATE (applications_enabled)
ON TABLE public.competition_workspace_settings TO obrportal_m4p9_login;
