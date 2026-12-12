import { statusInterval } from './list-monitor.js';
import { readSettings, saveSettings } from './settings/revision.js';
import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { useLoad } from './settings/fields.js';
import { invoke } from './api.js';
import { approvalMode, fileReviewReasons, browseReason, label, libraryCopy, plain, t } from './strings.js';
import { Disclosure, Explanation, Notice, reveal, TechnicalDetails, TmdbLink } from './ui.js';
import { ActionResult, describe, failureText, ReviewStatus, RollbackAction, Rows, useReview } from './review-ui.js';

const stages = ['download', 'plan', 'apply', 'scrape', 'refresh', 'verify'];
const isVideo = name => /\.(mkv|mp4|avi|mov|m4v|ts|webm|mpg|wmv|m2ts)$/i.test(name);
const sourceKey = (root, path) => JSON.stringify([root, path]);
// The worker moves jobs out of these states on its own; the page follows them.
const working = ['READY', 'RUNNING', 'WAITING_EVENT'];
const year = date => typeof date === 'string' && /^\d{4}/.test(date) ? date.slice(0, 4) : null;

// TMDB answers in the configured metadata language; show that title, the original title and the year.
function matchText(match) {
  const title = plain(match.title || match.name);
  const original = match.original_title || match.original_name;
  return [title, original && original !== title && original, year(match.release_date || match.first_air_date)]
    .filter(Boolean).join(' · ');
}

// Keep polling until the displayed review catches up, even if a reload fails or the worker locks again.
function useFollowJob(id, job, review, retryValidation) {
  const state = job && [job.status, job.step, job.updated, job.error, job.worker_busy].join('/');
  useEffect(() => {
    if (!job || review.busy || !working.includes(job.status) && !job.worker_busy && !retryValidation) return;
    let timer, request, delay = statusInterval;
    function stop() { clearTimeout(timer); request?.abort(); }
    async function poll() {
      if (document.hidden) return;
      request = new AbortController();
      const { signal } = request;
      try {
        if (retryValidation) {
          // Validation can recover without any change to the job timestamp.
          await review.reload(signal, true);
        } else {
          const current = await invoke('get_job_status', { job_id: id, review: !!job.worker_busy }, signal);
          const next = [current.status, current.step, current.updated, current.error, current.worker_busy ?? job.worker_busy].join('/');
          if (next !== state) await review.reload(signal, true);
        }
      } catch { /* A failed poll waits for the next round. */ }
      if (signal.aborted) return;
      if (retryValidation) delay = Math.min(delay * 2, 30000);
      timer = setTimeout(poll, delay);
    }
    function wake() {
      stop();
      delay = statusInterval;
      if (!document.hidden) poll();
    }
    if (!document.hidden) timer = setTimeout(poll, statusInterval);
    document.addEventListener('visibilitychange', wake);
    return () => { stop(); document.removeEventListener('visibilitychange', wake); };
  }, [id, state, review.busy, retryValidation]);
}

function mappingText(item) {
  if (!item) return t('missing');
  return html`${[label('mediaType', item.type), item.title].filter(Boolean).join(' · ')}
    ${item.tmdb_id && html` · <${TmdbLink} kind=${item.type} id=${item.tmdb_id} />`}
    ${item.season != null && ' · S' + item.season + 'E' + (item.episodes || []).join('-')}`;
}

function mappingAction(row, kind = row.candidate?.type) {
  const series = kind === 'tv' || (!kind && /S\d+E\d+/i.test(row.path));
  if (row.candidate?.tmdb_id) return t(series ? 'editEpisode' : 'editMapping');
  return t(series ? 'chooseSeries' : 'chooseMovie');
}

