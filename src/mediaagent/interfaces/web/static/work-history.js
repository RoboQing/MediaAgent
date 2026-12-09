import { html, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { label, plain, t } from './strings.js';
import { canRevertSettings, RedirectPrompt, useRedirect } from './settings/fields.js';
import { describe, JobLink, ReviewStatus, RollbackAction, route, Rows, useReview, when } from './review-ui.js';

const size = 20;
const tabs = ['jobs', 'goals', 'changes', 'setupProposals', 'audit'];
const jobStates = ['READY', 'RUNNING', 'WAITING_EVENT', 'NEEDS_APPROVAL', 'NEEDS_INPUT', 'FAILED', 'DRY_RUN', 'COMPLETED', 'CANCELLED'];

async function loadHistory(tab, page, status, signal) {
  const names = { jobs: 'list_jobs', goals: 'list_goals', changes: 'settings_history', setupProposals: 'list_setup_proposals', audit: 'list_audit' };
  const args = { limit: size + 1, offset: page * size };
  if (tab === 'jobs' && status) args.status = status;
  const entries = await invoke(names[tab], args, signal);
  const rows = entries.slice(0, size);
  const plans = {};
  if (tab === 'jobs') {
    const ids = new Set(rows.map(job => job.plan).filter(Boolean));
    await Promise.all(Array.from(ids, async id => { plans[id] = await invoke('get_plan', { plan_id: id }, signal); }));
  }
  const settings = tab === 'changes' ? (await invoke('settings_show', {}, signal)).settings : {};
  const proposals = {};
  if (tab === 'changes') {
    const ids = new Set(rows.map(row => row.proposal_id).filter(Boolean));
    await Promise.all(Array.from(ids, async id => {
      try {
        proposals[id] = (await invoke('get_setup_proposal', { proposal_id: id }, signal)).can_rollback;
      } catch (err) {
        if (err.code !== 'not_found') throw err;
      }
    }));
  }
  return { rows, more: entries.length > size, plans, settings, proposals };
}

function HistoryList({ tab, page, status, move, changed }) {
  const review = useReview(signal => loadHistory(tab, page, status, signal), changed);
  const redirect = useRedirect();
  if (!review.data) return html`<${ReviewStatus} review=${review} />`;
  const { rows, plans, settings, proposals } = review.data;
  const revert = (name, args) => review.run(async signal => {
    await invoke(name, args, signal);
    return t('reverted');
  });
  function cells(row) {
    switch (tab) {
      case 'jobs': {
        const plan = plans[row.plan];
        const reversible = ['applied', 'applying', 'rolling_back'].includes(plan?.status);
        const ownsPlan = plan?.executing_job === row.id && !['DRY_RUN', 'CANCELLED'].includes(row.status);
        return [html`<${JobLink} job=${row} />`, label('job', row.status), label('step', row.step), when(row.updated),
          html`${plan?.executing_job && html`<small>${t('executingJob')} · ${plan.executing_job}</small>`}
            ${reversible && ownsPlan && html`<${RollbackAction} planId=${plan.id} jobId=${row.id} review=${review} />`}
            ${reversible && !plan.executing_job && html`<${RollbackAction} planId=${plan.id} text=${t('unknownOwnerRollback')} review=${review} />`}`];
      }
      case 'goals':
        return [html`<a href=${route('goals', row.id)}>${plain(row.objective)}</a>`, label('job', row.status), row.child_count, row.pending_count, when(row.created)];
      case 'setupProposals':
        return [html`<a href=${route('proposals', row.id)}>${plain(row.key)} <small>${row.id}</small></a>`,
          label('proposalStatus', row.status), when(row.created), row.can_rollback && html`<button disabled=${review.busy}
            onClick=${() => revert('rollback_setup', { proposal_id: row.id })}>${t('rollbackProposal')}</button>`];
      case 'audit':
        return [when(row.at), plain(row.interface), plain(row.action),
          html`${plain(row.subject)} ${row.rollback_plan && html`<${RollbackAction} planId=${row.rollback_plan}
            text=${t('unknownOwnerRollback')} review=${review} />`}`, t(row.confirmation_used ? 'yes' : 'no')];
      case 'changes': {
        const keys = row.keys || [];
        const source = row.source === 'legacy' ? t('legacy') : row.action === 'rollback_setup' ? t('rollbackProposal') : row.credential_subject ? t('credentialChange')
          : label('historySource', row.source);
        function value(key, raw) {
          if (settings[key]?.credential || /(?:password|username|key|token)_(?:env|file)$/.test(key)) {
            return label('credentialStatus', !raw ? 'missing' : key.endsWith('_env') ? 'from_env' : 'set');
          }
          return describe(raw);
        }
        const undo = ack => review.run(async signal =>
          await redirect.write('settings_revert', { entry_id: row.id }, signal, ack) && t('reverted'));
        return [when(row.time), html`<div>${source}<small>${plain(row.interface)}</small></div>`,
          keys.length ? html`<details><summary>${keys.join(', ')}</summary>
            ${keys.map(key => html`<p><code>${key}</code>${value(key, row.before?.[key])} → ${value(key, row.after?.[key])}</p>`)}</details>` : plain(row.action),
          row.proposal_id ? html`<div><a href=${route('proposals', row.proposal_id)}>${t('proposalDetail')}</a>
            ${proposals[row.proposal_id] && row.action !== 'rollback_setup' && html`<button disabled=${review.busy}
              onClick=${() => revert('rollback_setup', { proposal_id: row.proposal_id })}>${t('rollbackProposal')}</button>`}</div>` :
            canRevertSettings(row, settings) && html`<button disabled=${review.busy} onClick=${() => undo()}>${t('revert')}</button>
              ${redirect.pending?.entry_id === row.id && html`<${RedirectPrompt} redirect=${redirect}
                busy=${review.busy} confirm=${undo} />`}`];
      }
    }
  }
  const columns = { jobs: ['jobs','status','step','updated','action'], goals: ['goals','status','subtasks','openDecisions','created'],
    changes: ['time','changeSource','changes','action'], setupProposals: ['subject','status','created','action'],
    audit: ['time','interface','action','subject','passwordVerified'] }[tab];
  return html`<${ReviewStatus} review=${review} /><${Rows} caption=${t(tab)} columns=${columns}
    rows=${rows.map(row => ({ key: row.id, cells: cells(row) }))} />
    <div class="review-actions"><button disabled=${page === 0 || review.busy} onClick=${() => move(page - 1)}>${t('newer')}</button>
      <button disabled=${!review.data.more || review.busy} onClick=${() => move(page + 1)}>${t('older')}</button></div>`;
}

export function WorkHistory({ changed }) {
  const [tab, setTab] = useState('jobs');
  const [page, move] = useState(0);
  const [status, setStatus] = useState('');
  return html`<section class="panel"><div class="review-actions" role="group" aria-label=${t('historyFilters')}>
    ${tabs.map(key => html`<button aria-pressed=${tab === key} onClick=${() => { setTab(key); move(0); }}>${t(key)}</button>`)}
    </div>${tab === 'jobs' && html`<label class="field">${t('status')}
      <select aria-label=${t('status')} value=${status} onChange=${e => { setStatus(e.currentTarget.value); move(0); }}>
        <option value="">${t('allStates')}</option>${jobStates.map(value => html`<option value=${value}>${label('job', value)}</option>`)}
      </select></label>`}
    <${HistoryList} key=${[tab, page, status].join('/')} tab=${tab} page=${page} status=${status} move=${move} changed=${changed} />
  </section>`;
}
