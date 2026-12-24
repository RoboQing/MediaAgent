import { useDraftBase } from './draft-base.js';
import { t, fieldLabels, healthMessages, libraryCopy, metadataFile, metadataText, mediaServer, serverText, sectionOptions, settingsCopy, tmmSourceCopy } from '../strings.js';
import { html, useEffect, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { Notice, reveal } from '../ui.js';
import { invoke, request } from '../api.js';
import { useContribution } from './page-draft.js';
import { Feedback, lockReason, useAction, useLoad } from './fields.js';

export function MappingTable({ rows, roots, edit, disabled, service = 'qBittorrent' }) {
  const remoteLabel = t('qbitRemote').replace('qBittorrent', service);
  const sourceLabel = t('agentSource');
  const change = (index, field, value) => edit(rows.map((row, i) =>
    index === i ? { ...row, [field]: value } : row));
  return html`<fieldset disabled=${disabled}><legend>${t('pathMappings')}</legend>
    ${rows.length > 0 && html`<table class="review-table" aria-label=${t('pathMappings')}><thead><tr>
      <th scope="col">${remoteLabel}</th><th scope="col">${sourceLabel}</th><th scope="col">${t('action')}</th>
    </tr></thead><tbody>${rows.map((row, i) => html`<tr>
      <td data-label=${remoteLabel}><input required aria-label=${remoteLabel} value=${row.remote}
        onInput=${e => change(i, 'remote', e.target.value)} /></td>
      <td data-label=${sourceLabel}><select required aria-label=${sourceLabel} value=${row.source}
        onChange=${e => change(i, 'source', e.target.value)}><option value="">${t('selectOne')}</option>
        ${roots.map(id => html`<option key=${id} value=${id}>${id}</option>`)}
      </select>${row.subfolder && html`<small>${t('subfolderLabel')}${row.subfolder}</small>`}</td>
      <td data-label=${t('action')}><button type="button" onClick=${() => edit(rows.filter((_, n) => n !== i))}>${t('removeMapping')}</button></td>
    </tr>`)}</tbody></table>`}
    ${!roots.length && html`<p>${t('needSource')}</p>`}
    <button type="button" disabled=${!roots.length || rows.length >= 32}
      onClick=${() => edit([...rows, { remote: '', source: roots.length === 1 ? roots[0] : '' }])}>${t('addMapping')}</button>
  </fieldset>`;
}

function groupMappings(rows, keys) {
  const groups = new Map();
  for (const row of rows) {
    const key = keys.get(row.remote) ?? 'draft:' + row.remote;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return groups;
}

function sameRows(left, right) {
  return left.length === right.length && left.every((row, i) =>
    row.remote === right[i].remote && row.source === right[i].source && row.subfolder === right[i].subfolder);
}

function refreshMappingDraft(draft, previous, current, keys) {
  const old = groupMappings(previous, keys);
  const latest = groupMappings(current, keys);
  const edited = groupMappings(draft, keys);
  const rows = [];
  const conflicts = [];
  for (const key of new Set([...edited.keys(), ...old.keys(), ...latest.keys()])) {
    const before = old.get(key) || [];
    const after = latest.get(key) || [];
    const local = edited.get(key) || [];
    if (sameRows(local, before)) {
      rows.push(...after);
    } else {
      rows.push(...local);
      if (!sameRows(before, after) && !sameRows(local, after)) {
        conflicts.push((after[0] || before[0]).remote);
      }
    }
  }
  return { rows, conflicts };
}

function Suggestion({ row, rows, keys, edit, disabled }) {
  const conflicts = {
    remote_multiple_sources: t('multipleSources'),
    file_multiple_locations: t('multipleLocations'),
    overlapping_suggestions: t('overlappingSuggestions'),
    unverified_roots: t('unverifiedSources'),
    invalid_resolution: t('invalidSample'),
    shadowed_by_current: t('shadowed'),
  };
  const [previous, setPrevious] = useState(null);
  const sameRemote = item => keys.get(item.remote) === row.remote_key;
  const affected = rows.filter(sameRemote);
  const selected = affected.length === 1 && affected[0].source === row.source && !affected[0].subfolder;
  const replacing = affected.length > 0 && !selected;
  const blocked = row.conflicts.length > 0 || (selected && previous === null) || (!affected.length && rows.length >= 32);

  function toggle(checked) {
    const next = rows.filter(item => !sameRemote(item));
    if (checked) {
      const removed = rows.flatMap((item, index) => sameRemote(item) ? [{ index, item }] : []);
      setPrevious(removed);
      next.splice(removed[0]?.index ?? next.length, 0, { remote: row.remote, source: row.source });
    } else {
      for (const { index, item } of previous) next.splice(index, 0, item);
      setPrevious(null);
    }
    edit(next, row, checked ? rows.filter(sameRemote) : null);
  }
  return html`<li><label><input type="checkbox" checked=${selected} disabled=${disabled || blocked}
    onChange=${e => toggle(e.target.checked)} />
    ${replacing ? t('replaceWith') : t('adoptMapping')} ${row.remote} → ${row.source}</label>
    <div>${t('matchCount')(row.matched_files, row.qualifying_files)} · ${row.confidence === 'high' ? t('highConfidence') : t('lowConfidence')} ·
      ${{ missing: t('mappingNeeded'), overrides_current: t('changesMapping'), matches_current: t('matchesMapping'), current_suspect: t('suspectMapping') }[row.status]}</div>
    ${replacing && html`<p>${t('replaceSources')(affected.map(item => item.source).join(t('listSeparator')))}</p>`}
    ${row.conflicts.length > 0 && html`<p>${t('mappingConflict')}${row.conflicts.map(code => conflicts[code]).join(t('listSeparator'))}
      ${row.shadowing.join(t('listSeparator'))}${t('manualCorrection')}</p>`}
    <small>${t('samplePath')}<code>${row.example.qbittorrent}</code> → <code>${row.example.mediaagent}</code></small></li>`;
}

// The connection card and the manual editor share the same loaded setting row.
// Keep one folder check per card and never reuse it across revisions or instances.
const folderViews = new WeakMap();
export function useFolderView(setting) {
  if (setting && !folderViews.has(setting)) folderViews.set(setting, { listeners: new Set() });
  const view = folderViews.get(setting);
  const [, redraw] = useState(0);
  useLayoutEffect(() => {
    if (!view) return;
    const update = () => redraw(n => n + 1);
    view.listeners.add(update);
    return () => view.listeners.delete(update);
  }, [view]);
  return view;
}

export function DownloadLocations({ report, retry, action, choices, service }) {
  const locations = healthMessages.locations;
  // Keep the keyed editor and its review baseline if a location drops out of a check.
  const missing = new Map(choices);
  const folders = report.folders.map(folder => {
    const assessment = report.assessments?.[folder.remote];
    missing.delete(assessment?.location_id);
    return { folder, assessment };
  });
  for (const [location_id, folder] of missing) folders.push({ folder, assessment: { location_id, missing: true } });
  return html`<div aria-label=${locations.title}>
    ${folders.map(({ folder, assessment }, index) => {
      if (folder.hidden) return html`<p key=${index}>${locations.hidden}</p>`;
      return html`<div key=${assessment.location_id}>
        <p class="instance">${folder.adopted ? settingsCopy.downloadPath(folder.remote, folder.local, service) :
          folder.matched ? settingsCopy.downloadSuggestion(folder.remote, folder.local, service) : folder.remote}</p>
        <p>${assessment.message}</p>
        ${assessment.state === 'unknown' && !folder.local && html`<small>${locations.optional}</small>`}
        ${(folder.adopted || folder.matched) && html`<small>${folder.adopted ? locations.adopted : locations.suggestion}</small>`}
        ${action?.(folder, assessment)}
      </div>`;
    })}
    ${report.complete && !folders.length && html`<p>${locations.empty}</p>`}
    ${(!report.complete || missing.size > 0) && html`<p>${locations.incomplete} <button type="button" onClick=${retry}>${locations.retry}</button></p>`}
  </div>`;
}

function MappingDetection({ mapping, rows, keys, edit, disabled, keysReady, report, setReport }) {
  const locations = healthMessages.locations;
  const action = useAction();
  const ranInGuide = useRef(false);
  const folders = useFolderView(mapping.setting);
  const resultRef = useRef(null);
  const retry = () => folders.reload?.(resultRef);
  const detect = () => action.run(async signal => {
    setReport(null);
    folders.reload?.();
    const result = await invoke('detect_qbit_mappings', { instance: mapping.instance }, signal);
    if (signal.aborted) return;
    setReport(result);
    if (mapping.revision !== result.revision) mapping.refresh();
  });
  useEffect(() => {
    if (mapping.autoDetect && !ranInGuide.current) {
      ranInGuide.current = true;
      detect();
    }
  }, [mapping.autoDetect]);
  useEffect(() => { if (report || action.error) reveal(resultRef.current); }, [report, action.error]);
  const stale = report && mapping.revision !== report.revision;
  return html`<button type="button" disabled=${action.busy} onClick=${detect}>${settingsCopy.detectMappings}</button>
    ${action.busy && html`<p role="status">${t('checkingCompleted')}</p>`}
    ${(report || action.error) && html`<div class="mapping-report" ref=${resultRef} tabindex="-1" aria-label=${t('mappingResults')} role="group">
      ${folders.report && html`<${DownloadLocations} report=${folders.report} retry=${retry} />`}
      <strong>${locations.samples}</strong>
      <${Notice} message=${action.error} />
      ${report && html`
      ${stale && html`<p>${t('rerunDetection')}</p>`}
      ${!report.complete && html`<p>${t('partialResults')}</p>`}
      ${report.unverified_roots.length > 0 && html`<p>${t('uncheckedSources')}${report.unverified_roots.join(t('listSeparator'))}${t('stop')}</p>`}
      ${report.mode === 'pathspace' && html`<p>${t('usesPathspace')}</p>`}
      ${report.reason && html`<p>${{
        no_completed_torrents: locations.noSamples,
        unverified_roots: t('uncertainMapping'),
        no_matches: locations.noMatches,
        time_budget: t('detectionTimeout'),
      }[report.reason]}</p>`}
      ${report.suggestions.length > 0 && html`${report.mode === 'mappings' && !disabled && !stale &&
        html`<p>${t('reviewMappings')}</p>`}
        <ul>${report.suggestions.map(row => html`<${Suggestion} key=${JSON.stringify([row.remote, row.source])}
          row=${row} rows=${rows} keys=${keys} edit=${edit} disabled=${disabled || !keysReady || stale || report.mode === 'pathspace'} />`)}</ul>`}
      `}
    </div>`}`;
}

export function MappingEditor({ mapping, rows, edit, syncRows, disabled, needsReview, setNeedsReview, acceptReview }) {
  const current = mapping.setting;
  const [report, setReport] = useState(null);
  const [accepted, setAccepted] = useState(new Map());
  function selectSuggestion(next, suggestion, previous) {
    const updated = new Map(accepted);
    if (previous) updated.set(suggestion.remote_key, { suggestion, previous, connection: report.connection });
    else updated.delete(suggestion.remote_key);
    setAccepted(updated);
    edit(next);
  }
  const applied = (row, { suggestion }) => row.remote === suggestion.remote && row.source === suggestion.source && !row.subfolder;
  const active = [...accepted.values()].filter(entry => rows.some(row => applied(row, entry)));
  useContribution(mapping.batch, active.length > 0 && !sameRows(rows, current.value), (_changes, _credentials, options) => {
    options.mapping_reviews ||= {};
    options.mapping_reviews[mapping.instance] = active[0].connection;
    if (active.some(entry => entry.connection !== active[0].connection)) throw { message: settingsCopy.downloaderConnectionEdited };
  }, () => setAccepted(new Map()));
  useLayoutEffect(() => {
    if (!mapping.connectionEdited) return;
    setReport(null);
    if (active.length) edit(rows.flatMap(row => {
      const entry = active.find(entry => applied(row, entry));
      return entry ? entry.previous : [row];
    }));
    setAccepted(new Map());
  }, [mapping.connectionEdited]);
  const base = useRef({ setting: current, revision: mapping.revision });
  const [conflicts, setConflicts] = useState([]);
  const [resolved, setResolved] = useState({});
  const [keyError, setKeyError] = useState(false);
  const [attempt, retry] = useState(0);
  const keys = new Map(Object.entries({ ...base.current.setting.remote_keys, ...current.remote_keys, ...resolved }));
  for (const row of report?.suggestions || []) keys.set(row.remote, row.remote_key);
  keys.set('', null);
  const missing = [...new Set(rows.map(row => row.remote).filter(remote => !keys.has(remote)))];
  const pending = base.current.revision !== mapping.revision;

  useEffect(() => {
    setKeyError(false);
    if (!missing.length) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const result = await invoke('qbit_mapping_keys', { remotes: missing.slice(0, 32) }, controller.signal);
        if (!controller.signal.aborted) {
          const used = new Set(rows.map(row => row.remote));
          setResolved(old => Object.fromEntries(Object.entries({ ...old, ...result }).filter(([path]) => used.has(path))));
        }
      } catch {
        if (!controller.signal.aborted) setKeyError(true);
      }
    }, 150);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [JSON.stringify(missing), attempt]);

  useLayoutEffect(() => {
    if (!pending || missing.length) return;
    const previous = base.current.setting.value;
    base.current = { setting: current, revision: mapping.revision };
    if (sameRows(rows, previous) || sameRows(rows, current.value)) {
      syncRows(current.value);
      setNeedsReview(false);
      setConflicts([]);
    } else {
      if (!sameRows(previous, current.value)) setNeedsReview(true);
      const merged = refreshMappingDraft(rows, previous, current.value, keys);
      syncRows(merged.rows);
      setConflicts(old => [...new Set([...old, ...merged.conflicts])]);
    }
  }, [mapping.revision, pending, JSON.stringify(rows), missing.length]);

  function finishReview(discard) {
    if (discard) {
      setAccepted(new Map());
      syncRows(current.value);
    }
    acceptReview();
    setConflicts([]);
    setNeedsReview(false);
  }
  return html`${mapping.connectionEdited ? html`<button type="button" disabled>${settingsCopy.detectMappings}</button>` :
      html`<${MappingDetection} mapping=${mapping} rows=${rows} keys=${keys} edit=${selectSuggestion}
      disabled=${disabled} keysReady=${!pending && !missing.length} report=${report} setReport=${setReport} />`}
    ${keyError && html`<p>${t('remotePathUnavailable')}<button type="button" onClick=${() => retry(attempt + 1)}>${t('recheckPaths')}</button></p>`}
    ${needsReview && html`<p>${settingsCopy.draftConflict}</p>
      ${conflicts.length > 0 && html`<p>${settingsCopy.mappingConflictPaths(conflicts)}</p>`}
      ${current.value.length ? html`<ul>${current.value.map(item =>
        html`<li>${item.remote} → ${item.source}${item.subfolder && '/' + item.subfolder}</li>`)}</ul>` : html`<p>${settingsCopy.noSavedMappings}</p>`}
      <button type="button" disabled=${disabled || pending} onClick=${() => finishReview(false)}>${settingsCopy.keepReviewedDraft}</button>
      <button type="button" disabled=${disabled || pending} onClick=${() => finishReview(true)}>${settingsCopy.useCurrentSettings}</button>`}
    <${MappingTable} service=${mapping.service} rows=${rows} roots=${mapping.roots} edit=${edit} disabled=${disabled} />`;
}

