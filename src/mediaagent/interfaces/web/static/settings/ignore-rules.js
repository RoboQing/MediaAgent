import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { fieldLabels, locale, settingsCopy, t } from '../strings.js';
import { useLoad } from './fields.js';
import { ignoreKey } from './policy.js';

function Source({ roots, label, value, change, allowAny }) {
  return html`<label class="field">${label}<select aria-label=${label} value=${value ?? ''}
      onChange=${e => change(e.target.value)}>
    ${allowAny && html`<option value="">${t('ignore').anySource}</option>`}
    ${value && !roots.includes(value) && html`<option value=${value} disabled>${value}</option>`}
    ${roots.map(name => html`<option key=${name} value=${name}>${name}</option>`)}
  </select></label>`;
}

function Preview({ query, change, refresh }) {
  const { value, loading, error, code } = useLoad(signal => invoke('preview_ignore_rules', query, signal), [query, locale]);
  if (loading) return html`<p role="status">${t('loading')}</p>`;
  if (error) return html`<p role="alert">${error}</p>
    ${code === 'configuration_changed' && html`<button type="button" onClick=${refresh}>${settingsCopy.reloadSettings}</button>`}`;
  const { limit, offset } = query;
  const move = offset => change({ ...query, offset });
  return html`<p role="status">${t('ignore').summary(value.matched, value.total)}</p>
    <ul class="ignore-results">${value.items.map(item => html`<li key=${item.path}>
      <code>${item.path}</code> <small>${item.reason_text}</small></li>`)}</ul>
    ${(offset || value.total > limit) && html`<div class="review-actions">
      <button type="button" disabled=${!offset} onClick=${() => move(offset - limit)}>${t('newer')}</button>
      <button type="button" disabled=${offset + limit >= value.total} onClick=${() => move(offset + limit)}>${t('older')}</button>
    </div>`}`;
}

export function IgnoreRules({ row, value, roots, revision, refresh, busy, locked, edit, pluginsActive }) {
  const [selected, select] = useState('');
  const [query, preview] = useState(null);
  const source = roots.includes(selected) ? selected : roots[0];
  const copy = t('ignore');
  const defaults = row.default_value;
  const rules = value ?? defaults;
  function change(next) {
    preview(null);
    edit(next);
  }
  function toggle(kind, enabled) {
    if (!enabled) return change(rules.filter(rule => rule.kind !== kind));
    // Keep the relative order of existing rules. The first match supplies the explanation.
    const order = defaults.map(rule => rule.kind);
    const before = rules.findIndex(rule => rule.value != null || order.indexOf(rule.kind) > order.indexOf(kind));
    const next = [...rules];
    next.splice(before < 0 ? next.length : before, 0, { kind });
    change(next);
  }
  function custom(rule, index) {
    if (rule.value == null) return null;
    const replace = next => change(rules.map((item, i) => i === index ? next : item));
    return html`<fieldset class="automation-row ignore-controls">
      <label class="field">${copy.condition}<select aria-label=${copy.condition} value=${rule.kind}
          onChange=${e => replace({ ...rule, kind: e.target.value })}>
        <option value="suffix">${copy.suffix}</option><option value="folder">${copy.folder}</option>
      </select></label>
      <label class="field">${copy.value}<input required value=${rule.value}
        onInput=${e => replace({ ...rule, value: e.target.value })} /></label>
      <${Source} label=${t('matchSource')} roots=${roots} value=${rule.source} allowAny
        change=${name => replace(name ? { ...rule, source: name } : { kind: rule.kind, value: rule.value })} />
      <button type="button" onClick=${() => change(rules.filter((_, i) => i !== index))}>${copy.remove}</button>
    </fieldset>`;
  }
  return html`<fieldset class="panel" data-key=${ignoreKey} disabled=${busy}>
    <legend>${fieldLabels[ignoreKey]}</legend>
    <p>${copy.help}</p>
    ${pluginsActive && html`<p>${copy.pluginOrder} <a href="#/settings/system?field=plugins">${t('plugins').title}</a></p>`}
    ${locked && html`<p class="lock-note">${locked}</p>`}
    <fieldset disabled=${Boolean(locked)}>
      <div class="automation-followups">${defaults.map(({ kind }) => html`<label key=${kind}>
        <input type="checkbox" role="switch" aria-label=${copy[kind][0]} checked=${rules.some(rule => rule.kind === kind)}
          onChange=${e => toggle(kind, e.target.checked)} />
        <span>${copy[kind][0]}<small>${copy[kind][1]}</small></span></label>`)}</div>
      ${rules.some(rule => rule.value != null) && html`<small>${copy.syntax}</small>`}
      ${rules.map(custom)}
      <div class="review-actions">
        <button type="button" onClick=${() => change([...rules, { kind: 'suffix', value: '' }])}>${copy.add}</button>
        ${value !== row.value && html`<button type="button" onClick=${() => change(row.value)}>${t('cancel')}</button>`}
        ${!row.default && value !== null && html`<button type="button" onClick=${() => change(null)}>${settingsCopy.reset}</button>`}
      </div>
      ${value === null && html`<small>${t('defaultAfterSave')}</small>`}
    </fieldset>
    ${source ? html`<div class="ignore-controls">
      <${Source} roots=${roots} label=${copy.source} value=${source} change=${name => { select(name); preview(null); }} />
      <button type="button" onClick=${() => preview({ source, rules, limit: 25, offset: 0, expected_revision: revision })}>
        ${copy.preview}</button>
    </div>` : html`<p>${copy.noSource}</p>`}
    ${query?.rules === rules && query.source === source && query.expected_revision === revision &&
      html`<${Preview} query=${query} change=${preview} refresh=${refresh} />`}
  </fieldset>`;
}
