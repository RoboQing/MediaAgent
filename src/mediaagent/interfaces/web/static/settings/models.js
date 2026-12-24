import { ReferencedTables, SettingsRows, changedValues, useDraftBase } from './draft-base.js';
import { fieldLabels, settingsCopy as copy, t } from '../strings.js';
import { html, useEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { errorText, invoke, request } from '../api.js';
import { Notice } from '../ui.js';
import { RetargetNotice, useContribution, useDraftTarget, useDraftView } from './page-draft.js';
import { checkedRevision } from './revision.js';
import { CredentialEditor, credentialTargetKeys } from './secrets.js';
import { Field, Fields, Feedback, RedirectPrompt, lockedCreation, lockReason, segment, useAction, useLoad } from './fields.js';

import { CostPanel, Usage } from './usage.js';

const fieldName = key => ({ url: copy.serviceUrl, key: copy.apiKey, model: copy.modelName })[key];

function missingMessage(fields) {
  const labels = fields.map(field => fieldName(field)).join(t('listSeparator'));
  return t('missingField')(labels, fields[0] === 'key');
}

function backendName(preset, url, names) {
  let base = preset;
  if (preset === 'custom') {
    let host;
    try { host = new URL(url).hostname; } catch { return ''; }
    base = host.replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-|-$/g, '') || 'model';
  }
  let name = base.slice(0, 32);
  for (let number = 2; names.includes(name); number++) {
    const suffix = '-' + number;
    name = base.slice(0, 32 - suffix.length) + suffix;
  }
  return name;
}

function RemoveBackend({ data, name, prefix, referenced, guard }) {
  const action = useAction();
  const [removing, setRemoving] = useState(false);
  const base = useDraftBase(removing, () => setRemoving(false));
  const disabled = !data.file.writable || referenced || action.busy;
  const remove = () => action.run(async signal => {
    if (!guard.allow('remove')) return;
    await data.save(expected_revision => invoke('settings_update', { key: prefix, unset: true, expected_revision }, signal),
      { check: base.guard({}, { tables: [prefix] }), signal });
    return copy.removed;
  });
  return html`${removing ? html`<p>${t('removeModel')(name)}</p>
    <button disabled=${disabled} onClick=${remove}>${copy.confirmRemove}</button>
    <button onClick=${() => setRemoving(false)}>${t('cancel')}</button>` :
    html`<button disabled=${disabled} onClick=${() => setRemoving(true)}>${t('removeBackend')}</button>`}
    <${RetargetNotice} guard=${guard} location="remove" writable=${data.file.writable} />
    <${Feedback} action=${action} />`;
}

function Advanced({ data, item, names, children, advanced, guard }) {
  const prefix = item && 'intelligence.backends.' + segment(item.name);
  const priceKey = item?.settings.price_key;
  const prices = priceKey ? ['input', 'output', 'cache_read', 'cache_write'].map(field =>
    'pricing.overrides.' + segment(priceKey) + '.' + field) : [];
  const routes = Object.keys(data.settings).filter(k => k.startsWith('intelligence.') && !k.startsWith('intelligence.backends.'));
  const routeLabel = key => key.startsWith('intelligence.fallback.') ?
    fieldLabels.fallback + ' · ' + key.slice('intelligence.fallback.'.length) : fieldLabels[key.split('.').at(-1)];
  const references = item && routes.filter(k => {
    const row = data.settings[k];
    return !row.default && (row.value === item.name || (Array.isArray(row.value) &&
      (row.value.includes(item.name) || k === 'intelligence.fallback.' + segment(item.name))));
  });
  return html`<details ref=${advanced} class="model-advanced"><summary>${copy.advanced}</summary>
    ${item && html`<h4>${copy.modelLimits}</h4><${Fields} data=${data} matches=${k => k.startsWith(prefix + '.') &&
      ['context_chars', 'max_tokens', 'max_turns', 'max_tool_calls', 'request_timeout', 'deadline'].includes(k.slice(prefix.length + 1))} />`}
    ${!data.batch && prices.length > 0 && html`<h4>${copy.unitPrice}</h4>${prices.map(path => html`<${Field} key=${path}
      path=${path} row=${data.settings[path] || { type: 'number', locked: data.locked_paths.includes(path) }}
      file=${data.file} save=${data.save} batch=${data.batch} />`)}`}
    ${item && html`<details><summary>${t('technicalDetails')}</summary><h4>${copy.modelSources}</h4>
      <p>${t('apiType')}${item.settings.provider} ${t('backendType')}${data.settings[prefix + '.type']?.value}</p>
      ${['url_env', 'key_env', 'model_env'].map(field => {
        const variable = item.settings[field] || (field === 'model_env' ? data.settings[prefix + '.' + field]?.value : '');
        return variable && html`<p>${fieldName(field.split('_')[0])}${t('providedFromEnv')}${variable}</p>`;
      })}</details>`}
    ${children}
    ${names.length > 0 && html`<h4>${copy.modelRoutes}</h4>${routes.map(k => html`<${Field} key=${k} path=${k} row=${data.settings[k]}
      targetGuard=${['intelligence.default', 'intelligence.routing.chat'].includes(k) ? guard : null}
      title=${routeLabel(k)} file=${data.file}
      choices=${data.settings[k].type === 'list' ? null : names} save=${data.save} batch=${data.batch} />`)}`}
    ${item && html`<${CredentialEditor} key=${item.name} batch=${data.batch} integration=${item} save=${data.save} disabled=${lockReason(data.settings[prefix + '.key_file'], data.file)} />
      ${references.length > 0 && html`<p>${copy.changeModelReferences(references.map(routeLabel))}</p>`}
      <${RemoveBackend} key=${prefix} data=${data} name=${item.name} prefix=${prefix} guard=${guard} referenced=${references.length > 0} />`}
  </details>`;
}