export function SectionChoice({ row, server, catalog, value, locked, onChange, hint, manualEntry }) {
  const caption = libraryCopy.sectionLabel(row.name, server);
  const numeric = server !== 'Jellyfin';
  const change = e => onChange(e.target.value);
  if (manualEntry && catalog && !catalog.complete) return html`<label class="field">${caption}
    <input type="text" inputmode=${numeric ? 'numeric' : 'text'} pattern=${numeric ? '[1-9][0-9]{0,17}' : undefined} aria-label=${caption} disabled=${locked}
      value=${value} onInput=${change} /></label>`;
  const kind = row.type === 'movie' ? 'movie' : 'show';
  const options = catalog?.sections.filter(s => s.type === kind) || [];
  const labels = sectionOptions(options, server);
  const selected = options.find(s => s.id === value);
  return html`${!value && catalog?.candidates?.[row.name]?.length > 1 && html`<p>${serverText(libraryCopy.pickSection, server)}</p>`}
    <label class="field">${caption}
      <select aria-label=${caption} value=${value} disabled=${locked || !catalog} onChange=${change}>
        <option value="">${!catalog || options.length ? libraryCopy.unselectedSection : libraryCopy.noSection[row.type]}</option>
        ${value && !selected && html`<option value=${value}>${libraryCopy.unavailableSection} · ${value}</option>`}
        ${options.map((s, i) => html`<option value=${s.id} title=${s.locations.join(' · ')}>${labels[i]}</option>`)}
      </select>
      ${value && html`<small>${libraryCopy.sectionId(value, selected?.locations, server)}</small>`}
      ${hint && html`<small>${hint}</small>`}
    </label>`;
}

