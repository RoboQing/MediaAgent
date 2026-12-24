import { html, useEffect, useMemo, useRef, useState } from '../vendor/htm-preact.module.js';
import { browseReason, approvalMode, downloadFiles, fileReviewReasons, serviceName, placementStatus, plain, problemText, t } from '../strings.js';
import { ActionResult, ReviewStatus, Rows, WorkEntry, route, useReview, when } from '../review-ui.js';
import { ListMonitor, useListPage } from '../list-monitor.js';
import { useWorkDialog } from '../job-review.js';
import { reveal, Explanation, settingsHref, useModal } from '../ui.js';
import { call, Pager, pageSize, size } from './shared.js';

const states = ['completed','all','downloading','seeding','paused','stopped','active','inactive','stalled','errored'];

function jobLink(id, title = t('openJob')) {
  return html`<a href=${route('jobs', id)}>${title} <small>${id}</small></a>`;
}

function Page({ offset, searched, children }) {
  const target = useRef(null);
  const previous = useRef(offset);
  useEffect(() => {
    if (searched || previous.current !== offset) reveal(target.current);
    previous.current = offset;
  }, [offset]);
  return html`<div tabindex="-1" ref=${target}>${children}</div>`;
}

function ConfirmFile({ file, cancel, submit }) {
  const dialog = useModal();
  return html`<dialog class="task-detail" ref=${dialog} aria-label=${t('organizeFile')} onCancel=${cancel}>
    <h2>${t('organizeFile')}</h2><strong>${file.name}</strong>
    <p>${downloadFiles.subtitles} · ${file.selection.subtitles.join(t('listSeparator')) || downloadFiles.none}</p>
    <p>${t('policyTitle')} · ${approvalMode(file.selection.policy)}</p>
    <div class="review-actions"><button class="primary" onClick=${submit}>${t('confirmFile')}</button>
      <button onClick=${cancel}>${t('cancel')}</button></div>
  </dialog>`;
}

function byEpisode(a, b) {
  const left = a.work_row.candidate, right = b.work_row.candidate;
  return (left?.season ?? Infinity) - (right?.season ?? Infinity) ||
    (left?.episodes?.[0] ?? Infinity) - (right?.episodes?.[0] ?? Infinity);
}

