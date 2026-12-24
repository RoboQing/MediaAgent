import { html, useEffect, useState } from '../vendor/htm-preact.module.js';
import { categoryText, fieldLabels, settingsCopy, t } from '../strings.js';
import { invoke } from '../api.js';
import { equalValue, useDraftBase } from './draft-base.js';
import { Feedback, lockReason, sourceNames, useAction, useLoad } from './fields.js';
import { categoriesKey } from './policy.js';

const examples = { genres: '16, 99', countries: 'CN, US', languages: 'zh, en' };

function inputs(rule) {
  const fields = { library: rule.library || '' };
  for (const key of Object.keys(examples)) fields[key] = rule[key]?.join(', ') || '';
  return fields;
}

// Keep unfinished lists editable. Both trial and save send the same structured values.
function toRule(fields) {
  const rule = { library: fields.library };
  for (const key of Object.keys(examples)) {
    const values = fields[key].split(/[\s,，]+/).filter(Boolean);
    if (!values.length) continue;
    if (key === 'genres') rule.genres = values.map(s => /^\d+$/.test(s) ? Number(s) : s);
    else rule[key] = values.map(s => key === 'countries' ? s.toUpperCase() : s.toLowerCase());
  }
  return rule;
}

function CategoryEditor({ data, row, version }) {
  const copy = t('categories');
  const catalog = useLoad(signal => invoke('preview_category', {}, signal), [version]);
  const [preset, choose] = useState('animation');
  const [draft, setDraft] = useState(null);
  const [sample, setSample] = useState({ kind: 'movie', id: '', source: '' });
  const [query, preview] = useState(null);
  useEffect(() => preview(null), [data.revision]);
  const check = useLoad(async signal => query && { query, result: await invoke('preview_category', query, signal) }, [query]);
  const result = query && check.value?.query === query && check.value.result;
  const stale = catalog.value?.revision !== data.revision || result && result.revision !== data.revision;
  const action = useAction();
  const base = useDraftBase(!!draft, () => change(null), data.settings);
  const locked = lockReason(row, data.file);
  const presets = catalog.value?.presets || [];
  const libraries = data.settings['library.libraries']?.value || catalog.value?.libraries || [];
  const current = row.value.map(inputs);
  const entries = draft ?? current;
  const missing = name => !libraries.some(lib => lib.name === name);
  const blocked = stale || entries.some(entry => missing(entry.library));
  function change(next) {
    preview(null);
    setDraft(equalValue(next, current) ? null : next);
  }
  function move(index, step) {
    const next = [...entries];
    const [item] = next.splice(index, 1);
    next.splice(index + step, 0, item);
    change(next);
  }
  function rule(entry, index) {
    const update = (key, value) => change(entries.map((item, i) => i === index ? { ...item, [key]: value } : item));
    const match = result && result.matches.find(item => item.index === index);
    return html`<fieldset class="automation-row">
      <legend>${copy.rule(index + 1)}</legend>
      <label class="field">${copy.target}<select aria-label=${copy.target} required value=${entry.library}
          onChange=${e => update('library', e.target.value)}>
        <option value="">${t('selectOne')}</option>
        ${entry.library && missing(entry.library) && html`<option value=${entry.library} disabled>${entry.library}</option>`}
        ${libraries.map(lib => html`<option value=${lib.name}>${t(lib.type)} · ${lib.name}</option>`)}
      </select></label>
      ${entry.library && missing(entry.library) && html`<p role="alert">${copy.missing}</p>`}
      <div class="preference-fields">${Object.entries(examples).map(([key, example]) => html`
        <label class="field">${copy[key]}<input value=${entry[key]} placeholder=${example}
          onInput=${e => update(key, e.target.value)} /></label>`)}</div>
      <div class="review-actions">
        <button type="button" disabled=${!index} onClick=${() => move(index, -1)}>${copy.up}</button>
        <button type="button" disabled=${index === entries.length - 1} onClick=${() => move(index, 1)}>${copy.down}</button>
        <button type="button" onClick=${() => change(entries.filter((_, i) => i !== index))}>${copy.remove}</button>
      </div>
      ${result && !stale && html`<p>${match ? copy.matched + ' · ' + categoryText(match) : copy.missed}</p>`}
    </fieldset>`;
  }
  function test(key, value) {
    preview(null);
    setSample({ ...sample, [key]: value });
  }
  function submit() {
    if (!draft || blocked || locked) return;
    const rules = entries.map(toRule);
    action.run(async signal => {
      await data.save(expected_revision => invoke('settings_update', {
        key: categoriesKey, expected_revision, ...(rules.length ? { value: rules } : { unset: true }),
      }, signal), { check: base.guard({ [categoriesKey]: rules }), signal });
      change(null);
      return settingsCopy.saved;
    });
  }
  return html`<form onSubmit=${e => e.preventDefault()} data-dirty=${!!draft}>
    <p>${copy.help}</p><small>${copy.choices}</small>
    ${locked && html`<p class="lock-note">${locked}</p>`}
    <fieldset disabled=${!!locked || action.busy}>
      <div class="ignore-controls">
        <label class="field">${copy.preset}<select aria-label=${copy.preset} value=${preset} onChange=${e => choose(e.target.value)}>
          ${presets.map(item => html`<option value=${item.id}>${copy[item.id]}</option>`)}
          <option value="custom">${copy.custom}</option>
        </select></label>
        <button type="button" disabled=${!presets.length} onClick=${() =>
          change([...entries, inputs(presets.find(item => item.id === preset) || {})])}>${copy.add}</button>
      </div>
      ${entries.length > 0 && html`<p>${copy.syntax}</p>`}
      ${entries.map(rule)}
    </fieldset>
    <fieldset class="automation-row"><legend>${copy.sample}</legend>
      <div class="preference-fields">
        <label class="field">${copy.kind}<select aria-label=${copy.kind} value=${sample.kind} onChange=${e => test('kind', e.target.value)}>
          <option value="movie">${t('movie')}</option><option value="tv">${t('tv')}</option>
        </select></label>
        <label class="field">${t('tmdbId')}<input inputmode="numeric" value=${sample.id} onInput=${e => test('id', e.target.value)} /></label>
        <label class="field">${copy.source}<select aria-label=${copy.source} value=${sample.source} onChange=${e => test('source', e.target.value)}>
          <option value="">${copy.any}</option>${sourceNames(data).map(name => html`<option value=${name}>${name}</option>`)}
        </select></label>
      </div>
      <button type="button" disabled=${blocked || !/^[1-9]\d*$/.test(sample.id) || check.loading}
        onClick=${() => preview({ kind: sample.kind, tmdb_id: Number(sample.id), source: sample.source || undefined,
          rules: entries.map(toRule) })}>${copy.preview}</button>
      ${query && check.loading && html`<p role="status">${t('loading')}</p>`}
      ${query && check.error && html`<p role="alert">${check.error}</p>`}
      ${result && !stale && html`<p role="status"><strong>${result.library}</strong> <code>${result.folder}/</code>
        <br />${result.reason_text}</p>
        <small>${copy.facts}${t('colon')}${categoryText(result.facts)}</small>`}
    </fieldset>
    ${!catalog.loading && stale && html`<p role="alert">${catalog.error || settingsCopy.reviewChanged}
      <button type="button" onClick=${() => { preview(null); data.refresh(); }}>${settingsCopy.reloadSettings}</button></p>`}
    ${draft && html`<div class="review-actions">
      <button type="button" onClick=${() => change(null)}>${t('cancel')}</button>
      <button type="button" class="primary" onClick=${submit} disabled=${blocked || !!locked || action.busy}>${copy.save}</button>
    </div>`}
    <${Feedback} action=${action} />
  </form>`;
}

export function CategoryRules({ data, version }) {
  const [opened, open] = useState(false);
  const row = data.settings[categoriesKey];
  return row && html`<details class="settings-block" data-key=${categoriesKey} onToggle=${e => e.currentTarget.open && open(true)}>
    <summary>${fieldLabels[categoriesKey]}</summary>
    ${opened && html`<${CategoryEditor} data=${data} row=${row} version=${version} />`}
  </details>`;
}