function sectionLabel(row) {
  const plexTypes = { movie: t('movie'), show: t('tv') };
  const type = plexTypes[row.type] || row.type;
  return row.id + ' · ' + (row.title ? row.title + t('parentheses')(type) : type);
}
export function PlexPathReview({ data, provisional, suggestion, accepted, onAccept, disabled }) {
  const action = useAction();
  const [detected, selectDetected] = useState(null);
  const useDetected = detected && provisional?.warning && detected.endpoint === provisional.endpoint &&
    detected.reviewed_path === provisional.detected;
  const base = useDraftBase(Boolean(useDetected), () => selectDetected(null));
  useContribution(data.batch, useDetected, (_changes, _credentials, options) => {
    if (options.plex_review) throw {message: settingsCopy.plexReviewConflict};
    options.plex_review = detected;
    return base.guard({}, { keys: ['plex.visible_root'] });
  }, () => selectDetected(null), false, null, 'plex');
  const pair = provisional || suggestion;
  if (!pair) return null;
  return html`<p ref=${accepted ? reveal : undefined}>${serverText(provisional || accepted ? (provisional ? libraryCopy.pathAccepted : data.batch ? libraryCopy.pathSelected : libraryCopy.pathSaving) : libraryCopy.pathProposed, mediaServer(data.settings))} <code>${pair.visible_root}</code> ${t('mediaagentSees')} <code>${pair.library}</code>${provisional?.warning || provisional?.note ? '' : t('autoRecheck')}</p>
    ${provisional?.note && html`<p role="status">${provisional.note}</p>`}
    ${provisional?.warning ? html`<p role="status">${provisional.warning}</p>
      <button type="button" disabled=${disabled || action.busy || !data.file.writable || provisional.revision !== data.revision}
        onClick=${() => data.batch ? selectDetected({ endpoint: provisional.endpoint, apply_detected: true, reviewed_path: provisional.detected }) : action.run(async signal => {
          await data.save(expected_revision => invoke('save_plex_libraries', { sections: {}, expected_revision,
            endpoint: provisional.endpoint, apply_detected: true, reviewed_path: provisional.detected }, signal), { reviewedRevision: provisional.revision, check: base.guard({}, { keys: ['plex.visible_root'] }), signal });
          return t('detectedSaved');
        })}>${t('switchDetection')}</button><${Feedback} action=${action} />` :
      !provisional && !accepted && html`<button type="button" disabled=${disabled || !data.file.writable} onClick=${onAccept}>${libraryCopy.acceptPath}</button>`}`;
}