function Torrent({ instance, item, changed, counted }) {
  const args = { instance, torrent_hash: item.hash };
  const requested = useRef(0);
  const [expanded, expand] = useState(null);
  const [created, setCreated] = useState(null);
  const [confirming, confirm] = useState(null);
  const group = useRef(null);
  const review = useReview(async signal => {
    const page = requested.current;
    const data = await call('inspect_download_files', { ...args, limit: pageSize, offset: page * pageSize }, signal);
    const rows = data.items.filter(file => file.work_row).sort(byEpisode).map(file => ({ ...file, id: file.index }));
    return { ...data, rows, offset: page };
  }, changed);
  const { open, dialog } = useWorkDialog(review, 'job');
  const data = useListPage('downloadFiles', review, group);
  const summary = data?.summary;
  const failed = review.readError;
  const total = summary && summary.placed + summary.remaining;
  useEffect(() => { if (total != null) counted(total); }, [total]);
  function move(page) {
    requested.current = page;
    review.run(null, 'refresh');
  }
  function create(row, at) {
    confirm(null);
    setCreated(null);
    review.run(async signal => {
      if (row) {
        const job = await call('organize_download_file', { ...args, index: row.index,
          review_version: row.selection.review_version }, signal);
        setCreated(job.id);
        return t('fileJob');
      }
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
    }, at);
  }
  function video(file) {
    const row = file.work_row;
    const show = action => event => open(row.job_id, row, action, event.currentTarget);
    const actions = html`${row.job_id && row.action !== 'organize' && html`<button class="link"
      onClick=${show('view')}>${t('viewJob')}</button>`}
      ${row.action === 'correct' && html`<button onClick=${show('correct')}>${row.action_text}</button>`}
      ${row.action === 'settings' && html`<a class="button-link" href=${settingsHref(row.explanation.settings)}>${t('goSettings')}</a>`}
      ${row.action === 'organize' && html`<button disabled=${review.busy}
        onClick=${() => { review.clearResult(); confirm(file); }}>${t('organizeFile')}</button>`}`;
    return html`<${WorkEntry} key=${file.index} row=${row} actions=${actions} />`;
  }
  function fileRow(row) {
    const reason = row.unavailable_reason;
    // Skipped files can be intentionally absent from the download directory.
    const excluded = !row.selected && reason === 'download_not_selected' && !row.job_id;
    const action = row.job_id ? jobLink(row.job_id, t('allJobs')) :
      downloadFiles.reasons[reason] || (!data.blocked_reason && problemText(reason));
    return { key: row.index, cells: [plain(row.name), size(row.size), row.root && row.root + '/' + row.path,
      excluded ? action : html`<div>${browseReason(row.reason)}<div>${t(placementStatus[row.placement])}</div>
        ${fileReviewReasons[row.skip_reason] || problemText(row.skip_reason)} ${action}</div>`] };
  }
  return html`<details ref=${group} class="download-group" open=${expanded ?? (summary?.remaining > 0 || !!failed)}
    onToggle=${e => expand(e.currentTarget.open)}>
    <summary><span class="download-name"><strong>${item.name || item.hash}</strong>
      ${item.save_path && html`<small>${item.source && item.source + ' · '}<code>${item.save_path}</code></small>`}</span>
      <span>${failed ? t('browseFailed') : summary ? downloadFiles.summary.replace(/\{(\w+)\}/g, (_, key) => summary[key]) :
        t('loading')}</span></summary>
    ${(!data || failed) && html`<${ReviewStatus} review=${review} />`}
    <${ActionResult} review=${review} at="job" />
    <${ActionResult} review=${review} at="file">${created && jobLink(created, t('allJobs'))}</${ActionResult}>
    ${data && html`<${Pager} page=${data.offset} move=${move}
      busy=${review.busy} more=${(data.offset + 1) * pageSize < data.total} />
      <${Page} offset=${data.offset}>
        ${data.rows.map(video)}
        <${Explanation} explanation=${data.blocked_explanation} />
        ${!data.job_id && html`
          <button class="primary" disabled=${review.busy || !!data.blocked_reason}
            onClick=${() => create(null, 'create')}>${t(review.busy && review.origin === 'create' ? 'creatingJob' : 'createDownloadJob')}</button>`}
        <${ActionResult} review=${review} at="create">${created && jobLink(created)}</${ActionResult}>
        <details><summary>${t('mappingCheck')}</summary>
          <p>${item.category && item.category + ' · '}${size(item.size)} · ${when(item.completed_on)}</p>
          <${Rows} caption=${t('fileReview')} columns=${['sourceFile','browseSize','mappedPath','status']}
            rows=${data.items.map(fileRow)} />
        </details>
        ${data.latest_job_id && html`<details><summary>${downloadFiles.history}</summary>
          ${jobLink(data.latest_job_id, t('latestDownloadJob'))}
          <${Rows} caption=${downloadFiles.history} columns=${['existingJob', 'status', 'policyTitle', 'time']}
            rows=${data.jobs.map(job => ({ key: job.id, href: route('jobs', job.id), cells: [jobLink(job.id), plain(job.status_text),
              approvalMode(job.policy), when(job.created)] }))} /></details>`}
      </${Page}>`}
    ${dialog}
    ${confirming && html`<${ConfirmFile} file=${confirming} cancel=${() => confirm(null)}
      submit=${() => create(confirming, 'file')} />`}
  </details>`;
}

async function list(instance, state, source, { query, path }, offset, signal) {
  const limit = query || path || source ? 100 : pageSize + 1;
  const items = [];
  // Bound each search even if a provider ignores its offset. The next page resumes at the cursor.
  for (let batch = 0; batch < 5; batch++) {
    const rows = await call('list_downloads', { instance, state, offset, limit }, signal);
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      if (source && row.source !== source) continue;
      if (path && !row.save_path?.toLocaleLowerCase().includes(path)) continue;
      if (query && !row.name.toLocaleLowerCase().includes(query)) continue;
      if (items.length === pageSize) return { items, next: offset + i };
      items.push(row);
    }
    if (rows.length < limit) return { items, next: null };
    offset += limit;
  }
  return { items, next: offset };
}