function ModelForm({ data, presets, items, item, selected, resolved, choose, onModelIssue, refresh, newBackend, guard }) {
  const action = useAction();
  const keyInput = useRef(null);
  const form = useRef(null);
  const [replaceKey, setReplaceKey] = useState(false);
  const [draft, setDraft] = useState({});
  const [hasKey, setHasKey] = useState(false);
  const [models, setModels] = useState([]);
  const [failure, setFailure] = useState('');
  const [redirect, setRedirect] = useState(null);
  const [listNote, setListNote] = useState('');
  const names = items.map(i => i.name);
  const prefix = item && 'intelligence.backends.' + segment(item.name) + '.';
  const row = field => data.settings[prefix + field];
  const originalUrl = item?.settings.url || '';
  const originalModel = item?.settings.model || '';
  const originalPreset = row('preset')?.value || presets.find(p => p.url === originalUrl)?.id ||
    (row('provider')?.value === 'openai' ? 'custom' : row('provider')?.value) || 'custom';
  const preset = presets.find(p => p.id === (draft.preset ?? originalPreset));
  const url = draft.url ?? originalUrl;
  const model = draft.model ?? originalModel;
  const keyState = item?.credentials.key.status;
  const keyStored = ['set', 'from_env'].includes(keyState);
  const env = { url: item?.settings.url_env, key: item?.settings.key_env, model: row('model_env')?.value };
  const savedProvider = row('provider')?.value;
  const provider = draft.preset || !item ? preset.provider : savedProvider;
  const keyOptional = provider === 'ollama' && !item?.settings.key_source;
  const keyLabel = keyStored ? (keyState === 'set' || data.batch ? t('alreadySet') : copy.installedCredential) : keyOptional ? t('keyNotNeeded') : '';
  const missing = { url: env.url ? !item.settings.url_env_set : !url.trim(),
    key: env.key ? !keyStored : !keyStored && !hasKey && !keyOptional, model: !model.trim() };
  const missingFields = Object.keys(missing).filter(k => missing[k]);
  const missingEnv = missingFields.map(field => env[field]).filter(Boolean);
  const changes = {};
  if (model !== originalModel) changes.model = model;
  if (url !== originalUrl) changes.url = url;
  if (draft.preset && (draft.preset !== originalPreset || provider !== savedProvider)) changes.preset = draft.preset;
  const edited = Object.keys(changes).length > 0 || hasKey;
  const choosing = selected && selected !== (resolved || (items.length ? '' : newBackend));
  const dirty = edited || choosing;
  const namingBase = useDraftView(names, dirty);
  const name = item?.name || backendName(preset.id, url, namingBase);
  const target = 'intelligence.backends.' + segment(name);
  function clear() {
    if (keyInput.current) keyInput.current.value = '';
    setHasKey(false); setReplaceKey(false); setDraft({}); setFailure(''); setRedirect(null); choose(null);
  }
  const editor = useContribution(null, edited, null, clear, false, form);
  const base = useDraftBase(dirty, clear);
  const lockedFields = item ? Object.keys(changes) : ['type', 'preset', 'provider', 'url', 'model'];
  if (hasKey) lockedFields.push('key_file');
  const route = data.settings['intelligence.routing.chat'];
  const locked = (name && lockedCreation(data, target, lockedFields)) ||
    (route?.locked && (route.default || route.value !== name) && 'intelligence.routing.chat');
  const ready = item?.verified && item.name === resolved && !dirty && !missingFields.length;
  const testError = failure || (!edited && item?.test_error);
  let guidance = copy.modelInstructions;
  if (!selected) guidance = copy.selectChatService;
  else if (missingEnv.length) guidance = copy.missingModelDeployment;
  else if (testError) guidance = testError;
  else if (missingFields.length && (item || edited)) guidance = missingMessage(missingFields);
  else if (locked) guidance = t('adminLocked');
  else if (ready) guidance = t('readyModel') + item.name;
  else if (item) guidance = t('configuredModel') + item.name + t('testConfiguredModel');
  else if (!missingFields.length) guidance = t('testHint');
  const issue = ready && !testError ? '' : guidance;
  const stepLabel = !issue ? t('guideReady') : testError ? copy.connectionFailed :
    item && !missingFields.length ? copy.awaitingTest : t('guidePending');
  useEffect(() => { onModelIssue?.({issue, label: stepLabel}); }, [issue, stepLabel]);
  function edit(changes) {
    setDraft(old => changedValues({ url: originalUrl, model: originalModel, preset: originalPreset },
      { ...old, ...changes }));
    setFailure(''); setRedirect(null); setListNote('');
  }
  function changeEndpoint(changes) {
    setModels([]); edit(changes);
  }
  function operate(operation, acknowledgement) {
    if (operation === 'save' && (guard.deferred || name !== resolved || model !== originalModel || changes.url || changes.preset) &&
        !guard.allow('submit', editor)) return;
    action.run(async signal => {
      setListNote('');
      if (operation === 'save') setFailure('');
      const key = keyInput.current?.value || '';
      const bound = key ? credentialTargetKeys('model', name) : [];
      try {
        if (operation === 'list') {
          const endpointChanged = changes.url !== undefined || changes.preset !== undefined;
          const expected = key && item ? await checkedRevision(base.guard({}, { bound }), signal) : data.getRevision();
          const args = env.url ? { name: item.name, expected_revision: expected, key } : { provider, url, key };
          const result = item && !endpointChanged && !key ? await invoke('list_backend_models', { name: item.name }, signal) :
            await request('/api/models/list', { ...args, ...(keyStored ? { name: item.name, expected_revision: expected,
              confirm_redirect: acknowledgement } : {}) }, signal);
          setRedirect(null);
          setModels(result.models);
          setListNote(result.message || (result.models.length ? copy.listUpdated : t('noModels')));
          return;
        }
        const settings = item ? changes : { type: 'model_api', preset: preset.id, url, model };
        const edits = Object.fromEntries(Object.entries(settings).map(([field, value]) => [target + '.' + field, value]));
        edits['intelligence.routing.chat'] = name;
        if (!item || changes.preset) edits[target + '.provider'] = provider;
        const check = base.guard(edits, { tables: [target], bound, creating: item ? [] : [target] });
        await data.save(revision => item ? request('/api/credentials/model/' + encodeURIComponent(name),
          { settings: changes, key, expected_revision: revision, confirm_redirect: acknowledgement }, signal) :
          request('/api/models/add/' + encodeURIComponent(name), { preset: preset.id, url, model, key,
            expected_revision: revision, use_for_chat: true }, signal), { check, signal });
        clear();
      } catch (error) {
        if (error.code === 'draft_conflict' || error.code === 'confirmation_cancelled') throw error;
        if (error.redirect) setRedirect({ ...error.redirect, operation });
        else if (operation === 'list') setListNote(errorText(error));
        else {
          setFailure(errorText(error) + (error.code === 'invalid_response' ? t('checkApi') : ''));
          if (operation === 'save' && item && !edited) refresh();
        }
      }
    });
  }
  function fieldNote(field) {
    const variable = env[field];
    if (data.batch) {
      const hints = {url: copy.modelUrlHint, key: copy.modelKeyHint, model: copy.modelNameHint};
      return html`<small id=${'note-' + field}>${variable ? copy.deploymentValue : hints[field]}</small>`;
    }
    if (!variable && !missing[field]) return null;
    const note = variable ? (missing[field] ? copy.missingInstallValue(fieldName(field)) : copy.deploymentValue) :
      missingMessage([field]) + t('stop');
    return html`<small id=${'note-' + field}>${note}</small>`;
  }
  return html`<form ref=${form} aria-label=${copy.chatModel} aria-busy=${Boolean(action.busy)} class="model-form" data-dirty=${dirty || undefined}
    onSubmit=${e => { e.preventDefault(); operate('save'); }}>
    ${data.batch && selected && html`<header class="model-identity">
      <span class="ov-ic"><img width="22" height="22" src="/static/vendor/lucide/bot.svg" alt="" /></span>
      <span><strong>${preset.id === 'custom' && item ? item.name : preset.display_name}</strong>
        <small>${item?.name === resolved ? copy.activeChatModel : copy.candidateModel} · ${(item ? originalModel : model) || copy.modelNameMissing}</small></span>
      <small class="model-state">${ready ? t('available') : testError ? copy.connectionFailed : copy.awaitingTest}</small></header>`}
    <fieldset disabled=${action.busy}>
      <label class="field">${copy.backendSelector}<select aria-label=${copy.backendSelector} value=${selected} onChange=${e => {
        const next = e.target.value;
        if (guard.allow('selector')) choose(next);
        else e.target.value = selected;
      }}>
        ${!resolved && items.length > 0 && html`<option value="">${t('selectPrompt')}</option>`}
        ${items.map(i => html`<option key=${i.name} value=${i.name}>${i.name} · ${i.settings.model || copy.modelNameMissing}</option>`)}
        <option value=${newBackend}>${t('createNew')}</option></select></label>
      <${RetargetNotice} guard=${guard} location="selector" writable=${data.file.writable} />
      ${selected && html`<fieldset disabled=${!data.file.writable}>
        <div class="model-field"><label class="field">${copy.serviceUrl}<input aria-label=${copy.serviceUrl} type=${env.url ? 'text' : 'url'} required
          value=${env.url ? (missing.url ? copy.unset : t('alreadySet')) : url}
          readonly=${Boolean(env.url) || item && row('url')?.locked} aria-invalid=${missing.url} aria-describedby="note-url"
          onInput=${e => changeEndpoint({ url: e.target.value })} />${fieldNote('url')}</label>
        <label class="field">${fieldLabels.preset}<select aria-label=${fieldLabels.preset} disabled=${Boolean(env.url) || item && (row('url')?.locked || row('preset')?.locked)}
          value=${preset.id} onChange=${e => { const p = presets.find(p => p.id === e.target.value); changeEndpoint({ preset: p.id, url: p.url || '' }); }}>
          ${presets.map(p => html`<option value=${p.id}>${p.display_name}</option>`)}</select></label></div>
        <label class="field">${copy.apiKey}${(keyStored || env.key) && !replaceKey ? html`<input aria-label=${copy.apiKey} readonly
          aria-invalid=${missing.key} aria-describedby="note-key" value=${keyLabel || copy.unset} />` :
          html`<input ref=${keyInput} aria-label=${copy.apiKey} type="password" required=${!keyOptional} autocomplete="new-password" placeholder=${keyLabel}
            aria-invalid=${missing.key} aria-describedby="note-key" onInput=${e => { setHasKey(Boolean(e.target.value)); edit({}); }} />`}
          ${fieldNote('key')}</label>
        ${data.batch && keyStored && !env.key && !replaceKey && html`<button type="button"
          disabled=${row('key_file')?.locked} onClick=${() => setReplaceKey(true)}>${copy.replaceKey}</button>`}
        <div class="model-field"><label class="field">${copy.modelName}<input aria-label=${copy.modelName} list="candidate-models" required value=${model}
          readonly=${Boolean(env.model) || item && row('model')?.locked} aria-invalid=${missing.model} aria-describedby="note-model"
          onInput=${e => edit({ model: e.target.value })} />${fieldNote('model')}</label>
          ${preset.list_path && html`<button type="button" disabled=${missing.url || missing.key && preset.id !== 'openrouter'} onClick=${() => operate('list')}>${copy.listModels}</button>`}</div>
        <datalist id="candidate-models">${models.map(m => html`<option key=${m.id} value=${m.id}>${m.display_name || m.id}</option>`)}</datalist>
        ${listNote && html`<p role="status">${listNote}</p>`}
        <${RedirectPrompt} redirect=${{ pending: redirect, clear: () => setRedirect(null) }} busy=${action.busy}
          confirm=${({ operation, ...ack }) => operate(operation, ack)} />
        <p role="status">${guidance}</p>
        <button type="submit" class="primary" disabled=${missingFields.length > 0 || Boolean(locked)}>${t('testAndUse')}</button><small>${copy.autoSaveAfterTest}</small>
        <${RetargetNotice} guard=${guard} location="submit" writable=${data.file.writable} />
      </fieldset>`}
      ${!selected && html`<p role="status">${guidance}</p>`}
    </fieldset>${action.conflict && html`<${Feedback} action=${action} />`}</form>`;
}

