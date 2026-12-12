import { html, useEffect, useState } from '../vendor/htm-preact.module.js';
import { browseReason, approvalMode, label, plain, t } from '../strings.js';
import { ActionResult, ReviewStatus, Rows, route, useReview, when } from '../review-ui.js';
import { reveal, Explanation } from '../ui.js';
import { call, Pager, pageSize, size } from './shared.js';

const states = ['completed','all','downloading','seeding','paused','stopped','active','inactive','stalled','errored'];

function jobLink(id, title = t('openJob')) {
  return html`<a href=${route('jobs', id)}>${title} <small>${id}</small></a>`;
}

function Files({ instance, item, linked, loaded, changed }) {
  const args = { instance, torrent_hash: item.hash };
  const [page, move] = useState(0);
  const [direction, setDirection] = useState('');
  const [created, setCreated] = useState(null);
  const review = useReview(async signal => {
    const data = await call('inspect_download_files', { ...args, limit: pageSize, offset: page * pageSize }, signal);
    return { ...data, page };
  }, changed, page);
  const data = review.data;
  useEffect(() => { if (!review.busy) loaded(); }, [review.busy]);
  function create() {
    review.run(async signal => {
      try {
        const job = await call('notify_download', args, signal);
        setCreated(job.id);
        return t('jobCreated');
      } catch (error) {
        // Recheck mapping if the source changed. Preserve the creation error if
        // the downloader is also unavailable for the follow-up inspection.
        if (!signal.aborted) await review.reload().catch(() => {});
        throw error;
      }
    }, 'create');
  }
  const showLinked = linked && data?.latest_job_id && !direction;
  return html`<section class="panel"><h2>${item.name}</h2>
    <${ReviewStatus} review=${review} focus />
    ${data && html`<h3>${t('mappingCheck')}</h3>
      <${Pager} page=${page} move=${next => { review.clearResult(); setDirection(next > page ? 'older' : 'newer'); move(next); }}
        pending=${review.busy && direction} busy=${review.busy} more=${(page + 1) * pageSize < data.total} />
      <div tabindex="-1" key=${data.page} ref=${!showLinked && data.page === page && !review.busy && !review.origin ? reveal : null}>
        <${Rows} caption=${t('fileReview')} columns=${['sourceFile','browseSize','mappedPath','status']}
          rows=${data.items.map((row, index) => ({ key: index, cells: [plain(row.name), size(row.size),
            row.root && row.root + '/' + row.path, browseReason(row.reason)] }))} /></div>
      ${!data.job_id && html`<${Explanation} explanation=${data.blocked_explanation} />
        <button class="primary" disabled=${review.busy || !!data.blocked_reason || !!created}
          onClick=${create}>${t(review.busy && review.origin === 'create' ? 'creatingJob' : 'createDownloadJob')}</button>`}
      <${ActionResult} review=${review} at="create">${created && jobLink(created)}</${ActionResult}>
      ${data.latest_job_id && html`<div tabindex="-1" ref=${showLinked && !review.busy && !review.origin ? reveal : null}><h3>关联的整理任务</h3>
        ${jobLink(data.latest_job_id, '查看最新整理任务')}
        <${Rows} caption="关联的整理任务" columns=${['existingJob', 'status', 'policyTitle', 'time']}
          rows=${data.jobs.map(job => ({ key: job.id, href: route('jobs', job.id), cells: [jobLink(job.id), plain(job.status_text),
            approvalMode(job.policy), when(job.created)] }))} /></div>`}`}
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

function DownloadList({ instance, state, query, offset, page, move, changed, source, loaded }) {
  const [selection, select] = useState(null);
  const [loading, setLoading] = useState(false);
  const review = useReview(signal => list(instance, state, query, offset, signal));
  useEffect(() => { if (!review.busy) loaded(); }, [review.busy]);
  function inspect(row, linked) {
    select({ row, linked, version: (selection?.version || 0) + 1 });
    setLoading(true);
  }
  function button(row, linked, text) {
    const active = row.hash === selection?.row.hash && linked === selection.linked;
    return html`<button aria-expanded=${active} disabled=${active && loading}
      onClick=${() => inspect(row, linked)}>${active && loading ? t('loading') : text}</button>`;
  }
  return html`<div><${Pager} page=${page} move=${index => move(index, review.data.next)} pending=${review.busy && source}
      more=${review.data?.next != null} busy=${review.busy} />
    <${ReviewStatus} review=${review} focus=${!!source} />
    ${review.data && html`<div tabindex="-1" ref=${source && !review.busy ? reveal : null}><${Rows} caption=${t('downloads')}
      columns=${['browseName','category','browseSize','completedOn','existingJob']}
      rows=${review.data.items.map(row => ({ key: row.hash, cells: [button(row, false, row.name || row.hash), row.category || null,
        size(row.size), when(row.completed_on), row.job_id && button(row, true, '查看关联任务')],
        detail: selection?.row.hash === row.hash && html`<${Files} key=${selection.version} instance=${instance} item=${row}
          linked=${selection.linked} loaded=${() => setLoading(false)} changed=${changed} />` }))} /></div>`}</div>`;
}

function DownloadPages({ instance, state, query, changed, source, loaded }) {
  const [offsets, setOffsets] = useState([0]);
  const [direction, setDirection] = useState('');
  const page = offsets.length - 1;
  function move(index, next) {
    setDirection(index < page ? 'newer' : 'older');
    setOffsets(index < page ? offsets.slice(0, -1) : [...offsets, next]);
  }
  return html`<${DownloadList} key=${page} instance=${instance} state=${state} query=${query}
    offset=${offsets[page]} page=${page} move=${move} changed=${changed} source=${direction || source} loaded=${loaded} />`;
}

export function Downloads({ changed }) {
  const [selected, setSelected] = useState('');
  const [state, setState] = useState('completed');
  const [keyword, setKeyword] = useState('');
  const [filter, setFilter] = useState({ query: '', source: '', version: 0 });
  const [loadingFilter, setLoadingFilter] = useState('');
  function filterBy(source, query = filter.query) {
    setFilter({ query, source, version: filter.version + 1 });
    setLoadingFilter(source);
  }
  const setup = useReview(async signal => {
    const status = await call('setup_status', {}, signal);
    return status.integrations.filter(row => row.kind === 'qbittorrent').map(row => row.name);
  });
  const instance = selected || setup.data?.[0];
  return html`<section class="panel"><h2>${t('downloads')}</h2><${ReviewStatus} review=${setup} />
    ${setup.data && (instance ? html`<form onSubmit=${e => {
      e.preventDefault(); filterBy('search', keyword.trim().toLocaleLowerCase());
    }}><label class="field">${t('instance')}<select aria-label=${t('instance')} value=${instance} disabled=${loadingFilter === 'instance'}
      onChange=${e => { setSelected(e.currentTarget.value); filterBy('instance'); }}>
      ${setup.data.map(name => html`<option value=${name}>${loadingFilter === 'instance' && name === instance ? t('loading') : name}</option>`)}</select></label>
      <label class="field">${t('status')}<select aria-label=${t('status')} value=${state} disabled=${loadingFilter === 'state'}
        onChange=${e => { setState(e.currentTarget.value); filterBy('state'); }}>
        ${states.map(value => html`<option value=${value}> ${t(loadingFilter === 'state' && state === value ? 'loading' : value === 'all' ? 'browseAll' : value)}</option>`)}</select></label>
      <label class="field">${t('keyword')}<input value=${keyword} maxLength="300"
        onInput=${e => setKeyword(e.currentTarget.value)} /></label><button disabled=${loadingFilter === 'search'}>${t(loadingFilter === 'search' ? 'searching' : 'search')}</button></form>
      <${DownloadPages} key=${filter.version} instance=${instance}
        state=${state} query=${filter.query} source=${filter.source} loaded=${() => setLoadingFilter('')} changed=${changed} />`
      : html`<p>${t('noInstances')}</p>`)}
  </section>`;
}
