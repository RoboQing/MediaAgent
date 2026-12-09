import { html, render, useLayoutEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { t } from './strings.js';
import { Notice } from './ui.js';

function Confirmation({ verify, errorText, cancel, done }) {
  const ref = useRef(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useLayoutEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const password = event.currentTarget.elements.password;
    setBusy(true);
    setError('');
    try {
      const pending = verify(password.value);
      password.value = '';
      await pending;
    } catch (failure) {
      setBusy(false);
      setError(errorText(failure));
      password.focus();
      return;
    }
    done();
  }

  return html`<dialog ref=${ref} class="confirm-dialog" aria-label=${t('confirmAdmin')} onCancel=${cancel}>
    <h2>${t('confirmAdmin')}</h2>
    <form method="post" onSubmit=${submit}>
      <label class="field">${t('currentPassword')}
        <input name="password" type="password" autoComplete="current-password" required autoFocus />
      </label>
      <${Notice} message=${error} />
      <div class="form-actions">
        <button type="button" onClick=${cancel}>${t('cancel')}</button>
        <button class="primary" disabled=${busy}>${t('confirmContinue')}</button>
      </div>
    </form>
  </dialog>`;
}

export async function confirmPassword(verify, errorText, signal) {
  signal?.throwIfAborted();
  const host = document.body.appendChild(document.createElement('div'));
  let cancel;
  try {
    await new Promise((resolve, reject) => {
      cancel = () => reject({ code: 'confirmation_cancelled', message: t('confirmCancelled') });
      signal?.addEventListener('abort', cancel, { once: true });
      window.addEventListener('signin-required', cancel);
      render(html`<${Confirmation} verify=${verify} errorText=${errorText} cancel=${cancel} done=${resolve} />`, host);
    });
  } finally {
    signal?.removeEventListener('abort', cancel);
    window.removeEventListener('signin-required', cancel);
    render(null, host);
    host.remove();
  }
}