function fileRows(job, plan, conflicts) {
  const notes = plan?.notes || {};
  const placed = new Set(job.placed_items);
  const files = new Map((job.review_files || job.body.files || []).map((ref, index) =>
    [sourceKey(ref.root, ref.path), { ...ref, index }]));
  function merge(root, path, detail) {
    const key = sourceKey(root, path);
    files.set(key, { ...files.get(key), root, path, ...detail });
  }
  for (const file of job.reviewed_files || []) {
    merge(file.root, file.path, { item: file.identity === 'ignore' ? null : file.identity,
      reason: file.reason, state: file.identity === 'ignore' ? 'skipFile' : 'willOrganize' });
  }
  for (const [ordinal, item] of (plan?.items || []).entries()) {
    merge(item.root, item.source, { item, placed: placed.has(ordinal),
      state: conflicts[item.target] ? 'fileConflict' : 'willOrganize' });
  }
  for (const item of notes.needs_review || []) merge(item.root, item.path, { state: 'needsReview', reason: item.reason });
  for (const item of notes.skipped_sources || (!plan && job.status === 'COMPLETED' && job.decision?.skipped_sources) || []) {
    merge(item.root, item.path, { state: 'skipFile', reason: item.reason });
  }
  for (const item of notes.skipped_items || []) merge(item.root, item.source, { item, state: 'skipFile' });
  const hints = job.decision?.rule_hints || {};
  const verified = new Map((job.decision?.verified_mappings || []).map(item => [item.index, item]));
  return Array.from(files.values(), row => {
    const matches = candidate => row.source_revision && candidate?.source_revision === row.source_revision;
    const mapping = verified.get(row.index);
    if (row.unverified) {
      row.state = 'needsReview';
      delete row.item;
    }
    if (!row.source_changed && row.state === 'skipFile') return { ...row, candidate: row.item };
    if (!row.state && matches(mapping) && mapping.ignore) {
      return { ...row, state: 'skipFile', reason: mapping.reason };
    }
    const hint = hints[row.index];
    const candidate = (!row.source_changed && row.item) || (matches(mapping) && mapping) || (matches(hint) && hint.rule_guess);
    return { ...row, candidate, state: row.source_changed && job.status !== 'COMPLETED' ? 'needsReview' : row.state || (isVideo(row.path) ? 'needsReview' : null) };
  });
}


function LibraryException({ kind, tmdbId, review, at }) {
  const [draft, setDraft] = useState(null);
  const open = !!draft && !draft.discarded && draft.kind === kind && draft.tmdbId === tmdbId;
  const changed = draft && !open;
  useEffect(() => {
    if (changed && !draft.discarded) setDraft({ discarded: true });
  }, [changed]);
  const panel = useRef(null);
  const layout = useLoad(signal => open ? readSettings(() => invoke('list_libraries', {}, signal), signal) : Promise.resolve(null), [open]);
  useEffect(() => { if (open) panel.current?.scrollIntoView({ block: 'nearest' }); }, [open, layout.value]);
  const notice = changed && html`<${Notice} message=${t('exceptionChanged')} />`;
  if (!['movie','tv'].includes(kind) || !Number.isSafeInteger(Number(tmdbId)) || Number(tmdbId) <= 0) return notice;
  const choices = layout.value?.libraries.filter(row => row.type === kind) || [];
  const chosen = draft?.library || layout.value?.defaults[kind];
  function save() {
    const library = chosen;
    if (!open || !choices.some(row => row.name === library)) return;
    review.run(async signal => {
      const remaining = layout.value.exceptions.filter(rule => rule.tmdb_id !== Number(tmdbId) || rule.source ||
        layout.value.libraries.find(lib => lib.name === rule.library)?.type !== kind);
      await saveSettings(expected_revision => invoke('settings_update', { key:'library.exceptions', value:[{ library, type:kind, tmdb_id:Number(tmdbId) }, ...remaining],
        expected_revision }, signal), layout.value.revision);
      setDraft(null);
      return t('exceptionSaved');
    }, at);
  }
  return html`${notice}<button type="button" onClick=${() => setDraft({ kind, tmdbId })}>${t('otherLibrary')}</button>
    ${open && html`<div ref=${panel} role="group" aria-label=${t('otherLibrary')}><label class="field">${t('targetLibrary')}
      <select aria-label=${t('targetLibrary')} value=${chosen} onChange=${e => setDraft({ ...draft, library: e.target.value })}>${choices.map(r => html`<option value=${r.name}>${r.name}</option>`)}</select></label>
      <p>${libraryCopy.exceptionNotice(kind)}</p><${Notice} message=${layout.error} />
      <button type="button" disabled=${!chosen || review.busy} onClick=${save}>${t('confirmException')}</button>
      <button type="button" onClick=${() => setDraft(null)}>${t('cancel')}</button></div>`}`;
}

