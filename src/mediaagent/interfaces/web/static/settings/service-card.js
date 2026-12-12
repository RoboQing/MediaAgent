import { equalValue, useDraftBase } from './draft-base.js';
import { html, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke, request } from '../api.js';
import { fieldLabels, label, libraryCopy, settingsCopy, serviceInfo, t, credentialHelp, plexReasons } from '../strings.js';
import { Notice } from '../ui.js';
import { Feedback, RedirectPrompt, parseField, sameFieldInput, servicePrefix, sourceNames, useAction, useFormDraft, useLoad } from './fields.js';
import { FolderChoice } from './folder-browser.js';
import { MappingTable, PlexPathReview } from './services.js';
import { useConnectionDraft, useContribution } from './page-draft.js';
import { credentialTargetKeys, privateFields } from './secrets.js';

const examples = { qbittorrent: 'http://qbittorrent:8080', plex: 'http://plex:32400',
  tmm: 'http://tmm:7878', tmdb: 'https://api.themoviedb.org/3' };

export function DownloadFolder({ data, instance, remote, local, caption, revision = data.revision }) {
  const action = useAction();
  const [chosen, choose] = useState(null);
  const selected = local || chosen;
  const base = useDraftBase(Boolean(chosen), () => choose(null));
  useContribution(null, Boolean(chosen), null, () => choose(null), false, null, instance && servicePrefix('qbittorrent', instance));
  function adopt(path) {
    action.run(async signal => {
      await data.save(expected_revision => invoke('adopt_download_folder', { path, instance, remote, expected_revision }, signal),
        { reviewedRevision: instance ? revision : undefined, signal, check: base.guard({}, {
          tables: ['sources', 'mount_markers', ...(instance ? [servicePrefix('qbittorrent', instance)] : [])],
        }) });
      choose(null);
      return settingsCopy.savedDownloadFolder;
    });
  }
  return html`<div data-dirty=${Boolean(chosen)}>${chosen && html`<p>${settingsCopy.downloadPath(remote, chosen)}</p>`}
    ${selected && html`<button type="button" disabled=${action.busy || !data.file.writable || revision !== data.revision}
    onClick=${() => adopt(selected)}>${settingsCopy.adoptDownloadFolder}</button>`}
    ${!local &&
    html`<${FolderChoice} caption=${caption} disabled=${action.busy || !data.file.writable || revision !== data.revision} onChoose=${instance ? choose : adopt} />`}
    <${Feedback} action=${action} /></div>`;
}

function DownloadPaths({ row, data, version }) {
  const result = useLoad(signal => invoke('detect_qbit_mappings', { instance: row.name, setup: true }, signal),
    [row.name, version]);
  const report = result.loading ? null : result.value;
  return html`<div aria-label="下载文件夹"><${Notice} message=${result.error} />
    ${result.loading && html`<p role="status">正在查找下载文件夹…</p>`}
    ${report && !report.folders.length && html`<p>${settingsCopy.noDownloadLocation}</p>`}
    ${report?.folders.map((folder, index) => folder.hidden
      ? html`<p key=${index}>已隐藏一个下载文件夹：路径含有访问凭据。</p>` : html`<div key=${folder.remote}>
      <p>${settingsCopy.downloadPath(folder.remote, folder.local)}</p>
      ${!folder.local ? html`<p>${settingsCopy.unmatchedDownload}</p>` :
        !folder.matched && html`<small>${settingsCopy.uncheckedDownloadPath}</small>`}
      ${folder.adopted ? html`<small>${settingsCopy.adoptedDownloadFolder}</small>` : data.batch ? html`<a href="#/settings/storage">${settingsCopy.setDownloadFolder}</a>` :
        html`<${DownloadFolder} data=${data} instance=${row.name} remote=${folder.remote} local=${folder.local}
          revision=${report.revision} caption="选择 qBittorrent 下载到的文件夹" />`}</div>`)}</div>`;
}

