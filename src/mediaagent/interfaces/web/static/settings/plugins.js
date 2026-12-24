import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { settingsCopy, t } from '../strings.js';
import { settingsHref } from '../ui.js';
import { Feedback, useAction, useLoad } from './fields.js';

const maxBytes = 16 * 1024;

function PluginInfo({ plugin, manifest }) {
  const copy = t('plugins');
  const { api, id, name, version, kind, contributes, digest } = plugin;
  const ignore = t('ignore');
  return html`<strong>${name}</strong> · ${version} · ${copy[kind]}
    <small><code>${id}</code>${!manifest && html` · ${plugin.bundled ? copy.bundled : copy.custom}
      · ${plugin.enabled ? copy.enabled : copy.disabled}`}</small>
    ${kind === 'catalog' ? html`
      <p>${copy.catalogHelp} <a href=${settingsHref({ page: 'downloader', field: 'resource_source.url' })}>${copy.configure}</a></p>
      <code>${contributes.search.path} · ${contributes.item.path}</code>` : html`
      <p>${copy.ignoreHelp}</p>
      <ul class="ignore-results">${contributes.rules.map(rule => html`
        <li>${ignore[rule.kind]} · <code>${rule.value}</code></li>`)}</ul>`}
    <details><summary>${copy.manifest}</summary>
      <pre>${JSON.stringify(manifest || { api, id, name, version, kind, contributes }, null, 2)}</pre>
      <code>${digest}</code></details>`;
}

export function Plugins({ data, version }) {
  const copy = t('plugins');
  const list = useLoad(signal => invoke('list_plugins', {}, signal), [data.revision, version]);
  const [draft, edit] = useState('');
  const [preview, show] = useState(null);
  const [removing, remove] = useState(null);
  const action = useAction();
  const plugins = list.value?.plugins || [];
  const catalog = plugins.find(plugin => plugin.kind === 'catalog' && plugin.enabled);
  const stale = list.value && list.value.revision !== data.revision;
  const current = preview?.revision === data.revision && preview;
  const locked = key => data.settings['plugins.' + key]?.locked;
  const switchLocked = plugin => locked(plugin.kind === 'catalog' ? 'catalog' : 'filters');
  const changeLocked = plugin => locked('installed') || plugin?.enabled && switchLocked(plugin);

  function input(text) {
    edit(text);
    show(null);
    action.closeReview();
  }
  function loadFile(event) {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = '';
    show(null);
    action.run(async signal => {
      if (file.size > maxBytes) throw { message: copy.tooLarge };
      const text = await file.text();
      signal.throwIfAborted();
      edit(text);
    });
  }
  function inspect(event) {
    event.preventDefault();
    show(null);
    action.run(async signal => {
      if (new TextEncoder().encode(draft).length > maxBytes) throw { message: copy.tooLarge };
      let manifest;
      try { manifest = JSON.parse(draft); } catch { throw { message: copy.invalid }; }
      if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) throw { message: copy.invalid };
      const result = await invoke('preview_plugin', { manifest }, signal);
      if (result.revision !== data.revision) {
        data.refresh();
        throw { message: settingsCopy.reviewChanged };
      }
      show({ ...result, manifest });
    });
  }
  function change(plugin, operation, review) {
    action.run(async signal => {
      await data.save(expected_revision => invoke('change_plugin', {
        plugin_id: plugin.id, action: operation, expected_revision,
        ...(review && { manifest: review.manifest, expected_digest: review.digest }),
      }, signal), { reviewedRevision: (review || list.value).revision, signal });
      remove(null);
      show(null);
      if (review) edit('');
      return review ? copy.installed(plugin.name) : settingsCopy.saved;
    });
  }

  return html`<section class="panel" aria-label=${copy.title}>
    <h3 data-key="plugins" tabindex="-1">${copy.title}</h3><p>${copy.hint}</p>
    ${['installed', 'catalog', 'filters'].some(locked) && html`<p class="lock-note">${settingsCopy.adminLocked}</p>`}
    ${list.loading && html`<p role="status">${t('loading')}</p>`}
    ${(list.error || stale) && !list.loading && html`<p role="alert">${list.error || settingsCopy.reviewChanged}
      <button onClick=${data.refresh}>${settingsCopy.reloadSettings}</button></p>`}
    <fieldset disabled=${action.busy || !list.value || list.loading || data.loading || stale || !data.file.writable}>
      ${plugins.map(plugin => html`<article key=${plugin.id} class="setting" aria-label=${plugin.name}>
        <${PluginInfo} plugin=${plugin} />
        <div class="form-actions">
          ${removing === plugin ? html`<button onClick=${() => remove(null)}>${t('cancel')}</button>
            <button disabled=${changeLocked(plugin)} onClick=${() => change(plugin, 'remove')}>${settingsCopy.confirmRemove}</button>` : html`
            <button disabled=${switchLocked(plugin)} onClick=${() => change(plugin, plugin.enabled ? 'disable' : 'enable')}>
              ${plugin.enabled ? copy.disable : plugin.kind === 'catalog' && catalog ? copy.replace(catalog.name) : copy.enable}</button>
            ${!plugin.bundled && html`<button disabled=${changeLocked(plugin)} onClick=${() => remove(plugin)}>${copy.remove}</button>`}`}
        </div></article>`)}
      <details class="setting"><summary>${copy.add}</summary>
        <form onSubmit=${inspect} data-dirty=${Boolean(draft)}>
          <label class="field">${copy.file}<input type="file" accept=".json,application/json" onChange=${loadFile} /></label>
          <label class="field">${copy.input}<textarea rows="5" spellcheck="false" value=${draft} onInput=${e => input(e.target.value)} /></label>
          <div class="form-actions">
            <button disabled=${!draft.trim()}>${copy.preview}</button>
            ${draft && html`<button type="button" onClick=${() => input('')}>${t('cancel')}</button>`}
          </div>
        </form>
        ${current && html`<article aria-label=${copy.preview} class="setting">
          <${PluginInfo} plugin=${current.plugin} manifest=${current.manifest} />
          ${current.action === 'unchanged' ? html`<p role="status">${copy.unchanged}</p>` :
            html`<button class="primary" disabled=${changeLocked(plugins.find(p => p.id === current.plugin.id))}
              onClick=${() => change(current.plugin, current.action, current)}>${copy[current.action]}</button>`}
        </article>`}
      </details>
    </fieldset>
    <${Feedback} action=${action} />
  </section>`;
}
