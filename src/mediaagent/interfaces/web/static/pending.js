import { html, useEffect, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { ConfigGuideLink, useModal } from './ui.js';
import { label, plain, t } from './strings.js';
import { failureText, JobLink, PlanDecision, ReviewStatus, RollbackAction, route, Rows, useReview, when } from './review-ui.js';

export function nextStep(job) {
  return job.status === 'NEEDS_INPUT' && job.step === 'plan' ? t('fixMapping') : t('retryHint');
}

function BatchDialog({ jobs, close, approve }) {
  const dialog = useModal();
  return html`<dialog ref=${dialog} aria-label=${t('approveSelected')} onCancel=${close}>
    <h2>${t('approveSelected')}</h2><ul>${jobs.map(job => html`<li>${plain(job.goal)} · ${job.plan.slice(0, 12)} ·
      ${label('execution', job.resolved_policy.execution)}</li>`)}</ul>
    <p>${t('writesToLibrary')} · ${jobs.filter(job => job.resolved_policy.execution === 'apply').length}</p>
    <button onClick=${close}>${t('cancel')}</button><button onClick=${approve}>${t('approve')}</button></dialog>`;
}

const pageSize = 20;
const groups = { jobs: 'organization', proposals: 'setupProposals', decisions: 'goalProposals', failed: 'failedJobs' };

function PendingJobs({ jobs, review }) {
  const [selection, select] = useState([]);
  const [results, setResults] = useState([]);
  const [confirming, confirm] = useState(false);
  const selected = selection.filter(previous => jobs.some(job => job.id === previous.id && job.plan === previous.plan
    && job.status === 'NEEDS_APPROVAL' && job.resolved_policy.execution === previous.resolved_policy.execution));
  useEffect(() => {
    if (selected.length !== selection.length) {
      select(selected);
      confirm(false);
    }
  }, [jobs]);
  function batch(signal) {
    return invoke('approve_jobs', { job_ids: selected.map(job => job.id),
      expected_plan_ids: Object.fromEntries(selected.map(job => [job.id, job.plan])) }, signal).then(rows => {
      setResults(rows);
      select([]);
      return t('batchFinished');
    });
  }
  return html`<button class="primary" disabled=${review.busy || !selected.length} onClick=${() => confirm(true)}>
    ${t('approveSelected')} (${selected.length})</button>
    <${Rows} caption=${t('organization')} columns=${['select', 'jobs', 'planId', 'status', 'executionMode', 'fileCount', 'created']}
      rows=${jobs.map(job => ({ key: job.id, cells: [
        html`<input type="checkbox" aria-label=${t('select') + ' ' + job.id}
          disabled=${review.busy || job.status !== 'NEEDS_APPROVAL' || !job.plan}
          checked=${selected.some(row => row.id === job.id)} onChange=${e => select(e.currentTarget.checked
            ? [...selected, job] : selected.filter(row => row.id !== job.id))} />`,
        html`<${JobLink} job=${job} />`, job.plan?.slice(0, 12), label('job', job.status),
        label('execution', job.resolved_policy.execution), job.file_count, when(job.created)] }))} />
    ${confirming && selected.length === selection.length && html`<${BatchDialog} jobs=${selected} close=${() => confirm(false)}
      approve=${() => { confirm(false); review.run(batch); }} />`}
    ${results.length > 0 && html`<ul aria-label=${t('batchResults')}>${results.map(row => html`<li key=${row.id}>
      <a href=${route('jobs', row.id)}>${row.id}</a> · ${row.error ? failureText(row.error) : label('job', row.status)}
      ${row.status === 'DRY_RUN' && t('dryApproved')}</li>`)}</ul>`}`;
}

function PendingRows({ group, rows, review }) {
  if (group === 'jobs') return html`<${PendingJobs} jobs=${rows} review=${review} />`;
  if (group === 'proposals') return html`<${Rows} caption=${t(groups[group])} columns=${['subject', 'status', 'created']}
    rows=${rows.map(p => ({ key: p.id, cells: [html`<a href=${route('proposals', p.id)}>${plain(p.key)}</a>
      <${ConfigGuideLink} kind=${p.key.split(':')[0]} />`,
      p.status === 'NEEDS_RECREATION' ? t('recreateProposal') : label('job', p.status), when(p.created)] }))} />`;
  if (group === 'decisions') return html`<${Rows} caption=${t(groups[group])} columns=${['goals', 'decision', 'executionMode']}
    rows=${rows.map(item => ({ key: item.id, cells: [html`<a href=${route('goals', item.goal_id) + '/' + item.id}>
      ${plain(item.objective)}</a>`, label('decision', item.kind), label('execution', item.execution)] }))} />`;
  return html`<${Rows} caption=${t(groups[group])} columns=${['jobs', 'reason', 'nextStep']} rows=${rows.map(job =>
    ({ key: job.id, cells: [html`<${JobLink} job=${job} />`, plain(job.error), nextStep(job)] }))} />`;
}

function PendingGroup({ group, revision, changed }) {
  const [offset, move] = useState(0);
  const review = useReview(async signal => {
    const page = await invoke('list_pending_items', { group, limit: pageSize, offset }, signal);
    return { ...page, offset };
  }, changed, revision + '/' + offset);
  const page = review.data;
  useEffect(() => {
    if (page?.offset === offset && offset > 0 && offset >= page.total) {
      move(Math.max(0, Math.floor((page.total - 1) / pageSize) * pageSize));
    }
  }, [page, offset]);
  return html`<section class="panel"><h2>${t(groups[group])}${page && ' · ' + page.total}</h2>
    <${ReviewStatus} review=${review} />
    ${page && html`<${PendingRows} group=${group} rows=${page.rows} review=${review} />
      ${(offset > 0 || page.total > pageSize) && html`<div class="review-actions">
        <button disabled=${review.busy || !offset} onClick=${() => move(offset - pageSize)}>${t('newer')}</button>
        <button disabled=${review.busy || offset + pageSize >= page.total} onClick=${() => move(offset + pageSize)}>${t('older')}</button>
      </div>`}`}</section>`;
}

export function Pending({ changed, revision }) {
  return Object.keys(groups).map(group => html`<${PendingGroup} key=${group} group=${group}
    changed=${changed} revision=${revision} />`);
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
      <p>${plain(goal.status)} · ${label('execution', goal.policy.execution)}</p>
      ${goal.detail && html`<p>${plain(goal.detail)}</p>`}
      <h3>${t('subtasks')}</h3><${Rows} caption=${t('subtasks')} columns=${['subject', 'type', 'status', 'action']}
        rows=${goal.children.map(child => ({ key: child.id, cells: [child.job ? html`<a href=${route('jobs', child.job)}>${child.job}</a>` : child.id,
          label('decision', child.kind), label('job', child.status), child.kind === 'conversion' && child.status === 'COMPLETED' &&
            html`<${RollbackAction} planId=${child.plan} review=${review} />`] }))} />
      <h3>${t('openDecisions')}</h3>
      ${!goal.pending.length && html`<p>${t('noItems')}</p>`}
      <ul>${goal.pending.map(row => html`<li><a href=${row.kind === 'job' || row.kind === 'file'
        ? route('jobs', row.job || row.id) : route('goals', id) + '/' + row.id}>
        ${label('decision', row.kind)} · ${plain(row.path || row.id)}</a> ${plain(row.detail || row.reason || '')}</li>`)}</ul>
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