function PlexChoices({ data, catalog, version, provisional, continuePlex }) {
  const types = { movie: 'movie', tv: 'show' };
  const [draft, setDraft] = useState(null);
  const savedCatalog = useRef(null);
  const [returnedError, setReturnedError] = useState('');
  const errorField = useRef(null);
  useLayoutEffect(() => {
    if (!returnedError || !errorField.current) return;
    errorField.current.querySelector('select')?.focus({ preventScroll: true });
    errorField.current.scrollIntoView({ block: 'center' });
  }, [returnedError]);
  const fresh = catalog !== savedCatalog.current && catalog.revision === data.revision;
  const libraries = data.settings['library.libraries'];
  const rows = libraries.value;
  const matches = new Map(Object.entries(catalog.libraries || {}));
  function initial(row) {
    const saved = String(row.plex_section ?? '');
    if (continuePlex?.discardedRevision === catalog.revision) return saved;
    if (!fresh || saved || libraries.locked || catalog.omitted?.includes(row.name)) return saved;
    const match = matches.get(row.name);
    if (match || !catalog.complete) return saved;
    const suffix = '/' + row.folder;
    const choices = catalog.sections.filter(section => section.type === types[row.type] && section.locations.some(path =>
      ('/' + path.replaceAll('\\', '/').split('/').filter(Boolean).join('/')).endsWith(suffix)));
    return choices.length === 1 ? choices[0].id : '';
  }
  const defaults = Object.fromEntries(rows.map(row => [row.name, initial(row)]));
  const suggestions = Object.fromEntries(rows.filter(row => defaults[row.name] !== String(row.plex_section ?? ''))
    .map(row => [row.name, defaults[row.name]]));
  function change(row, value) {
    setReturnedError('');
    setAccept(null);
    const next = { ...(draft || (suggested ? suggestions : {})), [row.name]: value || null };
    if (value === initial(row) && value === String(row.plex_section ?? '')) delete next[row.name];
    setDraft(Object.keys(next).length ? next : null);
  }
  // Preview suggestions when clean. During a manual edit both detection and
  // saving use exactly the same per-library changes.
  const sections = draft ?? suggestions;
  const selection = JSON.stringify(sections);
  const detection = useLoad(async signal => fresh ? {
    selection, report: await invoke('detect_plex_paths', { sections }, signal),
  } : null, [selection, fresh, data.revision, version]);
  const reply = detection.value;
  const report = fresh && !detection.loading && reply?.selection === selection &&
    reply.report.revision === data.revision ? reply.report : null;
  const action = useAction();
  const hasChoice = Object.keys(sections).length > 0;
  const suggested = hasChoice && !draft && data.file.writable && !detection.error;
  const choosing = Boolean(draft) || suggested;
  const changed = choosing ||
    (!provisional && report?.status === 'matched' && (report.same_path ? report.current != null : report.current !== report.visible_root));
  const [accepted, setAccept] = useState(null);
  const accept = accepted && report?.suggestion && accepted.endpoint === report.endpoint &&
    accepted.reviewed_path === report.suggestion.visible_root &&
    JSON.stringify(accepted.reviewed_sections) === JSON.stringify(report.reviewed_sections) ? accepted : null;
  function review(acceptance) {
    return acceptance || { sections, reviewed_path: !choosing && report?.status === 'matched' ? report.visible_root : null, accept_suggestion: false };
  }
  function acceptPath() {
    const snapshot = { endpoint: report.endpoint, sections, reviewed_sections: report.reviewed_sections,
      reviewed_path: report.suggestion.visible_root, accept_suggestion: true };
    setAccept(snapshot);
    if (!data.batch) save(snapshot);
  }
  const pending = Boolean(draft || accept);
  function adoptSuggestions() {
    if (!draft && !data.batch) { save(review()); return; }
    setDraft({ ...suggestions, ...draft });
    setAccept(null);
  }
  function clearChoices() { setDraft(null); setAccept(null); setReturnedError(''); }
  const contribute = pending || Boolean(data.batch && choosing);
  const base = useDraftBase(pending || choosing, clearChoices);
  const plexGuard = () => base.guard({}, { keys: ['plex.visible_root', ...(Object.keys(sections).length ? ['library.libraries'] : [])] });
  useContribution(data.batch, contribute, (_changes, _credentials, options) => {
    if (options.plex_review || !report) throw { message: settingsCopy.waitForPlexPath };
    options.plex_review = { endpoint: report.endpoint, ...review(accept) };
    return plexGuard();
  }, clearChoices, !report, null, pending ? 'plex' : null, !pending);
  async function persist(acceptance, signal) {
    const { endpoint, ...fields } = review(acceptance);
    const result = await data.save(expected_revision => invoke('save_plex_libraries', { ...fields, expected_revision }, signal),
      { reviewedRevision: catalog.revision, check: plexGuard(), signal });
    savedCatalog.current = catalog;
    clearChoices();
    return result;
  }
  useLayoutEffect(() => {
    if (!continuePlex || !choosing) return;
    continuePlex.current = {
      save(signal) {
        setReturnedError('');
        return persist({ sections, reviewed_path: null, accept_suggestion: false }, signal);
      },
      returnToForm: setReturnedError,
    };
    return () => { continuePlex.current = null; };
  });
  function save(acceptance) {
    action.run(async signal => {
      try {
        await persist(acceptance, signal);
      } catch (error) {
        setAccept(null);
        throw error;
      }
      return '已保存媒体库。';
    });
  }
  return html`<form aria-label="Plex 媒体库" data-dirty=${contribute}
    onSubmit=${e => { e.preventDefault(); if (data.batch) data.batch.submit(null); else if (draft) save(); }}><fieldset disabled=${!fresh || action.busy || !data.file.writable}>
    ${rows.map(row => {
      const { name, type, plex_section } = row;
      const caption = libraryCopy.sectionLabel(name);
      const match = matches.get(name);
      if (match && !match.manual) return html`<p>${name} · ${libraryCopy.plexMatch(match)}</p>`;
      const options = catalog.sections.filter(s => s.type === types[type]);
      const ambiguous = catalog.candidates?.[name]?.length > 1;
      const saved = String(plex_section ?? '');
      // A dirty draft only contains the selections it will submit.
      const selected = draft ? (Object.hasOwn(draft, name) ? draft[name] : saved) : suggested ? defaults[name] : saved;
      const unavailable = saved && !options.some(s => s.id === saved);
      const showError = returnedError && name === Object.keys(sections)[0];
      return html`${ambiguous && html`<p>${libraryCopy.pickSection}</p>`}
        <div ref=${showError ? errorField : null}>
          <label class="field">${caption}<select aria-label=${caption} value=${selected ?? ''} disabled=${libraries.locked}
          onChange=${e => change(row, e.target.value)}>
          <option value="">${options.length ? libraryCopy.unselectedSection : libraryCopy.noSection[type]}</option>
          ${unavailable && html`<option value=${saved}>${libraryCopy.unavailableSection}</option>`}
          ${options.map(s => html`<option value=${s.id} title=${s.locations.join(' · ')}>${libraryCopy.sectionOption(s, options)}</option>`)}</select></label>
          ${suggested && data.batch && Object.hasOwn(suggestions, name) && html`<small>${settingsCopy.plexSuggestionUnsaved}</small>`}
          ${showError && html`<${Notice} message=${returnedError} />`}
        </div>
        ${selected === saved && unavailable && html`<button type="button" disabled=${libraries.locked}
            onClick=${() => change(row, '')}>${libraryCopy.removeSection(name)}</button>`}`;
    })}
    <${Notice} message=${hasChoice && !data.file.writable ? settingsCopy.plexReadOnly : detection.error} />
    <p role="status">${detection.loading ? '正在核对媒体库文件夹…' : !provisional && report?.status === 'matched'
      ? html`Plex 看到 <code>${report.visible_root}</code> → MediaAgent 看到 <code>${data.settings['library.path']?.value}</code> ✓`
      : report?.suggestion || provisional ? '' : plexReasons[report?.reason === 'empty_section' ? 'no_items' : report?.status]}</p>
    <${PlexPathReview} data=${data} provisional=${provisional} suggestion=${report?.suggestion} accepted=${accept && (data.batch || action.busy)}
      onAccept=${acceptPath} disabled=${choosing || !report || data.settings['plex.visible_root']?.locked} />
    ${(changed && !pending || draft && Object.keys(suggestions).some(name => !Object.hasOwn(draft, name))) &&
      html`<button type="button" disabled=${!report} onClick=${adoptSuggestions}>${settingsCopy.useDetection}</button>`}
    ${draft && !data.batch && html`<button type="submit" disabled=${!report}>保存媒体库选择</button>`}
    </fieldset><${Feedback} action=${action} /></form>`;
}

