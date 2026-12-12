import { ListMonitor, useListPage } from './list-monitor.js';
import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { ConfigGuideLink, Explanation, reveal, TechnicalDetails } from './ui.js';
import { approvalMode, goalStatus, label, mentionsScrape, problemText, plain, t } from './strings.js';
import { ActionResult, failureText, JobLink, PlanDecision, ReviewStatus, RollbackAction, route, Rows, useReview, when } from './review-ui.js';

function BatchConfirmation({ jobs, invalid, close, approve, busy }) {
  return html`<div role="group" data-batch-confirm tabindex="-1" ref=${reveal} aria-label=${t('approveSelected')}>
    <h2>${t('approveSelected')}</h2><ul>${jobs.map(job => html`<li>${plain(job.title)} · ${job.plan.slice(0, 12)} ·
      ${approvalMode(job.resolved_policy, job.mode_override)}</li>`)}</ul>
    ${invalid.map(job => html`<p role="status">${t('approvalChanged')(plain(job.title), job.id)}</p>`)}
    <p>${t('writesToLibrary')} · ${jobs.filter(job => job.resolved_policy.execution === 'apply').length}</p>
    <button disabled=${busy} onClick=${close}>${t('cancel')}</button><button disabled=${busy} aria-disabled=${invalid.length > 0} onClick=${() => { if (!invalid.length) approve(); }}>${t(busy ? 'approving' : 'approve')}</button></div>`;
}

const pageSize = 20;
// Failed tasks first: they stop until someone acts. The server orders its counts the same way.
const groups = { failed: 'failedJobs', jobs: 'organization', proposals: 'setupProposals', decisions: 'goalProposals' };

function PendingJobs({ jobs, review, watched }) {
  const trigger = useRef(null);
  const [selection, select] = useState([]);
  const [results, setResults] = useState([]);
  const [confirming, confirm] = useState(false);
  watched.current = selection;
  const current = [...review.data.rows, ...review.data.offPage];
  const selected = selection.filter(previous => current.some(job => job.id === previous.id && job.plan === previous.plan
    && job.status === 'NEEDS_APPROVAL' && !job.mode_changed && job.resolved_policy.execution === previous.resolved_policy.execution));
  useEffect(() => {
    if (!confirming && selected.length !== selection.length) {
      select(selected);
      confirm(false);
    }
  }, [review.data, confirming]);
  function batch(signal) {
    return invoke('approve_jobs', { job_ids: selected.map(job => job.id),
      expected_plan_ids: Object.fromEntries(selected.map(job => [job.id, job.plan])),
      expected_executions: Object.fromEntries(selected.map(job => [job.id, job.resolved_policy.execution])) }, signal).then(rows => {
      setResults(rows);
      select([]);
      const busy = rows.find(row => row.error?.code === 'busy');
      if (busy) throw busy.error;
      return t('batchFinished');
    });
  }
  return html`<button class="primary" ref=${trigger} disabled=${confirming || review.busy || !selected.length} onClick=${() => { review.clearResult(); setResults([]); confirm(true); }}>
    ${t('approveSelected')} (${selected.length})</button>
    ${confirming && html`<${BatchConfirmation} jobs=${selection} invalid=${selection.filter(job => !selected.includes(job))} close=${() => { confirm(false); reveal(trigger.current); }}
      busy=${review.busy} approve=${() => review.run(async signal => {
        try { return await batch(signal); } finally { confirm(false); }
      }, 'batch')} />`}
    <${ActionResult} review=${review} at="batch">
      ${!review.error && results.length > 0 && html`<ul aria-label=${t('batchResults')}>${results.map(row => html`<li key=${row.id}>
        <a href=${route('jobs', row.id)}>${row.id}</a> · ${row.status ? label('job', row.status) : failureText(row.error)}
        ${row.status === 'DRY_RUN' && t('dryApproved')}</li>`)}</ul>`}
    </${ActionResult}>
    <${Rows} caption=${t('organization')} columns=${['select', 'jobs', 'planId', 'status', 'executionMode', 'fileCount', 'created']}
      rows=${jobs.map(job => ({ key: job.id, href: route('jobs', job.id), cells: [
        html`<input type="checkbox" aria-label=${t('select') + ' ' + job.id}
          disabled=${confirming || review.busy || job.status !== 'NEEDS_APPROVAL' || job.resolved_policy.execution !== 'apply' || job.mode_changed || !job.plan}
          checked=${selected.some(row => row.id === job.id)} onChange=${e => select(e.currentTarget.checked
            ? [...selected, job] : selected.filter(row => row.id !== job.id))} />`,
        html`<${JobLink} job=${job} />`, job.plan?.slice(0, 12), plain(job.status_text),
        job.mode_changed ? html`<a href=${route('jobs', job.id)}>${t('replanCurrent')}</a>` : approvalMode(job.resolved_policy, job.mode_override), job.file_count, when(job.created)] }))} />`;
}

