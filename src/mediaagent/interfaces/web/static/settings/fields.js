import { locale, label, pageMetadata, settingsCopy, t } from '../strings.js';
import { html, useEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke, errorText } from '../api.js';
import { Disclosure, Icon, Notice } from '../ui.js';
import { DraftReview, displaySetting, equalValue, useDraftBase } from './draft-base.js';
import { RetargetNotice, useContribution } from './page-draft.js';
import { fieldHelp, fieldLabels, optionLabels, settingExamples } from '../strings.js';

export const segment = value => /^[A-Za-z0-9_-]+$/.test(value) ? value : JSON.stringify(value);
export const servicePrefix = (kind, name) => kind === 'qbittorrent' ? kind + '.' + segment(name) : kind;

export function mappingInstance(field) {
  const part = /^qbittorrent\.(.+)\.mappings$/s.exec(field)?.[1];
  if (!part) return null;
  try {
    const name = part.startsWith('"') ? JSON.parse(part) : part;
    return segment(name) === part ? name : null;
  } catch {
    return null;
  }
}

export function sourceNames(data) {
  return Object.keys(data.settings).filter(key => key.startsWith('sources.')).map(key => {
    const name = key.slice(8);
    return name.startsWith('"') ? JSON.parse(name) : name;
  });
}

export function useLoad(loader, deps, keepOnError = false) {
  const [result, setResult] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    setResult(old => ({ value: old.value, loading: true }));
    loader(controller.signal).then(value => {
      if (!controller.signal.aborted) setResult({ value });
    }).catch(error => {
      if (!controller.signal.aborted) setResult(old => ({ value: keepOnError ? old.value : undefined, error: errorText(error), code: error.code }));
    });
    return () => controller.abort();
  }, deps);
  return result;
}

function settingsError(error) {
  if (error.reason && /^(web\.allowed_hosts|library\.(libraries|exceptions|defaults\.(tv|movie)|path))$/.test(error.field)) {
    return error.reason;
  }
  return errorText(error);
}

export function useAction() {
  const [state, setState] = useState({});
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);
  async function run(fn) {
    if (active.current) return;
    const controller = new AbortController();
    const trigger = document.activeElement;
    active.current = controller;
    setState({ busy: true });
    try {
      const message = await fn(controller.signal);
      if (!controller.signal.aborted) setState({ message });
    } catch (error) {
      if (!controller.signal.aborted) {
        if (error.code === 'confirmation_cancelled') {
          setState({ message: error.message });
          requestAnimationFrame(() => trigger?.focus());
        } else if (error.code === 'draft_conflict') setState({ conflict: error });
        else setState({ error: error.message ? settingsError(error) : t('actionFailed') });
      }
    } finally {
      active.current = null;
    }
  }
  return { ...state, run, closeReview: () => setState({}) };
}

// Keep only the dirty flag. Credential text stays in its password input.
export function useFormDraft() {
  const [dirty, change] = useState(false);
  return { props: { 'data-dirty': dirty, onInput: () => change(true), onChange: () => change(true) },
    saved: () => change(false) };
}

export async function connectionFeedback(test, onResult) {
  let result;
  try {
    result = await test();
  } catch (error) {
    if (error.code === 'confirmation_cancelled' || error.name === 'AbortError') throw error;
    result = error;
  }
  const code = result.code || result.status;
  const success = ['ok', 'local', 'verified'].includes(code);
  onResult?.(success);
  const reasons = {
    ok: t('testToolCalled'), verified: t('serviceVerified'), local: t('programAvailable'),
    auth_failed: t('checkKey'), model_not_found: t('missingModel'),
    no_tool_support: t('noTools'), no_tool_call: t('noTestCall'),
    unreachable: t('modelUnreachable'), invalid_response: t('modelInvalid'),
  };
  return html`<span>${success ? t('success') : t('failed')} · ${Object.hasOwn(reasons, code) ? reasons[code] : t('checkConnection')}</span>
    <details><summary>${t('details')}</summary><code>${code}</code>${result.message && html`<p>${result.message}</p>`}</details>`;
}

export function Feedback({ action }) {
  return html`<${DraftReview} conflict=${action.conflict} close=${action.closeReview} /><${Notice} message=${action.error} /><div role="status" aria-busy=${Boolean(action.busy)}>${action.message}</div>`;
}

export function lockedCreation(data, prefix, fields) {
  return fields.map(field => prefix + '.' + field).find(key => data.locked_paths.includes(key));
}

export function lockReason(row, file) {
  if (!row) return t('loading');
  if (row.override) return t('providedBy')(row.override);
  if (!file.writable) return t('readonlyConfig');
  if (row.locked) return settingsCopy.adminLocked;
  if (row.deployment) return settingsCopy.deployment;
  if (row.tier === 'read_only') return settingsCopy.managedField;
  if (row.tier === 'propose_only') return t('proposalRequired');
  return '';
}

