import { html } from '../vendor/htm-preact.module.js';
import { t, approvalMode, fieldLabels, optionLabels } from '../strings.js';

const triggerEvents = () => ({
  manual: t('manualEvent'), download_added: t('downloadAdded'), download_completed: t('downloadCompleted'),
  file_changed: t('fileChanged'), scheduled: t('scheduled'), goal: t('goalEvent'),
});

// Use the draft list, including matcher edits that have not been saved yet.
export function triggerRules(raw) {
  try {
    const rules = typeof raw === 'string' ? JSON.parse(raw) : raw;
    if (Array.isArray(rules) && rules.every(rule => rule && typeof rule === 'object' && !Array.isArray(rule))) return rules;
  } catch { /* The advanced editor keeps incomplete JSON for correction. */ }
  return [];
}

export function describeOverride(rule, values) {
  const filters = [];
  if (rule.instance != null) filters.push(t('filterInstance') + rule.instance);
  if (rule.source != null) filters.push(t('filterSource') + rule.source);
  if (rule.category != null) filters.push(rule.category ? t('filterCategory') + rule.category : t('noCategory'));
  if (Array.isArray(rule.tags) && rule.tags.length) filters.push(t('filterTags') + rule.tags.join(t('listSeparator')));
  const event = triggerEvents()[rule.event] || t('noEvent');
  const subject = t('triggerSubject')(event, filters.join(t('listSeparator')));
  const approval = rule.approval || values['automation.approval'];
  const execution = rule.execution || values['automation.execution'];
  const mode = values['automation.mode'];
  let result;
  if (!rule.event) result = t('ruleInactive');
  else if (mode === 'consult') result = t('consultOnly');
  else {
    result = approvalMode({ execution, approval: mode === 'plan' ? 'manual' : approval });
    if (execution === 'dry_run') result += t('filesUntouched');
    else if (!values['permissions.create_links']) result += t('noLinks')(fieldLabels.create_links);
  }
  return subject + t('colon') + result;
}

export function inheritRulePolicy(rules) {
  return rules.map(({ approval, execution, ...matchers }) => matchers);
}

function Choice({ label, value, choices, change, optional = false, emptyLabel = t('anyOrDefault'), labels = {} }) {
  return html`<label class="field">${label}<select aria-label=${label} required=${!optional} value=${value ?? ''}
    onChange=${e => change(e.target.value)}>
    <option value="">${optional ? emptyLabel : t('selectOne')}</option>
    ${choices.map(choice => html`<option key=${choice} value=${choice}>${labels[choice] || choice}</option>`)}
  </select></label>`;
}

function Trigger({ row, change, roots, instances, restricted }) {
  const tags = row.tags || [];
  const events = triggerEvents();
  const limited = restricted.includes(row.instance);
  if (limited && row.event !== 'download_added') delete events.download_added;
  return html`<${Choice} label=${t('triggerEvent')} choices=${Object.keys(events)} labels=${events} optional emptyLabel=${t('noEvent')}
      value=${row.event} change=${v => change('event', v)} />
    <${Choice} label=${t('matchSource')} choices=${roots} value=${row.source} optional change=${v => change('source', v)} />
    <${Choice} label=${t('instance')} choices=${instances} value=${row.instance} optional change=${v => change('instance', v)} />
    ${restricted.length > 0 && html`<small>${t('serviceChoice').filters}</small>`}
    ${(!limited || row.category != null) && html`<label class="field">${t('downloadCategory')}<input value=${row.category ?? ''} onInput=${e => change('category', e.target.value || undefined)} /></label>
    ${!row.category && html`<label class="field">${t('ifEmptyCategory')}<select aria-label=${t('ifEmptyCategory')}
      value=${row.category === '' ? 'empty' : 'any'}
      onChange=${e => change('category', e.target.value === 'empty' ? '' : undefined)}>
      <option value="any">${t('allCategories')}</option><option value="empty">${t('emptyCategory')}</option></select></label>`}`}
    ${tags.map((tag, i) => html`<div><label class="field">${t('matchingTag')}<input value=${tag} onInput=${e =>
      change('tags', tags.map((old, n) => n === i ? e.target.value : old))} /></label>
      <button type="button" onClick=${() => change('tags', tags.filter((_, n) => n !== i))}>${t('removeTag')}</button></div>`)}
    <button type="button" disabled=${limited} onClick=${() => change('tags', [...tags, ''])}>${t('addTag')}</button>
    <${Choice} label=${t('policyTitle')} choices=${['manual', 'auto']} labels=${optionLabels} value=${row.approval}
      optional change=${v => change('approval', v)} />
    <${Choice} label=${t('executionMode')} choices=${['dry_run', 'apply']} labels=${optionLabels} value=${row.execution}
      optional change=${v => change('execution', v)} />`;
}

export function AutomationList({ path, raw, edit, disabled, roots, instances, restricted = [] }) {
  const field = path.slice('automation.'.length);
  const scan = field === 'scan_sources';
  const trigger = field === 'triggers';
  const title = trigger ? t('organizeRules') : fieldLabels[field];
  let rows;
  try {
    const value = JSON.parse(raw || '[]');
    if (Array.isArray(value) && value.every(row => scan ? typeof row === 'string' :
        row && typeof row === 'object' && !Array.isArray(row) && (!trigger || row.tags == null || Array.isArray(row.tags)))) rows = value;
  } catch { /* Keep incomplete JSON available in the advanced editor. */ }
  const write = next => edit(JSON.stringify(next, null, 2));
  const replace = (index, next) => write(rows.map((row, i) => i === index ? next : row));
  function change(index, key, value) {
    const next = { ...rows[index], [key]: value };
    if (value === undefined || (value === '' && key !== 'category')) delete next[key];
    replace(index, next);
  }
  const newRow = () => trigger ? { event: 'download_completed' } : scan ? '' : { source: '', every_seconds: 3600 };
  return html`<fieldset disabled=${disabled}>
    ${rows ? html`${rows.map((row, i) => html`<fieldset class="automation-row"><legend>${title} ${i + 1}</legend>
      ${trigger ? html`<${Trigger} row=${row} roots=${roots} instances=${instances} restricted=${restricted} change=${(k, v) => change(i, k, v)} />` :
        html`<${Choice} label=${t('downloadSource')} value=${scan ? row : row.source} choices=${roots}
          change=${v => scan ? replace(i, v) : change(i, 'source', v)} />
          ${!scan && html`<label class="field">${t('scanInterval')}<input type="number" min="60" max=${366 * 86400} step="1" required
            value=${row.every_seconds ?? ''} onInput=${e => change(i, 'every_seconds', e.target.value === '' ? '' : Number(e.target.value))} /></label>`}`}
      <button type="button" onClick=${() => write(rows.filter((_, n) => n !== i))}>${t('removeNamed')(title)}</button>
    </fieldset>`)}
      <button type="button" onClick=${() => write([...rows, newRow()])}>${t('addNamed')(title)}</button>` :
      html`<p role="status">${t('fixList')}</p>`}
    <details><summary>${t('editJson')}</summary>
      <textarea id=${path} aria-label=${fieldLabels[field] + ' JSON'} rows="4" value=${raw} onInput=${e => edit(e.target.value)} />
    </details></fieldset>`;
}