export function PlexSettings({ data, report, loading, canAdopt, editing }) {
  const server = mediaServer(data.settings);
  const plexMessages = {
    sensitive_location: t('pathExcludesToken'),
    missing_sections: t('selectPlex'),
    conflict: t('multiplePlexRoots'),
    not_indexed: t('notIndexed'),
    no_items: t('noPlexFolder'),
    limit: t('incompletePlex'),
    no_library: t('needLibrary'),
    storage_unavailable: t('storageOffline'),
    pathspace_incomplete: t('pathspacePlex'),
    pathspace: t('pathspaceManaged'),
  };
  const key = 'plex.visible_root';
  const [review, setReview] = useState(null);
  useEffect(() => { if (editing) setReview(null); }, [editing]);
  const base = useDraftBase(Boolean(review), () => setReview(null));
  const ready = canAdopt && review?.endpoint === report.endpoint && review?.path === report.visible_root;
  useContribution(data.batch, Boolean(review), ready ? (_changes, _credentials, options) => {
    if (options.plex_review) throw { message: settingsCopy.plexReviewConflict };
    options.plex_review = { endpoint: review.endpoint, sections: {}, reviewed_path: review.path, accept_suggestion: false };
    return base.guard({}, { keys: [key] });
  } : null, () => setReview(null), !ready);
  return html`<div role="group" aria-label=${serverText(t('plexResults'), server)} data-dirty=${Boolean(review)}>
    <button type="button" disabled=${editing || loading} onClick=${data.refresh}>${serverText(t('detectPlex'), server)}</button>
    <p role="status">${serverText(loading ? t('readingSections') :
      report?.status === 'matched' ? t('verifiedPlex')(report.matched_files) :
      report?.suggestion ? t('emptyLibrary') : plexMessages[report?.reason === 'empty_section' ? 'no_items' : report?.status || report?.reason] || t('unknownPlexPath'), server)}</p>
    ${report?.status === 'matched' && html`<p>${report.same_path ? t('samePath') : t('suggestedRoot')}${t('colon')}<code>${report.visible_root}</code></p>`}
    ${report?.status === 'conflict' && html`<ul>${report.conflicts.map(row => html`<li>
      <code>${row.visible_root}</code> ${t('samplePath')}<code>${row.example}</code></li>`)}</ul>`}
    ${report && !report.complete && html`<p>${report.reason === 'timeout' ? libraryCopy.sectionTimeout : libraryCopy.incompleteSections}</p>`}
    ${Object.entries(report?.libraries || {}).map(([name, match]) => html`<p>${name} → ${match.title}</p>`)}
    ${(data.settings['library.libraries']?.value || []).filter(row => row.plex_section).map(row => {
      const section = report?.sections?.find(s => s.id === String(row.plex_section));
      return html`<p>${row.name} → ${section ? sectionLabel(section) : row.plex_section}</p>`;
    })}
    ${review && !ready && html`<button type="button" onClick=${() => setReview(null)}>${settingsCopy.discardDraft}</button>`}
    ${!editing && canAdopt && html`<button type="button"
      disabled=${Boolean(lockReason(data.settings[key], data.file))}
      onClick=${() => setReview(ready ? null : { endpoint: report.endpoint, path: report.visible_root })}>${ready ? settingsCopy.selectedDetection : settingsCopy.adoptDetection}</button>`}
    </div>`;
}