function format(value) {
  if (value == null) return '';
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
}

export function parseField(raw, type) {
  if (type === 'bool') return raw === 'true';
  if (type === 'int' || type === 'number') {
    const number = Number(raw);
    if (raw.trim() && Number.isFinite(number)) return number;
    throw { message: settingsCopy.invalidNumber };
  }
  if (type === 'list') {
    try { const value = JSON.parse(raw); if (Array.isArray(value)) return value; } catch {}
    throw { message: t('jsonArray') };
  }
  return raw;
}

export function sameFieldInput(raw, current, type) {
  if (typeof raw !== 'string') return equalValue(raw, current);
  if (raw === format(current)) return true;
  if (!raw) return false;
  try { return equalValue(parseField(raw, type), current); }
  catch { return false; } // Keep incomplete input editable until submission.
}

export function Field(props) {
  return props.row ? html`<${SettingField} key=${props.path} ...${props} />` : html`<p role="status">${t('loading')}</p>`;
}

export function useRedirect() {
  const [pending, setPending] = useState(null);
  async function write(name, args, signal, acknowledgement) {
    try {
      const result = await invoke(name, acknowledgement ? { ...args, confirm_redirect: acknowledgement } : args, signal);
      setPending(null);
      return result;
    } catch (error) {
      if (!error.redirect) throw error;
      setPending(error.redirect);
      return false;
    }
  }
  return { pending, clear: () => setPending(null), write };
}

export function RedirectPrompt({ redirect, confirm, busy }) {
  const ack = redirect.pending;
  if (!ack) return null;
  const action = { set: t('save'), list: settingsCopy.listModels, unset: settingsCopy.reset, revert: settingsCopy.revert }[ack.action];
  return html`<div role="group" aria-label=${t('confirmEndpoint')}><p>${t('sendExisting')(action)}</p>
    <ul>${ack.endpoints.map(url => html`<li><code>${url}</code></li>`)}</ul>
    <button type="button" disabled=${busy} onClick=${() => confirm(ack)}>${t('allowSend')(action)}</button>
    <button type="button" disabled=${busy} onClick=${redirect.clear}>${t('cancel')}</button></div>`;
}

function HostList({ value, edit, disabled }) {
  const hosts = JSON.parse(value || '[]');
  const save = rows => edit(format(rows));
  return html`<fieldset disabled=${disabled}><legend>${fieldLabels['web.allowed_hosts']}</legend>
    ${hosts.map((host, index) => html`<div class="form-actions">
      <input aria-label=${t('hostNumber') + (index + 1)} value=${host} placeholder=${settingsCopy.example('nas.example.com')}
        onInput=${e => save(hosts.map((v, i) => i === index ? e.target.value : v))} />
      <button type="button" aria-label=${settingsCopy.removeHost + ' ' + (index + 1)}
        onClick=${() => save(hosts.filter((_, i) => i !== index))}>${t('removeFile')}</button></div>`)}
    <button type="button" disabled=${hosts.length >= 64} onClick=${() => save([...hosts, ''])}>${settingsCopy.addHost}</button></fieldset>`;
}

