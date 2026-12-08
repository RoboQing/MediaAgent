import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke, request } from './api.js';
import { credentialTitle, label, t } from './strings.js';
import { Notice } from './ui.js';

const readProposal = (id, signal) => invoke('get_setup_proposal', { proposal_id: id }, signal);

function Credential({ field, reference, provided, signal, refresh }) {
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
        await refresh();
      }
    } finally {
      setBusy(false);
    }
  }

  const caption = label('credentialField', field);
  if (provided) return html`<p class="credential-card" role="status">✓ ${caption} · ${t('credentialSaved')}</p>`;
  const username = field === 'username';
  return html`<form class="credential-card" onSubmit=${submit}>
    <label class="field">${caption}
      <input type=${username ? 'text' : 'password'} name="credential"
        autoComplete=${username ? 'username' : field === 'password' ? 'new-password' : 'off'} required disabled=${busy} />
    </label>
    <${Notice} message=${error} />
    <button disabled=${busy}>${busy ? t('saving') : t('saveCredential')}</button>
  </form>`;
}

export function ProposalCredentials({ id, signal }) {
  const [proposal, setProposal] = useState(null);
  const [error, setError] = useState('');

  const latest = useRef(0);
  async function load(savedReference) {
    const sequence = ++latest.current;
    setError('');
    try {
      const data = await readProposal(id, signal);
      if (signal.aborted || sequence !== latest.current) return;
      setProposal({
        title: credentialTitle(data.after.kind, data.after.name),
        fields: data.status === 'NEEDS_APPROVAL'
          ? data.credentials.filter(item => item.in_use === false &&
            (item.provided === false || (item.provided === true && item.reference === savedReference))) : [],
      });
      return data;
    } catch (failure) {
      if (!signal.aborted && sequence === latest.current) {
        setProposal(null);
        setError(errorText(failure));
      }
    }
  }
  useEffect(() => {
    const refresh = () => load();
    refresh();
    window.addEventListener('focus', refresh);
    return () => {
      window.removeEventListener('focus', refresh);
      latest.current++;
    };
  }, [id, signal]);

  if (!proposal?.fields.length && !error) return null;
  return html`<section class="credentials"><h3>${proposal?.title ?? t('credential')}</h3>
    ${proposal && html`<p class="credential-hint">${t('credentialHint')}</p>`}
    <${Notice} message=${error} />
    ${error && html`<button onClick=${load}>${t('retry')}</button>`}
    ${proposal?.fields.map(item => html`<${Credential} key=${item.reference} provided=${item.provided} field=${item.field}
      reference=${item.reference} signal=${signal} refresh=${load} />`)}
  </section>`;
}