export function Models({ data, status, onModelIssue, refresh, version, report, modelFooter }) {
  const result = useLoad(signal => invoke('model_presets', {}, signal), []);
  const advanced = useRef(null);
  const [priceModels, setPriceModels] = useState([]);
  function editPrice(model) {
    if (model) setPriceModels(previous => [model, ...previous.filter(name => name !== model)]);
  }
  const [choice, choose] = useState(null);
  const items = status.integrations.filter(i => i.kind === 'model');
  const resolved = status.chat_backend.name;
  const names = items.map(i => i.name);
  // Keep the creation option distinct even with operator-defined TOML names.
  let newBackend = ':new';
  while (names.includes(newBackend)) newBackend += ':';
  const automatic = resolved || (items.length ? '' : newBackend);
  const selected = choice === newBackend || names.includes(choice) ? choice : automatic;
  const item = items.find(i => i.name === selected);
  const guard = useDraftTarget({ selected, item, items, resolved, newBackend, settings: data.settings },
    JSON.stringify([selected, item?.settings.model, item?.settings.price_key]), data.batch);
  if (!result.value) return html`<${Notice} message=${result.error} />`;
  const view = guard.target;
  const backend = 'intelligence.backends.' + segment(view.selected);
  const routingKeys = ['intelligence.routing.chat', 'intelligence.default', backend,
    ...['model', 'model_env', 'type', 'provider', 'preset', 'url', 'url_env'].map(field => backend + '.' + field)];
  // A reload may remove the backend. Its pending editor still needs its field
  // definitions until the user finishes saving or discarding the draft.
  const settings = guard.deferred ? { ...data.settings } : data.settings;
  if (guard.deferred) {
    for (const [key, row] of Object.entries(settings)) if (row.table === backend) delete settings[key];
    for (const [key, row] of Object.entries(view.settings)) if (row.table === backend) settings[key] = row;
  }
  // A route or unit price also refers to the backend whose model the user saw.
  function referencedTables(edits, rows) {
    const referenced = view.items.filter(item => Object.entries(edits).some(([key, value]) => {
      if (key.startsWith('pricing.overrides.')) {
        return item.settings.price_key && key.startsWith('pricing.overrides.' + segment(item.settings.price_key) + '.');
      }
      if (!key.startsWith('intelligence.') || key.startsWith('intelligence.backends.')) return false;
      return [value, rows[key]?.value].flat().includes(item.name) || key === 'intelligence.fallback.' + segment(item.name);
    }));
    return referenced.map(item => 'intelligence.backends.' + segment(item.name));
  }
  const editorData = { ...data, settings };
  return html`<${SettingsRows.Provider} value=${settings}><${ReferencedTables.Provider} value=${referencedTables}><section class="settings-block model-panel">${!data.batch && html`<h3>${copy.chatModel}</h3>`}
    <${ModelForm} key=${view.selected} ...${view} data=${editorData} ...${{ choose, onModelIssue, refresh, guard }} presets=${result.value} />
    ${data.batch && html`<${CostPanel} report=${report} editPrice=${key => {
      editPrice(key); advanced.current.open = true; document.getElementById('unit-prices')?.focus();
    }} />`}
    <${Advanced} guard=${guard} data=${editorData} item=${view.item} names=${view.items.map(i => i.name)} advanced=${advanced}>
      ${data.batch && html`<${Usage} ...${{data: editorData, refresh, version, priceModels, editPrice}} />`}
    </${Advanced}></section></${ReferencedTables.Provider}></${SettingsRows.Provider}>${modelFooter && modelFooter(guard, row => row.keys.some(key => routingKeys.includes(key)))}`;
}