function SettingField({ path, row, file, save, batch, choices, choiceLabels, suggestions, title, mapping, targetGuard }) {
  const form = useRef(null);
  const hosts = path === 'web.allowed_hosts';
  const current = format(row.value);
  const [reset, setReset] = useState(false);
  const [override, setOverride] = useState(null);
  const draft = override ?? current;
  const action = useAction();
  const redirect = useRedirect();
  const [needsReview, setNeedsReview] = useState(false);
  function edit(value) {
    redirect.clear();
    setOverride(sameFieldInput(value, row.value, row.type) ? null : value);
    setReset(false);
  }
  // Clean controls follow the loaded row in the same render. An unrelated reload
  // must never register the previous displayed value as a page-save contribution.
  useEffect(() => {
    redirect.clear();
    setOverride(value => value === current ? null : value);
  }, [current]);
  const locked = lockReason(row, file);
  const field = path.split('.').at(-1);
  const caption = title || fieldLabels[path] || fieldLabels[field] || t('value');
  const dirty = draft !== current || reset;
  function resetToEffective() {
    setReset(false);
    setOverride(null);
  }
  const base = useDraftBase(dirty, resetToEffective);
  const editor = useContribution(batch, dirty, (changes, _credentials, _options, saving) => {
    // A batch resolves its own drafts together in one write.
    if (targetGuard && !targetGuard.allow(path, editor, saving)) return false;
    changes[path] = reset || draft === '' ? null : parseField(draft, row.type);
    return base.guard({ [path]: changes[path] });
  }, resetToEffective, needsReview, form);
  const help = fieldHelp[path] || fieldHelp[field];
  const options = choices;
  const listId = path + '-choices';
  const disabled = Boolean(locked || action.busy);
  const store = (unset, acknowledgement) => action.run(async signal => {
    if (needsReview || targetGuard && !targetGuard.allow(path, editor)) return;
    const args = unset || draft === '' ? { key: path, unset: true } : { key: path, value: parseField(draft, row.type) };
    const result = await save(revision => redirect.write('settings_update',
      { ...args, expected_revision: revision }, signal, acknowledgement), { check: base.guard({ [path]: args.value }), signal });
    if (!result) return;
    resetToEffective();
    if (path !== 'ui.language') return settingsCopy.saved;
  });
  return html`<form ref=${form} class="setting" role="group" aria-label=${caption} data-key=${path} data-dirty=${dirty || undefined} onSubmit=${e => { e.preventDefault(); if (batch) batch.submit(null); else store(false); }}>
    ${hosts ? null : mapping ? html`<strong>${caption}</strong>` : html`<label for=${path}><strong>${caption}</strong></label>`}
    ${help && html`<small>${help}</small>`}
    <div class="setting-meta"> ${row.override ? t('externalValue') : row.default ? settingsCopy.defaultValue : row.value == null ? settingsCopy.unset : settingsCopy.set}
      ${row.restart && t('restartRequired')} ${!locked && row.tier === 'confirm' && t('passwordRequired')}</div>
    ${mapping && row.warnings?.map(message => html`<p role="status">${message}</p>`)}
    ${reset && html`<small>${settingsCopy.resetOnSave}</small>`}
    ${!hosts && !mapping && draft !== current && html`<small>${t('effective')}${choiceLabels?.[current] || optionLabels[current] || current || settingsCopy.unset}</small>`}
    ${!hosts && row.type === 'list' && !mapping && !locked && html`<small>${t('arrayPrompt')}${settingExamples[field] && html`<details><summary>${t('exampleFormat')}</summary><pre>${JSON.stringify(settingExamples[field], null, 2)}</pre></details>`}</small>`}
    ${locked && html`<p class="lock-note"><${Icon} name="lock" /> ${row.deployment || row.override ? settingsCopy.deploymentValue : locked}</p>`}
    ${hosts ? html`<${HostList} value=${draft} edit=${edit} disabled=${disabled} />` : row.type === 'bool' ? html`<input id=${path} type="checkbox" role="switch" checked=${draft === 'true'}
      disabled=${disabled} onChange=${e => edit(String(e.target.checked))} />` : options ? html`<select id=${path} value=${draft} disabled=${disabled} onChange=${e => edit(e.target.value)}>
      ${path !== 'ui.language' && html`<option value="">${choiceLabels?.[''] || t('useDefault')}</option>`}${[...new Set([...options, ...(draft ? [draft] : [])])].map(v =>
        html`<option key=${v} value=${v}>${choiceLabels?.[v] || optionLabels[v] || v}</option>`)}</select>` :
      mapping ? html`<${mapping.Editor} mapping=${mapping} rows=${JSON.parse(draft || '[]')}
        edit=${rows => edit(format(rows))} syncRows=${rows => edit(format(rows))} disabled=${disabled}
        needsReview=${needsReview} setNeedsReview=${setNeedsReview} acceptReview=${() => base.accept(path)} />` :
      row.type === 'list' && locked ? html`<span>${(row.value || []).join(t('listSeparator')) || settingsCopy.unset}</span>` :
      row.type === 'list' ? html`<textarea id=${path} disabled=${disabled} rows="3" value=${draft}
        onInput=${e => edit(e.target.value)} />` :
      html`<input id=${path} list=${suggestions ? listId : undefined} disabled=${disabled}
        value=${draft} placeholder=${locked ? settingsCopy.unset : settingsCopy.resetPlaceholder} onInput=${e => edit(e.target.value)} />
        ${suggestions && html`<datalist id=${listId}>${suggestions.map(v => html`<option value=${v} />`)}</datalist>`}`}
    <${RedirectPrompt} redirect=${redirect} busy=${disabled} confirm=${ack => store(ack.action === 'unset', ack)} />
    ${!locked && html`<div class="form-actions">${!batch && html`<button type="submit" disabled=${disabled || needsReview || draft === current}>${t(path === 'ui.language' ? 'saveLanguage' : 'save')}</button>`}
      ${!row.default && row.value != null && html`<button type="button" disabled=${disabled || needsReview}
        onClick=${() => batch ? setReset(!reset) : store(true)}>${reset ? settingsCopy.cancelReset : settingsCopy.reset}</button>`}</div>`}
    ${targetGuard && html`<${RetargetNotice} guard=${targetGuard} location=${path} writable=${file.writable} />`}
    <${Feedback} action=${action} />
  </form>`;
}

