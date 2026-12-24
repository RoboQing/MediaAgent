import { statusInterval } from './list-monitor.js';
import { readSettings, saveSettings } from './settings/revision.js';
import { RememberCorrection } from './settings/corrections.js';
import { html, useEffect, useLayoutEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { useLoad } from './settings/fields.js';
import { invoke } from './api.js';
import { jobApprovalMode, browseReason, pageProblems, label, libraryCopy, locale, metadataDiagnostic, plain, t } from './strings.js';
import { Disclosure, Explanation, Notice, reveal, TechnicalDetails, TmdbLink, useModal } from './ui.js';
import { ActionResult, describe, failureText, JobProgress, ReviewStatus, RollbackAction, Rows, WorkEntry, route, useReview } from './review-ui.js';

const stages = ['download', 'plan', 'apply', 'scrape', 'refresh', 'verify'];
// The worker moves jobs out of these states on its own; the page follows them.
const working = ['READY', 'RUNNING', 'WAITING_EVENT'];
const year = date => typeof date === 'string' && /^\d{4}/.test(date) ? date.slice(0, 4) : null;

// TMDB answers in the configured metadata language; show that title, the original title and the year.
function matchText(match) {
  const title = plain(match.title || match.name);
  const original = match.original_title || match.original_name;
  const date = year(match.release_date || match.first_air_date);
  return html`${t('matchTitle')(title, date)}${original && original !== title && html`<small>${plain(original)}</small>`}`;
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

function mappingText({ candidate, title }) {
  return html`${[candidate && label('mediaType', candidate.type), title].filter(Boolean).join(' · ')}
    ${candidate?.tmdb_id && html` · <${TmdbLink} kind=${candidate.type} id=${candidate.tmdb_id} />`}`;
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

// Other pages can open the same dialog with just the job and source, without a task-page loader.
export function RecognitionDialog({ id, source, changed, close }) {
  const review = useReview(signal => invoke('get_job_status', { job_id: id, review: true }, signal), changed, id);
  const job = review.data;
  useFollowJob(id, job, review);
  return html`<${Correction} job=${job} source=${source} review=${{ ...review, standalone: true }} close=${close} />`;
}

function Correction({ job, source, review, close, candidates }) {
  const dialog = useModal();
  const row = job?.work_rows.find(item => item.root === source.root && item.path === source.path);
  function cancel(event) {
    event.preventDefault();
    if (!review.origin || !review.busy) close();
  }
  return html`<dialog class="correction" ref=${dialog} aria-label=${t('correct')} onCancel=${cancel} onKeyDown=${e => { if (e.key === 'Escape') cancel(e); }}>
    <h2>${t('correct')}</h2>
    ${job ? html`<${CorrectionDraft} ...${{ job, row, review, close, candidates }} />`
      : html`<${ReviewStatus} review=${review} /><button onClick=${cancel}>${t('cancel')}</button>`}
  </dialog>`;
}

function draftMappings(files, edits) {
  const mappings = [];
  for (const file of files) {
    const edit = edits[file.index];
    if (!edit) continue;
    const mapping = { index: file.index, source: { root: file.root, path: file.path }, source_revision: file.source_revision };
    if (!file.video) mapping.video_index = edit.video_index;
    else if (edit.ignore || edit.ignore === false && !edit.kind) mapping.ignore = edit.ignore;
    else {
      const { kind, choice, season, episodes, library } = edit;
      if (!(Number(choice) > 0)) return null;
      Object.assign(mapping, { type: kind, tmdb_id: Number(choice), library });
      if (kind === 'tv') {
        if (season === '' || !/^\d+(,\d+)*$/.test(episodes)) return null;
        Object.assign(mapping, { season: Number(season), episodes: episodes.split(',').map(Number) });
      } else if (file.candidate?.tmdb_id === mapping.tmdb_id && file.candidate.edition) {
        mapping.edition = file.candidate.edition;
      }
    }
    mappings.push(mapping);
  }
  return mappings;
}

function CorrectionDraft({ job, row, review, close, candidates = [] }) {
  // Keep the original source versions, including when a background refresh replaces the job.
  const [{ files, version }] = useState({ files: job.work_rows, version: job.review_version });
  const [file, select] = useState(row);
  const [edits, setEdits] = useState(() => Object.fromEntries(candidates.map(({ index, candidate }) =>
    [index, { kind: candidate.type, choice: candidate.tmdb_id,
      season: candidate.season ?? '', episodes: candidate.episodes?.join(',') ?? '' }])));
  const current = job.work_rows.find(item => item.id === file?.id);
  const replaced = current?.source_revision && current.source_revision !== file?.source_revision;
  // An explicit pairing or library choice can produce exactly the old paths.
  const changed = files !== job.work_rows && files.some((item, i) => {
    const next = job.work_rows[i];
    return item.id !== next?.id || item.video_index !== next.video_index || item.preferred_library !== next.preferred_library;
  });
  const stale = replaced || changed || !current?.editable || version !== job.review_version || current.index !== file.index;
  const staleMessage = replaced ? t('mappingSourceReplaced') : current?.explanation?.what || t('mappingChanged');
  const input = useRef(null);
  // Finish the row switch before the user can focus the next field.
  useLayoutEffect(() => { input.current?.focus(); input.current?.select(); }, [file]);
  const candidate = file?.candidate || {};
  const edit = edits[file?.index] || {};
  const kind = edit.kind || candidate.type || (/S\d+E\d+/i.test(file?.path) ? 'tv' : 'movie');
  const season = edit.season ?? candidate.season ?? '';
  const episodes = edit.episodes ?? candidate.episodes?.join(',') ?? '';
  const title = edit.query?.title ?? candidate.title ?? '';
  const query = edit.query || file;
  function change(item, values) {
    setEdits({ ...edits, [item.index]: { ...edits[item.index], ...values } });
  }
  function update(title, delay = false, type = kind) {
    change(file, { kind: type, choice: null, query: { title, delay }, ...(type !== kind && { library: '' }) });
  }
  const layout = useLoad(signal => invoke('list_libraries', {}, signal), []);
  const matches = useLoad(async signal => {
    if (!file?.video || stale || !title.trim()) return null;
    if (query.delay) await new Promise(resolve => setTimeout(resolve, 300));
    signal.throwIfAborted();
    return invoke('search_metadata', { title: title.trim(), kind }, signal).then(
      rows => ({ query, rows: rows.filter(item => Number.isSafeInteger(item?.id) && item.id > 0 && !item.excluded) }),
      error => ({ query, error: failureText(error) }));
  }, [query]);
  const { rows, error } = matches.value && matches.value.query === query ? matches.value : {};
  const previous = candidate.type === kind && candidate.tmdb_id;
  const restore = !file?.unverified && title.trim() === candidate.title;
  const selected = rows?.length === 1 ? rows[0] : restore && rows?.find(item => item.id === previous);
  const choice = Object.hasOwn(edit, 'choice') ? edit.choice : file?.unverified && candidate.title ? null : candidate.tmdb_id;
  const tmdbId = choice ?? selected?.id ?? '';
  const searching = matches.loading && !query?.delay;
  const skipped = edit.ignore ?? file?.status === 'skipped';
  const choosing = tmdbId || edit.kind || Object.hasOwn(edit, 'choice');
  const draft = !file?.video || skipped || !choosing ? edits
    : { ...edits, [file.index]: { ...edit, kind, season, episodes, choice: tmdbId } };
  const mappings = !stale && draftMappings(files, draft);
  // A future match uses just this video's identity, never its library or edition.
  const { library, edition, ...mapping } = !stale && file.video && draftMappings([file], draft)?.[0] || {};
  const correction = { job_id: job.id, expected_plan_id: version, mapping };
  const remember = file?.id + '/correction';
  const libraries = layout.value?.libraries.filter(item => item.type === kind) || [];
  const busy = review.busy || job.worker_busy;
  function switchFile(next) {
    setEdits(draft);
    select(next);
  }
  function skipButton(item) {
    if (!item.can_skip) return null;
    const original = item.status === 'skipped';
    const ignored = edits[item.index]?.ignore ?? original;
    function toggle() {
      const next = { ...edits };
      if (item === file) next[item.index] = draft[item.index];
      if (ignored !== original && !next[item.index]?.kind) delete next[item.index];
      else next[item.index] = { ...next[item.index], ignore: !ignored };
      setEdits(next);
    }
    return html`<button disabled=${busy} onClick=${toggle}>${t(ignored ? 'restoreFile' : 'skipFile')}</button>`;
  }
  return html`<fieldset disabled=${review.busy}>
    <p>${file?.path}</p>
    ${file?.video && !skipped && html`<div>
    <form class="pair" onSubmit=${event => { event.preventDefault(); update(title); }}>
      <label class="field">${t('titleSearch')}<input type="search" autofocus ref=${input} value=${title}
        readonly=${stale} maxLength="300" onInput=${e => update(e.target.value, true)} required /></label>
      <button disabled=${stale || !title.trim() || searching}>${t(searching ? 'searching' : 'search')}</button>
    </form>
    <fieldset><legend>${t('searchResults')}</legend><div aria-live="polite">
      ${!stale && error && html`<div class="notice" role="alert" ref=${scrollNear}>${error}</div>`}
      ${rows?.length === 0 && html`<p role="status" ref=${scrollNear}>${t('noTitles')}</p>`}
      ${rows && rows.map(item => html`<label class="check" key=${item.id}>
        <input type="radio" name="work" disabled=${stale} checked=${Number(tmdbId) === item.id} onChange=${() => change(file, { choice: item.id })} />
        ${matchText(item)}</label>`)}
    </div></fieldset>
    <div class="pair"><label class="field">${t('type')}
      <select aria-label=${t('type')} value=${kind} disabled=${stale} onChange=${e => update(title, false, e.target.value)}>
        <option value="movie">${t('movie')}</option><option value="tv">${t('tv')}</option></select></label>
      <label class="field">${t('tmdbId')}<input type="number" min="1" value=${tmdbId} readonly=${stale}
        onInput=${e => change(file, { choice: e.target.value })} /></label></div>
    ${kind === 'tv' && html`<div class="pair"><label class="field">${t('season')}<input type="number" min="0" value=${season}
      readonly=${stale} onInput=${e => change(file, { season: e.target.value })} /></label>
      <label class="field">${t('episodes')}<input value=${episodes} readonly=${stale} placeholder=${t('episodeHint')}
        onInput=${e => change(file, { episodes: e.target.value })} /></label></div>`}
    ${tmdbId && (libraries.length > 1 || file.preferred_library) && html`<label class="field">${t('reviewLibrary')}
      <select aria-label=${t('reviewLibrary')} disabled=${stale} value=${edit.library ?? file.preferred_library ?? ''}
        onChange=${e => change(file, { library: e.target.value })}>
        <option value="">${t('useSettings')}</option>
        ${libraries.map(item => html`<option value=${item.name}>${item.name}</option>`)}
      </select></label>`}
    ${!stale && tmdbId && html`<div class="correction-options">
      <div><${RememberCorrection} key=${JSON.stringify([title, correction, locale])} args=${correction}
        busy=${busy} review=${review} at=${remember} /></div>
      <div><${LibraryException} kind=${kind} tmdbId=${tmdbId} review=${review} at=${file.id} />
        <small>${t('saveAsException')}</small></div>
    </div>`}
    </div>`}
    <${ActionResult} review=${review} at=${remember}>${review.error && t('corrections').separate}</${ActionResult}>
    ${stale && html`<p class="notice" role="alert" ref=${reveal} tabindex="-1">${staleMessage}</p>`}
    <${MappingPreview} ...${{ mappings, job, version, review, busy, close, stale, files, file, edits, change, skipButton, switchFile }}
      hint=${file?.video ? t(tmdbId ? 'checkMapping' : 'chooseWork') : t('pickPair')} />
    <${ActionResult} review=${review} at=${file?.id} />
  </fieldset>`;
}

function scrollNear(node) {
  if (node) queueMicrotask(() => node.scrollIntoView({ block: 'nearest' }));
}

function showTarget(node) {
  if (node && document.activeElement.type !== 'search' && !document.activeElement.closest('.review-files')) {
    scrollNear(node.parentElement);
  }
}

const sourceKey = item => JSON.stringify([item.root, item.path ?? item.source]);

function previewTargets(result) {
  const targets = new Map();
  for (const item of result.items) targets.set(sourceKey(item), item.target);
  for (const item of result.skipped_items) targets.set(sourceKey(item), t('targetConflict') + ' · ' + item.target);
  for (const item of result.skipped_sources) targets.set(sourceKey(item), t('skippedFile'));
  for (const item of result.deferred_sources) targets.set(sourceKey(item), t('guidePending'));
  return targets;
}

function ReviewFiles({ files, file, targets, latest, edits, change, skipButton, switchFile }) {
  const folder = row => row.path.slice(0, row.path.lastIndexOf('/') + 1);
  const videos = files.filter(row => row.video && row.index != null);
  return html`<ul class="review-files" aria-label=${t('reviewFiles')}>${files.map(row => {
    const edit = edits[row.index];
    const skipped = edit?.ignore ?? row.status === 'skipped';
    const target = targets?.get(sourceKey(row));
    const updated = latest?.get(row.id);
    const owners = !row.video && row.editable && videos.filter(v => row.root === v.root && folder(v) === folder(row));
    return html`<li key=${row.id} aria-current=${file === row ? 'true' : undefined}>
      <strong>${row.root}/${row.path}</strong>
      ${target && html`<div>→ ${target}</div>`}
      ${target && target !== row.target && html`<small>${row.target ? t('originalTarget') + row.target : t('newDestination')}</small>`}
      ${!target && targets && html`<div>${row.video ? row.status_text : t('notInTask')}</div>`}
      ${updated && updated.target !== row.target && html`<div>${t('currentPlan')} ${updated.target || updated.status_text}</div>`}
      ${updated && updated.video_index !== row.video_index && html`<div>${t('currentPair')} ${files[updated.video_index]?.path || t('autoPair')}</div>`}
      ${updated && updated.preferred_library !== row.preferred_library && html`<div>${t('currentLibrary')} ${updated.preferred_library || t('useSettings')}</div>`}
      ${updated?.source_revision && updated.source_revision !== row.source_revision && html`<div>${t('sourceChanged')}</div>`}
      ${owners && html`<label>${t('pairedVideo')}<select aria-label=${t('pairedVideo') + ' ' + row.path}
          value=${edit ? edit.video_index ?? '' : row.video_index ?? ''}
          onChange=${e => change(row, { video_index: e.target.value ? Number(e.target.value) : null })}>
        <option value="">${t('autoPair')}</option>
        ${owners.map(v => html`<option value=${v.index}>${v.path}</option>`)}
      </select></label>`}
      ${row.video && row.editable && html`<div class="row-actions">
        ${row !== file && !skipped && html`<button onClick=${() => switchFile(row)}>${t('correct')}</button>`}
        ${skipButton(row)}
      </div>`}
    </li>`;
  })}</ul>`;
}

function placementNotice(items) {
  const mode = items?.find(item => item.mode === 'copy' || item.mode === 'move')?.mode;
  return mode && html`<p class="notice"><strong>${t(mode)}</strong> · ${t('placementOptions')[mode]}</p>`;
}

function MappingPreview({ mappings, job, version, review, busy, close, hint, stale, ...editor }) {
  const { file } = editor;
  const at = file?.id;
  const single = !stale && editor.files.length === 1;
  const args = { job_id: job.id, expected_plan_id: version, mappings };
  const key = JSON.stringify(mappings);
  const preview = useLoad(async signal => mappings && {
    key, result: await invoke('preview_review', args, signal),
  }, [job, key]);
  useEffect(() => {
    if (preview.code === 'plan_changed' || preview.code === 'source_changed') review.run(null, at);
  }, [preview.code]);
  const result = !preview.loading && preview.value?.key === key && preview.value.result;
  const targets = result ? previewTargets(result) : null;
  const previous = useRef(null);
  if (targets) previous.current = targets;
  const latest = stale ? new Map(job.work_rows.map(row => [row.id, row])) : null;
  const target = file && targets?.get(sourceKey(file));
  const conflicts = result && Object.values(result.conflicts).flat();
  const blocked = busy || !mappings?.length || !result?.review_token || !!conflicts.length || !!result.mount_explanation;
  const ready = !blocked && result.valid && result.items.length &&
    !result.deferred_sources.length && !result.unavailable.length;
  async function save(approve) {
    let saved, updated;
    await review.run(async signal => {
      updated = await invoke('resume_task', { ...args, approve, review_token: result.review_token,
        ...(approve && { expected_execution: 'apply' }) }, signal);
      if (approve && ['FAILED', 'NEEDS_INPUT'].includes(updated.status)) {
        const data = await review.reload();
        const job = data.job || data;
        throw { message: job.explanation?.what || job.status_text };
      }
      saved = t(approve ? 'approvedRunning' : updated.status === 'NEEDS_APPROVAL' ? 'mappingSaved' : 'jobUpdated');
      return review.standalone ? false : saved;
    }, at);
    if (saved) close(saved, updated.status);
  }
  return html`<div>
    ${!stale && html`<div class="folder-preview" aria-live="polite"><strong>${t('corrections').current} · ${t('targetPath')}</strong>
    ${preview.error ? html`<p role="alert" ref=${scrollNear}>${preview.error}</p>`
      : html`<p ref=${target && mappings.length ? showTarget : null}>${target || (mappings?.length && !result ? t('loading') : hint)}</p>`}
    ${result && html`${conflicts.length > 0 && html`<p role="alert">${t('previewConflict')}${conflicts.join(t('listSeparator'))}</p>`}
      ${result.ambiguous_existing_works.length > 0 && html`<p>${t('previewFolders')}${result.ambiguous_existing_works.join(t('listSeparator'))}</p>`}
      ${result.unavailable.map(item => html`<p>${item.path} ${item.explanation.what} ${item.explanation.fix}</p>`)}
      <${Explanation} explanation=${result.mount_explanation} />`}</div>`}
    ${!single && html`<fieldset disabled=${busy || stale}><legend>${t('reviewFiles')}</legend>
      ${stale && previous.current && html`<p>${t('stalePreview')}</p>`}
      <${ReviewFiles} ...${editor} targets=${stale ? previous.current : targets} latest=${latest} />
    </fieldset>`}
    ${result && placementNotice(result.items)}
    ${result && !ready && !blocked && html`<p>${t('saveWhileReviewing')}</p>`}
    <div class="form-actions">
      ${single && html`<div>${editor.skipButton(file)}</div>`}
      <button disabled=${review.busy} onClick=${close}>${t('cancel')}</button>
      <button disabled=${blocked} onClick=${() => save(false)}>${t('submitMapping')}</button>
      ${job.resolved_policy.execution === 'apply' && html`<button class="primary" disabled=${!ready}
        onClick=${() => save(true)}>${t(result?.items?.some(item => item.mode === 'move') ? 'confirmMove' : 'confirmOrganize')}</button>`}</div>
  </div>`;
}

export function useWorkDialog(review, at) {
  const [active, setActive] = useState(null);
  function open(id, source, action, trigger) {
    review.clearResult();
    setActive({ id, source, action, trigger });
  }
  function close(notice, status) {
    if (status === 'NEEDS_APPROVAL') {
      // Refresh the list on approval or dismissal. The original edit button may be gone.
      setActive({ id: active.id, source: active.source, action: 'review', saved: notice });
      return;
    }
    setActive(null);
    const message = typeof notice === 'string' ? notice : active.saved;
    if (message) review.run(message, at);
    else reveal(active.trigger);
  }
  const dialog = active && (active.action === 'correct'
      ? html`<${RecognitionDialog} ...${active} close=${close} />`
      : html`<${TaskDialog} ...${active} close=${close} edit=${() => setActive({ ...active, action: 'correct' })} />`);
  return { open, dialog };
}

export function WorkList({ jobs, caption, review, select, after, at = 'entry', children }) {
  const { open, dialog } = useWorkDialog(review, at);
  const problem = pageProblems();
  return html`<${ActionResult} review=${review} at=${at} />
    <div role="group" aria-label=${caption}>
    ${!jobs.length && !children && html`<p class="empty">${t('noItems')}</p>`}
    ${jobs.map(job => {
      const videos = (job.work_rows || []).filter(row => row.video);
      const issue = job.explanation;
      const note = issue ? problem(issue.code, issue.what) : job.body?.step_notes?.scrape;
      return html`<div class="work-job" key=${job.id} data-job=${job.id}>
        ${(videos.length ? videos : [null]).map((row, i) => html`<${WorkEntry} key=${i ? row.id : job.id} job=${job} row=${row}
          problem=${i === 0 && note} open=${open}>${i === 0 && select?.(job)}</${WorkEntry}>`)}
        ${after?.(job)}
      </div>`;
    })}${children}</div>
    ${dialog}
  `;
}

function TaskDialog({ id, source, close, edit }) {
  const dialog = useModal();
  const submitting = useRef(false);
  function cancel(event) {
    event.preventDefault();
    if (!submitting.current) close();
  }
  return html`<dialog ref=${dialog} class="task-detail" aria-labelledby="task-heading" onCancel=${cancel}>
    <h2 id="task-heading">${t('organization')} ${id}</h2>
    <${JobReview} id=${id} compact=${{ source, close, edit, submitting }} />
  </dialog>`;
}

export function JobReview({ id, changed, compact }) {
  const [editing, edit] = useState(null);
  const editingSource = useRef(null);
  const cancelButton = useRef(null);
  const [cancelling, setCancelling] = useState(false);
  const actionReview = useReview(async signal => {
    const job = await invoke('get_job_status', { job_id: id, review: true }, signal);
    if (!job.plan) return { job };
    const plan = await invoke('get_plan', { plan_id: job.plan }, signal);
    let validation, validationError, validationCode;
    if (!['rolling_back', 'rolled_back'].includes(plan.status)) {
      try { validation = job.validation || await invoke('validate_plan', { plan_id: plan.id, preview: true }, signal); }
      catch (err) { validationError = failureText(err); validationCode = err.code; }
    }
    return { job, plan, validation, validationError, validationCode };
  }, changed);
  const { job, plan, validation, validationError, validationCode } = actionReview.data || {};
  const review = { ...actionReview, busy: actionReview.busy || job?.worker_busy };
  const stale = job?.plan_staleness || ['policy_changed', 'configuration_changed', 'target_changed'].includes(validationCode);
  const retryValidation = job?.status === 'NEEDS_APPROVAL' && !stale && (!!validationError || validation?.valid === false);
  useFollowJob(id, job, actionReview, retryValidation);
  if (!job) return html`<${ReviewStatus} review=${review} />
    ${compact && html`<button onClick=${compact.close}>${t('close')}</button>`}`;
  const conflicts = validation?.conflicts || {};
  const rows = job.work_rows;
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
  const confirmable = new Set(!editingBlocked ? job.confirmable : []);
  const current = job.step.endsWith('_wait') ? 'download' : job.step === 'rollback' ? 'apply' : job.step;
  const progress = current === 'done' ? (job.status === 'DRY_RUN' ? stages.indexOf('apply') : stages.length) : stages.indexOf(current);
  const decision = job.decision || {};
  const paths = { ...(plan?.skipped || {}), ...conflicts };
  const counts = {};
  for (const { status_text: status } of rows) {
    counts[status] = (counts[status] || 0) + 1;
  }
  // Show what is happening at once, then the result; the buttons stay where they are.
  function act(at, work) {
    review.run(async signal => {
      const notice = await work(signal);
      if (compact) {
        compact.close(notice || t('jobUpdated'));
        return false;
      }
      setCancelling(false);
      return notice;
    }, at);
  }
  function toggleSkip(row, at) {
    const ignore = row.status !== 'skipped';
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
  function confirm(at, index) {
    act(at, async signal => {
      const result = await invoke('confirm_recognition', { job_id: id, expected_plan_id: job.review_version,
        indices: [index] }, signal);
      return t(result.status === 'NEEDS_INPUT' ? 'jobUpdated' : 'recognitionConfirmed');
    });
  }
  function approve() {
    act('approve', async signal => {
      const result = job.moves_source
        ? await invoke('resume_task', { job_id: id, expected_plan_id: job.plan, approve: true, expected_execution: 'apply' }, signal)
        : (await invoke('approve_jobs', { job_ids: [id], expected_plan_ids: { [id]: job.plan },
            expected_executions: { [id]: job.resolved_policy.execution } }, signal))[0];
      if (!result.status && result.error) throw result.error;
      if (['FAILED', 'NEEDS_INPUT'].includes(result.status)) {
        changed?.();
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
  const buttonText = (at, text, pending) => t(review.busy && review.origin === at ? pending : text);
  const result = at => html`<${ActionResult} review=${review} at=${at} />`;
  const mainActions = ['replan', 'approve', 'retry', 'skipScrape', 'rollback'];
  const approval = job.status === 'NEEDS_APPROVAL' && job.resolved_policy.execution === 'apply' && !replan && html`<button class="primary" disabled=${review.busy || job.can_retry_plan || !!validationError || validation?.valid === false}
        onClick=${approve}>${buttonText('approve', placed ? 'approve' : job.moves_source ? 'confirmMove' : 'confirmOrganize', 'approving')}</button>`;
  const retry = mayRetry && html`<button disabled=${review.busy} onClick=${() => run('retry', 'resume_task', {}, 'retried')}>${buttonText('retry', job.step === 'verify' ? 'reverify' : 'retry', 'retrying')}</button>`;
  if (compact) {
    const row = rows.find(r => r.id === compact.source?.id);
    compact.submitting.current = actionReview.busy;
    const readOnly = ['placed', 'uncertain', 'skipped'].includes(row?.status);
    const correct = !readOnly && row?.editable && (!editingBlocked || row.unverified);
    const reviewPlan = !readOnly && approval && plan && (['approval', 'conflict'].includes(row?.status) || row?.reason === 'file_unavailable');
    const taskAction = reviewPlan ? approval : retry;
    return html`<h3>${row?.title || job.title} · ${row?.status_text || job.status_text}</h3>
      <p><${JobProgress} job=${job} /></p>
      <p>${row?.explanation?.what || row?.reason_text}</p>
      ${row?.correction && row.explanation?.what && html`<p>${row.reason_text}</p>`}
      ${row?.classification && html`<p>${row.classification.reason_text}</p>`}
      <${Explanation} compact explanation=${row?.explanation} />
      ${job.explanation && html`<p>${job.explanation.what}</p><${Explanation} compact explanation=${job.explanation} />`}
      ${reviewPlan ? html`<h3>${t('approvalScope')(plan.items.length)}</h3>
        <ul>${plan.items.map(item => html`<li>${item.root}/${item.source} → ${item.target}
          ${conflicts[item.target] && html`<p>${t('targetConflict')}</p>`}</li>`)}</ul>`
        : row && html`<h3>${t('sourceFile')}</h3>${row.root}/${row.path}
        <h3>${t('targetPath')}</h3>${row.target_text}`}
      <p>${jobApprovalMode(job)}${row?.mode && ' · ' + t(row.mode)}</p>
      ${reviewPlan && placementNotice(plan.items)}
      <a href=${route('jobs', id)}>${t('fullJob')}</a>
      ${job.worker_busy && html`<p role="status">${t('workerBusy')}</p>`}
      <${Notice} message=${validationError || (!reviewPlan && conflicts[row?.target] && t('targetConflict'))} />
      <${Explanation} explanation=${validation?.mount_explanation || plan?.mount_explanation} />
      <div class="form-actions"><button disabled=${actionReview.busy} onClick=${compact.close}>${t(taskAction || correct ? 'cancel' : 'close')}</button>
        ${correct && html`<button disabled=${review.busy} onClick=${compact.edit}>${t('correct')}</button>`}
        ${taskAction}</div>${result(review.origin)}`;
  }
  function openMapping(row, trigger, candidates) {
    review.clearResult();
    edit({ source: row, candidates, close() {
      const parent = editingSource.current?.closest('tr');
      edit(null);
      requestAnimationFrame(() => {
        const target = trigger.isConnected && !trigger.disabled ? trigger : parent;
        if (target === parent && parent) parent.tabIndex = -1;
        reveal(target);
      });
    } });
  }
  function reviewRow(row) {
    const key = row.id;
    const skip = key + '/skip';
    const { library, editable } = row;
    const allowException = !preview && !['placed', 'uncertain'].includes(row.placement);
    const confirmFile = key + '/confirm';
    const recoverable = row.unverified;
    const detail = !editing && [key, skip, confirmFile].includes(review.origin) && result(review.origin);
    return { key, detail, cells: [
      html`<code ref=${editing?.source.id === key ? editingSource : null}>${row.root}/${row.path}</code>`, mappingText(row),
      html`<div>${plain(row.target_text)} ${library && html`<small>${libraryCopy.destination(library)}</small>`}</div>`,
      html`<div>${row.explanation && html`<${Explanation} explanation=${row.explanation} label=${row.path} />`}
        <p class="row-note">${row.status_text}</p>
        ${(!row.explanation || row.correction) && html`<p>${row.reason_text}</p>`}
        ${row.classification && html`<p>${row.classification.reason_text}</p>`}<div class="row-actions">
        <${LibraryException} kind=${allowException && row.candidate?.type} tmdbId=${row.candidate?.tmdb_id} review=${review} at=${key} />
        ${confirmable.has(row.index) && html`<button disabled=${review.busy} onClick=${() => confirm(confirmFile, row.index)}>
          ${buttonText(confirmFile, 'confirmRecognition', 'confirming')}</button>`}
        ${(row.can_skip || row.action === 'restore') && html`<button disabled=${review.busy || editingBlocked} onClick=${() => toggleSkip(row, skip)}>
          ${buttonText(skip, row.status === 'skipped' ? 'restoreFile' : 'skipFile', 'submitting')}</button>`}
        ${editable && html`<button disabled=${review.busy || (!recoverable && editingBlocked)} onClick=${event => openMapping(row, event.currentTarget)}>${row.video ? t('correct') : t('pairSubtitle')}</button>`}
      </div></div>`,
    ] };
  }
  return html`<${ReviewStatus} review=${review} /><section class="panel job-summary">
    <header><h2>${plain(job.title)}</h2></header><small>${t('scrapeHint')}</small>
    <p class="job-status"><${JobProgress} job=${job} />
      ${job.resolved_policy && ' · ' + jobApprovalMode(job)}</p>
    ${job.worker_busy && html`<p role="status">${t('workerBusy')}</p>`}
    ${placementPending && placementNotice(plan?.items)}
    <div class="review-actions job-actions">
      ${(replan || job.mode_changed) && html`<button class="primary" disabled=${review.busy || !replan} onClick=${() => run('replan', 'replan_job', { expected_plan_id: job.plan, current_settings: true, formal: formalAction }, formalAction ? 'formalPlanReady' : 'replanned')}>${buttonText('replan', formalAction ? 'formalOrganize' : 'replanCurrent', 'replanning')}</button>`}
      ${confirmable.size > 0 && html`<button class="primary" disabled=${review.busy} onClick=${event => {
        const candidates = rows.filter(row => confirmable.has(row.index));
        openMapping(candidates[0], event.currentTarget, candidates);
      }}>${t('confirmAll')}</button>`}
      ${approval}
      ${retryValidation && html`<button disabled=${review.busy} onClick=${() => review.run(null, 'refresh')}>${t('retryValidation')}</button>`}
      ${job.can_skip_scrape && html`<button disabled=${review.busy}
        onClick=${() => run('skipScrape', 'skip_scrape', {expected_plan_id: job.plan}, 'scrapeSkipped')}>${t('skipScrape')}</button>`}
      ${retry}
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
        onClick=${event => openMapping(manualFile, event.currentTarget)}>${t('correct')}</button>`}
      ${job.error_details?.folders?.length > 0 && html`<p>${t('tmmFolders')}</p><ul aria-label=${t('tmmFolders')}>${job.error_details.folders.map(folder =>
        html`<li><code>${folder}</code></li>`)}</ul>`}</${Explanation}>
    ${mountWarning && job.explanation?.code !== mountWarning.code && html`<${Explanation}
      explanation=${validation?.mount_explanation || plan?.mount_explanation} />`}
    <${TechnicalDetails} rows=${[[t('jobId'), id], [t('planId'), plan?.id], [t('statusCode'), job.status], [t('stepCode'), job.step],
      [t('errorCode'), job.explanation?.code], [t('errorMessage'), metadataDiagnostic(job.explanation?.code, rawError) || job.review_error],
      [t('mountCheck'), mountWarning?.message !== job.error ? mountWarning?.message : null]]}>
      <h2>${t('evidence')}</h2>
      ${[[t('ruleHints'), decision.rule_hints], [t('aiDecision'), { ...decision, rule_hints: undefined, warnings: job.warnings }],
        [t('libraryMatches'), [...new Set((plan?.items || []).map(item => item.existing_work).filter(Boolean)),
          ...(plan?.notes?.ambiguous_existing_works || [])]]].map(([title, value]) =>
          html`<${Disclosure} title=${title}><pre>${describe(value)}</pre></${Disclosure}>`)}
    </${TechnicalDetails}>
    </section>
    <section class="panel"><h2>${t('fileReview')}</h2><dl class="review-counts">${Object.entries(counts).map(([key, count]) =>
      html`<div><dt>${key}</dt><dd>${count}</dd></div>`)}</dl>
      <${Rows} columns=${['sourceFile', 'recognition', 'targetPath', 'status']} caption=${t('fileReview')}
        rows=${rows.map(reviewRow)} /></section>
    ${editing && html`<${Correction} job=${job} review=${actionReview} ...${editing} />`}
    <${Notice} message=${validationError || (job.plan_staleness && browseReason(job.plan_staleness)) || job.review_error && t('reviewUnavailable')} />
    ${Object.keys(paths).length > 0 && html`<section class="panel"><h2>${t('fileConflict')}</h2><${Rows} caption=${t('fileConflict')}
      columns=${['targetPath', 'existingFile']} rows=${Object.entries(paths).map(([target, files]) =>
        ({ key: target, cells: [target, files.map(plain).join('\n')] }))} /></section>`}`;
}
