import { useDraftBase } from './draft-base.js';
import { locale, t, settingsCopy } from '../strings.js';
import { html, useRef } from '../vendor/htm-preact.module.js';
import { useContribution } from './page-draft.js';
import { request } from '../api.js';
import { label } from '../strings.js';
import { Feedback, segment, servicePrefix, useAction, useFormDraft } from './fields.js';

export const privateFields = { model: ['key'], qbittorrent: ['username', 'password'], tmdb: ['token'],
  tmm: ['key'], plex: ['token'], resource_source: ['token'] };

export function credentialTargetKeys(kind, name) {
  const prefix = kind === 'model' ? 'intelligence.backends.' + segment(name) : servicePrefix(kind, name);
  const destination = kind === 'model' ? ['url', 'url_env', 'type', 'provider', 'preset'] : ['url', 'url_env'];
  if (kind === 'qbittorrent' || kind === 'plex') destination.push('type');
  const references = privateFields[kind].flatMap(field => [field + '_env', field + '_file']);
  return [...destination, ...references].map(field => prefix + '.' + field);
}

export function SecretInputs({ fields, required = true }) {
  return fields.map(field => html`<label class="field" key=${field}>${label('credentialField', field)}
    <input type="password" name=${field} autocomplete="new-password" required=${required} /></label>`);
}

export function CredentialEditor({ integration, disabled, save, batch }) {
  const action = useAction();
  const draft = useFormDraft();
  const element = useRef(null);
  function values(form) {
    return Object.fromEntries([...new FormData(form)].filter(([, value]) => value !== ''));
  }
  function clear() { element.current.reset(); draft.saved(); }
  const base = useDraftBase(draft.props['data-dirty'], clear);
  const check = () => base.guard({}, { bound: credentialTargetKeys(integration.kind, integration.name) });
  useContribution(batch, draft.props['data-dirty'], (_changes, credentials) => {
    const edited = values(element.current);
    credentials.push({ kind: integration.kind, name: integration.name, values: edited });
    return check();
  }, clear, false, element);
  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    await action.run(async signal => {
      const edited = values(form);
      if (!Object.keys(edited).length) throw { message: settingsCopy.enterCredentials };
      const path = '/api/credentials/' + encodeURIComponent(integration.kind) + '/' + encodeURIComponent(integration.name);
      await save(expected_revision => request(path, { ...edited, expected_revision }, signal), { check: check(), signal });
      form.reset(); draft.saved();
      return settingsCopy.credentialsSaved;
    });
  }
  const states = { set: t('alreadySet'), from_env: settingsCopy.installedCredential, missing: settingsCopy.unset, not_required: t('noCredentials') };
  return html`<dl class="facts">${Object.entries(integration.credentials).map(([field, row]) => html`<div key=${field}>
    <dt>${label('credentialField', field)}</dt><dd>${states[row.status]}
    ${row.updated && ' · ' + new Date(row.updated * 1000).toLocaleString(locale)}</dd></div>`)}</dl>
    <details><summary>${integration.kind === 'model' ? settingsCopy.replaceKey : settingsCopy.replace}</summary><form ref=${element} ...${draft.props}
      onInput=${e => Object.keys(values(e.currentTarget)).length ? draft.props.onInput() : draft.saved()}
      onChange=${e => Object.keys(values(e.currentTarget)).length ? draft.props.onChange() : draft.saved()}
      onSubmit=${batch ? e => { e.preventDefault(); if (batch.dirty) batch.submit(null); } : submit}><fieldset disabled=${Boolean(disabled || action.busy)}>
      <legend>${t('enterNewCredentials')}</legend>
      ${integration.settings.key_env && html`<p>${settingsCopy.replaceInstalledKey}</p>`}
      <${SecretInputs} fields=${privateFields[integration.kind]} required=${false} />
      ${!batch && html`<button type="submit">${settingsCopy.verifiedSave}</button>`}</fieldset>${disabled && html`<p>🔒 ${disabled}</p>`}
      <${Feedback} action=${action} /></form></details>`;
}