export function Fields({ data, matches, choices = {}, choiceLabels, mapping, credentialStates = false }) {
  return Object.entries(data.settings).filter(([key, row]) => matches(key, row) && (!row.credential || credentialStates))
    .map(([key, row]) => row.credential ? html`<div class="setting" key=${key} data-key=${key}><strong>${fieldLabels[key.split('.').at(-1)] || t('serviceCredential')}</strong>
      <small>${settingsCopy.credentialUsage}</small><p>${label('credentialStatus', row.status)}
        ${row.updated && ' · ' + new Date(row.updated * 1000).toLocaleString(locale)}</p>
      ${(row.locked || row.deployment) && html`<p><${Icon} name="lock" /> ${lockReason(row, data.file)}
        ${row.restart && t('restartRequired')}</p>`}</div>` :
      html`<${Field} key=${key} path=${key} row=${row} file=${data.file} save=${data.save} batch=${data.batch} choices=${choices[key]}
        choiceLabels=${choiceLabels?.[key]}
        mapping=${mapping && key === mapping.key && mapping} />`);

}

export function canRevertSettings(row, settings) {
  return !row.proposal_id && row.keys?.length > 0 && row.keys.every(key =>
    !settings[key]?.deployment && !settings[key]?.locked && (!settings[key]?.credential || row.credential_subject || row.credential_subjects?.length));
}

export function HistoryComparison({ row, format = text => text }) {
  const value = (change, side) => displaySetting(change.key, row[side]?.[change.key], change[side]);
  if (!row.comparison.length) return html`<p>${row.source === 'legacy' &&
    (row.action === 'approve_setup' ? t('approveProposal') : t('rollbackProposal'))} ${t('unavailable')}</p>`;
  return html`${row.comparison.map(change => html`<p class="setting-comparison" key=${change.key}>
    <strong>${format(change.label)}</strong><br />
    ${t('before')}${t('colon')}${value(change, 'before')}<br />${t('after')}${t('colon')}${value(change, 'after')}</p>`)}
    <${Disclosure} title=${settingsCopy.configFields}><code>${row.keys.join(t('listSeparator'))}</code></${Disclosure}>`;
}

export function History({ matches, prefixes, save, version, writable, settings, targetGuard, retargets, dirty, metadataExplained }) {
  const format = pageMetadata(metadataExplained);
  const [open, setOpen] = useState(false);
  const redirect = useRedirect();
  const action = useAction();
  const result = useLoad(signal => open ? invoke('settings_history', { prefixes }, signal) : Promise.resolve([]), [open, version]);
  const rows = prefixes ? result.value?.filter(row => row.keys.some(matches)) : result.value;
  const base = useDraftBase(Boolean(redirect.pending), redirect.clear, settings);
  const revert = (row, ack) => action.run(async signal => {
    if (retargets?.(row) && !targetGuard.allow(row.id)) return;
    if (await save(expected_revision => redirect.write('settings_revert', { entry_id: row.id, expected_revision }, signal, ack),
      { check: base.guard({}, { keys: row.keys }), signal })) return t('undoDone');
  });
  return html`<details class="change-history" onToggle=${e => setOpen(e.currentTarget.open)}>
    <summary>${settingsCopy.changeHistory}</summary><${Notice} message=${result.error} />
    ${open && (result.loading ? t('loading') : rows?.length ? html`<ol>${rows.map(row => html`<li key=${row.id}>
      <time>${new Date(row.time * 1000).toLocaleString(locale)}</time> · ${label('historySource', row.interface)}
      <${HistoryComparison} row=${row} format=${format} />
      ${redirect.pending?.entry_id === row.id && html`<${RedirectPrompt} redirect=${redirect}
        busy=${action.busy || !writable || dirty && !retargets?.(row)} confirm=${ack => revert(row, ack)} />`}
      ${row.proposal_id && html`<a href=${'#/workbench/proposals/' + encodeURIComponent(row.proposal_id)}>${t('proposalDetail')}</a>`}
      ${canRevertSettings(row, settings) && html`<button disabled=${action.busy || !writable || dirty && !retargets?.(row)}
        onClick=${() => revert(row)}>${settingsCopy.revert}</button>`}
      ${targetGuard && html`<${RetargetNotice} guard=${targetGuard} location=${row.id} writable=${writable} />`}</li>`)}</ol>` : settingsCopy.noHistory)}
    <${Feedback} action=${action} /></details>`;
}
