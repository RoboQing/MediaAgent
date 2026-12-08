import { html, useEffect, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke, request } from './api.js';
import { credentialTitle, label, t } from './strings.js';
import { Notice } from './ui.js';

const readProposal = (id, signal) => invoke('get_setup_proposal', { proposal_id: id }, signal);

function Credential({ id, field, reference, signal }) {
  const [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      if (!submitted) {
        const input = event.currentTarget.elements.credential;
        const pending = request('/api/private/' + encodeURIComponent(reference), { value: input.value }, signal);
        input.value = '';
        await pending;
        setSubmitted(true);
      }
      const proposal = await readProposal(id, signal);
      if (proposal.credentials.some(item => item.reference === reference && item.provided === true)) {
        setConfirmed(true);
      } else {
        setSubmitted(false);
        setError(t('credentialMissing'));
      }
    } catch (failure) {
      if (!signal.aborted) setError(errorText(failure));
    } finally {
      setBusy(false);
    }
  }

  const caption = label('credentialField', field);
  if (confirmed) return html`<p class="credential-card" role="status">✓ ${caption} · ${t('credentialSaved')}</p>`;
  const username = field === 'username';
  return html`<form class="credential-card" onSubmit=${submit}>
    <label class="field">${caption}
      ${!submitted && html`<input type=${username ? 'text' : 'password'} name="credential"
        autoComplete=${username ? 'username' : field === 'password' ? 'new-password' : 'off'} required disabled=${busy} />`}
    </label>
    <${Notice} message=${error} />
    <button disabled=${busy}>${busy ? t('saving') : submitted ? t('confirmCredential') : t('saveCredential')}</button>
  </form>`;
}

export function ProposalCredentials({ id, signal }) {
  const [proposal, setProposal] = useState(null);
  const [error, setError] = useState('');

  async function load() {
    setError('');
    try {
      const data = await readProposal(id, signal);
      setProposal({
        title: credentialTitle(data.after.kind, data.after.name),
        fields: data.credentials.filter(item => item.provided === false),
      });
    } catch (failure) {
      if (!signal.aborted) setError(errorText(failure));
    }
  }
  useEffect(() => { load(); }, [id]);

  if (!proposal?.fields.length && !error) return null;
  return html`<section class="credentials"><h3>${proposal?.title ?? t('credential')}</h3>
    ${proposal && html`<p class="credential-hint">${t('credentialHint')}</p>`}
    <${Notice} message=${error} />
    ${error && html`<button onClick=${load}>${t('retry')}</button>`}
    ${proposal?.fields.map(item => html`<${Credential} key=${item.reference} id=${id} field=${item.field}
      reference=${item.reference} signal=${signal} />`)}
  </section>`;
}
