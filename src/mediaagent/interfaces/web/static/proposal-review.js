import { html, useEffect, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { Credential } from './credentials.js';
import { ConfigGuideLink, TechnicalDetails } from './ui.js';
import { credentialTitle, label, t } from './strings.js';
import { describe, ReviewStatus, Rows, useReview } from './review-ui.js';

export function ProposalReview({ id, changed }) {
  const review = useReview(signal => invoke('get_setup_proposal', { proposal_id: id }, signal), changed);
  const [saved, setSaved] = useState('');
  const proposal = review.data;
  useEffect(() => {
    const focus = () => { setSaved(''); review.run(); };
    window.addEventListener('focus', focus);
    return () => window.removeEventListener('focus', focus);
  }, []);
  async function refresh(reference) {
    const updated = await review.reload();
    setSaved(reference || '');
    return updated;
  }
  function action(name) {
    review.run(async signal => {
      const result = await invoke(name, { proposal_id: id }, signal);
      setSaved('');
      return label('proposalStatus', result.status);
    });
  }
  if (!proposal) return html`<${ReviewStatus} review=${review} />`;
  const waiting = proposal.status === 'NEEDS_APPROVAL';
  const stale = proposal.status === 'NEEDS_RECREATION';
  const fields = waiting ? proposal.credentials.filter(field => !field.in_use && (!field.provided || field.reference === saved)) : [];
  return html`<${ReviewStatus} review=${review} /><section class="panel"><h2>${proposal.key}</h2>
    <p><code>${id}</code> · ${label('proposalStatus', proposal.status)}</p>
    <${TechnicalDetails} rows=${[[t('statusCode'), proposal.status]]} />
    <${ConfigGuideLink} kind=${proposal.key.split(':')[0]} />
    ${stale && html`<p role="status"><span>${t('recreateProposal')}</span> <a href="#/chat">${t('recreateChat')}</a></p>`}
    <${Rows} caption=${t('changes')} columns=${['settingKey','before','after']}
      rows=${proposal.comparison.map(row => ({ key: row.key, cells: [row.key,
        ...[row.before, row.after].map(value => row.credential ? label('credentialStatus', value) : describe(value))] }))} />
    ${fields.length > 0 && html`<section class="credentials"><h3>${credentialTitle(proposal.after.kind, proposal.after.name)}</h3>
      <p class="credential-hint">${t('credentialHint')}</p>
      ${proposal.after.kind === 'tmm' && html`<small>${t('scrapeHint')}</small>`}
      ${fields.map(item => html`<${Credential} key=${item.reference} field=${item.field} provided=${item.provided}
        reference=${item.reference} signal=${review.signal} refresh=${refresh} />`)}</section>`}
    <div class="review-actions">
      ${waiting && html`<button class="primary" disabled=${review.busy || proposal.credentials.some(field => !field.provided && !field.in_use)}
        onClick=${() => action('approve_setup')}>${t('verifyApprove')}</button>`}
      ${(waiting || stale && !proposal.active) && html`<button disabled=${review.busy} onClick=${() => action('discard_setup')}>${t('discard')}</button>`}
      ${proposal.can_rollback && html`<button disabled=${review.busy} onClick=${() => action('rollback_setup')}>${t('rollbackProposal')}</button>`}
    </div></section>`;
}
