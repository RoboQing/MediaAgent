import { html, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { label, plain, t } from './strings.js';
import { Notice } from './ui.js';
import { describe, failureText, ReviewStatus, Rows, useReview } from './review-ui.js';
import { nextStep } from './pending.js';

const stages = ['download', 'plan', 'apply', 'scrape', 'refresh', 'verify'];
const isVideo = name => /\.(mkv|mp4|avi|mov|m4v|ts|webm|mpg|wmv|m2ts)$/i.test(name);
const sourceKey = (root, path) => JSON.stringify([root, path]);

function mappingText(item) {
  if (!item) return t('missing');
  return [label('mediaType', item.type), item.title, item.tmdb_id && (t('tmdbId') + ' ' + item.tmdb_id),
    item.season != null && ('S' + item.season + 'E' + (item.episodes || []).join('-'))].filter(Boolean).join(' · ');
}

function fileRows(job, plan, conflicts) {
  const notes = plan?.notes || {};
  const files = new Map((job.review_files || job.body.files || []).map((ref, index) =>
    [sourceKey(ref.root, ref.path), { ...ref, index }]));
  function merge(root, path, detail) {
    const key = sourceKey(root, path);
    files.set(key, { ...files.get(key), root, path, ...detail });
  }
  for (const file of job.reviewed_files || []) {
    merge(file.root, file.path, { item: file.identity === 'ignore' ? null : file.identity,
      state: file.identity === 'ignore' ? 'skipFile' : 'willOrganize' });
  }
  for (const item of plan?.items || []) {
    merge(item.root, item.source, { item, state: conflicts[item.target] ? 'fileConflict' : 'willOrganize' });
  }
  for (const item of notes.needs_review || []) merge(item.root, item.path, { state: 'needsReview', reason: item.detail || item.reason });
  for (const item of notes.skipped_sources || job.decision?.skipped_sources || []) {
    merge(item.root, item.path, { state: 'skipFile', reason: item.reason });
  }
  for (const item of notes.skipped_items || []) merge(item.root, item.source, { item, state: 'skipFile' });
  return Array.from(files.values(), row => ({ ...row, state: row.state || (isVideo(row.path) ? 'needsReview' : 'skipFile') }));
}

function MappingForm({ row, review, id, close }) {
  const candidate = row.item || {};
  const [kind, setKind] = useState(candidate.type === 'tv' ? 'tv' : 'movie');
  const [tmdbId, setId] = useState(candidate.tmdb_id || '');
  const [query, setQuery] = useState(candidate.title || '');
  const [matches, setMatches] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function search(event) {
    event.preventDefault();
    setBusy(true);
    setMatches(null);
    setError('');
    try {
      const rows = await invoke('search_metadata', { title: query.trim(), kind }, review.signal);
      setMatches(rows.filter(match => Number.isSafeInteger(match?.id) && match.id > 0 && !match.excluded));
    } catch (err) { if (!review.signal.aborted) setError(failureText(err)); }
    finally { setBusy(false); }
  }
  function submit(event) {
    event.preventDefault();
    const fields = event.currentTarget.elements;
    const mapping = { index: row.index, source: { root: row.root, path: row.path }, type: kind, tmdb_id: Number(tmdbId) };
    if (kind === 'tv') {
      mapping.season = Number(fields.season.value);
      mapping.episodes = fields.episodes.value.split(',').map(Number);
    }
    review.run(async signal => {
      const job = await invoke('resume_task', { job_id: id, mappings: [mapping], expected_plan_id: row.reviewVersion }, signal);
      close();
      return t(job.status === 'NEEDS_INPUT' ? 'jobUpdated' : 'mappingSaved');
    });
  }
  return html`<section class="panel mapping"><h2>${t('editMapping')}</h2><p><code>${row.path}</code></p>
    <label class="field">${t('type')}<select aria-label=${t('type')} value=${kind} disabled=${busy || review.busy} onChange=${e => {
      setKind(e.currentTarget.value); setId(''); setMatches(null);
    }}><option value="movie">${t('movie')}</option><option value="tv">${t('tv')}</option></select></label>
    <form onSubmit=${search}><label class="field">${t('titleSearch')}<input value=${query} maxLength="300"
      onInput=${e => setQuery(e.currentTarget.value)} required /></label>
      <button disabled=${busy || review.busy || !query.trim()}>${t('search')}</button></form>
    <${Notice} message=${error} />
    ${matches && html`<ul aria-label=${t('searchResults')}>${matches.map(match =>
      html`<li><button type="button" onClick=${() => setId(match.id)}>${plain(match.title || match.name)} · ${match.id}</button></li>`)}</ul>`}
    ${matches?.length === 0 && html`<p>${t('noMatches')}</p>`}
    <form onSubmit=${submit}><label class="field">${t('tmdbId')}<input type="number" min="1" step="1" value=${tmdbId}
      onInput=${e => setId(e.currentTarget.value)} required /></label>
      ${kind === 'tv' && html`<label class="field">${t('season')}<input type="number" name="season" min="0" step="1"
        defaultValue=${candidate.season ?? 1} required /></label><label class="field">${t('episodes')}
        <input name="episodes" defaultValue=${candidate.episodes?.join(',') || ''} pattern="[0-9]+(,[0-9]+)*" required /></label>`}
      <div class="review-actions"><button class="primary" disabled=${review.busy || busy}>${t('submitMapping')}</button>
        <button type="button" disabled=${review.busy} onClick=${close}>${t('cancel')}</button></div></form></section>`;
}

export function JobReview({ id, changed }) {
  const [editing, edit] = useState(null);
  const [approvedDryRun, setApprovedDryRun] = useState(false);
  const review = useReview(async signal => {
    const job = await invoke('get_job_status', { job_id: id, review: true }, signal);
    if (!job.plan) return { job };
    const plan = await invoke('get_plan', { plan_id: job.plan }, signal);
    let validation, validationError;
    if (plan.status !== 'rolled_back') {
      try { validation = await invoke('validate_plan', { plan_id: plan.id, preview: true }, signal); }
      catch (err) { validationError = failureText(err); }
    }
    return { job, plan, validation, validationError };
  }, changed);
  const { job, plan, validation, validationError } = review.data || {};
  if (!job) return html`<${ReviewStatus} review=${review} />`;
  const conflicts = validation?.conflicts || {};
  const rows = fileRows(job, plan, conflicts);
  const canEdit = (job.status === 'NEEDS_INPUT' && job.step === 'plan' || job.status === 'NEEDS_APPROVAL' && job.step === 'apply')
    && (!plan || plan.status === 'ready');
  const mayRetry = job.status === 'FAILED' || job.status === 'NEEDS_INPUT' && job.step !== 'plan';
  const terminal = ['COMPLETED', 'DRY_RUN', 'CANCELLED'].includes(job.status);
  const current = job.step.endsWith('_wait') ? 'download' : job.step;
  const progress = current === 'done' ? (job.status === 'DRY_RUN' ? stages.indexOf('apply') : stages.length) : stages.indexOf(current);
  const decision = job.decision || {};
  const paths = { ...(plan?.skipped || {}), ...conflicts };
  const counts = { willOrganize: rows.filter(row => row.state === 'willOrganize').length,
    needsReview: rows.filter(row => row.state === 'needsReview').length,
    skipFile: rows.filter(row => row.state === 'skipFile').length, fileConflict: Object.keys(paths).length };
  function action(name) {
    review.run(async signal => {
      if (name === 'approve_jobs') {
        const [result] = await invoke(name, { job_ids: [id], expected_plan_ids: { [id]: job.plan } }, signal);
        if (result.error) throw result.error;
        setApprovedDryRun(result.status === 'DRY_RUN');
      } else await invoke(name, { job_id: id }, signal);
      edit(null);
      return t('jobUpdated');
    });
  }
  return html`<${ReviewStatus} review=${review} /><section class="panel">
    <header><h2>${plain(job.body.download?.name || job.goal)}</h2><code>${id}</code> ${plan && html`<span>${t('planId')} <code>${plan.id.slice(0, 12)}</code></span>`}</header>
    <p>${label('job', job.status)} · ${job.status} · ${label('step', job.step)}
      ${job.resolved_policy && ' · ' + label('approval', job.resolved_policy.approval) + ' / ' + label('execution', job.resolved_policy.execution)}</p>
    <ol class="review-stages" aria-label=${t('step')}>${stages.map((stage, i) => html`<li class=${i < progress ? 'passed' : ''} aria-current=${current === stage ? 'step' : undefined}>
      ${label('step', stage)}</li>`)}</ol>
    ${job.status === 'DRY_RUN' && (approvedDryRun || job.resolved_policy?.approval === 'manual') && html`<p role="status">${t('dryApproved')}</p>`}
    ${(job.error || decision.question && job.status === 'NEEDS_INPUT') && html`<p>${label('message', job.error || decision.question)}</p>`}
    ${(mayRetry || job.status === 'NEEDS_INPUT') && html`<p>${nextStep(job)}</p>`}
    <div class="review-actions">
      ${job.status === 'NEEDS_APPROVAL' && html`<button class="primary" disabled=${review.busy || !!validationError || validation?.valid === false}
        onClick=${() => action('approve_jobs')}>${t('approve')}</button>`}
      ${mayRetry && html`<button disabled=${review.busy} onClick=${() => action('resume_task')}>${t('retry')}</button>`}
      ${!terminal && html`<button disabled=${review.busy} onClick=${() => action('cancel_task')}>${t('cancelJob')}</button>`}
    </div></section>
    <section class="panel"><h2>${t('fileReview')}</h2><dl class="review-counts">${Object.entries(counts).map(([key, count]) =>
      html`<div><dt>${t(key)}</dt><dd>${count}</dd></div>`)}</dl>
      <${Rows} columns=${['sourceFile', 'recognition', 'targetPath', 'status']} caption=${t('fileReview')}
        rows=${rows.map(row => ({ key: sourceKey(row.root, row.path), cells: [
          html`<code>${row.root}/${row.path}</code>`, mappingText(row.item || decision.rule_hints?.[row.index]?.rule_guess),
          plain(row.item?.target), html`<div>${t(row.state)} ${plain(row.reason || '')}
            ${canEdit && job.review_version && row.index != null && isVideo(row.path) && html`<button disabled=${review.busy}
              onClick=${() => edit({ ...row, reviewVersion: job.review_version })}>${t('editMapping')}</button>`}</div>`] }))} /></section>
    ${editing && editing.reviewVersion === job.review_version && canEdit && html`<${MappingForm} key=${editing.index} row=${editing} review=${review} id=${id} close=${() => edit(null)} />`}
    <${Notice} message=${validationError || job.review_error} />
    ${Object.keys(paths).length > 0 && html`<section class="panel"><h2>${t('fileConflict')}</h2><${Rows} caption=${t('fileConflict')}
      columns=${['targetPath', 'existingFile']} rows=${Object.entries(paths).map(([target, files]) =>
        ({ key: target, cells: [target, files.map(plain).join('\n')] }))} /></section>`}
    <section class="panel"><h2>${t('evidence')}</h2>
      ${[[t('ruleHints'), decision.rule_hints], [t('aiDecision'), { ...decision, rule_hints: undefined, warnings: job.warnings }],
        [t('libraryMatches'), [...new Set((plan?.items || []).map(item => item.existing_work).filter(Boolean)),
          ...(plan?.notes?.ambiguous_existing_works || [])]]].map(([title, value]) =>
          html`<details><summary>${title}</summary><pre>${describe(value)}</pre></details>`)}
    </section>`;
}
