import { changedValues, useDraftBase } from './draft-base.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { approvalChoices, approvalPresets as presets, fieldLabels, optionLabels, permissionNotes, mediaServer, serverText, settingsCopy, automationHelp, t } from '../strings.js';
import { Info, PlanInfo } from '../ui.js';
import { Feedback, lockReason, parseField, sameFieldInput, sourceNames, useAction } from './fields.js';
import { AutomationList, describeOverride, inheritRulePolicy, triggerRules } from './automation.js';
import { IgnoreRules } from './ignore-rules.js';
import { SavedCorrections } from './corrections.js';
import { ignoreKey } from './policy.js';

const controls = { mode: ['consult', 'plan', 'managed', 'autonomous'], approval: ['manual', 'auto'], execution: ['dry_run', 'apply'] };
const syncKey = 'automation.sync_downloads';
const linkKey = 'permissions.create_links';
// Only apply presets need library links. Ordinary download jobs use the default task policy.
export function presetSettings(name, rows) {
  const link = !['copy', 'move'].includes(rows?.['library.link_mode']?.value);
  const { mode, approval, execution } = presets[name];
  return { 'automation.mode': mode, 'automation.approval': approval, 'automation.execution': execution,
    ...(link && execution === 'apply' && { [linkKey]: true }) };
}

export function matchingPreset(values) {
  return Object.keys(presets).find(name => Object.entries(presets[name]).every(([field, value]) =>
    values['automation.' + field] === value)) || 'custom';
}

export function followUpActions(rows) {
  const endpoint = kind => rows[kind + '.url']?.value || rows[kind + '.url_env']?.value;
  const actions = [];
  if (endpoint('plex')) actions.push(['permissions.refresh_plex', serverText(settingsCopy.refreshPlex, mediaServer(rows))]);
  const metadata = rows['library.metadata']?.value || 'tmm';
  if (metadata === 'builtin' || metadata === 'tmm' && (endpoint('tmm') || rows['tmm.executable']?.value)) {
    actions.push(['permissions.scrape_metadata', settingsCopy.writeMetadata]);
  }
  // Subtitle copies use the local library. They have no external service to connect.
  if (rows['library.path']?.value) actions.push(['permissions.copy_subtitles', fieldLabels.copy_subtitles]);
  return actions;
}

export function choosePreset(name, rows, locked) {
  const settings = Object.entries(presetSettings(name, rows)).filter(([key, value]) =>
    !locked(key) && (rows[key].default || (key !== linkKey && rows[key].value !== value)));
  return { name, settings: Object.fromEntries(settings) };
}

function guideRecommendations(rows, services, locked, choice) {
  const suggestions = {};
  const review = presetSettings('review', rows);
  // The three policy fields describe one radio choice, including any inherited defaults.
  if (!choice && Object.keys(controls).every(field => rows['automation.' + field].default) &&
      Object.entries(review).every(([key, value]) => !locked(key) || rows[key].value === value)) {
    Object.assign(suggestions, review);
  }
  for (const {kind, status} of services) {
    if (status !== 'connected') continue;
    if (kind === 'plex') suggestions['permissions.refresh_plex'] = true;
    if (kind === 'tmm' && (rows['library.metadata']?.value || 'tmm') === 'tmm') suggestions['permissions.scrape_metadata'] = true;
  }
  return Object.fromEntries(Object.entries(suggestions).filter(([key, value]) =>
    rows[key].default && !locked(key) && rows[key].value !== value));
}

