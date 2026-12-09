import { html, useState } from '../vendor/htm-preact.module.js';
import { browseReason, plain, t } from '../strings.js';
import { ReviewStatus, Rows, route, useReview, when } from '../review-ui.js';
import { call, Pager, pageSize, size } from './shared.js';

const states = ['completed','all','downloading','seeding','paused','stopped','active','inactive','stalled','errored'];

function jobLink(id) {
  return html`<a href=${route('jobs', id)}>${t('openJob')} <small>${id}</small></a>`;
}

function Files({ instance, item, page, move, changed }) {
  const args = { instance, torrent_hash: item.hash };
  const review = useReview(signal => call('inspect_download_files', {
    ...args, limit: pageSize, offset: page * pageSize,
  }, signal), changed);
  function create() {
    review.run(async signal => {
      try {
        const job = await call('notify_download', args, signal);
        signal.throwIfAborted();
        location.hash = route('jobs', job.id);
      } catch (error) {
        if (!signal.aborted) await review.reload();
        throw error;
      }
    });
  }
  return html`<section class="panel"><h2>${item.name}</h2><h3>${t('mappingCheck')}</h3>
    <${ReviewStatus} review=${review} />
    ${review.data && html`<${Rows} caption=${t('fileReview')} columns=${['sourceFile','browseSize','mappedPath','status']}
      rows=${review.data.items.map((row, index) => ({ key: index, cells: [plain(row.name), size(row.size),
        row.root && row.root + '/' + row.path, browseReason(row.reason)] }))} />
      <${Pager} page=${page} move=${move} busy=${review.busy} more=${(page + 1) * pageSize < review.data.total} />
      ${review.data.job_id ? jobLink(review.data.job_id) : html`${review.data.blocked_reason && html`<p>${browseReason(review.data.blocked_reason)}</p>`}
        <button class="primary" disabled=${review.busy || !!review.data.blocked_reason}
        onClick=${create}>${t('createDownloadJob')}</button>`}`}
  </section>`;
}

async function list(instance, state, query, offset, signal) {
  const limit = query ? 100 : pageSize + 1;
  const items = [];
  // Bound each search even if a provider ignores its offset. The next page resumes at the cursor.
  for (let batch = 0; batch < 5; batch++) {
    const rows = await call('list_downloads', { instance, state, offset, limit }, signal);
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      if (query && !row.name.toLocaleLowerCase().includes(query)) continue;
      if (items.length === pageSize) return { items, next: offset + i };
      items.push(row);
    }
    if (rows.length < limit) return { items, next: null };
    offset += limit;
  }
  return { items, next: offset };
}

function DownloadList({ instance, state, query, offset, page, move, changed }) {
  const [item, select] = useState(null);
  const [filePage, setFilePage] = useState(0);
  const review = useReview(signal => list(instance, state, query, offset, signal));
  return html`<${ReviewStatus} review=${review} />
    ${review.data && html`<${Rows} caption=${t('downloads')} columns=${['browseName','category','browseSize','completedOn','existingJob']}
      rows=${review.data.items.map(row => ({ key: row.hash, cells: [html`<button aria-pressed=${row.hash === item?.hash}
        onClick=${() => { select(row); setFilePage(0); }}>${row.name || row.hash}</button>`, row.category || null,
        size(row.size), when(row.completed_on), row.job_id && jobLink(row.job_id)] }))} />
      <${Pager} page=${page} move=${index => move(index, review.data.next)} more=${review.data.next != null} busy=${review.busy} />`}
    ${item && html`<${Files} key=${item.hash + '/' + filePage} instance=${instance} item=${item} page=${filePage}
      move=${setFilePage} changed=${changed} />`}`;
}

function DownloadPages({ instance, state, query, changed }) {
  const [offsets, setOffsets] = useState([0]);
  const page = offsets.length - 1;
  function move(index, next) {
    setOffsets(index < page ? offsets.slice(0, -1) : [...offsets, next]);
  }
  return html`<${DownloadList} key=${page} instance=${instance} state=${state} query=${query}
    offset=${offsets[page]} page=${page} move=${move} changed=${changed} />`;
}

export function Downloads({ changed }) {
  const [selected, setSelected] = useState('');
  const [state, setState] = useState('completed');
  const [keyword, setKeyword] = useState('');
  const [query, setQuery] = useState('');
  const setup = useReview(async signal => {
    const status = await call('setup_status', {}, signal);
    return status.integrations.filter(row => row.kind === 'qbittorrent').map(row => row.name);
  });
  const instance = selected || setup.data?.[0];
  return html`<section class="panel"><h2>${t('downloads')}</h2><${ReviewStatus} review=${setup} />
    ${setup.data && (instance ? html`<form onSubmit=${e => {
      e.preventDefault(); setQuery(keyword.trim().toLocaleLowerCase());
    }}><label class="field">${t('instance')}<select aria-label=${t('instance')} value=${instance}
      onChange=${e => { setSelected(e.currentTarget.value); }}>
      ${setup.data.map(name => html`<option value=${name}>${name}</option>`)}</select></label>
      <label class="field">${t('status')}<select aria-label=${t('status')} value=${state}
        onChange=${e => { setState(e.currentTarget.value); }}>
        ${states.map(value => html`<option value=${value}>${t(value === 'all' ? 'browseAll' : value)}</option>`)}</select></label>
      <label class="field">${t('keyword')}<input value=${keyword} maxLength="300"
        onInput=${e => setKeyword(e.currentTarget.value)} /></label><button>${t('search')}</button></form>
      <${DownloadPages} key=${JSON.stringify([instance,state,query])} instance=${instance}
        state=${state} query=${query} changed=${changed} />`
      : html`<p>${t('noInstances')}</p>`)}
  </section>`;
}
