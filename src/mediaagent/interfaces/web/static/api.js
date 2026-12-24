import { confirmDialog } from './confirm.js';
import { plain, setLanguage, t, taskError } from './strings.js';

let csrf = '';
const tokenPaths = new Set(['/api/auth/state', '/api/auth/login', '/api/auth/setup']);
let requestNumber = 0;
let lastLanguageRequest = 0;

function syncLanguage(headers, number) {
  const language = headers.get('Content-Language');
  const preference = headers.get('X-UI-Language');
  if (!['en', 'zh-CN'].includes(language) || !['auto', 'en', 'zh'].includes(preference)) return;
  // A slow response from before a settings change must not undo a more recent one.
  if (number < lastLanguageRequest) return;
  lastLanguageRequest = number;
  const root = document.documentElement;
  if (root.lang === language && root.dataset.language === preference) return;
  setLanguage(language);
  root.lang = language;
  root.dataset.language = preference;
  window.dispatchEvent(new Event('language-changed'));
}

export async function request(path, body, signal) {
  const options = { credentials: 'same-origin', signal, headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    options.method = 'POST';
    const upload = body instanceof Blob;
    options.headers['Content-Type'] = upload ? 'application/octet-stream' : 'application/json';
    options.headers['X-CSRF-Token'] = csrf;
    options.body = upload ? body : JSON.stringify(body);
  }
  return send(path, options, true);
}

async function send(path, options, canConfirm) {
  const number = ++requestNumber;
  const { signal } = options;
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    if (signal?.aborted) throw error;
    throw { code: 'network_error', message: t('networkError') };
  }
  const data = await response.json().catch(() => undefined);
  signal?.throwIfAborted();
  if (data !== undefined && (response.ok || typeof data?.error?.code === 'string')) {
    syncLanguage(response.headers, number);
  }
  if (!response.ok) {
    const code = typeof data?.error?.code === 'string' ? data.error.code : 'request_failed';
    const message = typeof data?.error?.message === 'string' ? data.error.message : t('invalidResponse');
    if (code === 'confirmation_required' && response.status === 403 && canConfirm && path !== '/api/auth/confirm') {
      const verify = password => request('/api/auth/confirm', { password }, signal);
      await confirmDialog({ verify, errorText }, signal);
      signal?.throwIfAborted();
      return send(path, options, false);
    }
    if (code === 'plan_impact' && response.status === 409 && /^[a-f0-9]{64}$/.test(data.error.token)) {
      await confirmDialog({ warning: message }, signal);
      signal?.throwIfAborted();
      options.headers['X-Plan-Impact'] = data.error.token;
      return send(path, options, true);
    }
    // Login and setup already display credential errors on the relevant public form.
    if (response.status === 401 && !tokenPaths.has(path)) {
      window.dispatchEvent(new CustomEvent('signin-required', { detail: message }));
    }
    throw { code, message, field: data?.error?.field, reason: data?.error?.reason,
      redirect: data?.error?.redirect, explanation: data?.error?.explanation };
  }
  if (data === undefined) throw { code: 'invalid_response', message: t('invalidResponse') };
  if (tokenPaths.has(path)) csrf = response.headers.get('X-CSRF-Token') || '';
  if (options.headers['X-Plan-Impact']) window.dispatchEvent(new Event('plans-invalidated'));
  if (['/api/capabilities/approve_setup', '/api/capabilities/rollback_setup'].includes(path)) {
    window.dispatchEvent(new Event('proposal-saved'));
  }
  return data;
}

export function errorText(error) {
  if (error.code === 'busy') return t('workerBusy');
  if (error.code === 'tmm_busy') return t('tmmBusy');
  if (error.field === 'tmm.visible_root') {
    return typeof error.reason === 'string' && error.reason || taskError(error.code);
  }
  return plain(error.message);
}

export const invoke = (name, args, signal) => request('/api/capabilities/' + name, args, signal);
