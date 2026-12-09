import { html, useState } from '../vendor/htm-preact.module.js';
import { browseReason, t } from '../strings.js';
import { ReviewStatus, Rows, useReview } from '../review-ui.js';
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

export function Library() {
  const [text, setText] = useState('');
  const [query, search] = useState('');
  const [page, move] = useState(0);
  const [checkVersion, check] = useState(0);
  const [linkPage, moveLinks] = useState(0);
  return html`<section class="panel"><h2>${t('library')}</h2>
    <form onSubmit=${e => { e.preventDefault(); search(text.trim()); move(0); }}>
      <label class="field">${t('searchLibrary')}<input value=${text} maxLength="300" onInput=${e => setText(e.currentTarget.value)} /></label>
      <div class="review-actions"><button>${t('search')}</button><button type="button" onClick=${() => { moveLinks(0); check(version => version + 1); }}>${t('linkCheck')}</button></div>
    </form>
    <${SearchResults} key=${JSON.stringify([query,page])} query=${query} page=${page} move=${move} />
    ${checkVersion > 0 && html`<${LinkCheck} key=${checkVersion + '/' + linkPage} page=${linkPage} move=${moveLinks} />`}</section>`;
}
