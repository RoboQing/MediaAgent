import { settingsCopy } from '../strings.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke, request } from '../api.js';
import { Notice } from '../ui.js';
import { CredentialEditor } from './secrets.js';
import { Field, Fields, Feedback, lockedCreation, lockReason, segment, useAction, useFormDraft, useLoad } from './fields.js';

function NewBackend({ presets, data, refresh }) {
  const draft = useFormDraft();
  const [id, setId] = useState(presets[0].id);
  const preset = presets.find(p => p.id === id);
  const [name, setName] = useState('');
  const [models, setModels] = useState([]);
  const [model, setModel] = useState('');
  const [tested, setTested] = useState(false);
  const [url, setUrl] = useState(preset.url || '');
  const action = useAction();
  const locked = lockedCreation(data, 'intelligence.backends.' + segment(name), ['url', 'model', 'provider', 'preset', 'type', 'key_file']);
  function operate(form, operation) {
    action.run(async signal => {
      const key = form.elements.key.value;
      const args = { preset: id, url, key };
      if (operation === 'list') {
        const result = await request('/api/models/list', args, signal);
        setModels(result.models);
        return result.models.length ? settingsCopy.listUpdated : '没有可用模型，请填写模型名称。';
      }
      if (operation === 'test') {
        const probe = await request('/api/models/test', { ...args, model }, signal);
        setTested(probe.code === 'ok');
        return probe.code + ' · ' + probe.message;
      }
      await request('/api/models/add/' + encodeURIComponent(name), { ...args, model }, signal);
      form.elements.key.value = '';
      draft.saved();
      setTested(false); setModels([]); setModel(''); setName('');
      refresh();
      return settingsCopy.backendSaved;
    });
  }
  return html`<form ...${draft.props} class="settings-block" onInput=${e => { draft.props.onInput(e); setTested(false); }} onSubmit=${e => {
    e.preventDefault(); operate(e.currentTarget, 'save');
  }}><h3>${settingsCopy.addModel}</h3><fieldset disabled=${action.busy || !data.file.writable}>
    <label class="field">${settingsCopy.preset}<select aria-label=${settingsCopy.preset} value=${id} onChange=${e => {
      const next = presets.find(p => p.id === e.target.value);
      e.target.form.elements.key.value = '';
      setId(next.id); setUrl(next.url || ''); setModel(''); setModels([]); setTested(false);
    }}>${presets.map(p => html`<option key=${p.id} value=${p.id}>${p.display_name}</option>`)}</select></label>
    <label class="field">${settingsCopy.backendName}<input required maxlength="32" value=${name} onInput=${e => setName(e.target.value)} /></label>
    ${locked && html`<p class="lock-note">🔒 ${locked} 已被 web.locked 锁定</p>`}
    <fieldset disabled=${Boolean(locked)}>
    <label class="field">${settingsCopy.serviceUrl}<input required type="url" value=${url} onInput=${e => { e.target.form.elements.key.value = ''; setUrl(e.target.value); setModels([]); setTested(false); }} /></label>
    <label class="field">${settingsCopy.apiKey}<input name="key" autocomplete="new-password" type="password" required=${id !== 'ollama'}
      onInput=${() => setModels([])} /></label>
    ${preset.list_path ? html`<button type="button" onClick=${e => operate(e.currentTarget.form, 'list')}>${settingsCopy.listModels}</button>` :
      html`<p>${settingsCopy.manualModel}</p>`}
    <label class="field">${settingsCopy.modelName}<input required list="candidate-models" value=${model} onInput=${e => setModel(e.target.value)} /></label>
    <datalist id="candidate-models">${models.map(m => html`<option value=${m.id}>${m.display_name || m.id}</option>`)}</datalist>
    <div class="form-actions"><button type="button" disabled=${!model || !url}
      onClick=${e => operate(e.currentTarget.form, 'test')}>${settingsCopy.testModel}</button>
      <button class="primary" disabled=${!tested}>${settingsCopy.saveBackend}</button></div></fieldset>
  </fieldset><${Feedback} action=${action} /></form>`;
}

function Backend({ item, data, presets, refresh }) {
  const action = useAction();
  const prefix = 'intelligence.backends.' + segment(item.name) + '.';
  const value = key => data.settings[prefix + key]?.value;
  const preset = presets.find(p => p.id === value('preset')) || presets.find(p => p.url && p.url === value('url'))
    || presets.find(p => p.id === (value('provider') === 'openai' ? 'custom' : value('provider')));
  const [models, setModels] = useState([]);
  const props = { data, refresh };
  const locked = lockReason(data.settings[prefix + 'key_file'], data.file);
  if (!data.settings[prefix + 'key_file']) return html`<p role="status">正在加载…</p>`;
  return html`<section class="settings-block"><h3>${item.name}</h3><p>${preset?.display_name || value('provider')} · ${value('model') || value('model_env')}</p>
    <button disabled=${action.busy} onClick=${() => action.run(async signal => {
      const result = await invoke('test_backend', { name: item.name }, signal);
      refresh(); return result.code + ' · ' + result.message;
    })}>${settingsCopy.testConnection}</button> <${Feedback} action=${action} />
    <details><summary>${settingsCopy.modelLimits}</summary>
      ${preset?.list_path !== null && html`<button disabled=${action.busy} onClick=${() => action.run(async signal => {
        const result = await invoke('list_backend_models', { name: item.name }, signal);
        setModels(result.models.map(m => m.id)); return result.message || settingsCopy.listUpdated;
      })}>${settingsCopy.listModels}</button>`}
      <${Field} path=${prefix + 'model'} row=${data.settings[prefix + 'model']} file=${data.file} refresh=${refresh} suggestions=${models} />
      <${Fields} ...${props} matches=${k => k.startsWith(prefix) && k !== prefix + 'model'} /></details>
    <${CredentialEditor} integration=${item} refresh=${refresh} disabled=${locked} /></section>`;
}

export function Models({ data, status, refresh }) {
  const result = useLoad(signal => invoke('model_presets', {}, signal), []);
  if (!result.value) return html`<${Notice} message=${result.error} />`;
  const backends = status.integrations.filter(item => item.kind === 'model');
  const names = backends.map(b => b.name);
  const routes = Object.keys(data.settings).filter(k => k.startsWith('intelligence.') && !k.startsWith('intelligence.backends.'));
  return html`${backends.map(item => html`<${Backend} key=${item.name} item=${item} data=${data} presets=${result.value} refresh=${refresh} />`)}
    <${NewBackend} presets=${result.value} data=${data} refresh=${refresh} />
    ${names.length > 0 && html`<h3>${settingsCopy.routing}</h3>${routes.map(k => html`<${Field} key=${k} path=${k} row=${data.settings[k]}
      title=${k.startsWith('intelligence.fallback.') ? '备用顺序 · ' + k.slice(22) : undefined} file=${data.file}
      choices=${data.settings[k].type === 'list' ? null : names} refresh=${refresh} />`)}`}`;
}
