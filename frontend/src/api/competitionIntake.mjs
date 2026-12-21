const ACTIVE = new Set(['registration', 'review']);

export function withIntakeClock(data, receivedAt = Date.now()) {
  if (!data?.configuration) return data;
  return { ...data, configuration: { ...data.configuration, intakeReceivedAt: receivedAt } };
}

export function intakeServerNow(cfg, now = Date.now()) {
  const server = Date.parse(cfg?.evaluated_at);
  const received = cfg?.intakeReceivedAt;
  if (!Number.isFinite(server) || !Number.isFinite(received) || !Number.isFinite(now) || now < received) return NaN;
  return server + now - received;
}

export function intakeWindowOpen(cfg, now = Date.now()) {
  const start = Date.parse(cfg?.applications_open_at);
  const end = Date.parse(cfg?.applications_close_at);
  const clock = intakeServerNow(cfg, now);
  return cfg?.applications_enabled === true && ACTIVE.has(cfg.status) &&
    Number.isFinite(start) && Number.isFinite(end) && start <= clock && clock < end;
}
