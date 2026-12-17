import { html, useState } from './vendor/htm-preact.module.js';
import { errorText, request } from './api.js';
import { label, proposalReview, t } from './strings.js';
import { reveal } from './ui.js';

export function Credential({ field, reference, provided, editing, edit, signal, refresh }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const input = event.currentTarget.elements.credential;
      const pending = request('/api/private/' + encodeURIComponent(reference), { value: input.value }, signal);
      input.value = '';
      await pending;
      const proposal = await refresh(reference);
      if (proposal?.credentials.some(item => item.reference === reference && !item.provided && !item.in_use)) {
        setError(t('credentialMissing'));
      }
    } catch (failure) {
      if (!signal.aborted) {
        setError(errorText(failure));
        try { await refresh(); } catch (err) { if (!signal.aborted) setError(errorText(err)); }
      }
    } finally {
      setBusy(false);
    }
  }

  const caption = label('credentialField', field);
  if (provided && editing !== reference) return html`<div class="credential-card">
    <span role="status">✓ ${caption} · ${t('credentialSaved')}</span>
    <button type="button" disabled=${!!editing} onClick=${() => edit(reference)}>${proposalReview.edit}${caption}</button></div>`;
  const username = field === 'username';
  return html`<form class="credential-card" onSubmit=${submit}>
    <label class="field">${caption}
      <input type=${username ? 'text' : 'password'} name="credential" ref=${provided ? reveal : null}
        autoComplete=${username ? 'username' : field === 'password' ? 'new-password' : 'off'} required disabled=${busy} />
    </label>
    ${error && html`<p role="alert" class="notice" ref=${reveal} tabindex="-1">${error}</p>`}
    <button disabled=${busy}>${busy ? t('saving') : t('saveCredential')}</button>
    ${provided && html`<button type="button" disabled=${busy} onClick=${() => edit('')}>${t('cancel')}</button>`}
  </form>`;
}