function DownloadPages({ instance, type, features, state, source, filter, changed, searched }) {
  const panel = useRef(null);
  const [offsets, setOffsets] = useState([0]);
  const [counts, setCounts] = useState({});
  const page = offsets.length - 1;
  const offset = offsets[page];
  const review = useReview(async signal => {
    const { items, next } = await list(instance, state, source, filter, offset, signal);
    return { rows: items.map(item => ({ ...item, id: item.hash })), offset, next };
  }, null, offset);
  const sorted = useMemo(() => review.data && { ...review.data,
    rows: [...review.data.rows].sort((a, b) => (counts[b.hash] || 0) - (counts[a.hash] || 0)),
  }, [review.data, counts]);
  const data = useListPage('downloads', { ...review, data: sorted }, panel);
  function move(index) {
    setCounts({});
    setOffsets(index < page ? offsets.slice(0, -1) : [...offsets, data.next]);
  }
  return html`<section ref=${panel} class="panel download-panel"><h2>${serviceName({ kind: 'qbittorrent', type })} · ${instance}</h2>
    ${features?.submit === false && html`<p>${t('serviceChoice').readonly}</p>`}
    <${Pager} page=${page} move=${move} more=${data?.offset === offset && data.next != null} busy=${review.busy} />
    <${ReviewStatus} review=${review} />
    ${data && html`<${Page} offset=${data.offset} searched=${searched}>
      ${!data.rows.length && html`<p class="empty">${t('noItems')}</p>`}
      ${data.rows.map(item =>
        html`<${Torrent} key=${item.hash} instance=${instance} item=${item} changed=${changed}
          counted=${n => setCounts(old => ({ ...old, [item.hash]: n }))} />`)}
    </${Page}>`}
  </section>`;
}

// scan returns video and subtitle paths. Only offer subtitles next to a selected video.
const subtitle = path => /\.(ass|ssa|srt|vtt|sub|idx|sup)$/i.test(path);
const folder = path => path.slice(0, path.lastIndexOf('/') + 1);
const videoFolders = paths => new Set(paths.filter(path => !subtitle(path)).map(folder));

function SourceFiles({ sources, open, review }) {
  const copy = t('sourceFiles');
  const [source, choose] = useState(sources[0]?.id);
  const [paths, setPaths] = useState(null);
  const [filter, setFilter] = useState('');
  const [page, move] = useState(0);
  const [selected, select] = useState([]);
  const [created, setCreated] = useState(null);
  const filtered = useMemo(() => {
    const query = filter.trim().toLocaleLowerCase();
    return query ? paths?.filter(path => path.toLocaleLowerCase().includes(query)) : paths;
  }, [paths, filter]);
  const folders = videoFolders(selected);
  function reset() {
    review.clearResult();
    setPaths(null);
    setFilter('');
    move(0);
    select([]);
    setCreated(null);
  }
  function scan() {
    reset();
    review.run(async signal => {
      const rows = await call('scan', { source, enqueue: false }, signal);
      setPaths(rows.map(row => row.path));
      return false;
    }, 'scan');
  }
  function toggle(path, checked) {
    const next = checked ? [...selected, path] : selected.filter(value => value !== path);
    const remaining = videoFolders(next);
    select(next.filter(value => !subtitle(value) || remaining.has(folder(value))));
  }
  function create(execution) {
    if (!selected.length) return;
    setCreated(null);
    review.run(async signal => {
      const files = selected.map(path => ({ root: source, path }));
      const job = await call('submit_goal', { goal: 'organize_and_scrape', files, approval: 'manual', execution }, signal);
      setCreated(job.id);
      select([]);
      return t('jobCreated');
    }, 'manual');
  }
  return html`<details open=${open}><summary>${copy.title}</summary>
    ${!sources.length ? html`<a href=${settingsHref({ page: 'storage' })}>${copy.addSource}</a>` : html`
      <p>${copy.help}</p>
      <div class="download-filters">
        <label class="field">${copy.source}<select aria-label=${copy.source} disabled=${review.busy} value=${source}
          onChange=${e => { reset(); choose(e.currentTarget.value); }}>
          ${sources.map(({ id }) => html`<option value=${id}>${id}</option>`)}
        </select></label>
        <button disabled=${review.busy} onClick=${scan}>${review.busy && review.origin === 'scan' ? t('loading') : copy.scan}</button>
      </div>
      <${ActionResult} review=${review} at="scan" />
      ${paths && html`
        <label class="field">${copy.filter}<input type="search" value=${filter}
          onInput=${e => { move(0); setFilter(e.currentTarget.value); }} /></label>
        <${Pager} page=${page} move=${move} more=${(page + 1) * pageSize < filtered.length} />
        <${Page} offset=${page}>
          ${!filtered.length && html`<p class="empty">${t('noItems')}</p>`}
          ${filtered.slice(page * pageSize, (page + 1) * pageSize).map(path => html`
            <label key=${path} class="check"><input type="checkbox" checked=${selected.includes(path)}
              disabled=${review.busy || (subtitle(path) && !folders.has(folder(path)))}
              onChange=${e => toggle(path, e.currentTarget.checked)} /><code>${path}</code></label>`)}
        </${Page}>
        <div class="review-actions">
          <span>${copy.count(selected.length)}</span>
          <button class="primary" disabled=${review.busy || !selected.length} onClick=${() => create('apply')}>${copy.create}</button>
          <button disabled=${review.busy || !selected.length} onClick=${() => create('dry_run')}>${approvalMode({ execution: 'dry_run' })}</button>
        </div>
        <${ActionResult} review=${review} at="manual">${created && jobLink(created)}</${ActionResult}>`}
    `}
  </details>`;
}

