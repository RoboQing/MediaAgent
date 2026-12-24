import { html, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { fieldLabels, locale, settingsCopy, t } from '../strings.js';
import { Feedback, lockReason, useAction, useLoad } from './fields.js';
import { useDraftBase } from './draft-base.js';

function Destination({ result }) {
  const copy = t('naming');
  return html`<div class="naming-preview" aria-live="polite">
    <small>${copy.source}</small><code>${result.source}</code>
    <small>${copy.target}</small><code>${result.target}</code>
    ${result.subtitles.length > 0 && html`<small>${copy.subtitles}</small>
      ${result.subtitles.map(path => html`<code>${path}</code>`)}`}
    ${result.warning && html`<p role="status">${result.warning}</p>`}
    ${result.conflicts.length > 0 && html`<p role="alert">${copy.conflicts}${t('colon')}${result.conflicts.join(t('listSeparator'))}</p>`}
  </div>`;
}

function Template({ kind, data, samples, opened }) {
  const key = 'preferences.' + kind;
  const row = data.settings[key];
  const copy = t('naming');
  const action = useAction();
  const input = useRef(null);
  const [sample, select] = useState(null);
  const [draft, edit] = useState(undefined);
  const dirty = draft !== undefined;
  const template = draft === null ? row.default_value : draft ?? row.value;
  const locked = lockReason(row, data.file);
  const base = useDraftBase(dirty, () => edit(undefined), data.settings);
  const request = JSON.stringify([data.revision, template, sample?.id, locale]);
  const preview = useLoad(async signal => {
    if (!opened) return null;
    if (dirty) await new Promise(resolve => setTimeout(resolve, 180));
    signal.throwIfAborted();
    const result = await invoke('preview_naming', {
      kind, template, ...(sample && { job_id: sample.job_id, index: sample.index }),
    }, signal);
    return { request, result };
  }, [opened, request], true);
  // The field list stays available for correcting an invalid template. Paths never survive an edit.
  const fields = preview.value?.result.fields || [];
  const current = !preview.loading && !preview.error && preview.value?.request === request && preview.value.result;
  const stale = current && current.revision !== data.revision;
  const ready = current && !stale;
  function change(value) {
    edit(value === row.value ? undefined : value);
  }
  function insert(field) {
    const text = input.current;
    text.setRangeText('{' + field + '}', text.selectionStart, text.selectionEnd, 'end');
    text.focus();
    change(text.value);
  }
  function submit(event) {
    event.preventDefault();
    if (!ready || !dirty || locked) return;
    action.run(async signal => {
      await data.save(expected_revision => invoke('settings_update', {
        key, expected_revision, ...(draft === null ? { unset: true } : { value: draft }),
      }, signal), { check: base.guard({ [key]: draft }), reviewedRevision: current.revision, signal });
      edit(undefined);
      return settingsCopy.saved;
    });
  }
  return html`<form class="setting" data-key=${key} data-dirty=${dirty} onSubmit=${submit}>
    <label for=${key}><strong>${fieldLabels[key]}</strong></label>
    <input id=${key} ref=${input} value=${template} disabled=${!!locked || action.busy} onInput=${e => change(e.target.value)} />
    ${locked && html`<p class="lock-note">${locked}</p>`}
    <details><summary>${copy.fields}</summary>
      <div class="review-actions">${fields.map(field => html`<span>
        <button type="button" disabled=${!!locked || action.busy} onClick=${() => insert(field)}>${'{' + field + '}'}</button>
        ${ready && html`<small>${current.values[field] || copy.empty}</small>`}
      </span>`)}</div>
    </details>
    <label class="field">${copy.sample}<select aria-label=${fieldLabels[key] + ' · ' + copy.sample}
      value=${sample?.id || ''} onChange=${e => select(samples.find(item => item.id === e.target.value) || null)}>
      <option value="">${copy.example}</option>
      ${samples.map(item => html`<option value=${item.id}>${item.root}/${item.path}</option>`)}
    </select></label>
    ${preview.loading && html`<p role="status">${t('loading')}</p>`}
    ${preview.error && html`<p role="alert">${preview.error}</p>`}
    ${stale && html`<p role="alert">${settingsCopy.reviewChanged}
      <button type="button" onClick=${data.refresh}>${settingsCopy.reloadSettings}</button></p>`}
    ${ready && html`<${Destination} result=${current} />`}
    ${draft === null && html`<small>${t('defaultAfterSave')}</small>`}
    <div class="review-actions">
      ${!locked && !row.default && draft !== null && html`<button type="button" onClick=${() => edit(null)}>${settingsCopy.reset}</button>`}
      ${dirty && html`<button type="button" onClick=${() => edit(undefined)}>${t('cancel')}</button>
        <button type="submit" class="primary" disabled=${!ready || !!locked || action.busy}>${copy.save}</button>`}
    </div>
    <${Feedback} action=${action} />
  </form>`;
}

export function NamingTemplates({ data }) {
  const [opened, open] = useState(false);
  const jobs = useLoad(signal => opened ? invoke('list_jobs', { limit: 10 }, signal) : Promise.resolve([]), [opened]);
  const videos = (jobs.value || []).flatMap(job => job.work_rows || [])
    .filter(item => item.video && item.target && !item.unverified && item.candidate?.tmdb_id);
  return html`<details class="settings-block" onToggle=${e => e.currentTarget.open && open(true)}>
    <summary>${t('naming').title}</summary><p>${t('naming').help}</p>
    ${jobs.error && html`<p role="alert">${jobs.error}</p>`}
    ${['movie', 'tv'].map(kind => data.settings['preferences.' + kind] &&
      html`<${Template} key=${kind} data=${data} kind=${kind} opened=${opened}
        samples=${videos.filter(item => item.candidate.type === kind)} />`)}
  </details>`;
}
