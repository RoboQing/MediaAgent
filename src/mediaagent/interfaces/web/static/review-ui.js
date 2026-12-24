import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke } from './api.js';
import { locale, taskError, plain, t, label } from './strings.js';
import { Explanation, followRow, reveal, PlanInfo, TechnicalDetails, useModal } from './ui.js';

export const route = (group, id) => '#/workbench/' + group + '/' + encodeURIComponent(id);
export const when = seconds => Number.isFinite(seconds) ? new Date(seconds * 1000).toLocaleString(locale) : t('missing');
export const describe = value => value == null ? t('missing') : typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
export function failureText(err) {
  if (!err.code && !(err instanceof Error) && err.message) return err.message;
  if (err.code === 'busy') return t('workerBusy');
  if (err.explanation) return explainedFailure(err.explanation, err.message);
  if (err.code === 'rollback_changed') return t('rollbackChanged');
  if (err.code === 'plan_changed') return t('planChanged');
  if (err.code === 'configuration_changed') return t('configurationChanged');
  if (err.code === 'invalid_state' && err.message) return errorText(err);
  if (err.field || ['rate_limited', 'network_error', 'invalid_response', 'tmm_busy'].includes(err.code)) return errorText(err);
  return taskError(err.code);
}

function explainedFailure(explanation, message) {
  return html`<${Explanation} explanation=${explanation} />
    <${TechnicalDetails} rows=${[[t('errorCode'), explanation.code], [t('errorMessage'), message]]} />`;
}

function waitForVisibility(signal) {
  return new Promise(resolve => {
    function wake() {
      signal.removeEventListener('abort', wake);
      resolve();
    }
    document.addEventListener('visibilitychange', wake, { once: true, signal });
    signal.addEventListener('abort', wake, { once: true });
  });
}

