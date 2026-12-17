import { html, useEffect, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { Credential } from './credentials.js';
import { ConfigGuideLink, TechnicalDetails } from './ui.js';
import { credentialTitle, label, proposalReview, t } from './strings.js';
import { HistoryComparison } from './settings/fields.js';
import { ReviewStatus, useReview } from './review-ui.js';

const draftChanges = new EventTarget();

export function ProposalReview({ id, changed, inSettings }) {
  return html`<${ProposalCard} key=${id} id=${id} changed=${changed} inSettings=${inSettings} />`;
}

function ProposalCard({ id, changed, inSettings }) {
  const review = useReview(signal => invoke('get_setup_proposal', { proposal_id: id }, signal), changed);
  const [selected, setEditing] = useState('');
  const proposal = review.data;
  const { signal } = review;
  const notifyPeers = () => draftChanges.dispatchEvent(new CustomEvent(id, { detail: signal }));
  useEffect(() => {
    const focus = () => review.run();
    window.addEventListener('focus', focus, { signal });
    window.addEventListener('proposal-saved', focus, { signal });
    draftChanges.addEventListener(id, event => {
      if (event.detail !== signal) review.run();
    }, { signal });
  }, []);
  async function refresh(reference) {
    notifyPeers();
    const updated = await review.reload();
    if (reference) setEditing(current => current === reference ? '' : current);
    return updated;
  }
  function action(name) {
    review.run(async signal => {
      const result = await invoke(name, { proposal_id: id }, signal);
      if (name === 'discard_setup') notifyPeers();
      setEditing('');
      const check = result.verification;
      const tested = check?.summary || proposalReview.results[check];
      return [tested, label('proposalStatus', result.status)].filter(Boolean).join(' ');
    });
  }
  if (!proposal) return html`<${ReviewStatus} review=${review} />`;
  const waiting = proposal.status === 'NEEDS_APPROVAL';
  const stale = proposal.status === 'NEEDS_RECREATION';
  const fields = proposal.credentials.filter(item => proposal.private_fields.includes(item.field));
  const editing = fields.find(item => item.reference === selected)?.reference;
  function edit(reference) {
    review.clearResult();
    setEditing(reference);
  }
  return html`<section class="panel" aria-label=${id}><h2>${proposal.key}</h2>
    <p><code>${id}</code> · ${label('proposalStatus', proposal.status)}</p>
    <${TechnicalDetails} rows=${[[t('statusCode'), proposal.status]]} />
    <${ConfigGuideLink} kind=${proposal.key.split(':')[0]} />
    ${stale && html`<p role="status"><span>${t('recreateProposal')}</span>
      ${!inSettings && html`<a href="#/chat">${t('recreateChat')}</a>`}</p>`}
    <p>${proposal.effect}</p>
    ${proposal.review.keys.length > 0 && html`<${HistoryComparison} row=${proposal.review} />`}
    ${proposal.address && html`<p><strong>${proposal.address}</strong></p>`}
    ${fields.length > 0 && html`<section class="credentials"><h3>${credentialTitle(proposal.after.kind, proposal.after.name)}</h3>
      <p class="credential-hint">${t('credentialHint')}</p>
      ${proposal.after.kind === 'tmm' && html`<small>${t('scrapeHint')}</small>`}
      ${fields.map(item => html`<${Credential} key=${item.reference} field=${item.field} provided=${item.provided}
        reference=${item.reference} editing=${editing} edit=${edit} signal=${review.signal} refresh=${refresh} />`)}</section>`}
    ${waiting && html`<p>${proposal.test} ${proposalReview.save}</p>`}
    <div class="review-actions">
      ${waiting && html`<button class="primary" disabled=${review.busy || !!editing || proposal.credentials.some(field => !field.provided && !field.in_use)}
        onClick=${() => action('approve_setup')}>${t('verifyApprove')}</button>`}
      ${proposal.can_discard && html`<button disabled=${review.busy} onClick=${() => action('discard_setup')}>${t('discard')}</button>`}
      ${proposal.can_rollback && html`<button disabled=${review.busy} onClick=${() => action('rollback_setup')}>${t('rollbackProposal')}</button>`}
    </div><${ReviewStatus} review=${review} focus /></section>`;
}
