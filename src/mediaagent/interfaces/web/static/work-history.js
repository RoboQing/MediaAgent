import { ListMonitor, useListPage } from './list-monitor.js';
import { html, useRef, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { goalStatus, label, mentionsScrape, plain, problemText, t } from './strings.js';
import { readSettings, saveSettings } from './settings/revision.js';
import { canRevertSettings, RedirectPrompt, useRedirect } from './settings/fields.js';
import { Disclosure, PlanInfo, reveal, TechnicalDetails } from './ui.js';
import { ActionResult, describe, JobLink, ReviewStatus, RollbackAction, route, Rows, useReview, when } from './review-ui.js';

const size = 20;
const tabs = ['jobs', 'goals', 'changes', 'setupProposals', 'audit'];
const jobStates = ['READY', 'RUNNING', 'WAITING_EVENT', 'NEEDS_APPROVAL', 'NEEDS_INPUT', 'FAILED', 'DRY_RUN', 'COMPLETED', 'CANCELLED'];

function auditCaption(action) {
  if (action === 'skip_scrape') return t('skippedScrape');
  const [state, reason] = action.split(':');
  if (/^\d+$/.test(state)) {
    const operation = label('planState', reason, '');
    return operation && t('auditOperation')(Number(state), operation);
  }
  const text = problemText(reason || state) || (reason && label('step', reason, ''));
  const status = label('job', state === 'failed' ? 'FAILED' : state, label('planState', state, ''));
  return [status, text].filter(Boolean).join(' · ');
}

function auditAction(action) {
  const caption = auditCaption(action);
  return caption ? html`${caption} <${TechnicalDetails} rows=${[[t('action'), action]]} />` : plain(action);
}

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
  const settings = tab === 'changes' ? (await readSettings(() => invoke('settings_show', {}, signal), signal)).settings : {};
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

function HistoryList({ tab, page, status, source, update, changed }) {
  const review = useReview(signal => loadHistory(tab, page, status, signal), changed, tab);
  // A status filter or a new history entry can remove the initiating row on reload.
  // Keep its position for the outcome even when its original button disappears.
  const position = useRef(0);
  const redirect = useRedirect();
  const pageData = useListPage(tab === 'jobs' ? 'historyJobs' : tab, review);
  const { rows, plans, settings, proposals } = pageData || {};
  function run(action, at) {
    position.current = rows.findIndex(row => row.id === at);
    return review.run(action, at);
  }
  const revert = (at, name, args) => run(async signal => {
    await invoke(name, args, signal);
    return t('reverted');
  }, at);
  let explained = false;
  function firstPlan(visible) {
    if (!visible || explained) return false;
    explained = true;
    return true;
  }
  function cells(row) {
    const at = row.id;
    const actionText = key => t(review.busy && review.origin === at ? 'reverting' : key);
    switch (tab) {
      case 'jobs': {
        const plan = plans[row.plan];
        const reversible = ['applied', 'applying', 'rolling_back'].includes(plan?.status);
        const ownsPlan = plan?.executing_job === row.id && !['DRY_RUN', 'CANCELLED'].includes(row.status);
        return [html`<${JobLink} job=${row} />`, plain(row.status_text), html`${label('step', row.step)}${firstPlan(['plan', 'apply', 'rollback'].includes(row.step)) && html`<${PlanInfo} />`}`, when(row.updated),
          html`${plan?.executing_job && html`<small>${t('executingJob')} · ${plan.executing_job}</small>`}
            ${reversible && ownsPlan && html`<${RollbackAction} explainPlan=${firstPlan(true)} planId=${plan.id} jobId=${row.id} review=${review} run=${run} at=${at} />`}
            ${reversible && !plan.executing_job && html`<${RollbackAction} explainPlan=${firstPlan(true)} planId=${plan.id} text=${t('unknownOwnerRollback')} review=${review} run=${run} at=${at} />`}`];
      }
      case 'goals':
        return [html`<a href=${route('goals', row.id)}>${plain(row.objective)}</a>`, goalStatus(row.status), row.child_count, row.pending_count, when(row.created)];
      case 'setupProposals':
        return [html`<a href=${route('proposals', row.id)}>${plain(row.key)} <small>${row.id}</small></a>`,
          label('proposalStatus', row.status), when(row.created), row.can_rollback && html`<button disabled=${review.busy}
            onClick=${() => revert(at, 'rollback_setup', { proposal_id: row.id })}>${actionText('rollbackProposal')}</button>`];
      case 'audit':
        return [when(row.at), plain(row.interface), auditAction(row.action),
          html`${plain(row.subject)} ${row.rollback_plan && html`<${RollbackAction} explainPlan=${firstPlan(true)} planId=${row.rollback_plan}
            text=${t('unknownOwnerRollback')} review=${review} run=${run} at=${at} />`}`, t(row.confirmation_used ? 'yes' : 'no')];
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
        const undo = ack => run(async signal =>
          await saveSettings(expected_revision => redirect.write('settings_revert', { entry_id: row.id, expected_revision }, signal, ack)) && t('reverted'), at);
        return [when(row.time), html`<div>${source}<small>${plain(row.interface)}</small></div>`,
          keys.length ? html`<${Disclosure} title=${keys.join(', ')}>
            ${keys.map(key => html`<p><code>${key}</code>${value(key, row.before?.[key])} → ${value(key, row.after?.[key])}</p>`)}</${Disclosure}>` : plain(row.action),
          row.proposal_id ? html`<div><a href=${route('proposals', row.proposal_id)}>${t('proposalDetail')}</a>
            ${proposals[row.proposal_id] && row.action !== 'rollback_setup' && html`<button disabled=${review.busy}
              onClick=${() => revert(at, 'rollback_setup', { proposal_id: row.proposal_id })}>${actionText('rollbackProposal')}</button>`}</div>` :
            canRevertSettings(row, settings) && html`<button disabled=${review.busy} onClick=${() => undo()}>${actionText('revert')}</button>
              ${redirect.pending?.entry_id === row.id && html`<div ref=${reveal} tabindex="-1"><${RedirectPrompt} redirect=${redirect}
                busy=${review.busy} confirm=${undo} /></div>`}`];
      }
    }
  }
  const columns = { jobs: ['jobs','status','step','updated','action'], goals: ['goals','status','subtasks','openDecisions','created'],
    changes: ['time','changeSource','changes','action'], setupProposals: ['subject','status','created','action'],
    audit: ['time','interface','action','subject','passwordVerified'] }[tab];
  const loading = !rows && review.busy;
  const tableRows = rows?.map(row => ({ key: row.id, cells: cells(row),
    detail: review.origin === row.id && html`<${ActionResult} review=${review} at=${row.id} />`,
    href: tab === 'jobs' ? route('jobs', row.id) : tab === 'goals' ? route('goals', row.id) : undefined }));
  const missing = review.origin != null && review.origin !== 'refresh' && !rows?.some(row => row.id === review.origin);
  const retained = missing && html`<${ActionResult} review=${review} at=${review.origin} />`;
  if (retained && tableRows?.length) {
    const index = Math.max(0, Math.min(position.current, tableRows.length) - 1);
    tableRows[index].detail = retained;
  }
  return html`<section class="panel"><div class="review-actions" role="group" aria-label=${t('historyFilters')}>
    ${tabs.map(key => html`<button aria-pressed=${tab === key} disabled=${tab === key && loading}
      onClick=${() => update(key, 0, status, key)}>${t(source === key && loading ? 'loading' : key)}</button>`)}
    </div>${tab === 'jobs' && html`<label class="field">${t('status')}
      <select aria-label=${t('status')} value=${status} disabled=${loading && source === 'filter'} onChange=${e => update(tab, 0, e.currentTarget.value, 'filter')}>
        <option value="">${t(loading && source === 'filter' && !status ? 'loading' : 'allStates')}</option>${jobStates.map(value => html`<option value=${value}>${loading && source === 'filter' && value === status ? t('loading') : label('job', value)}</option>`)}
      </select></label>`}
    ${(page || pageData?.more || loading && source === 'newer') ? html`<div class="review-actions">
      <button disabled=${!page || review.busy} onClick=${() => update(tab, page - 1, status, 'newer')}>${t(loading && source === 'newer' ? 'loading' : 'newer')}</button>
      <button disabled=${!pageData?.more || review.busy} onClick=${() => update(tab, page + 1, status, 'older')}>${t(loading && source === 'older' ? 'loading' : 'older')}</button></div>` : null}
    ${(tab === 'jobs' && rows?.some(mentionsScrape) || tab === 'audit' && rows?.some(row => auditCaption(row.action).includes(label('step', 'scrape')))) && html`<small>${t('scrapeHint')}</small>`}
    <${ReviewStatus} review=${review} focus=${!!source} />
    ${rows && html`<div class="history-results" tabindex="-1" ref=${source && !review.busy && !review.origin ? reveal : null}><${Rows} caption=${t(tab)} columns=${columns}
      rows=${tableRows} />${!tableRows.length && retained}</div>`}
  </section>`;
}

export function WorkHistory({ changed }) {
  const [query, setQuery] = useState({ tab: 'jobs', page: 0, status: '', version: 0 });
  function update(tab, page, status, source) {
    setQuery({ tab, page, status, source, version: query.version + 1 });
  }
  return html`<${ListMonitor}><${HistoryList} key=${query.version} ...${query} update=${update} changed=${changed} /></${ListMonitor}>`;
}