// The route (or filter) owns both its reads and any password dialog they trigger.
export function useReview(load, changed, revision, backgroundRead = false) {
  const [controller] = useState(() => new AbortController());
  const signal = controller.signal;
  const [{ data, background }, setData] = useState({ data: null, background: false });
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(true);
  const [readError, setReadError] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [action, setAction] = useState(null);
  const locked = useRef(false);
  const sequence = useRef(0);
  async function reload(readSignal = signal, background = false) {
    const version = ++sequence.current;
    const current = () => !signal.aborted && !readSignal.aborted && version === sequence.current;
    try {
      const result = await load(readSignal);
      if (current()) {
        setReadError('');
        setData({ data: result, background });
      }
      return result;
    } catch (err) {
      if (background && current()) setReadError(failureText(err));
      throw err;
    }
  }
  async function run(action, at = null) {
    if (locked.current || signal.aborted) return;
    const trigger = document.activeElement;
    locked.current = true;
    setAction({ at, refreshing: !action });
    setBusy(true);
    setError('');
    setMessage('');
    try {
      if (action) {
        const notice = typeof action === 'function' ? await action(signal) : action;
        signal.throwIfAborted();
        if (notice === false) return;
        setMessage(notice || '');
        changed?.();
      }
      await reload();
      if (!action && at && !signal.aborted) setMessage(t('refreshed'));
    } catch (err) {
      if (!signal.aborted) {
        if (err.code === 'confirmation_cancelled') {
          requestAnimationFrame(() => trigger?.focus());
          return;
        }
        if (err.code === 'busy') {
          setMessage(t('workerBusy'));
          try {
            while (!signal.aborted) {
              if (document.hidden) {
                await waitForVisibility(signal);
                continue;
              }
              if (!await invoke('worker_busy', {}, signal) && !document.hidden) break;
              await new Promise(resolve => setTimeout(resolve, 750));
            }
            if (!signal.aborted) {
              setMessage('');
              await reload();
            }
          } catch (error) {
            if (!signal.aborted) setError(failureText(error));
          }
          return;
        }
        if (at === 'refresh') setReadError(failureText(err));
        else setError(failureText(err));
        if (['plan_changed', 'policy_changed', 'configuration_changed', 'source_changed', 'target_changed'].includes(err.code)) {
          try { await reload(); } catch (loadError) { if (!signal.aborted) setError(failureText(loadError)); }
        }
      }
    } finally {
      locked.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }
  useEffect(() => {
    let current = true;
    setReading(!backgroundRead || !data);
    reload(signal, backgroundRead).catch(err => {
      if (current) setReadError(failureText(err));
    }).finally(() => {
      if (current) setReading(false);
    });
    return () => { current = false; };
  }, [revision]);
  useEffect(() => () => controller.abort(), []);
  function clearResult() {
    setAction(null);
    setMessage('');
    setError('');
  }
  return { data, background, origin: action?.at, refreshing: action?.refreshing, clearResult,
    busy: busy || reading, error, readError, message, run, reload, signal };
}

// The caller keeps this slot mounted even if refreshing the data removes its button.
export function ActionResult({ review, at, children }) {
  if (review.origin === at && review.busy && review.message === t('workerBusy')) {
    return html`<p role="status">${review.message}</p>`;
  }
  if (review.origin === at && review.refreshing && review.busy) {
    return html`<button type="button" disabled>${t('refreshing')}</button>`;
  }
  if (review.origin !== at || review.busy || !(review.error || review.message)) return null;
  return html`<div><div ref=${reveal} tabindex="-1" class=${review.error ? 'notice' : undefined}
    role=${review.error ? 'alert' : 'status'}>${review.error || review.message} ${children}</div>
    ${review.error && html`<button type="button" onClick=${() => review.run(null, at)}>${t('refresh')}</button>`}</div>`;
}

export function ReviewStatus({ review, focus = false }) {
  const retrying = review.origin === 'refresh';
  if (review.origin != null && !retrying && !review.readError) return null;
  const error = review.readError || review.error;
  const ref = !review.busy && (focus || retrying) ? reveal : null;
  return html`${error && html`<div class="notice" role="alert" tabindex="-1" ref=${ref}>${error}</div>`}
    ${(error || retrying && review.busy) && html`<button disabled=${review.busy}
      onClick=${() => review.run(null, 'refresh')}>${t(review.busy ? 'refreshing' : 'refresh')}</button>`}
    ${(review.busy || review.message && !error) && html`<p role="status" tabindex="-1" ref=${ref}>
      ${review.busy ? t('loading') : review.message}</p>`}`;
}

export function Rows({ columns, rows, caption }) {
  if (!rows.length) return html`<p class="empty">${t('noItems')}</p>`;
  return html`<table class="review-table" aria-label=${caption}><thead><tr>
    ${columns.map(column => html`<th scope="col">${t(column)}${column === 'planId' && html`<${PlanInfo} />`}</th>`)}</tr></thead><tbody>
    ${rows.flatMap(({ key, cells, href, detail }, rowIndex) => {
      const row = html`<tr key=${key} class=${href ? 'row-link' : undefined}
        onClick=${href ? event => followRow(event, href) : undefined}>${cells.map((cell, i) =>
          html`<td data-label=${t(columns[i])}>${columns[i] === 'planId' && rowIndex === 0
            ? html`<span>${cell ?? t('missing')}<span class="mobile-plan-info"><${PlanInfo} /></span></span>` : cell ?? t('missing')}</td>`)}</tr>`;
      return detail ? [row, html`<tr key=${'detail/' + key} class="expanded-row">
        <td colspan=${columns.length}>${detail}</td></tr>`] : [row];
    })}
    </tbody></table>`;
}

// Review the immutable file list and require an explicit choice for each execution mode.
export function PlanDecision({ plan, confirmation, actions = [], busy, blocked }) {
  const [checked, setChecked] = useState(false);
  const conversion = plan?.kind === 'migration';
  const destinations = plan?.destinations;
  blocked = blocked || Boolean(plan?.mount_warning);
  return html`${plan?.mount_explanation && explainedFailure(plan.mount_explanation, plan.mount_warning.message)}${plan && html`<${Rows} caption=${t('fileReview')}
    columns=${['sourceFile', 'targetPath', ...(conversion ? ['linkMode'] : destinations ? ['status'] : [])]}
    rows=${plan.items.map((item, index) => ({ key: index, cells: [
      item.source ? item.root + '/' + item.source : [plan.files?.[item.input]?.path, item.member].filter(Boolean).join(' · '),
      plain(item.target), ...(conversion ? [t(item.previous_mode || 'hardlink') + ' → ' + t(item.mode)]
        : destinations ? [t(destinations[item.target])] : []),
    ] }))} />`}
    ${actions.length > 0 && html`<label><input type="checkbox" checked=${checked} disabled=${busy || blocked}
      onChange=${e => setChecked(e.currentTarget.checked)} /> ${confirmation}</label>
      <div class="review-actions">${actions.map(action => html`<button disabled=${busy || blocked || !checked}
        onClick=${() => { setChecked(false); action.run(); }}>${action.text}</button>`)}</div>`}`;
}

export function JobProgress({ job }) {
  return html`<strong>${job.status_text}</strong> · ${t('currentStep')}${t('colon')}${label('step', job.step)}`;
}

export function WorkEntry({ job = {}, row, problem, open, actions, children }) {
  const result = !job.next_step && row?.kind === 'result';
  const action = row?.action;
  const direct = action === 'correct' && row.editable || action === 'review' && row.status === 'approval';
  const tone = { placed: 'reachable', approval: 'configured', failed: 'error', conflict: 'error',
    uncertain: 'error', review: 'offline', unrecognized: 'offline' }[row?.status] || (job.status === 'FAILED' ? 'error' : 'unknown');
  const reason = job.next_step || row?.explanation?.what || row?.reason_text;
  return html`<article class=${result ? 'entry result' : 'entry'}>
    <div>${children}<strong>${row?.title || job.title}</strong>
      ${row && html`<p class="path">${row.path.split('/').pop()} <span><b>→</b> ${row.target_text}</span></p>`}</div>
    <div><span class="status" data-status=${job.next_step ? 'configured' : tone}>${job.next_step ? job.status_text : row?.status_text || job.status_text}</span>
      <p>${result && when(row.updated) + ' · '}${reason || problem || label('step', job.step)}</p>
      ${!actions && html`<${Explanation} compact explanation=${row?.explanation} />`}
      ${row && !job.next_step && job.status && job.status !== 'COMPLETED' && html`<p><${JobProgress} job=${job} /></p>`}
      ${reason && problem && problem !== reason && html`<p>${problem}</p>`}</div>
    <div class="actions">${actions || html`${!job.next_step && html`<button class=${direct ? '' : 'link'}
      onClick=${e => open(job.id, row, direct ? action : 'view', e.currentTarget)}>
      ${direct ? row.action_text : t('viewJob')}</button>`}
      ${(job.next_step || direct && action === 'correct') && html`<a href=${route('jobs', job.id)}>${t('fullJob')}</a>`}`}</div>
  </article>`;
}

function RollbackDialog({ planId, jobId, close, submit, call, inline, loaded, submitting }) {
  const dialog = useModal();
  const args = { plan_id: planId, ...(jobId ? { job_id: jobId } : {}) };
  const preview = useReview(signal => call('preview_rollback', args, signal));
  useEffect(() => { if (!preview.busy) loaded(); }, [preview.busy]);
  const targets = preview.data?.targets || [];
  const body = html`
    <h2>${t('rollbackPlan')}<${PlanInfo} /></h2><p>${t('rollbackTargets')} <code>${planId}</code></p>
    <${ReviewStatus} review=${preview} />
    ${preview.data && (targets.length ? html`<ul>${targets.map(({ path, kind, root, source }) => html`<li>
      <code>${plain(path)}</code>
      ${kind === 'restore' && source && html` → <code>${root && root !== 'library' && root + '/'}${source}</code>`}
    </li>`)}</ul>`
      : html`<p>${t('noItems')}</p>`)}
    <div class="form-actions"><button autofocus=${!inline} disabled=${submitting} onClick=${close}>${t('cancel')}</button>
      <button disabled=${submitting || preview.busy || (!targets.length && !['applying', 'rolling_back'].includes(preview.data?.status))} onClick=${() => submit({ ...args, expected_digest: preview.data.digest })}>
        ${t(submitting ? 'reverting' : 'confirmRollback')}</button></div>`;
  return inline ? html`<div role="group" class="rollback-preview" tabindex="-1" ref=${preview.busy ? null : reveal}
      aria-label=${t('rollbackPlan')}>${body}</div>`
    : html`<dialog ref=${dialog} aria-label=${t('rollbackPlan')} onCancel=${close}>${body}</dialog>`;
}

export function RollbackAction({ planId, jobId, review, run = review.run, at = null, call = invoke, text = t('rollbackPlan'), explainPlan = false }) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const trigger = useRef(null);
  function close() {
    setOpen(false);
    setLoading(false);
    reveal(trigger.current);
  }
  return html`<button ref=${trigger} disabled=${review.busy || open} onClick=${() => { review.clearResult(); setOpen(true); setLoading(true); }}>
      ${at && loading ? t('loading') : at && review.busy && review.origin === at ? t('reverting') : text}</button>${explainPlan && html`<${PlanInfo} />`}
    ${open && html`<${RollbackDialog} planId=${planId} jobId=${jobId} call=${call} inline=${!!at}
      loaded=${() => setLoading(false)} close=${close} submitting=${review.busy} submit=${async args => {
        if (!at) setOpen(false);
        await run(async signal => { await call('rollback', args, signal); return t('reverted'); }, at);
        setOpen(false);
      }} />`}`;
}
