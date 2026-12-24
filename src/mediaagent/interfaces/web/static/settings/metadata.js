import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { settingsPages, t } from '../strings.js';
import { Rows } from '../review-ui.js';
import { settingsHref } from '../ui.js';
import { Feedback, Field, useAction } from './fields.js';

export function Metadata({ data, status }) {
  const copy = t('metadataEditor');
  const setting = data.settings['library.metadata'];
  const [sample, select] = useState('');
  const [report, show] = useState(null);
  const action = useAction();
  const current = report?.revision === data.revision && report;
  const allowed = setting.value === 'builtin' && status.permissions.scrape_metadata && status.automation.mode !== 'consult';
  function check(write) {
    action.run(async signal => {
      show(null);
      const result = write
        ? await invoke('test_builtin_scrape', { item: current.item, expected_digest: current.digest }, signal)
        : await invoke('preview_metadata', sample ? { item: sample } : {}, signal);
      show({ ...result, revision: data.revision });
    });
  }
  return html`<section class="panel">
    <${Field} path="library.metadata" row=${setting} choices=${Object.keys(copy.modes)}
      choiceLabels=${copy.modes} file=${data.file} batch=${data.batch} />
    <p>${copy.hint}</p>
    ${setting.value === 'builtin' && html`<h3>${copy.title}</h3>
      <form onSubmit=${e => { e.preventDefault(); check(false); }}>
        <label class="field">${copy.sample}<input value=${sample} disabled=${action.busy}
          placeholder=${copy.latest} onInput=${e => { select(e.target.value); show(null); action.closeReview(); }} /></label>
        <button disabled=${action.busy || data.batch.dirty}>${copy.preview}</button>
      </form>
      ${data.batch.dirty && html`<p>${copy.saveFirst}</p>`}
      ${current && html`${current.item && html`<p>${current.title} · ${current.language}<br /><code>${current.item}</code></p>`}
        ${current.files?.length > 0 && html`<${Rows} columns=${['targetPath', 'status']} caption=${copy.files}
          rows=${current.files.map(file => ({ key: file.target, cells: [file.target,
            [copy[file.status], file.reason].filter(Boolean).join(' · ')] }))} />`}
        ${current.status === 'preview' ? allowed ?
          html`<button class="primary" disabled=${action.busy || data.batch.dirty || !current.digest}
            onClick=${() => check(true)}>${copy.write}</button>` :
          html`<p>${copy.permission} <a href=${settingsHref({ page: 'automation', field: 'permissions.scrape_metadata' })}>${settingsPages.automation}</a></p>` :
          html`<p role="status">${copy[current.status]}</p>`}
        ${current.status !== 'preview' && current.missing?.length > 0 && html`<p>${copy.missing} · ${current.missing.join(t('listSeparator'))}</p>`}
        ${current.language_mismatches?.map(row => html`<p>${copy.language} · ${row.target} · ${row.found} → ${row.expected}</p>`)}`}
      <${Feedback} action=${action} />`}
  </section>`;
}