export function automationDraft(rows, choice, edits, suggestions) {
  const changes = { ...suggestions, ...choice?.settings, ...edits };
  // An advanced dry-run override must not inherit a preset's link permission.
  if (Object.hasOwn(edits, 'automation.execution') && edits['automation.execution'] !== 'apply' && !Object.hasOwn(edits, linkKey)) {
    delete changes[linkKey];
  }
  // In the guide, every edited field is an explicit choice, including an opt-out.
  // The settings page omits unchanged booleans unless they override a selected preset.
  for (const [key, value] of Object.entries(edits)) {
    if (!suggestions && typeof value === 'boolean' && value === rows[key].value &&
        !Object.hasOwn(choice?.settings || {}, key)) {
      delete changes[key];
    }
  }
  const values = Object.fromEntries(Object.entries(rows)
    .filter(([key]) => key === ignoreKey || /^(automation|permissions)\./.test(key))
    .map(([key, row]) => [key, row.value]));
  Object.assign(values, changes);
  const mode = values['automation.mode'] ?? 'plan';
  const approval = 'automation.approval';
  if (values[approval] == null || (rows[approval].default && !Object.hasOwn(changes, approval))) {
    values[approval] = ['managed', 'autonomous'].includes(mode) ? 'auto' : 'manual';
  }
  values['automation.mode'] = mode;
  values['automation.execution'] ??= 'dry_run';
  const selected = choice?.name || matchingPreset(values);
  let warning = '';
  if (choice && matchingPreset(values) !== selected) {
    const fields = Object.entries(presets[selected]).filter(([key, value]) => values['automation.' + key] !== value)
      .map(([key]) => t('policyField')(fieldLabels[key], optionLabels[values['automation.' + key]]));
    warning = t('advancedEffect')(fields.join(t('listSeparator')));
  }
  const placement = rows['library.link_mode']?.value;
  if (['review', 'direct'].includes(selected)) {
    if (placement === 'copy' || placement === 'move') {
      if (!values['permissions.' + placement + '_files']) warning += t('placementOptions').permission;
      if (placement === 'move') warning += t('placementOptions').move;
    } else if (!values[linkKey]) warning += t('linksDisabled')(fieldLabels.create_links, selected === 'review');
  }
  return { changes, values, selected, warning };
}

function AdvancedField({ path, row, value, edit, file, lists }) {
  const field = path.split('.')[1];
  const caption = serverText(fieldLabels[path] || fieldLabels[field], lists.server);
  const locked = row.locked ? settingsCopy.adminLocked : lockReason(row, file);
  const options = controls[field];
  return html`<div class="setting" data-key=${path}>
    <label for=${path}><strong>${caption}</strong></label>
    <${Info} label=${t('aboutField')(caption)} text=${serverText(automationHelp[field] || permissionNotes[field] || '', lists.server)} />
    ${locked && html`<p class="lock-note">${locked}</p>`}
    ${value === null ? html`<small>${t('defaultAfterSave')}</small>` :
      row.type === 'bool' ? html`<input id=${path} type="checkbox" role="switch" checked=${value}
        disabled=${Boolean(locked)} onChange=${e => edit(e.target.checked)} />` :
      options ? html`<select aria-label=${caption} id=${path} value=${value} disabled=${Boolean(locked)}
        onChange=${e => edit(e.target.value)}>
        ${options.map(v => html`<option value=${v}>${optionLabels[v]}</option>`)}
      </select>` : row.type === 'list' ? html`<${AutomationList} path=${path} raw=${value}
        edit=${edit} disabled=${Boolean(locked)} ...${lists} />` :
      html`<input id=${path} type="number" min="0" step="1" required value=${value} disabled=${Boolean(locked)}
        onInput=${e => edit(e.target.value)} />`}
    ${value !== null && !Array.isArray(row.value) && String(row.value) !== String(value) &&
      html`<small>${t('effective')}${optionLabels[row.value] || row.value}</small>`}
    ${!locked && !row.default && html`<button type="button" onClick=${() => edit(value === null ? row.value : null)}>
      ${value === null ? settingsCopy.cancelReset : settingsCopy.reset}</button>`}
  </div>`;
}

