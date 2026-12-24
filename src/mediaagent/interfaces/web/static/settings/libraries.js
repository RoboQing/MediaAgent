import { DraftReview, changedValues, equalValue, useDraftBase } from './draft-base.js';
import { html, useEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { fieldLabels, libraryCopy, mediaServer, serverText, settingExamples, settingsCopy, t } from '../strings.js';
import { Notice, TmdbLink, settingsHref } from '../ui.js';
import { SectionChoice } from './services.js';
import { Language } from './language.js';
import { FolderChoice } from './folder-browser.js';
import { categoriesKey } from './policy.js';
import { Feedback, Fields, sourceNames, useAction, useLoad } from './fields.js';

const compose = `services:
  mediaagent:
    volumes:
      - /volume1/data:/data
  qbittorrent:
    volumes:
      - /volume1/data:/data`;
function checksFor(checks, mode, root) {
  if (!['hardlink', 'symlink'].includes(mode)) return [];
  return Object.entries(checks || {}).map(([name, check]) => {
    const hard = mode === 'hardlink';
    const failed = hard ? check.hardlink === 'different_mounts' : Object.values(check.symlink_in_consumer).includes('unreachable_source');
    const verified = hard ? check.hardlink === 'same_mount_requires_write_check' : Object.values(check.symlink_in_consumer).includes('same_layout');
    const common = root.split('/');
    while (common.length && !(check.source + '/').startsWith(common.join('/') + '/')) common.pop();
    const cause = hard ? libraryCopy.mountFix(check.source, root, common.join('/')) : libraryCopy.symlinkFix;
    return { name, failed, text: failed ? '✗ ' + cause : verified ? '✓ ' + (hard ? settingsCopy.hardlinkFolders : settingsCopy.symlinkFolders) : settingsCopy.folderCheckPending };
  });
}
function PlacementModes({ data, savedPath, mode, change, checks }) {
  const copy = t('placementOptions');
  const sources = sourceNames(data);
  const [source, select] = useState('');
  const [file, edit] = useState('');
  const [request, inspect] = useState(null);
  const root = sources.includes(source) ? source : sources[0];
  const check = () => inspect(file ? { path: file } : {});
  const query = useLoad(signal => savedPath && root
    ? invoke('placement_options', { root, ...request }, signal)
    : Promise.resolve(null), [savedPath, root, request, data.revision]);
  const report = !query.loading && query.value?.root === root && query.value?.path === (request?.path ?? null) && query.value;
  const selected = report?.options?.find(row => row.mode === mode);
  const crossMount = Object.values(checks || {}).some(row => row.hardlink === 'different_mounts');
  return html`<fieldset class="link-modes" data-key="library.link_mode" disabled=${data.settings['library.link_mode']?.locked}>
    <legend>${fieldLabels['library.link_mode']}</legend>
    ${['hardlink', 'symlink', 'copy', 'move'].map(key => {
      const row = report?.options?.find(item => item.mode === key);
      const unavailable = key === 'hardlink' && crossMount || row?.available === false;
      return html`<label><input type="radio" name="link_mode" value=${key} checked=${mode === key}
        disabled=${unavailable && mode !== key} onChange=${() => change({'library.link_mode': key})} />
        <span>${t(key === 'symlink' ? 'softLink' : key)}<small>${libraryCopy.modeHelp[key] || copy[key]}</small>
        ${row && html`<small>${root} · ${unavailable ? copy.unavailable : copy.available} · ${row.permitted ? copy.allowed : copy.denied}
          ${row.reason && ' · ' + row.reason}</small>`}</span></label>`;
    })}
    ${selected && !selected.permitted && html`<p><a href=${settingsHref({ page: 'automation', field: 'permissions.' + selected.permission })}>${copy.permission}</a></p>`}
    ${root && savedPath && html`<details><summary>${copy.title}</summary>
      <label class="field">${t('downloadSource')}<select aria-label=${t('downloadSource')} value=${root}
        onChange=${e => { select(e.target.value); edit(''); inspect(null); }}>
        ${sources.map(name => html`<option value=${name}>${name}</option>`)}
      </select></label>
      <label class="field">${copy.path}<input value=${file} onInput=${e => { edit(e.target.value); inspect(null); }}
        onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); check(); } }} /></label>
      <button type="button" disabled=${query.loading} onClick=${check}>${copy.check}</button>
      ${report?.path && html`<p role="status"><code>${root}/${report.path}</code></p>`}
    </details>`}
    <${Notice} message=${query.error} />
  </fieldset>`;
}

