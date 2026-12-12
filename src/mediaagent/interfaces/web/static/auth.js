import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { request, errorText } from './api.js';
import { Brand, Notice, useModal } from './ui.js';
import { pageTitle, t } from './strings.js';

function Field({ name, title, type = 'text', complete, minimum, hint, command }) {
  return html`<label class="field">
    <span>${title}</span>
    <input name=${name} type=${type} autoComplete=${complete} required minLength=${minimum}
      aria-describedby=${hint ? name + '-hint' : undefined} />
    ${hint && html`<small id=${name + '-hint'}>${hint}</small>`}
  </label>${command && html`<details><summary>${t('technicalDetails')}</summary><p>${t('setupCommandHint')}</p><code>${command}</code></details>`}`;
}

function Credentials({ page, onSuccess, onCancel }) {
  const setup = page === 'setup';
  const change = page === 'password';
  const login = page === 'login';
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const password = fields.get('password');
    if (!login && Array.from(password).length < 10) return setError(t('minLength'));
    if (!login && password !== fields.get('confirm')) return setError(t('mismatch'));

    const body = change
      ? { current_password: fields.get('current_password'), new_password: password }
      : { username: fields.get('username'), password };
    if (setup) body.setup_code = fields.get('setup_code');
    if (login) body.remember = fields.has('remember');
    setError('');
    setBusy(true);
    try {
      await request('/api/auth/' + page, body);
      onSuccess();
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setBusy(false);
    }
  }

  return html`<form method="post" onSubmit=${submit}>
    ${change
      ? html`<${Field} name="current_password" title=${t('currentPassword')} type="password" complete="current-password" />`
      : html`<${Field} name="username" title=${t('username')} complete="username" />`}
    <${Field} name="password" title=${change ? t('newPassword') : t('password')} type="password"
      complete=${login ? 'current-password' : 'new-password'} minimum=${login ? undefined : 10}
      hint=${login ? undefined : t('minLength')} />
    ${!login && html`<${Field} name="confirm" title=${t('confirm')} type="password" complete="new-password" minimum=${10} />`}
    ${setup && html`<${Field} name="setup_code" title=${t('setupCode')} complete="one-time-code" hint=${t('setupHint')} command=${t('setupCommand')} />`}
    ${login && html`<label class="check"><input type="checkbox" name="remember" />${t('remember')}</label>`}
    <${Notice} message=${error} />
    <div class="form-actions">
      ${change && html`<button type="button" onClick=${onCancel}>${t('cancel')}</button>`}
      <button type="submit" class="primary" disabled=${busy}>
        ${busy ? t('saving') : change ? t('changePassword') : pageTitle(page)}
      </button>
    </div>
  </form>`;
}

export function LanHttpNotice() {
  const hostname = location.hostname.toLowerCase().replace(/\.$/, '');
  const loopback = hostname === 'localhost' || hostname.endsWith('.localhost') || hostname === '[::1]'
    || /^127(?:\.\d{1,3}){3}$/.test(hostname);
  return location.protocol === 'http:' && !loopback ? html`<p>${t('lanHttpNotice')}</p>` : null;
}

export function AuthPage({ page, message, onSuccess }) {
  const heading = useRef(null);
  useEffect(() => { heading.current.focus(); }, [page]);
  return html`<main class="auth-layout"><section class="auth-panel">
    <${Brand} /><h1 tabindex="-1" ref=${heading}>${pageTitle(page)}</h1>
    ${message && html`<p role="status">${message}</p>`}
    <${LanHttpNotice} />
    <${Credentials} page=${page} onSuccess=${onSuccess} />
    ${page === 'login' && html`<p>${t('resetHint')}</p>`}
  </section></main>`;
}

export function PasswordDialog({ onClose, onSuccess }) {
  const ref = useModal();
  return html`<dialog ref=${ref} aria-labelledby="password-title" onCancel=${onClose}>
    <h2 id="password-title">${t('changePassword')}</h2><p>${t('passwordHint')}</p>
    <${Credentials} page="password" onCancel=${onClose} onSuccess=${onSuccess} />
  </dialog>`;
}
