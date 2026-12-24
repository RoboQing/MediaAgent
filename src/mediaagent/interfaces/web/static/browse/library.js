import { html, useState } from '../vendor/htm-preact.module.js';
import { browseReason, t } from '../strings.js';
import { invoke } from '../api.js';
import { settingsHref } from '../ui.js';
import { ReviewStatus, RollbackAction, Rows, useReview } from '../review-ui.js';
import { call, Pager, pageSize, planPath } from './shared.js';

function LinkCheck({ page, move }) {
  const review = useReview(signal => call('check_links', { limit: pageSize + 1, offset: page * pageSize }, signal));
  const rows = review.data || [];
  return html`<h3>${t('linkResults')}</h3><${ReviewStatus} review=${review} />
    ${review.data && html`<${Rows} columns=${['targetPath','status']} caption=${t('linkResults')}
      rows=${rows.slice(0, pageSize).map(row => ({ key: row.target, cells: [row.target, browseReason(row.status)] }))} />`}
    <${Pager} page=${page} move=${move} busy=${review.busy} more=${rows.length > pageSize} />`;
}

function SearchResults({ query, page, move }) {
  const [target, choose] = useState('');
  const [to, setTo] = useState('symlink');
  const review = useReview(signal => call('library_search', { query, limit: pageSize + 1, offset: page * pageSize }, signal));
  const rows = review.data || [];
  function propose() {
    review.run(async signal => {
      const plan = await call('migrate_links', { targets: [target], to }, signal);
      if (!plan.id) return plan.skipped?.length ? browseReason(plan.skipped[0].reason) : t('emptyConversion');
      signal.throwIfAborted();
      location.hash = planPath('library', plan.id);
    });
  }
  return html`<${ReviewStatus} review=${review} />
    ${review.data && html`<${Rows} columns=${['targetPath','status','action']} caption=${t('searchResults')}
      rows=${rows.slice(0, pageSize).map(row => ({ key: row.target, cells: [row.target, browseReason(row.accessible ? 'reachable' : 'inaccessible'),
        html`<button disabled=${review.busy || !row.accessible} aria-pressed=${target === row.target}
          onClick=${() => choose(row.target)}>${t('select')}</button>`] }))} />`}
    <${Pager} page=${page} move=${move} busy=${review.busy} more=${rows.length > pageSize} />
    ${target && html`<h3>${t('createConversion')}</h3><p><code>${target}</code></p>
      <label class="field">${t('conversionTo')}<select aria-label=${t('conversionTo')} value=${to}
        disabled=${review.busy} onChange=${e => setTo(e.currentTarget.value)}>
        ${['symlink','hardlink'].map(value => html`<option value=${value}>${t(value)}</option>`)}</select></label>
      <button disabled=${review.busy} onClick=${propose}>${t('createConversion')}</button>`}`;
}

function RenameFiles({ changed }) {
  const copy = t('renameFiles');
  const blank = { source: '', target: '' };
  const [files, edit] = useState([blank]);
  const [preview, show] = useState(null);
  const [plan, saved] = useState(null);
  const review = useReview(signal => invoke('setup_status', {}, signal), changed);
  const allowed = review.data?.permissions.organize_in_place && review.data.automation.mode !== 'consult';
  function update(next) {
    edit(next);
    show(null);
    saved(null);
    review.clearResult();
  }
  function change(index, name, value) {
    update(files.map((file, i) => i === index ? { ...file, [name]: value } : file));
  }
  function check(apply) {
    review.run(async signal => {
      show(null);
      if (apply) {
        saved(await invoke('apply_renames', { files, expected_digest: preview.digest }, signal));
        return copy.complete;
      }
      show(await invoke('preview_renames', { files }, signal));
      return false;
    });
  }
  return html`<p>${copy.hint}</p>
    ${!plan && html`<form onSubmit=${e => { e.preventDefault(); check(false); }}>
      <fieldset disabled=${review.busy}>
        ${files.map((file, i) => html`<div class="form-actions">
          <label class="field">${copy.source}<input required value=${file.source}
            onInput=${e => change(i, 'source', e.target.value)} /></label>
          <label class="field">${copy.target}<input required value=${file.target}
            onInput=${e => change(i, 'target', e.target.value)} /></label>
          ${files.length > 1 && html`<button type="button" onClick=${() => update(files.filter((_, n) => n !== i))}>${copy.remove}</button>`}
        </div>`)}
        <button type="button" disabled=${files.length >= 100} onClick=${() => update([...files, blank])}>${copy.add}</button>
        <button>${copy.preview}</button>
      </fieldset>
    </form>`}
    ${(preview || plan) && html`<${Rows} caption=${copy.preview} columns=${['sourceFile', 'targetPath']}
      rows=${(preview || plan).items.map(item => ({ key: item.source, cells: [item.source, item.target] }))} />`}
    ${preview?.digest && (allowed ?
      html`<button class="danger" disabled=${review.busy} onClick=${() => check(true)}>${copy.confirm}</button>` :
      html`<a href=${settingsHref({ page: 'automation', field: 'permissions.organize_in_place' })}>${t('placementOptions').permission}</a>`)}
    <${ReviewStatus} review=${review} />
    ${plan && html`<div class="form-actions">
      <${RollbackAction} planId=${plan.id} review=${review} run=${action => review.run(async signal => {
        const message = await action(signal);
        update([blank]);
        return message;
      })} />
      <button disabled=${review.busy} onClick=${() => update([blank])}>${copy.reset}</button>
    </div>`}`;
}

export function Library() {
  const [text, setText] = useState('');
  const [renaming, open] = useState(false);
  const [version, refresh] = useState(0);
  const [query, search] = useState('');
  const [page, move] = useState(0);
  const [checkVersion, check] = useState(0);
  const [linkPage, moveLinks] = useState(0);
  return html`<section class="panel"><h2>${t('library')}</h2>
    <form onSubmit=${e => { e.preventDefault(); search(text.trim()); move(0); }}>
      <label class="field">${t('searchLibrary')}<input value=${text} maxLength="300" onInput=${e => setText(e.currentTarget.value)} /></label>
      <div class="review-actions"><button>${t('search')}</button><button type="button" onClick=${() => { moveLinks(0); check(version => version + 1); }}>${t('linkCheck')}</button></div>
    </form>
    <${SearchResults} key=${JSON.stringify([query,page,version])} query=${query} page=${page} move=${move} />
    ${checkVersion > 0 && html`<${LinkCheck} key=${checkVersion + '/' + linkPage} page=${linkPage} move=${moveLinks} />`}</section>
    <details class="panel" onToggle=${() => open(true)}><summary>${t('renameFiles').title}</summary>
      ${renaming && html`<${RenameFiles} changed=${() => { refresh(old => old + 1); check(0); }} />`}
    </details>`;
}