export function LibraryEditor({ data, guideStep, root, chooseRoot, markerEdits = {}, version, roots, leaveGuard, onSaved, onAdvanced }) {
  const kinds = { movie: t('movie'), tv: t('tv') };
  const langs = { 'zh-CN': t('simplifiedChinese'), 'zh-TW': t('traditionalChinese'), 'en-US': t('english'), 'ja-JP': t('japanese'), 'ko-KR': t('korean') };
  const saved = key => data.settings['library.' + key]?.value;
  const [draft, setDraft] = useState(null);
  const [editor, setEditor] = useState(null);
  const [issue, setIssue] = useState('');
  const action = useAction();
  const draftEndpoint = useRef(null);
  const editRegion = useRef(null);
  const discardRegion = useRef(null);
  const [pending, setPending] = useState(null);
  const baseRoot = saved('path') || '';
  const path = root ?? draft?.['library.path'] ?? baseRoot;
  function languageValue(key) {
    const row = data.settings[key];
    return draft?.[key] ?? (row?.default ? '' : row?.value || '');
  }
  const lang = languageValue('library.language') || languageValue('tmdb.language') || 'en-US';
  const mode = draft?.['library.link_mode'] ?? saved('link_mode');
  const scan = useLoad(signal => path ? invoke('inspect_library_folders', { path, language: lang }, signal) : Promise.resolve(null), [path, guideStep && lang, version]);
  const report = scan.value?.path === path ? scan.value : null;
  const server = mediaServer(data.settings);
  const connected = Boolean(data.settings['plex.url']?.value || data.settings['plex.url_env']?.value);
  const plex = useLoad(signal => connected && !guideStep ? invoke('list_plex_sections', {}, signal) : Promise.resolve(null), [version, connected]);
  const feasibility = useLoad(signal => path ? invoke('inspect_library_folders', { path, links_only:true }, signal) : Promise.resolve(null),
    [path, mode, version]);
  const linkReport = feasibility.value?.path === path && !feasibility.loading ? feasibility.value : null;
  const initial = guideStep ? report?.suggestions || [] : saved('libraries');
  const rows = draft?.['library.libraries'] || initial;
  const rules = draft?.['library.exceptions'] ?? saved('exceptions') ?? [];
  const categories = draft?.[categoriesKey] ?? data.settings[categoriesKey]?.value ?? [];
  const selected = rows.filter(row => !row.off);
  const catalog = plex.value?.revision === data.revision && !plex.loading && !plex.error ? plex.value : null;
  const sectionsLocked = !data.file.writable || data.settings['library.libraries']?.locked;
  function suggestion(row) {
    if (guideStep || sectionsLocked || path !== baseRoot || !catalog?.complete ||
        Object.hasOwn(row, 'plex_section') ||
        !saved('libraries').some(lib => lib.name === row.name && lib.folder === row.folder && lib.type === row.type)) return '';
    return Object.hasOwn(catalog.suggested, row.name) ? catalog.suggested[row.name] : '';
  }
  const defaults = Object.fromEntries(Object.keys(kinds).map(kind => {
    const byType = selected.filter(row => row.type === kind);
    const want = draft?.['library.defaults.' + kind] ?? (guideStep ? report?.defaults[kind] : saved('defaults.' + kind));
    return [kind, byType.find(row => row.name === want)?.name ?? byType[0]?.name];
  }));
  const dirty = Boolean(draft || editor || Object.keys(markerEdits).length);
  function clear() {
    draftEndpoint.current = null;
    setDraft(null); setEditor(null); setIssue(''); onSaved?.();
  }
  const base = useDraftBase(dirty, clear);
  const defaultKeys = Object.fromEntries(Object.entries(defaults).map(([k, v]) => ['library.defaults.' + k, v]));
  const displayed = { 'library.libraries': rows, 'library.exceptions': rules, ...defaultKeys,
    'library.language': languageValue('library.language'), 'tmdb.language': languageValue('tmdb.language') };
  const languageOnly = !guideStep && path === baseRoot && !Object.keys(markerEdits).length && draft &&
    Object.keys(draft).every(key => key === 'library.language' || key === 'tmdb.language');

  function change(values) {
    setIssue('');
    const previous = Object.fromEntries(Object.keys(values).map(key => [key,
      Object.hasOwn(displayed, key) ? displayed[key] : draft?.[key] ?? data.settings[key]?.value]));
    const edits = changedValues(previous, values);
    setDraft(prev => {
      const next = { ...prev, ...edits };
      for (const key of Object.keys(edits)) {
        const row = data.settings[key];
        const loaded = key === 'library.libraries' ? initial :
          key.endsWith('.language') && row?.default ? '' : row?.value;
        if (equalValue(next[key], loaded)) delete next[key];
      }
      return Object.keys(next).length ? next : null;
    });
    return edits;
  }
  function moveRoot(value) {
    if (value === path) return;
    chooseRoot?.(value);
    setDraft(previous => {
      const next = { ...previous, 'library.path': value };
      for (const key of ['library.libraries', 'library.defaults.tv', 'library.defaults.movie']) delete next[key];
      if (value === baseRoot) delete next['library.path'];
      return Object.keys(next).length ? next : null;
    });
  }
  function rowEdits(source, original, values) {
    const old = original.name;
    const edits = { 'library.libraries': source.map(r => r === original ? { ...r, ...values } : r) };
    if (Object.hasOwn(values, 'name') && values.name !== old) {
      for (const [key, name] of Object.entries(defaultKeys)) if (name === old) edits[key] = values.name;
      for (const [key, entries] of [['library.exceptions', rules], [categoriesKey, categories]]) {
        if (entries.some(r => r.library === old)) {
          edits[key] = entries.map(r => r.library === old ? { ...r, library: values.name } : r);
        }
      }
    }
    return edits;
  }
  function updateRow(index, values) {
    change(rowEdits(rows, rows[index], values));
  }
  useEffect(() => { if (editor) editRegion.current?.scrollIntoView({ block: 'nearest' }); }, [editor?.action, editor?.original]);
  useEffect(() => {
    if (!dirty || !leaveGuard || guideStep) return;
    leaveGuard.current = target => { setPending(target); return false; };
    return () => { leaveGuard.current = null; };
  }, [dirty, leaveGuard, guideStep]);
  useEffect(() => { if (pending) discardRegion.current?.scrollIntoView({ block: 'nearest' }); }, [pending]);
  function remove(index) {
    const row = rows[index];
    if (defaults[row.type] === row.name) return setIssue(libraryCopy.defaultReference(row.type));
    if (rules.some(rule => rule.library === row.name)) return setIssue(t('removeLibraryExceptions'));
    if (categories.some(rule => rule.library === row.name)) return setIssue(t('categories').referenced);
    change({ 'library.libraries': rows.filter((_, i) => i !== index) });
  }
  const checks = checksFor(linkReport?.link_checks, mode, path);
  const checkList = () => checks.map(result => html`<p class="link-result">${result.name} · ${result.text}</p>`);
  const options = obj => Object.entries(obj).map(([value, label]) => html`<option value=${value}>${label}</option>`);
  const counts = folder => report?.counts?.[folder];
  function add(type) {
    const base = settingExamples.defaultFolder(type, lang);
    let name = base;
    for (let i = 2; rows.some(row => row.name === name || row.folder === name); i++) name = base + ' ' + i;
    setEditor({ action: 'add', type, name, folder: name });
  }
  const folderInput = () => html`<label class="field">${t('folder')}<input value=${editor.folder} onInput=${e => setEditor({ ...editor, folder: e.target.value })} /></label>
    <${FolderChoice} base=${path} value=${path + '/' + editor.folder} caption=${t('chooseSubfolder')} writable
      onChoose=${p => setEditor({ ...editor, folder: p.slice(path.length + 1) })} />`;
  const targetRow = editor?.original && rows.find(row => row.name === editor.original.name);
  function dialogEdits() {
    const source = targetRow ? rows : [...rows, editor.original];
    return rowEdits(source, targetRow || editor.original,
      editor.action === 'rename' ? { name: editor.name } : { folder: editor.folder });
  }
  function acceptEdit() {
    const { type, name, folder } = editor;
    if (editor.action === 'add') change({ 'library.libraries': [...rows, { type, name, folder }] });
    else if (!targetRow && !editor.review) {
      setEditor({ ...editor, review: true });
      return;
    } else {
      // A local deletion can coexist with a separate server change that still needs review.
      if (editor.review && equalValue(rows, saved('libraries'))) base.accept('library.libraries');
      const edits = change(dialogEdits());
      action.run(() => base.guard(edits)(data));
    }
    setEditor(null);
  }
  function submit(e) {
    e.preventDefault();
    action.run(async signal => {
      const changes = { ...markerEdits, ...draft };
      if (guideStep) {
        Object.assign(changes, changedValues(Object.fromEntries(Object.keys(defaultKeys).map(key =>
          [key, data.settings[key]?.value])), defaultKeys));
        changes['library.language'] = lang;
      }
      // The displayed root decides: a disk chosen earlier and then typed back must not be submitted.
      if (path !== baseRoot) changes['library.path'] = path;
      else delete changes['library.path'];
      if (guideStep || changes['library.path'] || changes['library.libraries']) {
        changes['library.libraries'] = selected.map(({ off, ...row }) => row);
      } else if (!Object.keys(changes).length && selected.some(suggestion)) {
        // As on the services page, explicit edits save separately from untouched suggestions.
        changes['library.libraries'] = selected.map(row => {
          const id = suggestion(row);
          return id ? { ...row, plex_section: id } : row;
        });
      }
      for (const key of ['library.language', 'tmdb.language']) {
        if (changes[key] === '') changes[key] = null;
      }
      if (!Object.keys(changes).length) {
        clear();
        return t('libraryCurrent');
      }
      // A section number in the submitted library list belongs to the displayed Plex server.
      const sections = changes['library.libraries'] &&
        [...changes['library.libraries'], ...saved('libraries')].some(row => Object.hasOwn(row, 'plex_section'));
      await data.save(revision => invoke('settings_update', { key: languageOnly ? 'storage' : 'libraries', value: changes,
        plex_endpoint: sections ? draftEndpoint.current ?? catalog?.endpoint : undefined,
        expected_revision: revision }, signal), { check: base.guard(changes, { tables: sections ? ['plex'] : [] }), signal });
      clear();
      return languageOnly ? settingsCopy.languageSaved : t('libraryWritable');
    });
  }
  return html`<form aria-label=${t('library')} class="library-editor" id="library-editor" data-dirty=${dirty} onSubmit=${submit}>
    ${data.legacy_routing && html`<p>${t('legacyLibraryNotice')}</p>`}
    ${!guideStep && html`<section class="library-flow" aria-label=${t('fileFlow')}>
      <div><strong>${t('downloadFolder')}</strong><p>${Object.values(report?.link_checks || {}).map(c => html`<code>${c.source}</code>`)}</p>
      <small>${Object.keys(data.settings).some(k => k.startsWith('qbittorrent.')) ? t('completedQbit') : t('pickDownloads')}</small></div>
      <div><strong>${t(mode === 'symlink' ? 'softLink' : mode)} →</strong>${checkList()}</div><div><strong>${t('libraryRoot')}</strong><p>${path || t('noneSelected')}</p></div></section>`}
    ${guideStep && html`<strong>${t('libraryRoot')}</strong><${FolderChoice} value=${path} caption=${!baseRoot ? t('chooseFolder') : t('change')} onChoose=${moveRoot} writable />`}
    <${Notice} message=${scan.error || feasibility.error || plex.error} />
    ${path && html`<section data-key="library.libraries"><h3>${guideStep ? t('chooseLibraries') : t('library')}</h3>
      ${guideStep && html`<p>${t('safeFolders')}</p>`}
      ${report?.truncated && html`<p>${t('someFolders')}</p>`}
      ${(!guideStep || report) && rows.map((row, i) => {
        const count = counts(row.folder);
        const persisted = saved('libraries')?.find(lib => lib.name === row.name && lib.folder === row.folder);
        const moving = saved('libraries')?.some(lib => lib.name === row.name && lib.folder !== row.folder);
        const match = path === baseRoot && persisted && row.plex_section === persisted.plex_section && catalog?.libraries[row.name];
        const suggested = suggestion(row);
        const value = row.plex_section || match?.section || suggested;
        return html`<article class="library-card" aria-label=${t('library') + ' ' + row.name}>
        ${guideStep ? html`<label><input type="checkbox" checked=${!row.off} onChange=${e => updateRow(i, { off: !e.target.checked })} /> ${t('includeFolder')}</label>
          <label class="field">${t('contentType')}<select aria-label=${t('contentType') + ' ' + row.folder} value=${row.type} onChange=${e => updateRow(i, { type: e.target.value })}>${options(kinds)}</select></label>
          <label class="field">${t('browseName')}<input aria-label=${t('browseName') + ' ' + row.folder} value=${row.name} onInput=${e => updateRow(i, { name: e.target.value })} /></label>` :
          html`<header><strong>${row.name}</strong> <small>${kinds[row.type]} ${defaults[row.type] === row.name ? t('defaultLibrary') : ''}</small></header>`}
        <code>${row.folder}/</code> <small>${count ? t('detectedTitles')(count[row.type], row.type) + (report.partial_counts.includes(row.folder) ? ' · ' + t('partialLibraryCount') : '') : report?.truncated ? t('countPending') : t('newDirectory')}</small>
        ${!guideStep && html`<p>${match?.section ? libraryCopy.plexMatch(match, server) : serverText(!connected ? t('plexDisconnected') : moving ? t('plexRecheckFolder') : t('plexCheckMatch'), server)}</p>
          ${connected && !moving && !match?.indexed && html`<${SectionChoice} server=${server} row=${row}
            manualEntry catalog=${catalog} value=${value} hint=${suggested && libraryCopy.unsavedSection}
            locked=${sectionsLocked} onChange=${value => {
              draftEndpoint.current ??= catalog.endpoint;
              updateRow(i, { plex_section: value || null });
            }} />`}
          ${(match?.mismatch || !moving && !match && plex.value?.sections.some(s => s.id === String(row.plex_section) && s.type !== (row.type === 'movie' ? 'movie' : 'show'))) && html`<p>${serverText(t('plexTypeMismatch'), server)}</p>`}
          ${rules.map((rule, n) => rule.library === row.name && html`<p>${t('exceptionLabel')} ${rule.source}${rule.source && rule.tmdb_id && ' · '}
            ${rule.tmdb_id ? html`<${TmdbLink} kind=${rule.type || row.type} id=${rule.tmdb_id} />` : !rule.source && kinds[row.type]}
            <button type="button" onClick=${() => change({ 'library.exceptions': rules.filter((_, j) => j !== n) })}>${t('removeException')}</button></p>`)}
          <div class="form-actions">${[['rename',t('renameSession')],['folder',t('switchFolder')]].map(([action,title]) => html`<button type="button"
            onClick=${() => {setIssue(''); setEditor({ ...row, original:row, action });}}>${title}</button>`)}
          <button type="button" onClick=${() => remove(i)}>${t('delete')}</button>
          ${defaults[row.type] !== row.name && html`<button type="button" onClick=${() => change({ ['library.defaults.' + row.type]: row.name })}>${t('makeDefault')}</button>`}</div>`}</article>`;
      })}
      ${guideStep && Object.keys(kinds).filter(k => selected.filter(row => row.type === k).length > 1).map(k =>
        html`<label class="field">${t('defaultDestination')(k)}<select aria-label=${t('defaultDestination')(k)} value=${defaults[k]}
          onChange=${e => change({ ['library.defaults.' + k]: e.target.value })}>${selected.filter(row => row.type === k).map(row => html`<option value=${row.name}>${row.name}</option>`)}</select></label>`)}
      ${!guideStep && html`<small>${t('libraryChangeHelp')}</small>
        <p><button type="button" onClick=${() => add('movie')}>${t('addLibrary')}</button></p>`}
      ${editor?.review ? html`<${DraftReview} conflict=${{
        changed: ['library.libraries'], current: { 'library.libraries': { value: rows } }, edits: dialogEdits(),
        keep: acceptEdit, discard: () => setEditor(null),
      }} />` : editor && html`<fieldset ref=${editRegion}><legend>${{add:t('addLibrary'),rename:t('renameSession'),folder:t('switchFolder')}[editor.action]}</legend>
        ${editor.action === 'add' && html`<label class="field">${t('contentType')}<select aria-label=${t('contentType')} value=${editor.type} onChange=${e => add(e.target.value)}>${options(kinds)}</select></label>`}
        ${editor.action !== 'folder' && html`<label class="field">${t('browseName')}<input value=${editor.name} onInput=${e => setEditor({ ...editor, name:e.target.value,
          folder:editor.folder === editor.name ? e.target.value : editor.folder })} /></label>`}
        ${editor.action !== 'rename' && folderInput()}
        <button type="button" onClick=${acceptEdit}>${t('okay')}</button> <button type="button" onClick=${() => setEditor(null)}>${t('cancel')}</button></fieldset>`}
    </section>`}
    <${Notice} message=${issue} />
    <label class="field">${fieldLabels["library.language"]}<select aria-label=${fieldLabels["library.language"]} value=${lang} disabled=${['library.language', 'tmdb.language'].some(key => data.settings[key]?.locked)}
      onChange=${e => change({ 'library.language': e.target.value, 'tmdb.language': e.target.value })}>
      ${!langs[lang] && html`<option value=${lang}>${lang}</option>`}${options(langs)}</select></label>
    ${path && html`<details><summary>${t('namingPreview')}</summary>${Object.keys(kinds).map(k => html`<p>${selected.find(r => r.name === defaults[k])?.folder}/${k === 'tv' ? t('sampleShow') : t('sampleMovie')}</p>`)}</details>`}
    <${PlacementModes} data=${data} mode=${mode} change=${change} checks=${linkReport?.link_checks}
      savedPath=${path === baseRoot && path} />
    ${feasibility.loading ? html`<p role="status">${settingsCopy.checkFolders}</p>` : checkList()}
    <details><summary>${t('technicalDetails')}</summary><p>${settingsCopy.folderLayoutExample}</p><pre>${compose}</pre></details>
    ${!guideStep && html`<details><summary>${t('replaceDisk')}</summary><p>${t('newRootHint')}</p>
      <${FolderChoice} writable value=${path} onChoose=${moveRoot} /></details>`}
    ${!guideStep && html`<details class="library-advanced" onToggle=${onAdvanced}><summary>${t('advanced')}</summary>
      ${[['library.language', settingsCopy.libraryLanguage], ['tmdb.language', settingsCopy.tmdbLanguage]].map(([key, title]) =>
        html`<${Language} field=${key} title=${title} value=${languageValue(key)} disabled=${data.settings[key]?.locked}
          onChange=${code => change({ [key]: code })} />`)}
      ${languageValue('library.language') && languageValue('tmdb.language') && languageValue('library.language') !== languageValue('tmdb.language') &&
        html`<small>${settingsCopy.languagePrecedence}${lang}${t('stop')}</small>`}
      <h3>${settingsCopy.identification}</h3>
      ${['library.seed_nfo', 'anidb.enabled'].map(key =>
        html`<label data-key=${key}><input type="checkbox" checked=${draft?.[key] ?? data.settings[key]?.value}
          onChange=${e => change({[key]: e.target.checked})} /> ${fieldLabels[key]}</label>`)}
      <label class="field" data-key="recognition.verify">${fieldLabels["recognition.verify"]}<select aria-label=${fieldLabels["recognition.verify"]} value=${draft?.['recognition.verify'] ?? data.settings['recognition.verify']?.value}
        onChange=${e => change({'recognition.verify': e.target.value})}>
        ${options({auto:t('automatic'),always:t('alwaysVerify'),never:t('skipVerification')})}</select></label>
      <label class="field" data-key="anidb.local_port">${fieldLabels["anidb.local_port"]}<input type="number" min="1" max="65535" value=${draft?.['anidb.local_port'] ?? data.settings['anidb.local_port']?.value ?? ''}
        onInput=${e => change({'anidb.local_port': e.target.value ? Number(e.target.value) : null})} /></label>
      <${Fields} data=${data} credentialStates matches=${(key, row) => key.startsWith("anidb.") && row.credential} />
    </details>`}
    <div class="form-actions"><button class="primary" type="submit" disabled=${!data.file.writable || action.busy || !!editor || !languageOnly && (!path || !report || !linkReport || scan.loading)}>
      ${guideStep ? t('saveCheck') : t('saveLibrary')}</button></div><${Feedback} action=${action} />
    ${!guideStep && html`<p data-key="library.defaults">${t('currentDefaults')(saved('defaults.movie'), saved('defaults.tv'))}</p>`}
    ${pending && html`<div ref=${discardRegion} role="group" aria-label=${settingsCopy.discardTitle}><p>${t('unsavedLibrary')}</p>
      <button type="button" onClick=${() => setPending(null)}>${settingsCopy.keepEditing}</button>
      <button type="button" onClick=${() => { leaveGuard.current = null; pending.leave(); }}>${settingsCopy.discardAndContinue}</button></div>`}
  </form>`;
}