function MappingForm({ row, review, id, close, act, at, outdated, replaced }) {
  const candidate = row.candidate || {};
  const [kind, setKind] = useState(['movie', 'tv'].includes(candidate.type) ? candidate.type : '');
  const [typeChanged, setTypeChanged] = useState(false);
  const [tmdbId, setId] = useState(candidate.tmdb_id || '');
  const [season, setSeason] = useState(candidate.season ?? '');
  const [episodes, setEpisodes] = useState(candidate.episodes?.join(',') || '');
  const [query, setQuery] = useState(candidate.title || '');
  const idField = useRef(null);
  const [matches, setMatches] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function search(event) {
    event.preventDefault();
    if (replaced) return;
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
    if (outdated) return;
    const mapping = { index: row.index, source: { root: row.root, path: row.path }, source_revision: row.source_revision, type: kind, tmdb_id: Number(tmdbId) };
    if (kind === 'tv') {
      mapping.season = Number(season);
      mapping.episodes = episodes.split(',').map(Number);
    }
    act(at, async signal => {
      const job = await invoke('resume_task', { job_id: id, mappings: [mapping], expected_plan_id: row.reviewVersion }, signal);
      return t(job.status === 'NEEDS_INPUT' ? 'jobUpdated' : 'mappingSaved');
    });
  }
  return html`<section class="panel mapping"><h2>${mappingAction(row, kind)}</h2><p><code>${row.path}</code></p>
    ${replaced ? html`<p class="notice" role="status">${t('mappingSourceReplaced')}</p>`
      : outdated && html`<${Notice} message=${t('mappingChanged')} />`}
    <label class="field">${t('type')}<select ref=${reveal} aria-label=${t('type')} value=${kind} disabled=${replaced || busy || review.busy} onChange=${e => {
      setKind(e.currentTarget.value); setTypeChanged(true); setId(''); setMatches(null); setError('');
    }}><option value="">请选择类型</option><option value="movie">${t('movie')}</option><option value="tv">${t('tv')}</option></select></label>
      ${kind === 'tv' && html`<label class="field">${t('season')}<input type="number" form="job-mapping" name="season" ref=${typeChanged ? reveal : null} min="0" step="1"
        value=${season} readonly=${replaced} onInput=${e => setSeason(e.currentTarget.value)} required /></label><label class="field">${t('episodes')}
        <input form="job-mapping" name="episodes" value=${episodes} readonly=${replaced} onInput=${e => setEpisodes(e.currentTarget.value)} pattern="[0-9]+(,[0-9]+)*" required /></label>`}
    <form onSubmit=${search}><label class="field">${t('titleSearch')}<input value=${query} readonly=${replaced} maxLength="300"
      onInput=${e => setQuery(e.currentTarget.value)} required /></label>
      <button disabled=${replaced || busy || review.busy || !kind || !query.trim()}>${t(busy ? 'searching' : 'search')}</button></form>
    ${!replaced && error && html`<p class="notice" role="alert" tabindex="-1" ref=${reveal}>${error}</p>`}
    ${!replaced && matches?.length > 0 && html`<ul aria-label=${t('searchResults')} tabindex="-1" ref=${reveal}>${matches.map(match =>
      html`<li key=${match.id}><button type="button" onClick=${() => {
        setId(match.id);
        setMatches(null);
        reveal(idField.current);
      }}>${matchText(match)}</button> <${TmdbLink} kind=${kind} id=${match.id} /></li>`)}</ul>`}
    ${!replaced && matches?.length === 0 && html`<p role="status" tabindex="-1" ref=${reveal}>${t('noMatches')}</p>`}
    <form id="job-mapping" onSubmit=${submit}><label class="field">${t('tmdbId')}<input ref=${idField} type="number" min="1" step="1" value=${tmdbId} readonly=${replaced}
      onInput=${e => setId(e.currentTarget.value)} required /></label><${TmdbLink} kind=${kind} id=${tmdbId} />
      <div class="review-actions">${!replaced && html`<button class="primary" disabled=${outdated || review.busy || busy || !kind}>${t(review.busy && review.origin === at ? 'submitting' : 'submitMapping')}</button>`}
        <button type="button" disabled=${review.busy} onClick=${close}>${t('cancel')}</button></div><${ActionResult} review=${review} at=${at} /></form>
    ${!outdated && html`<${LibraryException} kind=${kind} tmdbId=${tmdbId} review=${review} at=${at} />`}</section>`;
}