export function PlexLibraries({ data, version, provisional, continuePlex }) {
  const catalog = useLoad(signal => invoke('list_plex_sections', {}, signal), [data.revision, version]);
  return html`<${Notice} message=${catalog.error} />
    ${catalog.value && html`<${PlexChoices} catalog=${catalog.value} continuePlex=${continuePlex} data=${data} version=${version} provisional=${provisional} />`}`;
}

const advancedFields = {
  qbittorrent: ['category'], tmm: ['request_timeout', 'timeout', 'pending_wait_minutes'], plex: ['visible_root'],
};

export function ServiceCard({ row, data, connection, version, onConnectionEdit, onTestFailed, separatePlexChoices }) {
  const { kind, name } = row;
  const prefix = servicePrefix(kind, name);
  const dependent = useConnectionDraft(data.batch, prefix);
  const rows = connection.settings;
  const stored = key => rows[prefix + '.' + key];
  const item = connection.status.integrations.find(i => i.kind === kind && i.name === name);
  const draft = useFormDraft();
  const [replaceEnv, replace] = useState(false);
  const [endpointDirty, setEndpointDirty] = useState(false);
  const [mappings, editMappings] = useState(null);
  const [ack, setAck] = useState(null);
  const form = useRef(null);
  const action = useAction();
  const formVersion = useRef(data.revision);
  const dirty = draft.props['data-dirty'] || mappings !== null;
  const connected = !endpointDirty && row.status === 'connected';
  const showDownloadHints = kind === 'qbittorrent' && row.status === 'connected' && (data.batch || item?.verified);
  const touched = useRef(new Set());
  function changed(event) {
    const input = event.target;
    if (!form.current) return;
    const fields = new FormData(form.current);
    if (input.name) {
      const original = input.name === 'url' ? address : input.name === 'name' ? name :
        input.type === 'password' ? '' : stored(input.name)?.value ?? (input.name === 'include_adult' ? false : '');
      if (sameFieldInput(input.value, original, stored(input.name)?.type)) touched.current.delete(input.name);
      else touched.current.add(input.name);
    }
    if (['plex', 'qbittorrent', 'tmm'].includes(kind)) {
      const connectionChanged = touched.current.has('url') || privateFields[kind].some(key => fields.get(key));
      setEndpointDirty(Boolean(connectionChanged));
      onConnectionEdit?.(Boolean(connectionChanged));
    }
    if (touched.current.size) draft.props.onInput(); else draft.saved();
  }
  if (!dirty) formVersion.current = connection.revision;
  const configuredUrl = !stored('url')?.default && stored('url')?.value;
  const address = configuredUrl || item?.settings.url || row.address || (kind === 'tmdb' ? examples.tmdb : '');
  const localTmm = kind === 'tmm' && stored('executable')?.value && !item?.settings.url && !row.environment?.url;
  function collect() {
    const fields = new FormData(form.current);
    const settings = {};
    for (const key of ['url', ...(advancedFields[kind] || [])]) {
      if (row.configured && !touched.current.has(key)) continue;
      const value = fields.get(key);
      if (key === 'url' && (row.configured || kind === 'tmdb' && !stored('url')?.default) && value === address) continue;
      if (key !== 'url' && fields.has(key) && !value && stored(key)?.value && data.batch) settings[key] = null;
      if (value && (key === 'url' || value !== String(stored(key)?.value ?? ''))) {
        settings[key] = parseField(value, stored(key)?.type);
      }
    }
    if (kind === 'tmdb' && fields.has('include_adult') && (!row.configured || touched.current.has('include_adult'))) {
      const adult = fields.get('include_adult') === 'true';
      if (adult !== (stored('include_adult')?.value ?? false)) settings.include_adult = adult;
    }
    if (mappings !== null) settings.mappings = mappings;
    const values = Object.fromEntries(privateFields[kind].filter(key => fields.get(key)).map(key => [key, fields.get(key)]));
    const instance = fields.get('name') || name;
    return { kind, name: instance, settings, values };
  }
  function clear() {
    form.current?.reset();
    touched.current.clear();
    setAck(null); replace(false); editMappings(null); draft.saved();
    setEndpointDirty(false); onConnectionEdit?.(false);
  }
  const base = useDraftBase(dirty, clear, rows);
  function guard(instance, settings, values) {
    const target = servicePrefix(kind, instance);
    return base.guard(Object.fromEntries(Object.entries(settings).map(([key, value]) => [target + '.' + key, value])),
      { tables: [target], bound: Object.keys(values).length ? credentialTargetKeys(kind, instance) : [],
        creating: !row.configured && kind === 'qbittorrent' ? [target] : [] });
  }
  useContribution(data.batch, dirty, (changes, credentials) => {
    if (!form.current.reportValidity()) throw { message: settingsCopy.serviceRequired };
    const { name: instance, settings, values } = collect();
    if (!row.configured && kind === 'qbittorrent' && !/^[a-zA-Z0-9_-]{1,32}$/.test(instance)) throw {message: settingsCopy.unusedDownloaderName};
    const target = servicePrefix(kind, instance);
    for (const [field, value] of Object.entries(settings)) changes[target + '.' + field] = value;
    if (Object.keys(values).length) credentials.push({ kind, name: instance, values });
    return guard(instance, settings, values);
  }, clear);
  function submit(confirmation) {
    action.run(async signal => {
      const { name: instance, settings, values } = collect();
      let result;
      try {
        result = await data.save(expected_revision => request('/api/services/save', { kind, name: instance, settings, values,
          expected_revision, confirm_redirect: confirmation }, signal), { check: guard(instance, settings, values), signal });
      } catch (error) {
        if (error.redirect) { setAck(error.redirect); return; }
        if (!signal.aborted && error.code === 'verification_failed') onTestFailed?.(error);
        throw error;
      }
      clear();
      return ['连接成功，已保存。', ...(result.notices || [])].join(' ');
    });
  }
  return html`<form key=${formVersion.current} ref=${form} aria-label=${serviceInfo[kind][0] + ' 连接设置'} ...${draft.props} onInput=${changed} onChange=${changed} data-dirty=${dirty}
    onSubmit=${e => { e.preventDefault(); if (data.batch) data.batch.submit(null); else submit(null); }}><fieldset disabled=${!data.file.writable || action.busy}>
    ${dependent && html`<p>${settingsCopy.retargetDraft} <button type="button" onClick=${() => dependent.current.reset()}>${settingsCopy.discardDraft}</button></p>`}
    <label class="field" data-key=${prefix + '.url'}>${fieldLabels.url}
      ${row.environment?.url ? html`<small>${settingsCopy.deploymentValue}</small>` :
        html`<input aria-label=${fieldLabels.url} type="url" name="url" required=${!localTmm} disabled=${!!dependent || stored('url')?.locked || data.locked_paths.includes(prefix + '.url')}
          placeholder=${settingsCopy.example(examples[kind] || 'http://nas:8080')} defaultValue=${address} />
          <small>填写 MediaAgent 可以访问的地址，例如 ${examples[kind] || 'http://nas:8080'}。</small>`}</label>
      ${!(kind === 'qbittorrent' && item?.credentials.username.status === 'not_required' && !row.needs_login) && privateFields[kind].map(key => html`<label class="field" data-key=${prefix + '.' + key + (row.environment?.[key] && !replaceEnv ? '_env' : '_file')}>
        ${label('credentialField', key)}
        ${row.environment?.[key] && !replaceEnv ? html`<small>${settingsCopy.deploymentValue}</small>` :
          html`<input aria-label=${label('credentialField', key)} type="password" autocomplete="new-password" placeholder=${item?.credentials[key]?.status === 'set' ? settingsCopy.storedCredential : undefined} name=${key}
            required=${!row.configured && !['resource_source', 'qbittorrent'].includes(kind)} disabled=${!!dependent || stored(key + '_file')?.locked || data.locked_paths.includes(prefix + '.' + key + '_file')} />
            <small>${item?.credentials[key]?.status === 'set' ? '已保存，留空沿用。' : credentialHelp[kind]?.[key]}</small>`}</label>`)}
    ${kind === 'tmm' && stored('executable')?.value && html`<p>${settingsCopy.tmmExecutable} <code>${stored('executable').value}</code></p>`}
    <details><summary>${settingsCopy.advanced}</summary>
      ${data.batch && privateFields[kind].some(k => row.environment?.[k]) && html`
        <button type="button" onClick=${() => replace(!replaceEnv)}>${settingsCopy.replace}</button>
        <small>${settingsCopy.newCredentialHelp}</small>`}
      ${kind === 'qbittorrent' && html`<label class="field">${settingsCopy.downloaderName}<input name="name" defaultValue=${name}
        disabled=${row.configured} maxlength="32" /><small>${settingsCopy.downloaderNameHelp}</small></label>
        ${(mappings !== null || (data.batch ? !row.configured : connected && item?.verified)) && html`<p>${settingsCopy.manualFolderHelp}</p><${MappingTable} rows=${mappings ?? stored('mappings')?.value ?? []} roots=${sourceNames(data)}
          edit=${next => editMappings(equalValue(next, stored('mappings')?.value || []) ? null : next)} disabled=${stored('mappings')?.locked} />`}`}
      ${Object.keys(row.environment || {}).length > 0 && html`<details><summary>${t('technicalDetails')}</summary><p>${Object.values(row.environment).join('、')}</p></details>`}
      ${(advancedFields[kind] || []).map(key => html`<label class="field" data-key=${prefix + '.' + key}>
        ${fieldLabels[prefix + '.' + key] || fieldLabels[key]}
        <input name=${key} defaultValue=${stored(key)?.value ?? ''} disabled=${stored(key)?.locked} />
        <small>${key === 'visible_root' ? (kind === 'plex' ? settingsCopy.plexFolderHelp : settingsCopy.symlinkVisibility) :
          key === 'pending_wait_minutes' ? settingsCopy.tmmWaitHelp : key === 'category' ? settingsCopy.categoryHelp : '超过此秒数后停止等待。'}</small></label>`)}
      ${kind === 'tmdb' && html`<label class="field" data-key="tmdb.include_adult">${fieldLabels.include_adult}<select name="include_adult" aria-label=${fieldLabels.include_adult}
        defaultValue=${String(stored('include_adult')?.value ?? false)} disabled=${stored('include_adult')?.locked}>
        <option value="false">关闭</option><option value="true">开启</option></select><small>${settingsCopy.adultHelp}</small></label>`}
    </details>${!data.batch && html`<button type="submit" class="primary">测试并保存</button>`}
    <${RedirectPrompt} redirect=${{ pending: ack, clear: () => setAck(null) }} confirm=${submit} busy=${action.busy} />
    </fieldset><${Feedback} action=${action} /></form>
    ${!endpointDirty && showDownloadHints && html`<${DownloadPaths} row=${row} data=${data} version=${version} />`}
    ${endpointDirty && (kind !== 'qbittorrent' || showDownloadHints) && html`<p role="status">${{ plex: settingsCopy.plexConnectionEdited, tmm: settingsCopy.tmmConnectionEdited, qbittorrent: settingsCopy.downloaderConnectionEdited }[kind]}</p>`}
    ${!separatePlexChoices && !endpointDirty && (row.status === 'connected' || row.choose_libraries) && kind === 'plex' && html`<${PlexLibraries} provisional=${item?.provisional} data=${data} version=${version} />`}`;
}
