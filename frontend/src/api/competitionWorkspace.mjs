const ROOT = '/api/v1/competitions/distant-teacher/workspace';

export const COMPETITION_STAGE_LABELS = Object.freeze({ draft: 'Подготовка', registration: 'Приём заявок', review: 'Рассмотрение и оценивание', final: 'Утверждение результатов', closed: 'Завершён', archived: 'Архив' });
export const COMPETITION_STATE_LABELS = Object.freeze({ pending: 'Ожидает решения', approved: 'Одобрено', rejected: 'Отклонено', revoked: 'Допуск отозван', draft: 'Черновик', submitted: 'Подана', under_review: 'На рассмотрении', admitted: 'Допущена', withdrawn: 'Отозвана' });

export function workspaceError(error) {
  if (error?.status === 401) return 'Сеанс завершён. Войдите в ОбрПортал повторно.';
  if (error?.status === 403) return 'Нет подтверждённых полномочий в этом конкурсе.';
  if (error?.status === 404) return 'Запись не найдена или недоступна вашей учётной записи.';
  if (error?.status === 409) {
    const reason = error.payload?.detail ?? error.message;
    if (reason === 'competition.reviews_incomplete') {
      return 'Откройте «Конкурсные работы». Рассмотрите все поданные заявки и завершите оценивание всех допущенных работ.';
    }
    if (reason === 'competition.intake_must_be_closed') return 'Закройте приём заявок перед переходом к утверждению результатов.';
    return 'Данные или этап изменились. Обновите страницу и проверьте версию, допуск, сроки, согласие и материалы.';
  }
  if (error?.status === 413) return 'Превышен допустимый размер материалов.';
  if (error?.status === 415) return 'Для локального теста принимаются только текстовые файлы UTF-8 (.txt).';
  if (error?.status === 422) return 'Проверьте обязательные поля, сроки, диапазон баллов и причину решения.';
  return 'Не удалось завершить операцию. Обновите данные; при повторе тот же запрос будет проверен сервером на дублирование.';
}

export function createCompetitionWorkspaceApi(request, download) {
  const pending = new Map();
  async function send(method, path, data, extra = {}) {
    const signature = method + path + JSON.stringify(data ?? null) + (extra.fingerprint ?? '');
    const id = pending.get(signature) ?? crypto.randomUUID(); pending.set(signature, id);
    const result = await request(path, { method, cache: 'no-store',
      ...(data === undefined ? {} : { body: JSON.stringify(data) }),
      ...extra.options, headers: { 'Idempotency-Key': id, ...extra.options?.headers } });
    pending.delete(signature); return result;
  }
  return Object.freeze({
    capabilities: () => request('/api/v1/competition-workspace/capabilities', { cache: 'no-store' }),
    overview: () => request(ROOT, { cache: 'no-store' }),
    publicConfiguration: () => request('/api/v1/competitions/distant-teacher/public-configuration', { cache: 'no-store' }),
    create: body => send('POST', '/api/v1/competition-workspace/competitions', body),
    configure: body => send('PUT', ROOT + '/configuration', body),
    installTestConsent: () => send('POST', ROOT + '/test-consent'),
    requestMembership: role => send('POST', ROOT + '/memberships', { role }),
    memberships: () => request(ROOT + '/memberships', { cache: 'no-store' }),
    expertCandidates: q => request(ROOT + '/expert-candidates?' + new URLSearchParams({ q }), { cache: 'no-store' }),
    appointExpert: user_id => send('POST', ROOT + '/expert-memberships', { user_id }),
    decideMembership: (id, body) => send('PUT', ROOT + '/memberships/' + encodeURIComponent(id), body),
    history: id => request(ROOT + '/memberships/' + encodeURIComponent(id) + '/history', { cache: 'no-store' }),
    application: () => request(ROOT + '/application', { cache: 'no-store' }),
    draft: body => send('PUT', ROOT + '/application/draft', body),
    consent: () => request(ROOT + '/consent', { cache: 'no-store' }),
    acceptConsent: revision_id => send('POST', ROOT + '/application/consent', { revision_id, accepted: true }),
    packageReadiness: (options = {}) => request(ROOT + '/package-readiness', { cache: 'no-store', ...options }),
    packageDetails: () => request(ROOT + '/package-details', { cache: 'no-store' }),
    savePackageDetails: body => send('PUT', ROOT + '/package-details', body),
    materialOperations: (options = {}) => request(ROOT + '/material-operations', { cache: 'no-store', ...options }),
    materialSlots: () => request(ROOT + '/material-slots', { cache: 'no-store' }),
    materialOperation: id => request(ROOT + '/material-operations/' + encodeURIComponent(id), { cache: 'no-store' }),
    previewMaterial: (id, page = 1) => download(ROOT + '/material-versions/' + encodeURIComponent(id) + '/previews/' + page),
    materials: () => request(ROOT + '/materials', { cache: 'no-store' }),
    versions: id => request(ROOT + '/materials/' + encodeURIComponent(id) + '/versions', { cache: 'no-store' }),
    async upload(file, slot, version) {
      if (!file.size || file.size > 500 * 1024 * 1024) throw Object.assign(new Error('Invalid material size'), { status: 413 });
      const body = await file.arrayBuffer();
      const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', body))].map(x => x.toString(16).padStart(2, '0')).join('');
      const query = new URLSearchParams({ filename: file.name, slot, expected_version: String(version) });
      return send('POST', ROOT + '/materials?' + query, undefined, { fingerprint: hash, options: { body, headers: { 'Content-Type': file.type || 'application/octet-stream' } } });
    },
    downloadMaterial: id => download(ROOT + '/material-versions/' + encodeURIComponent(id) + '/content'),
    submit: expected_version => send('POST', ROOT + '/application/submit', { expected_version }),
    applications: (q = '', status = '') => request(ROOT + '/applications?' + new URLSearchParams({ q, ...(status ? { status } : {}) }), { cache: 'no-store' }),
    detail: id => request(ROOT + '/applications/' + encodeURIComponent(id), { cache: 'no-store' }),
    expertDetail: id => request(ROOT + '/applications/' + encodeURIComponent(id) + '?view=expert', { cache: 'no-store' }),
    review: (id, body) => send('PUT', ROOT + '/applications/' + encodeURIComponent(id) + '/review', body),
    assign: (id, expert_id) => send('POST', ROOT + '/applications/' + encodeURIComponent(id) + '/assignments', { expert_id }),
    assignments: () => request(ROOT + '/assignments', { cache: 'no-store' }),
    score: (id, body) => send('PUT', ROOT + '/assignments/' + encodeURIComponent(id), body),
    result: () => request(ROOT + '/result', { cache: 'no-store' }),
    preview: (progress = false) => request(ROOT + '/results/preview' + (progress === true ? '?progress=true' : ''), { cache: 'no-store' }),
    publish: () => send('POST', ROOT + '/results/publish'),
    publicResults: () => request('/api/v1/competitions/distant-teacher/published-results', { cache: 'no-store' }),
    resultDocument: () => download(ROOT + '/result/document'),
  });
}