function Instances({ changed }) {
  const [selected, setSelected] = useState('');
  const [requestedState, setState] = useState('completed');
  const [root, setRoot] = useState('');
  const [path, setPath] = useState('');
  const [keyword, setKeyword] = useState('');
  const [filter, setFilter] = useState({ query: '', path: '', version: 0 });
  const setup = useReview(async signal => {
    const [status, sources] = await Promise.all([call('setup_status', {}, signal), call('list_sources', {}, signal)]);
    return { sources, rows: status.integrations.filter(row => row.kind === 'qbittorrent').map(row => ({ id: row.name, type: row.type, features: row.features })) };
  }, changed);
  const data = useListPage('changes', setup);
  const instance = data?.rows.some(row => row.id === selected) ? selected : '';
  const source = data?.sources.some(row => row.id === root) ? root : '';
  const instances = data?.rows.filter(row => !instance || row.id === instance);
  const available = instances?.some(row => row.type && row.type !== 'qbittorrent') ? states.slice(0, 6) : states;
  const state = available.includes(requestedState) ? requestedState : 'completed';
  return html`<section class="panel"><${ReviewStatus} review=${setup} />
    ${data && (instances.length ? html`<form class="download-filters" onSubmit=${e => {
      e.preventDefault();
      setFilter({ query: keyword.trim().toLocaleLowerCase(), path: path.trim().toLocaleLowerCase(), version: filter.version + 1 });
    }}><label class="field">${t('instance')}<select aria-label=${t('instance')} value=${instance}
      onChange=${e => setSelected(e.currentTarget.value)}>
      <option value="">${t('browseAll')}</option>
      ${data.rows.map(({ id }) => html`<option value=${id}>${id}</option>`)}</select></label>
      <label class="field">${t('downloadSource')}<select aria-label=${t('downloadSource')} value=${source}
        onChange=${e => setRoot(e.currentTarget.value)}>
        <option value="">${t('browseAll')}</option>
        ${data.sources.map(({ id }) => html`<option value=${id}>${id}</option>`)}</select></label>
      <label class="field">${t('status')}<select aria-label=${t('status')} value=${state}
        onChange=${e => setState(e.currentTarget.value)}>
        ${available.map(value => html`<option value=${value}>${t(value === 'all' ? 'browseAll' : value)}</option>`)}</select></label>
      <label class="field">${t('savePath')}<input value=${path} maxLength="2048"
        onInput=${e => setPath(e.currentTarget.value)} /></label>
      <label class="field">${t('keyword')}<input value=${keyword} maxLength="300"
        onInput=${e => setKeyword(e.currentTarget.value)} /></label><button>${t('search')}</button></form>`
      : html`<p>${t('noInstances')}</p>`)}
    ${data && html`<${SourceFiles} key=${data.sources.map(row => row.id).join('/')}
      sources=${data.sources} open=${!instances.length} review=${setup} />`}
  </section>
  ${instances?.map(({ id, type, features }, i) => html`<${DownloadPages} type=${type} features=${features} key=${[id, type, state, source, filter.version].join('/')} instance=${id}
    state=${state} source=${source} filter=${filter} searched=${!i && filter.version} changed=${changed} />`)}`;
}

export function Downloads({ changed }) {
  return html`<${ListMonitor} onVersionChange=${changed}><${Instances} changed=${changed} /></${ListMonitor}>`;
}
