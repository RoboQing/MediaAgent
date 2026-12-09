import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke } from './api.js';
import { plain, t } from './strings.js';
import { Notice, useModal } from './ui.js';

export const route = (group, id) => '#/workbench/' + group + '/' + encodeURIComponent(id);
export const when = seconds => Number.isFinite(seconds) ? new Date(seconds * 1000).toLocaleString('zh-CN') : t('missing');
export const describe = value => value == null ? t('missing') : typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
export const failureText = err => err.code === 'rollback_changed' ? t('rollbackChanged') : err.code === 'plan_changed' ? t('planChanged') : err.code === 'configuration_changed' ? t('configurationChanged') + ' (configuration_changed)' : errorText(err);

// The route (or filter) owns both its reads and any password dialog they trigger.
export function useReview(load, changed, revision) {
  const [controller] = useState(() => new AbortController());
  const signal = controller.signal;
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(true);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const locked = useRef(false);
  const sequence = useRef(0);
  async function reload() {
    const version = ++sequence.current;
    const result = await load(signal);
    if (!signal.aborted && version === sequence.current) setData(result);
    return result;
  }
  async function run(action) {
    if (locked.current || signal.aborted) return;
    locked.current = true;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      if (action) {
        const notice = await action(signal);
        signal.throwIfAborted();
        if (notice === false) return;
        setMessage(notice || '');
        changed?.();
      }
      await reload();
    } catch (err) {
      if (!signal.aborted) {
        setError(failureText(err));
        if (['plan_changed', 'policy_changed', 'target_changed'].includes(err.code)) {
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
    setReading(true);
    reload().then(() => {
      if (current) setError('');
    }).catch(err => {
      if (current) setError(failureText(err));
    }).finally(() => {
      if (current) setReading(false);
    });
    return () => { current = false; };
  }, [revision]);
  useEffect(() => () => controller.abort(), []);
  return { data, busy: busy || reading, error, message, run, reload, signal };
}

export function ReviewStatus({ review }) {
  return html`<${Notice} message=${review.error} />
    ${review.error && html`<button disabled=${review.busy} onClick=${() => review.run()}>${t('refresh')}</button>`}
    ${(review.busy || review.message) && html`<p role="status">${review.busy ? t('loading') : review.message}</p>`}`;
}

export function Rows({ columns, rows, caption }) {
  if (!rows.length) return html`<p class="empty">${t('noItems')}</p>`;
  return html`<table class="review-table" aria-label=${caption}><thead><tr>
    ${columns.map(column => html`<th scope="col">${t(column)}</th>`)}</tr></thead><tbody>
    ${rows.map(({ key, cells }) => html`<tr key=${key}>${cells.map((cell, i) =>
      html`<td data-label=${t(columns[i])}>${cell ?? t('missing')}</td>`)}</tr>`)}
    </tbody></table>`;
}

// Review the immutable file list and require an explicit choice for each execution mode.
export function PlanDecision({ plan, confirmation, actions = [], busy, blocked }) {
  const [checked, setChecked] = useState(false);
  const conversion = plan?.kind === 'migration';
  const destinations = plan?.destinations;
  return html`${plan && html`<${Rows} caption=${t('fileReview')}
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

export function JobLink({ job }) {
  return html`<a href=${route('jobs', job.id)}>${plain(job.download_name || job.body?.download?.name || job.goal)} <small>${plain(job.id)}</small></a>`;
}

function RollbackDialog({ planId, jobId, close, submit, call }) {
  const dialog = useModal();
  const args = { plan_id: planId, ...(jobId ? { job_id: jobId } : {}) };
  const preview = useReview(signal => call('preview_rollback', args, signal));
  const targets = preview.data?.targets || [];
  return html`<dialog ref=${dialog} aria-label=${t('rollbackPlan')} onCancel=${close}>
    <h2>${t('rollbackPlan')}</h2><p>${t('rollbackTargets')} <code>${planId}</code></p>
    <${ReviewStatus} review=${preview} />
    ${preview.data && (targets.length ? html`<ul>${targets.map(({ path }) => html`<li><code>${plain(path)}</code></li>`)}</ul>`
      : html`<p>${t('noItems')}</p>`)}
    <div class="form-actions"><button onClick=${close}>${t('cancel')}</button>
      <button disabled=${preview.busy || (!targets.length && preview.data?.status !== 'rolling_back')} onClick=${() => submit({ ...args, expected_digest: preview.data.digest })}>
        ${t('confirmRollback')}</button></div></dialog>`;
}

export function RollbackAction({ planId, jobId, review, call = invoke, text = t('rollbackPlan') }) {
  const [open, setOpen] = useState(false);
  return html`<button disabled=${review.busy} onClick=${() => setOpen(true)}>${text}</button>
    ${open && html`<${RollbackDialog} planId=${planId} jobId=${jobId} call=${call} close=${() => setOpen(false)}
      submit=${args => {
        setOpen(false);
        review.run(async signal => { await call('rollback', args, signal); return t('reverted'); });
      }} />`}`;
}
