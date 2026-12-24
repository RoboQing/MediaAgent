import { html, useRef, useState } from '../vendor/htm-preact.module.js';
import { t } from '../strings.js';
import { ReviewStatus, Rows, useReview } from '../review-ui.js';
import { call, Pager, pageSize, planPath, size, UploadForm } from './shared.js';

function Discovery({ source, video, page, move, choose }) {
  const review = useReview(signal => call('discover_subtitles', { source, video, offset: page * pageSize, limit: pageSize + 1 }, signal));
  const rows = review.data || [];
  return html`<${ReviewStatus} review=${review} />
    ${review.data && html`<${Rows} caption=${t('discoverSubs')} columns=${['sourceFile','action']}
      rows=${rows.slice(0, pageSize).map(ref => ({ key: ref.path, cells: [ref.path,
        html`<button onClick=${() => choose(ref)}>${t('chooseInput')}</button>`] }))} />`}
    <${Pager} page=${page} move=${move} more=${rows.length > pageSize} busy=${review.busy} />`;
}

function Inspected({ file, video, initialLanguage, page, move }) {
  const [selection, setSelection] = useState('');
  const [language, setLanguage] = useState(initialLanguage);
  const review = useReview(signal => call('inspect_subtitle_inputs', {
    files: [file], offset: page * pageSize, limit: pageSize + 1,
  }, signal));
  const rows = review.data || [];
  const member = selection || rows[0]?.member || '';
  function propose(event) {
    event.preventDefault();
    review.run(async signal => {
      const plan = await call('propose_subtitles', { files: [file], mappings: [{ input: 0, member, video, language }] }, signal);
      signal.throwIfAborted();
      location.hash = planPath('subtitles', plan.id);
    });
  }
  return html`<${ReviewStatus} review=${review} />
    ${review.data && (rows.length ? html`<form onSubmit=${propose}>
      <label class="field">${t('subtitleMember')}<select aria-label=${t('subtitleMember')} value=${member}
        disabled=${review.busy} onChange=${e => setSelection(e.currentTarget.value)}>
        ${rows.slice(0, pageSize).map(row => html`<option value=${row.member}>${row.member || row.file} · ${size(row.size)}</option>`)}</select></label>
      <label class="field">${t('language')}<input required value=${language} pattern="[a-z]{2,3}(-[A-Z]{2})?"
        disabled=${review.busy} onInput=${e => setLanguage(e.currentTarget.value)} /></label>
      <button class="primary" disabled=${review.busy}>${t('subtitlePreview')}</button></form>` : html`<p>${t('noItems')}</p>`)}
    <${Pager} page=${page} move=${move} more=${rows.length > pageSize} busy=${review.busy} />`;
}

function SubtitleItem({ item }) {
  const [file, setFile] = useState(null);
  const [inspected, setInspected] = useState(false);
  const [page, move] = useState(0);
  const [discoveryPage, moveDiscovery] = useState(0);
  const [source, setSource] = useState('');
  const [discovery, discover] = useState(null);
  const review = useReview(async signal => {
    const key = 'uploads.max_file_bytes';
    const [settings, sources] = await Promise.all([call('settings_show', { key }, signal), call('list_sources', {}, signal)]);
    return { limit: settings.settings[key].value, sources: sources.map(row => row.id) };
  });
  const selectionVersion = useRef(0);
  function startUpload() {
    const version = ++selectionVersion.current;
    return ref => {
      if (version === selectionVersion.current) choose(ref);
    };
  }
  function choose(ref) {
    selectionVersion.current++;
    setFile(ref);
    setInspected(false);
    move(0);
  }
  const root = source || review.data?.sources[0];
  return html`<section class="panel"><h3>${item.video}</h3><${ReviewStatus} review=${review} />
    ${review.data && html`<${UploadForm} review=${review} limit=${review.data.limit} accept=".ass,.ssa,.srt,.vtt,.zip,.7z" onUploadStart=${startUpload} />
      ${root ? html`<label class="field">${t('sourceRoot')}<select aria-label=${t('sourceRoot')} value=${root}
        onChange=${e => { setSource(e.currentTarget.value); discover(null); moveDiscovery(0); }}>
        ${review.data.sources.map(name => html`<option value=${name}>${name}</option>`)}</select></label>
        <button disabled=${review.busy} onClick=${() => { discover('matching'); moveDiscovery(0); }}>${t('discoverSubs')}</button>` : html`<p>${t('noSources')}</p>`}
      ${discovery && html`<button onClick=${() => {
        discover(discovery === 'matching' ? 'all' : 'matching');
        moveDiscovery(0);
      }}>${t(discovery === 'matching' ? 'allSubtitleInputs' : 'matchingSubtitleInputs')}</button>
        <${Discovery} key=${[root, discovery, discoveryPage].join('/')} source=${root}
        video=${discovery === 'matching' ? item.video : undefined} page=${discoveryPage}
        move=${moveDiscovery} choose=${choose} />`}`}
    ${file && html`<p><code>${file.path}</code></p><button disabled=${review.busy || inspected}
      onClick=${() => setInspected(true)}>${t('inspectSubs')}</button>
      ${inspected && html`<${Inspected} key=${JSON.stringify([file, page])} file=${file} page=${page} move=${move}
        video=${item.video} initialLanguage=${item.missing_external[0]} />`}`}
  </section>`;
}

function Inventory({ page, move }) {
  const [item, select] = useState(null);
  const review = useReview(signal => call('subtitle_inventory', { limit: pageSize + 1, offset: page * pageSize }, signal));
  const rows = review.data || [];
  return html`<section class="panel"><h2>${t('missingTracks')}</h2><${ReviewStatus} review=${review} />
    ${review.data && html`<${Rows} caption=${t('missingTracks')} columns=${['video','missingTracks','action']}
      rows=${rows.slice(0, pageSize).filter(row => row.missing_external.length).map(row => ({ key: row.video, cells: [row.video,
        row.missing_external.join(t('listSeparator')), html`<button disabled=${!row.accessible}
          onClick=${() => select(row)}>${t('attachSubtitle')}</button>`] }))} />`}
    <${Pager} page=${page} move=${move} more=${rows.length > pageSize} busy=${review.busy} />
    ${item && html`<${SubtitleItem} key=${item.video} item=${item} />`}</section>`;
}

export function Subtitles() {
  const [page, move] = useState(0);
  return html`<${Inventory} key=${page} page=${page} move=${move} />`;
}