export function JobReview({ id, changed }) {
  const [editing, edit] = useState(null);
  const cancelButton = useRef(null);
  const [cancelling, setCancelling] = useState(false);
  const actionReview = useReview(async signal => {
    const job = await invoke('get_job_status', { job_id: id, review: true }, signal);
    if (!job.plan) return { job };
    const plan = await invoke('get_plan', { plan_id: job.plan }, signal);
    let validation, validationError, validationCode;
    if (!['rolling_back', 'rolled_back'].includes(plan.status)) {
      try { validation = await invoke('validate_plan', { plan_id: plan.id, preview: true }, signal); }
      catch (err) { validationError = failureText(err); validationCode = err.code; }
    }
    return { job, plan, validation, validationError, validationCode };
  }, changed);
  const { job, plan, validation, validationError, validationCode } = actionReview.data || {};
  const review = { ...actionReview, busy: actionReview.busy || job?.worker_busy };
  const stale = job?.plan_staleness || ['policy_changed', 'configuration_changed', 'source_changed', 'target_changed'].includes(validationCode);
  const retryValidation = job?.status === 'NEEDS_APPROVAL' && !!validationError && !stale;
  useFollowJob(id, job, actionReview, retryValidation);
  if (!job) return html`<${ReviewStatus} review=${review} />`;
  const conflicts = validation?.conflicts || {};
  const rows = fileRows(job, plan, conflicts);
  const canEdit = (job.status === 'NEEDS_INPUT' && job.step === 'plan' || job.status === 'NEEDS_APPROVAL' && job.step === 'apply')
    && (!plan || plan.status === 'ready');
  const preview = job.status === 'DRY_RUN';
  const placed = plan?.status === 'applied' && plan.executing_job === id && ['scrape', 'refresh', 'verify'].includes(job.step);
  const placementPending = !plan || plan.kind === 'organization' && (['stale', 'rolled_back'].includes(plan.status)
    || plan.status === 'applied' && plan.executing_job !== id
    || plan.status === 'ready' && (!plan.executing_job || plan.executing_job === id));
  const replan = job.can_replan_cancelled || !['COMPLETED', 'CANCELLED'].includes(job.status) && (placed
    ? preview || job.mode_changed
    : placementPending && (job.can_formalize || stale || job.mode_changed)
      && (preview || ['plan', 'apply', 'download', 'added_wait', 'download_wait'].includes(job.step)));
  const modelFailure = job.explanation?.code === 'recognition_failed';
  const manualFile = modelFailure && rows.find(row => row.unverified);
  const formalAction = Boolean(plan && job.can_formalize && !job.mode_changed);
  const editingBlocked = !manualFile && replan && (!job.can_formalize || job.mode_changed || stale);
  const mountWarning = validation?.mount_warning || plan?.mount_warning;
  const rawError = job.error === 'qbittorrent_file_missing' ? job.error_details?.message || job.error : job.error;
  const mayRetry = (!editingBlocked || placed) && (job.status === 'FAILED' || job.can_retry_plan || job.status === 'NEEDS_INPUT'
    && (job.step !== 'plan' || !!job.plan || ['no_recognition_model', 'recognition_failed'].includes(job.explanation?.code)));
  const terminal = ['COMPLETED', 'DRY_RUN', 'CANCELLED'].includes(job.status);
  const confirmable = new Set(canEdit && !editingBlocked && job.review_version ? job.confirmable : []);
  for (const row of rows) {
    if (row.state === 'skipFile') confirmable.delete(row.index);
  }
  const current = job.step.endsWith('_wait') ? 'download' : job.step === 'rollback' ? 'apply' : job.step;
  const progress = current === 'done' ? (job.status === 'DRY_RUN' ? stages.indexOf('apply') : stages.length) : stages.indexOf(current);
  const decision = job.decision || {};
  const paths = { ...(plan?.skipped || {}), ...conflicts };
  const finished = ['COMPLETED', 'CANCELLED', 'FAILED'].includes(job.status);
  function fileStatus(row) {
    if (!finished) return row.state || 'skipFile';
    if (row.placed) return 'organized';
    return row.state === 'skipFile' ? 'skippedFile' : 'notOrganized';
  }
  const counts = finished ? { organized: 0, notOrganized: 0, skippedFile: 0 }
    : { willOrganize: 0, needsReview: 0, skipFile: 0 };
  for (const row of rows) {
    const status = fileStatus(row);
    if (status !== 'fileConflict') counts[status]++;
  }
  counts.fileConflict = Object.keys(paths).length;
  // Show what is happening at once, then the result; the buttons stay where they are.
  function act(at, work) {
    if (editing && editing.key !== at) edit(null);
    review.run(async signal => {
      const notice = await work(signal);
      edit(null);
      setCancelling(false);
      return notice;
    }, at);
  }
  function toggleSkip(row, at) {
    const ignore = row.state !== 'skipFile';
    act(at, async signal => {
      if (job.status === 'COMPLETED') {
        await invoke('replan_job', { job_id: id, expected_plan_id: job.review_version, restore_index: row.index, expected_source: row.source_revision }, signal);
      } else {
        await invoke('resume_task', { job_id: id, expected_plan_id: job.review_version,
          mappings: [{ index: row.index, source: { root: row.root, path: row.path }, source_revision: row.source_revision, ignore }] }, signal);
      }
      return t('jobUpdated');
    });
  }
  function confirm(at, indices) {
    act(at, async signal => {
      const result = await invoke('confirm_recognition', { job_id: id, expected_plan_id: job.review_version,
        ...(indices ? { indices } : {}) }, signal);
      return t(result.status === 'NEEDS_INPUT' ? 'jobUpdated' : 'recognitionConfirmed');
    });
  }
  function approve() {
    act('approve', async signal => {
      const [result] = await invoke('approve_jobs', { job_ids: [id], expected_plan_ids: { [id]: job.plan },
        expected_executions: { [id]: job.resolved_policy.execution } }, signal);
      if (!result.status && result.error) throw result.error;
      if (['FAILED', 'NEEDS_INPUT'].includes(result.status)) {
        changed();
        const { job: updated } = await review.reload();
        throw { message: updated.explanation?.what || updated.status_text };
      }
      return t(result.status === 'DRY_RUN' ? 'dryRunRecorded' : 'approvedRunning');
    });
  }
  const run = (at, name, args, notice) => act(at, async signal => {
    const updated = await invoke(name, { job_id: id, ...args }, signal);
    return updated.explanation?.code === 'recognition_failed' ? '' : t(notice);
  });
  const reason = row => (row.state === 'needsReview' && job.review_notes?.[row.index]) || fileReviewReasons[row.reason] || '';
  const buttonText = (at, text, pending) => t(review.busy && review.origin === at ? pending : text);
  const result = at => html`<${ActionResult} review=${review} at=${at} />`;
  const mainActions = ['replan', 'confirmAll', 'approve', 'retry', 'skipScrape', 'rollback'];
  function openMapping(row, trigger) {
    review.clearResult();
    edit({ ...row, key: sourceKey(row.root, row.path), trigger, reviewVersion: job.review_version });
  }
  function reviewRow(row) {
    const key = sourceKey(row.root, row.path);
    const skip = key + '/skip';
    const confirmFile = key + '/confirm';
    const recoverable = row.unverified;
    const editable = (recoverable || canEdit) && row.source_revision && job.review_version && row.index != null && isVideo(row.path);
    const restorable = job.status === 'COMPLETED' && !plan && row.state === 'skipFile'
      && row.source_revision && job.review_version && row.index != null && isVideo(row.path);
    const replaced = !!row.source_revision && editing?.source_revision !== row.source_revision;
    const outdated = !editable || editing?.reviewVersion !== job.review_version || replaced;
    const formOpen = editing?.key === key && (!outdated || review.background || replaced);
    function close() {
      edit(null);
      reveal(editing.trigger);
    }
    const detail = formOpen
      ? html`<${MappingForm} key=${key + '/' + editing.source_revision} row=${editing} outdated=${outdated} replaced=${replaced}
          review=${review} id=${id} at=${key} act=${act} close=${close} />`
      : [key, skip, confirmFile].includes(review.origin) && result(review.origin);
    return { key, detail, cells: [
      html`<code>${row.root}/${row.path}</code>`, mappingText(row.candidate),
      html`<div>${plain(row.item?.target)} ${row.item?.library && html`<small>${libraryCopy.destination(row.item.library)}</small>`}</div>`,
      html`<div>${row.explanation ? html`<${Explanation} explanation=${row.explanation} label=${row.path} />`
        : recoverable && html`<p>${t('searchUnverifiedTitle')}</p>`}<p class="row-note">${t(fileStatus(row))} ${plain(reason(row))}</p><div class="row-actions">
        <${LibraryException} kind=${!preview && row.candidate?.type} tmdbId=${row.candidate?.tmdb_id} review=${review} at=${key} />
        ${confirmable.has(row.index) && html`<button disabled=${review.busy} onClick=${() => confirm(confirmFile, [row.index])}>
          ${buttonText(confirmFile, 'confirmRecognition', 'confirming')}</button>`}
        ${(canEdit && editable || restorable) && html`<button disabled=${review.busy || editingBlocked} onClick=${() => toggleSkip(row, skip)}>
          ${buttonText(skip, row.state === 'skipFile' ? 'restoreFile' : 'skipFile', 'submitting')}</button>`}
        ${editable && html`<button disabled=${review.busy || (!recoverable && editingBlocked) || (formOpen && !replaced)} onClick=${event => openMapping(row, event.currentTarget)}>${mappingAction(row)}</button>`}
      </div></div>`,
    ] };
  }
  return html`<${ReviewStatus} review=${review} /><section class="panel job-summary">
    <header><h2>${plain(job.title)}</h2></header><small>${t('scrapeHint')}</small>
    <p class="job-status"><strong>${plain(job.status_text)}</strong> · ${t('currentStep')}：${label('step', job.step)}
      ${job.resolved_policy && ' · ' + approvalMode(job.resolved_policy, job.mode_override)}</p>
    ${job.worker_busy && html`<p role="status">${t('workerBusy')}</p>`}
    <div class="review-actions job-actions">
      ${(replan || job.mode_changed) && html`<button class="primary" disabled=${review.busy || !replan} onClick=${() => run('replan', 'replan_job', { expected_plan_id: job.plan, current_settings: true, formal: formalAction }, formalAction ? 'formalPlanReady' : 'replanned')}>${buttonText('replan', formalAction ? 'formalOrganize' : 'replanCurrent', 'replanning')}</button>`}
      ${confirmable.size > 0 && html`<button class="primary" disabled=${review.busy} onClick=${() => confirm('confirmAll')}>${buttonText('confirmAll', 'confirmAll', 'confirming')}</button>`}
      ${job.status === 'NEEDS_APPROVAL' && job.resolved_policy.execution === 'apply' && !replan && html`<button class="primary" disabled=${review.busy || job.can_retry_plan || !!validationError || validation?.valid === false}
        onClick=${approve}>${buttonText('approve', 'approve', 'approving')}</button>`}
      ${retryValidation && html`<button disabled=${review.busy} onClick=${() => review.run(null, 'refresh')}>${t('retryValidation')}</button>`}
      ${job.can_skip_scrape && html`<button disabled=${review.busy}
        onClick=${() => run('skipScrape', 'skip_scrape', {expected_plan_id: job.plan}, 'scrapeSkipped')}>${t('skipScrape')}</button>`}
      ${mayRetry && html`<button disabled=${review.busy} onClick=${() => run('retry', 'resume_task', {}, 'retried')}>${buttonText('retry', job.step === 'verify' ? 'reverify' : 'retry', 'retrying')}</button>`}
      ${job.status === 'NEEDS_INPUT' && plan?.executing_job === id && ['applying', 'rolling_back'].includes(plan.status)
        && html`<${RollbackAction} planId=${plan.id} jobId=${id} review=${review} at="rollback" />`}
    </div>
    <div class="action-feedback">${mainActions.includes(review.origin) && result(review.origin)}</div>
    ${(!terminal || review.origin === 'cancel') && html`<div class="danger-actions">
      ${!terminal && html`<button class="danger" ref=${cancelButton} disabled=${review.busy || cancelling}
        onClick=${() => { review.clearResult(); setCancelling(true); }}>${t('cancelJob')}</button>`}
      ${cancelling && !terminal && html`<div role="group" tabindex="-1" ref=${reveal} aria-label=${t('confirmCancel')}><p>${t('cancelQuestion')}</p>
        <button class="danger" disabled=${review.busy} onClick=${() => run('cancel', 'cancel_task', {}, 'cancelled')}>${buttonText('cancel', 'confirmCancel', 'cancelling')}</button>
        <button disabled=${review.busy} onClick=${() => { setCancelling(false); reveal(cancelButton.current); }}>${t('keepJob')}</button></div>`}
      ${result('cancel')}</div>`}
    <ol class="review-stages" aria-label=${t('step')}>${stages.map((stage, i) => html`<li class=${i < progress && !job.body.step_notes?.[stage] ? 'passed' : ''} aria-current=${current === stage ? 'step' : undefined}>
      ${job.body.step_notes?.[stage] || label('step', stage)}</li>`)}</ol>
    ${preview && html`<p>${t('previewPlacement')}</p>`}
    ${placed && (preview || job.mode_changed) && html`<p>${t('existingPlacement')}</p>`}
    ${job.mode_changed && !replan && html`<p>${t('pendingJournal')}</p>`}
    <${Explanation} explanation=${job.explanation}>
      ${manualFile && job.review_version && html`<button disabled=${review.busy}
        onClick=${event => openMapping(manualFile, event.currentTarget)}>${mappingAction(manualFile)}</button>`}
      ${job.error_details?.folders?.length > 0 && html`<p>发给 TMM 的文件夹：</p><ul aria-label="发给 TMM 的文件夹">${job.error_details.folders.map(folder =>
        html`<li><code>${folder}</code></li>`)}</ul>`}</${Explanation}>
    ${mountWarning && job.explanation?.code !== mountWarning.code && html`<${Explanation}
      explanation=${validation?.mount_explanation || plan?.mount_explanation} />`}
    <${TechnicalDetails} rows=${[[t('jobId'), id], [t('planId'), plan?.id], [t('statusCode'), job.status], [t('stepCode'), job.step],
      [t('errorCode'), job.explanation?.code], [t('errorMessage'), rawError || job.review_error],
      ['挂载检查', mountWarning?.message !== job.error ? mountWarning?.message : null]]}>
      <h2>${t('evidence')}</h2>
      ${[[t('ruleHints'), decision.rule_hints], [t('aiDecision'), { ...decision, rule_hints: undefined, warnings: job.warnings }],
        [t('libraryMatches'), [...new Set((plan?.items || []).map(item => item.existing_work).filter(Boolean)),
          ...(plan?.notes?.ambiguous_existing_works || [])]]].map(([title, value]) =>
          html`<${Disclosure} title=${title}><pre>${describe(value)}</pre></${Disclosure}>`)}
    </${TechnicalDetails}>
    </section>
    <section class="panel"><h2>${t('fileReview')}</h2><dl class="review-counts">${Object.entries(counts).map(([key, count]) =>
      html`<div><dt>${t(key)}</dt><dd>${count}</dd></div>`)}</dl>
      <${Rows} columns=${['sourceFile', 'recognition', 'targetPath', 'status']} caption=${t('fileReview')}
        rows=${rows.map(reviewRow)} /></section>
    <${Notice} message=${validationError || (job.plan_staleness && browseReason(job.plan_staleness)) || job.review_error && t('reviewUnavailable')} />
    ${Object.keys(paths).length > 0 && html`<section class="panel"><h2>${t('fileConflict')}</h2><${Rows} caption=${t('fileConflict')}
      columns=${['targetPath', 'existingFile']} rows=${Object.entries(paths).map(([target, files]) =>
        ({ key: target, cells: [target, files.map(plain).join('\n')] }))} /></section>`}`;
}