function PendingRows({ group, rows, review, watched }) {
  if (group === 'jobs') return html`<${PendingJobs} jobs=${rows} review=${review} watched=${watched} />`;
  if (group === 'proposals') return html`<${Rows} caption=${t(groups[group])} columns=${['subject', 'status', 'created']}
    rows=${rows.map(p => ({ key: p.id, cells: [html`<a href=${route('proposals', p.id)}>${plain(p.key)}</a>
      <${ConfigGuideLink} kind=${p.key.split(':')[0]} />`,
      p.status === 'NEEDS_RECREATION' ? t('recreateProposal') : label('job', p.status), when(p.created)] }))} />`;
  if (group === 'decisions') return html`<${Rows} caption=${t(groups[group])} columns=${['goals', 'decision', 'executionMode']}
    rows=${rows.map(item => ({ key: item.id, cells: [html`<a href=${route('goals', item.goal_id) + '/' + item.id}>
      ${plain(item.objective)}</a>`, label('decision', item.kind), label('execution', item.execution)] }))} />`;
  return html`<${Rows} caption=${t(groups[group])} columns=${['jobs', 'reason', 'nextStep']} rows=${rows.map(job =>
    ({ key: job.id, href: route('jobs', job.id), cells: [html`<${JobLink} job=${job} />`,
      plain(job.explanation?.what || job.status_text), html`<${Explanation} compact explanation=${job.explanation} />`] }))} />`;
}

function PendingGroup({ group, revision, changed }) {
  const [offset, move] = useState(0);
  const watched = useRef([]);
  const [paging, setPaging] = useState('');
  function turn(step, direction) {
    review.clearResult();
    setPaging(direction);
    move(offset + step);
  }
  const review = useReview(async signal => {
    const page = await invoke('list_pending_items', { group, limit: pageSize, offset }, signal);
    // Newer tasks may push an otherwise approvable selection off this page.
    const missing = (offset || page.total > pageSize) ? watched.current.filter(
      job => !page.rows.some(row => row.id === job.id)) : [];
    const offPage = await Promise.all(missing.map(job =>
      invoke('get_job_status', { job_id: job.id, review: true }, signal)));
    return { ...page, offset, offPage };
  }, changed, revision + '/' + offset);
  const page = useListPage(group, review);
  useEffect(() => {
    if (page?.offset === offset && offset > 0 && offset >= page.total) {
      move(Math.max(0, Math.floor((page.total - 1) / pageSize) * pageSize));
    }
  }, [page, offset]);
  return html`<section class="panel"><h2>${t(groups[group])}${page && ' · ' + page.total}</h2>
    ${page?.rows.some(mentionsScrape) && html`<small class="list-scrape-hint">${t('scrapeHint')}</small>`}
    ${page && (offset > 0 || page.total > pageSize) && html`<div class="review-actions">
      <button disabled=${review.busy || !offset} onClick=${() => turn(-pageSize, 'newer')}>${t(review.busy && paging === 'newer' ? 'loading' : 'newer')}</button>
      <button disabled=${review.busy || offset + pageSize >= page.total} onClick=${() => turn(pageSize, 'older')}>${t(review.busy && paging === 'older' ? 'loading' : 'older')}</button>
    </div>`}
    <${ReviewStatus} review=${review} focus=${!!paging} />
    ${page && html`<div tabindex="-1" ref=${paging && page.offset === offset ? reveal : null}>
      <${PendingRows} group=${group} rows=${page.rows} review=${review} watched=${watched} /></div>`}</section>`;
}

