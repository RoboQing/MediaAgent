import { confirmDialog } from './confirm.js';
import { label, t, taskError } from './strings.js';

let csrf = '';
const tokenPaths = new Set(['/api/auth/state', '/api/auth/login', '/api/auth/setup']);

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
    throw { code, message, redirect: data?.error?.redirect, explanation: data?.error?.explanation };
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
  if (error.code === 'tmm_busy') return label('message', error.code);
  if (error.message?.startsWith('tmm.visible_root: ')) {
    const reason = error.message.slice('tmm.visible_root: '.length);
    return /[㐀-鿿]/.test(reason) ? reason : taskError(error.code);
  }
  return error.code === 'rate_limited' ? t('rateLimited') : label('message', error.message);
}

export const invoke = (name, args, signal) => request('/api/capabilities/' + name, args, signal);
