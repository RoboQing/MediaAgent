import { settingsCopy } from '../strings.js';
import { html } from '../vendor/htm-preact.module.js';
import { request } from '../api.js';
import { label } from '../strings.js';
import { Feedback, useAction, useFormDraft } from './fields.js';

export const privateFields = { model: ['key'], qbittorrent: ['username', 'password'], tmdb: ['token'],
  tmm: ['key'], plex: ['token'], resource_source: ['token'] };

export function SecretInputs({ fields, required = true }) {
  return fields.map(field => html`<label class="field" key=${field}>${label('credentialField', field)}
    <input type="password" name=${field} autocomplete="new-password" required=${required} /></label>`);
}

export function CredentialEditor({ integration, disabled, refresh }) {
  const action = useAction();
  const draft = useFormDraft();
  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    await action.run(async signal => {
      const values = Object.fromEntries([...new FormData(form)].filter(([, v]) => v !== ''));
      if (!Object.keys(values).length) throw { message: '请填写需要更换的凭据。' };
      await request('/api/credentials/' + encodeURIComponent(integration.kind) + '/' + encodeURIComponent(integration.name), values, signal);
      form.reset(); draft.saved();
      refresh();
      return settingsCopy.credentialsSaved;
    });
  }
  const states = { set: '已设置', from_env: '来自环境变量', missing: settingsCopy.unset, not_required: '无需凭据' };
  return html`<dl class="facts">${Object.entries(integration.credentials).map(([field, row]) => html`<div key=${field}>
    <dt>${label('credentialField', field)}</dt><dd>${states[row.status]}
    ${row.updated && ' · ' + new Date(row.updated * 1000).toLocaleString('zh-CN')}</dd></div>`)}</dl>
    <details><summary>${settingsCopy.replace}</summary><form ...${draft.props} onSubmit=${submit}><fieldset disabled=${Boolean(disabled || action.busy)}>
      <legend>填写需要更换的凭据</legend><${SecretInputs} fields=${privateFields[integration.kind]} required=${false} />
      <button>${settingsCopy.verifiedSave}</button></fieldset>${disabled && html`<p>🔒 ${disabled}</p>`}
      <${Feedback} action=${action} /></form></details>`;
}
