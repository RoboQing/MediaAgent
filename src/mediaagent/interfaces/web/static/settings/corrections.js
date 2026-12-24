import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { correctionTitle, fieldLabels, settingsCopy, t } from '../strings.js';
import { reveal } from '../ui.js';
import { Feedback, lockReason, useAction, useLoad } from './fields.js';
import { useDraftBase } from './draft-base.js';
import { correctionsKey } from './policy.js';
import { readSettings, saveSettings } from './revision.js';

function Scope({ args, busy, save, cancel }) {
  const copy = t('corrections');
  // The parent remounts this preview only after a fresh request for the selected identity.
  const { value, loading, error } = useLoad(signal =>
    readSettings(() => invoke('preview_correction', args, signal), signal), []);
  const { rule, previous, items } = value || {};
  return html`<section class="correction-scope" aria-label=${copy.scope} ref=${loading ? null : reveal} tabindex="-1">
    ${loading && html`<p role="status">${t('loading')}</p>`}
    ${error && html`<p role="alert">${error}</p>`}
    ${rule && html`<h3>${copy.scope}</h3>
      <code>${rule.source}/${rule.pattern}</code>
      ${rule.type === 'tv' && html`<p>${copy.episodes}</p>`}
      ${previous && html`<p>${copy.replaces}${t('colon')}${correctionTitle(previous)}</p>`}
      <strong>→ ${correctionTitle(rule)}</strong>
      <ul class="review-files">${items.map(item => html`<li key=${item.index}>
        <strong>${item.matched ? copy.hit : copy.miss}</strong> <code>${item.root}/${item.path}</code>
        <div>${item.before || t('missing')} → ${item.after || t('missing')}</div></li>`)}</ul>`}
    <p>${copy.separate}</p>
    <div class="review-actions">
      <button type="button" disabled=${busy} onClick=${cancel}>${copy.cancel}</button>
      ${rule && html`<button type="button" disabled=${busy || !value.token} onClick=${() => save(value)}>${copy.save}</button>`}
    </div>
  </section>`;
}

export function RememberCorrection({ args, busy, review, at }) {
  const [open, setOpen] = useState(false);
  const copy = t('corrections');
  function save({ token, revision }) {
    review.run(async signal => {
      try {
        await saveSettings(() => invoke('save_correction', { ...args, token }, signal), revision, undefined, signal);
        return copy.saved;
      } finally {
        setOpen(false);
      }
    }, at);
  }
  return open ? html`<${Scope} args=${args} busy=${busy} save=${save} cancel=${() => setOpen(false)} />` :
    html`<button type="button" disabled=${busy || !args.mapping.tmdb_id}
      onClick=${() => { review.clearResult(); setOpen(true); }}>${copy.preview}</button>
      <small>${copy.previewHint}</small>`;
}

function Rule({ rule, data, locked }) {
  const copy = t('corrections');
  const [draft, edit] = useState(null);
  const [removing, remove] = useState(false);
  const action = useAction();
  const dirty = draft !== null || removing;
  const base = useDraftBase(dirty, clear, data.settings);
  function clear() {
    edit(null);
    remove(false);
  }
  function submit(event) {
    event.preventDefault();
    if (!dirty) return;
    const change = removing ? { remove: true } : { season: Number(draft) };
    action.run(async signal => {
      await data.save(expected_revision => invoke('change_correction', { rule, expected_revision, ...change }, signal),
        { check: base.guard({}, { keys: [correctionsKey] }), signal });
      clear();
      return settingsCopy.saved;
    });
  }
  return html`<form class="setting" data-dirty=${dirty} onSubmit=${submit}>
    <code>${rule.source}/${rule.pattern}</code>
    <fieldset disabled=${action.busy || Boolean(locked)}>
      ${rule.type === 'tv' && html`<label class="field">${copy.season}
        <input type="number" min="0" max="99" required disabled=${removing} value=${draft ?? rule.season}
          onInput=${e => edit(e.target.value === String(rule.season) ? null : e.target.value)} /></label>`}
      <div class="review-actions">
        ${dirty && html`<button type="button" onClick=${clear}>${t('cancel')}</button>
          <button type="submit">${removing ? copy.confirm : copy.update}</button>`}
        ${!dirty && html`<button type="button" onClick=${() => remove(true)}>${copy.remove}</button>`}
      </div>
    </fieldset>
    <${Feedback} action=${action} />
  </form>`;
}

export function SavedCorrections({ data }) {
  const row = data.settings[correctionsKey];
  if (!row) return null;
  const locked = lockReason(row, data.file);
  const groups = new Map();
  for (const rule of row.value) {
    const key = rule.type + '/' + rule.tmdb_id;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(rule);
  }
  return html`<section class="panel" data-key=${correctionsKey}>
    <h3>${fieldLabels[correctionsKey]}</h3>
    <p>${groups.size ? t('corrections').help : t('corrections').empty}</p>
    ${locked && html`<p class="lock-note">${locked}</p>`}
    ${Array.from(groups, ([key, rules]) => html`<details key=${key}>
      <summary>${correctionTitle({ ...rules[0], season: null })}</summary>
      ${rules.map(rule => html`<${Rule} key=${JSON.stringify([rule.source, rule.pattern])}
        rule=${rule} data=${data} locked=${locked} />`)}
    </details>`)}
  </section>`;
}