export function Pending({ changed, revision }) {
  return html`<${ListMonitor}>${Object.keys(groups).map(group => html`<${PendingGroup} key=${group} group=${group}
    changed=${changed} revision=${revision} />`)}</${ListMonitor}>`;
}

export function GoalDetail({ id, decisionId, changed }) {
  const review = useReview(async signal => {
    const goal = await invoke('get_harness_goal', { goal_id: id }, signal);
    const item = goal.pending.find(row => row.id === decisionId && !['file', 'job'].includes(row.kind));
    const readPlan = item?.kind === 'subtitles' ? 'preview_subtitle_plan' : 'get_plan';
    const plan = item?.plan ? await invoke(readPlan, { plan_id: item.plan }, signal) : null;
    return { goal, item, plan };
  }, changed);
  const { goal, item, plan } = review.data || {};
  return html`<${ReviewStatus} review=${review} />
    ${goal && html`<section class="panel"><h2>${plain(goal.objective)}</h2>
      <p>${goalStatus(goal.status)} · ${label('execution', goal.policy.execution)}</p>
      ${goal.detail && (goal.phase === 'FAILED' ? html`<p>${problemText(goal.detail) || label('goalFailure', goal.detail, problemText('unknown'))}</p>
        <${TechnicalDetails} rows=${[[t('errorCode'), goal.detail]]} />` : html`<p>${plain(goal.detail)}</p>`)}
      <h3>${t('subtasks')}</h3><${Rows} caption=${t('subtasks')} columns=${['subject', 'type', 'status', 'action']}
        rows=${goal.children.map(child => ({ key: child.id, cells: [child.job ? html`<a href=${route('jobs', child.job)}>${child.job}</a>` : child.id,
          label('decision', child.kind), label('job', child.status), child.kind === 'conversion' && child.status === 'COMPLETED' &&
            html`<${RollbackAction} explainPlan=${child === goal.children.find(c => c.kind === 'conversion' && c.status === 'COMPLETED')} planId=${child.plan} review=${review} />`] }))} />
      <h3>${t('openDecisions')}</h3>
      ${!goal.pending.length && html`<p>${t('noItems')}</p>`}
      <ul>${goal.pending.map(row => html`<li><a href=${row.kind === 'job' || row.kind === 'file'
        ? route('jobs', row.job || row.id) : route('goals', id) + '/' + row.id}>
        ${label('decision', row.kind)} · ${plain(row.path || row.id)}</a> ${problemText(row.detail || row.reason) || plain(row.detail || row.reason || '')}</li>`)}</ul>
    </section>`}
    ${item && html`<section class="panel"><h2>${label('decision', item.kind)}</h2><p>${plain(item.plan || item.resource_id)}</p>
      <${PlanDecision} key=${item.id} plan=${plan} busy=${review.busy}
        blocked=${goal.policy.execution === 'apply' && Object.values(plan?.destinations || {}).includes('conflict')}
        confirmation=${t('checkedDecision') + ' · ' + label('execution', goal.policy.execution)}
        actions=${[{ text: t('approve'), run: () => review.run(async signal => {
          const args = { goal_id: id, proposal_id: item.id };
          if (item.kind === 'subtitles') args.expected_digest = plan.digest;
          await invoke('approve_goal_proposal', args, signal);
          return t('approved');
        }) }]} /></section>`}`;
}