export function TmmSource({ onOpen, data, connection, connectionEdited }) {
  const key = 'tmm.visible_root';
  const { settings, status } = connection;
  const item = status.integrations.find(service => service.kind === 'tmm');
  const row = settings[key];
  const saved = item?.data_sources;
  const [draft, setDraft] = useState(null);
  const [cleared, setCleared] = useState(false);
  const kinds = ['movie', 'tv'];
  const initialPaths = { movie: '', tv: '', ...saved };
  const paths = draft ?? initialPaths;
  function editPath(kind, value) {
    const next = { ...paths, [kind]: value };
    setCleared(!next.movie && !next.tv);
    setDraft(kinds.some(k => next[k] !== initialPaths[k]) ? next : null);
  }
  const action = useAction();
  const sources = Object.fromEntries(Object.entries(paths).filter(([, value]) => value));
  const inspect = Boolean(paths.movie || paths.tv);
  const preview = useLoad(signal => inspect
    ? invoke('inspect_tmm_source', { path: paths.movie, tv_path: paths.tv }, signal)
    : Promise.resolve(null), [paths.movie, paths.tv, data.revision, inspect]);
  const mapping = !preview.loading && preview.value?.input === paths.movie && preview.value.tv_input === paths.tv
    && preview.value.revision === data.revision && preview.value;
  const locked = connectionEdited || !data.file.writable || row?.locked || (!item?.path_managed && row?.override);
  const confirmed = item?.path_confirmed && draft === null;
  const form = useRef(null);
  useLayoutEffect(() => {
    if (action.error || action.conflict) form.current?.querySelector('[role="alert"]')?.scrollIntoView({block: 'nearest'});
  }, [action.error, action.conflict]);
  function clear() { setDraft(null); setCleared(false); }
  const base = useDraftBase(draft !== null, clear, settings);
  const guard = value => base.guard({ [key]: value }, { tables: ['library', 'tmm'] });
  useContribution(data.batch, draft !== null, (_changes, _credentials, options) => {
    options.tmm_source = sources;
    return guard(mapping.root);
  }, clear, !mapping || locked, form, 'tmm');
  const storedRoot = row?.value;
  const useStored = !inspect && draft === null && (storedRoot || item?.path_managed);
  function confirm(event) {
    event.preventDefault();
    if ((!mapping && !useStored && !item?.path_managed) || locked || action.busy) return;
    action.run(async signal => {
      const result = await data.save(expected_revision => useStored || item?.path_managed
        ? invoke('confirm_tmm_path', {expected_revision}, signal)
        : request('/api/settings/page', {page: 'media', changes: {}, expected_revision, tmm_source: sources}, signal),
        { check: guard(mapping?.root || storedRoot), signal });
      clear();
      return (result.notices || []).join(" ");
    });
  }
  function restoreLibraryWide() {
    action.run(async signal => {
      await data.save(expected_revision => invoke('confirm_tmm_path', {clear: true, expected_revision}, signal), { check: guard(null), signal });
    });
  }

  return html`<details onToggle=${e => {
    onOpen?.(e.currentTarget.open);
    if (e.currentTarget.open) form.current?.scrollIntoView({block: 'nearest'});
  }}>
    <summary>${tmmSourceCopy.advanced} · ${fieldLabels[key]} ${(storedRoot || item?.path_managed) && html`<span>${Object.values(saved || {}).join(t('listSeparator')) || storedRoot || item.path_managed} · ${item?.path_confirmed ? tmmSourceCopy.confirmed : tmmSourceCopy.unverified}</span>`}</summary>
    <form ref=${form} aria-label=${fieldLabels[key]} onSubmit=${confirm} data-key=${key} data-dirty=${draft !== null} aria-busy=${action.busy}><fieldset><legend>${fieldLabels[key]}</legend>
    <p>${tmmSourceCopy.help}</p>
    ${!item?.path_managed && kinds.map(kind => html`<label class="field">${tmmSourceCopy.sourceLabel[kind]}
      <input value=${paths[kind]} placeholder=${tmmSourceCopy.placeholder[kind]} onInput=${e => editPath(kind, e.currentTarget.value)}
        disabled=${locked || action.busy || data.batch?.action.busy} /></label>`)}
    ${item?.cleanup_paths?.map(path => html`<p role="status">${tmmSourceCopy.cleanup(path)}</p>`)}
    ${mapping && mapping.mappings.map(m => html`<p>${tmmSourceCopy.mapping(m.source,
      m.library === 'Movies' && m.type === 'movie' ? tmmSourceCopy.movie :
      m.library === 'TV' && m.type === 'tv' ? tmmSourceCopy.tv : m.library)}</p>`)}
    <${Notice} message=${cleared && !inspect ? tmmSourceCopy.empty : preview.error || !preview.loading && preview.value?.error} />
    <small>${tmmSourceCopy.verifyHelp}</small></fieldset>
    <button type="submit"
      disabled=${(!mapping && !useStored && !item?.path_managed) || locked || action.busy || data.batch?.action.busy || confirmed || (draft === null && data.batch?.dirty)}>${tmmSourceCopy.confirm}</button>
    ${(storedRoot || item?.path_confirmed) && html`<button type="button" disabled=${locked || action.busy || draft !== null || data.batch?.dirty}
      onClick=${restoreLibraryWide}>${tmmSourceCopy.restore}</button>`}
    <${Feedback} action=${{ ...action, error: tmmSourceCopy.feedback(action.error) }} /></form></details>`;
}