export function AutomationForm({ data, status, finish, recommend, services, reportRevision }) {
  const [edits, setEdits] = useState({});
  const [choice, setChoice] = useState(null);
  const action = useAction();
  const hasEdits = Object.keys(edits).length > 0;
  const editing = choice !== null || hasEdits;
  const base = useDraftBase(editing, clear, data.settings);
  const edited = { ...choice?.settings, ...edits };
  const rows = { ...data.settings };
  for (const key of Object.keys(edited)) rows[key] = base.rows[key];
  // A field joins the draft with the value the administrator saw when editing it.
  function beginEdit(key) {
    if (!Object.hasOwn(edited, key)) base.accept(key);
  }
  const waitingForReport = finish && !reportRevision;
  const locked = key => lockReason(data.settings[key], data.file);
  const actions = followUpActions(rows);
  // An endpoint can disappear on reload while its permission is still being edited.
  for (const [key, caption] of followUpActions(base.rows)) {
    if (Object.hasOwn(edits, key) && !actions.some(([path]) => path === key)) actions.push([key, caption]);
  }
  const initial = automationDraft(rows, null, {});
  const suggestions = recommend ? guideRecommendations(rows, services, locked, choice) : undefined;
  const { changes, values, selected, warning } = automationDraft(rows, choice, edits, suggestions);
  // Compare guide selections with the original policy before advanced edits or later service checks.
  const changed = recommend ? hasEdits || (choice !== null && choice.name !== choice.original.name) :
    editing && (selected !== initial.selected || Object.entries(changes).some(([key, raw]) =>
      raw === null ? !rows[key].default : !sameFieldInput(raw, initial.values[key], rows[key].type)));
  function clear() {
    setChoice(null);
    setEdits({});
  }
  const rules = triggerRules(values['automation.triggers']);
  const overrides = rules.filter(rule => rule.approval || rule.execution);
  const downloaders = status.integrations.filter(i => i.kind === 'qbittorrent');
  const lists = { roots: sourceNames(data), server: mediaServer(rows), instances: downloaders.map(i => i.name),
    restricted: downloaders.filter(i => i.features?.category === false).map(i => i.name) };
  function selectPreset(name) {
    // A preset replaces only the three policy fields. Keep independent permission and rule edits.
    setEdits(previous => {
      const next = { ...previous };
      for (const field of Object.keys(controls)) delete next['automation.' + field];
      return next;
    });
    if (!recommend && name === initial.selected) {
      setChoice(null);
      return;
    }
    const preset = choosePreset(name, rows, locked);
    Object.keys(preset.settings).forEach(beginEdit);
    if (recommend) {
      const settings = guideRecommendations(rows, [], locked, null);
      const original = choice?.original ?? { name: automationDraft(rows, null, {}, settings).selected, settings };
      setChoice({ ...(name === original.name ? original : preset), original });
    } else {
      const loaded = Object.fromEntries(Object.keys(preset.settings).map(key => [key, rows[key].value]));
      setChoice({ ...preset, settings: changedValues(loaded, preset.settings) });
    }
  }
  function edit(key, value) {
    beginEdit(key);
    setEdits(previous => {
      const next = { ...previous, [key]: value };
      const original = choice?.settings[key] ?? rows[key].value;
      if (!recommend && sameFieldInput(value, original, rows[key].type)) delete next[key];
      return next;
    });
  }
  function submit(event) {
    event.preventDefault();
    if (waitingForReport) return;
    action.run(async signal => {
      const update = Object.fromEntries(Object.entries(changes).map(([key, raw]) =>
        [key, typeof raw === 'string' ? parseField(raw, rows[key].type) : raw]));
      const check = base.guard(update);
      if (finish) await data.save(revision => finish(update, revision, signal), { reviewedRevision: reportRevision, check, signal });
      else if (Object.keys(update).length) await data.save(revision => invoke('settings_update', {
        key: 'automation', value: update, expected_revision: revision }, signal), { check, signal });
      clear();
      return settingsCopy.saved;
    });
  }
  const permissions = Object.keys(permissionNotes).map(k => 'permissions.' + k);
  const needsConfirmation = key => data.settings[key].tier === 'confirm';
  function advancedField(key) {
    return html`<${AdvancedField} key=${key} path=${key} row=${data.settings[key]} file=${data.file}
      value=${edits[key] === null ? null : Array.isArray(values[key]) ? JSON.stringify(values[key], null, 2) : values[key]}
      edit=${v => edit(key, v)} lists=${lists} />`;
  }
  function option(name) {
    const [caption, note] = approvalChoices[name];
    return html`<div key=${name}><label class="automation-choice">
      <input type="radio" name="handling" aria-label=${caption} aria-describedby=${'note-' + name}
        checked=${selected === name} disabled=${Object.entries(presetSettings(name, rows)).some(([k, v]) => locked(k) && values[k] !== v)}
        onChange=${() => selectPreset(name)} />
      <span><strong>${caption}</strong>${name === 'review' && html`<small class="recommended">${t('recommended')}</small>`}<small id=${'note-' + name}>${note}</small></span></label></div>`;
  }
  return html`<form class="automation-form" data-dirty=${changed} onSubmit=${submit}>
    <div class="automation-sync panel" data-key=${syncKey}>
      <label><input type="checkbox" role="switch" checked=${values[syncKey] ?? true} disabled=${action.busy || Boolean(locked(syncKey))}
        onChange=${e => edit(syncKey, e.target.checked)} />${fieldLabels.sync_downloads}</label>
      <p>${settingsCopy.syncHelp}<${PlanInfo} /></p>
      ${!locked(syncKey) && !rows[syncKey].default && html`<button type="button" disabled=${action.busy}
        onClick=${() => edit(syncKey, edits[syncKey] === null ? rows[syncKey].value : null)}>
        ${edits[syncKey] === null ? settingsCopy.cancelReset : settingsCopy.reset}</button>`}
      ${rows[syncKey].locked && html`<small>${settingsCopy.adminLocked}</small>`}
    </div>
    <fieldset class="approval-options panel" disabled=${action.busy || !data.file.writable}><legend>${t('policyTitle')}</legend>
    ${['review', 'direct'].map(option)}
    ${finish ? option('practice') : selected === 'practice' && html`<p>${t('previewDefault')(approvalChoices.practice[0])}</p>`}
    ${selected === 'custom' && html`<label class="automation-choice"><input type="radio" name="handling" checked />
      <span>${t('advancedApproval')}</span></label>`}
    </fieldset>
      ${actions.length > 0 && html`<div class="automation-followups panel"><h3>${settingsCopy.followUpActions}</h3>
        ${actions.map(([key, label]) => html`<label key=${key}><input type="checkbox" checked=${values[key]}
          disabled=${action.busy || Boolean(locked(key))} onChange=${e => edit(key, e.target.checked)} aria-label=${label} /> <span>${label}<small>${serverText(permissionNotes[key.split('.')[1]], lists.server)}</small></span></label>`)}
        <small class=${actions.some(([key]) => key !== 'permissions.copy_subtitles' && !values[key]) ? '' : 'reserved-help'}>${settingsCopy.followUpPermissions}</small>
      </div>`}
    ${warning && html`<p role="status">${warning}</p>`}
    ${overrides.length > 0 && html`<section aria-label=${t('customRules')}>
      <p>${t('firstRule')}</p>
      <ul>${overrides.map(rule => html`<li>${describeOverride(rule, values)}</li>`)}</ul>
      <button type="button" disabled=${action.busy || Boolean(locked('automation.triggers'))}
        onClick=${() => edit('automation.triggers', inheritRulePolicy(rules))}>${t('inheritRules')}</button>
    </section>`}
    ${!finish && rows[ignoreKey] && html`<${IgnoreRules} row=${rows[ignoreKey]} value=${values[ignoreKey]}
      pluginsActive=${Boolean(rows['plugins.filters']?.value?.length)}
      roots=${lists.roots} revision=${data.revision} refresh=${data.refresh}
      busy=${action.busy} locked=${locked(ignoreKey)} edit=${v => edit(ignoreKey, v)} />`}
    <fieldset disabled=${action.busy}>
    <details><summary>${settingsCopy.advanced}</summary>
      <section><h3>${settingsCopy.approvalAndExecution}</h3>
        ${!finish && option('practice')}
        ${Object.keys(controls).map(k => advancedField('automation.' + k))}
      </section>
      <section><h3>${settingsCopy.fileChecks}</h3>
        ${['triggers', 'schedules', 'scan_sources', 'scan_min_age'].map(k => advancedField('automation.' + k))}
      </section>
      <section><h3>${settingsCopy.allowedActions}</h3>
        ${permissions.filter(key => !needsConfirmation(key)).map(advancedField)}
        <fieldset><legend>${settingsCopy.confirmBeforeEnabling}</legend>
          ${permissions.filter(needsConfirmation).map(advancedField)}
        </fieldset>
      </section>
    </details></fieldset>
    <div class="form-actions"><small>${changed ? settingsCopy.hasDraft : settingsCopy.nextJobPolicy}</small><${Feedback} action=${action} />
      ${waitingForReport && html`<small role="status">${settingsCopy.waitForServiceCheck}</small>`}
      <button type="submit" class="primary" disabled=${waitingForReport || action.busy || !data.file.writable || !finish && !changed}>
      ${finish ? settingsCopy.finish : t('save')}</button></div>
  </form>
  ${!finish && html`<${SavedCorrections} data=${data} />`}`;
}