export function TestScrape({ onMetadata, explained, availability, allowed, draftPending, libraryWide }) {
  const action = useAction();
  const [confirming, confirm] = useState(false);
  const [latest, setLatest] = useState(null);
  const question = libraryWide ? settingsCopy.testScrapeWideQuestion : settingsCopy.testScrapeQuestion;
  const message = latest && tmmSourceCopy.result(latest.status);
  const mentioned = explained || confirming || !!message?.includes(metadataFile);
  useLayoutEffect(() => {
    onMetadata(mentioned);
    return () => onMetadata(false);
  }, [mentioned]);
  const opened = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const result = await invoke('scrape_test_status', {}, controller.signal);
        if (controller.signal.aborted) return;
        setLatest(result);
        if (result?.status !== 'queued') return;
      } catch { if (controller.signal.aborted) return; }
      timer = setTimeout(refresh, 1000);
    }
    refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [latest?.status === 'queued']);
  const reason = { unsupported: settingsCopy.testScrapeLocal, no_items: settingsCopy.testScrapeEmpty,
    storage_unavailable: settingsCopy.testScrapeOffline }[availability] || (!allowed && settingsCopy.testScrapePermission);
  function run() {
    confirm(false);
    action.run(async signal => {
      const result = await invoke('test_tmm_scrape', {}, signal);
      opened.current = true;
      setLatest(result);
    });
  }
  return html`<div><button type="button" disabled=${draftPending || action.busy || latest?.status === 'queued' || confirming || !!reason || availability !== 'ready'}
    onClick=${() => confirm(true)}>${settingsCopy.testScrape}</button>
    ${reason && html`<p>${reason}</p>`}
    ${confirming && html`<div ref=${reveal} class="panel" role="group" aria-label=${settingsCopy.confirmTestScrape}>
      <p>${metadataText(question, explained)}</p>
      <button type="button" disabled=${draftPending || !!reason} onClick=${run}>${settingsCopy.confirmTestScrape}</button>
      <button type="button" onClick=${() => confirm(false)}>${t('cancel')}</button></div>`}
    ${latest && html`<p role="status" key=${latest.status} ref=${opened.current ? reveal : undefined}>${message ? metadataText(message, explained || confirming) : latest.message} ${latest.folder}
      ${latest.status === 'queued' && latest.owner && html`<a href=${'#/workbench/jobs/' + encodeURIComponent(latest.owner)}>${settingsCopy.openQueuedTask}</a>`}</p>`}
    <${Feedback} action=${action} /></div>`;
}
