import { equalValue, useDraftBase } from './draft-base.js';
import { html, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke, request } from '../api.js';
import { fieldLabels, healthMessages, label, libraryCopy, settingsCopy, serviceName, serviceTypes,
  mediaServer, serverText, t, credentialHelp, plexReasons } from '../strings.js';
import { Disclosure, Notice, reveal, settingsHref } from '../ui.js';
import { Feedback, RedirectPrompt, parseField, sameFieldInput, servicePrefix, sourceNames, useAction, useLoad } from './fields.js';
import { FolderChoice } from './folder-browser.js';
import { DownloadLocations, MappingTable, PlexPathReview, PlexSettings, SectionChoice, useFolderView } from './services.js';
import { useConnectionDraft, useContribution, useDraftView } from './page-draft.js';
import { credentialTargetKeys, privateFields } from './secrets.js';

const examples = { qbittorrent: 'http://qbittorrent:8080', plex: 'http://plex:32400',
  transmission: 'http://transmission:9091', deluge: 'http://deluge:8112',
  jellyfin: 'http://jellyfin:8096', emby: 'http://emby:8096',
  tmm: 'http://tmm:7878', tmdb: 'https://api.themoviedb.org/3' };

export function DownloadFolder({ data, instance, remote, local, caption, idle, chosen, choose, unavailable }) {
  const action = useAction();
  const selected = chosen || local;
  const clear = () => choose(null);
  const base = useDraftBase(Boolean(chosen), clear);
  useContribution(null, Boolean(chosen), null, clear, false, null, instance && servicePrefix('qbittorrent', instance));
  function select(path) {
    choose(path);
    if (!instance) adopt(path);
  }
  function adopt(path) {
    action.run(async signal => {
      await data.save(expected_revision => invoke('adopt_download_folder', { path, instance, remote, expected_revision }, signal),
        { signal, check: base.guard({}, {
          tables: instance ? credentialTargetKeys('qbittorrent', instance) : ['sources', 'mount_markers'],
        }) });
      clear();
      return settingsCopy.savedDownloadFolder;
    });
  }
  const controls = html`<div data-dirty=${Boolean(chosen)}>${chosen && html`<p tabindex="-1" ref=${reveal}>${settingsCopy.downloadChoice(remote, chosen)}</p>`}
    ${selected && html`<button type="button" disabled=${action.busy || !data.file.writable || unavailable}
    ref=${!instance && !action.busy ? reveal : null} onClick=${() => adopt(selected)}>${settingsCopy.adoptDownloadFolder}</button>`}
    ${(!local || chosen) &&
    html`<${FolderChoice} caption=${caption} disabled=${action.busy || !data.file.writable} onChoose=${select} />`}
    <${Feedback} action=${action} /></div>`;
  return idle && !selected ? html`<${Disclosure} title=${settingsCopy.setDownloadFolder}>${controls}<//>` : controls;
}

function DownloadPaths({ row, data, version, unavailable }) {
  const [choices, setChoices] = useState(new Map());
  const copy = healthMessages.locations;
  const key = servicePrefix('qbittorrent', row.name) + '.mappings';
  const view = useFolderView(data.batch && data.settings[key]);
  const [attempt, retry] = useState(0);
  const resultRef = useRef(null);
  const destination = useRef(null);
  const result = useLoad(async signal => {
    const report = await invoke('detect_qbit_mappings', { instance: row.name, setup: true }, signal);
    if (!report.complete && !report.folders.length) throw new Error(copy.incomplete);
    return report;
  }, [row.name, version, attempt], true);
  const report = result.error ? { folders: [], ...result.value, complete: false } : result.value;
  function reload(ref) {
    destination.current = ref;
    // A manual retry must pick up settings changed outside this page, too.
    if (ref) data.refresh();
    else retry(n => n + 1);
  }
  useLayoutEffect(() => {
    if (!view) return;
    view.report = report;
    view.reload = reload;
    view.listeners.forEach(update => update());
    return () => { delete view.reload; delete view.report; };
  }, [view, result]);
  useLayoutEffect(() => {
    if (!result.loading && destination.current) {
      reveal(destination.current.current);
      destination.current = null;
    }
  }, [result]);
  function action(folder, assessment) {
    if (data.batch) return assessment.affected > 0 &&
      html`<a href=${settingsHref({page: 'downloader', field: key})}>${copy.review}</a>`;
    const id = assessment.location_id;
    const chosen = choices.get(id)?.path;
    const blocked = assessment.missing || folder.adopted || assessment.state === 'unreadable' || report.pathspace || data.settings[key]?.locked;
    if (blocked && !chosen) return null;
    function choose(path) {
      setChoices(previous => {
        const next = new Map(previous);
        if (path) next.set(id, { remote: folder.remote, path });
        else next.delete(id);
        return next;
      });
    }
    return html`<${DownloadFolder} data=${data} instance=${row.name} remote=${folder.remote} local=${folder.local}
      chosen=${chosen} choose=${choose} unavailable=${unavailable || blocked || result.loading || result.error}
      idle=${assessment.state === 'unused'} caption=${copy.choose} />`;
  }
  return html`<div aria-label=${t('downloadFolders')} ref=${resultRef} tabindex="-1">
    ${result.loading && html`<p role="status">${copy.checking}</p>`}
    ${report && html`<${DownloadLocations} service=${serviceName(row)} report=${report} choices=${choices} retry=${() => reload(resultRef)} action=${action} />`}</div>`;
}

function PlexRetry({ error }) {
  return error && html`<p class="notice" role="alert" tabindex="-1" ref=${reveal}>${error} ${libraryCopy.retrySections}</p>`;
}

function PlexChoices({ data, catalog, provisional, discardedPlexRevision, fresh, connectionEdited, pathEdited }) {
  const [edit, setEdit] = useState(null);
  const server = mediaServer(data.settings);
  const draft = edit?.sections;
  const accepted = edit?.accepted;
  const action = useAction();
  const returnedError = !data.batch && action.error;
  const errorField = useRef(null);
  useLayoutEffect(() => {
    if (!returnedError || !errorField.current) return;
    errorField.current.querySelector('select')?.focus({ preventScroll: true });
    errorField.current.scrollIntoView({ block: 'center' });
  }, [returnedError]);
  const libraries = data.settings['library.libraries'];
  const rows = libraries.value;
  const readonly = libraries.locked || !data.file.writable;
  const suggestions = fresh && !libraries.locked && discardedPlexRevision !== catalog.revision
    ? catalog.suggested : {};
  function change(row, value) {
    if (returnedError) action.closeReview();
    const next = { ...draft, [row.name]: value || null };
    if (!Object.hasOwn(suggestions, row.name) && value === (row.plex_section ?? '')) delete next[row.name];
    setEdit(Object.keys(next).length ? { catalog, sections: next } : null);
  }
  // Preview suggestions when clean. During a manual edit both detection and
  // saving use exactly the same per-library changes.
  const sections = draft ?? suggestions;
  const selection = JSON.stringify(sections);
  const serverChanged = edit && edit.catalog.endpoint !== catalog.endpoint;
  const unavailable = draft && edit.catalog !== catalog && Object.entries(draft).some(([name, id]) =>
    !Object.hasOwn(catalog.choices, name) || id && !catalog.choices[name].includes(id));
  const canDetect = fresh && !serverChanged && !unavailable;
  const detection = useLoad(async signal => {
    if (!canDetect) return null;
    const report = await invoke('detect_plex_paths', { sections, endpoint: catalog.endpoint }, signal);
    if (report.endpoint === catalog.endpoint && report.revision !== catalog.revision) {
      // Refresh once for a new edit. A stale recheck must not restart discovery.
      if (edit?.catalog === catalog) data.refresh();
      throw new Error(settingsCopy.reviewChanged);
    }
    return { catalog, selection, report };
  }, [catalog, selection, canDetect]);
  const reply = detection.value;
  const current = canDetect && !detection.loading && reply?.catalog === catalog && reply.selection === selection ? reply.report : null;
  const stale = detection.code === 'configuration_changed' || current && current.endpoint !== catalog.endpoint;
  // Path detection enumerates sections again and resolves the submitted IDs.
  const removed = unavailable || !stale && current?.complete && Object.entries(sections).some(
    ([name, id]) => id && current.libraries[name]?.section !== id);
  const menu = current?.complete && !stale ? { ...catalog, sections: current.sections } : catalog;
  const report = stale || removed ? null : current;
  const hasChoice = Object.keys(sections).length > 0;
  const suggested = hasChoice && !draft && data.file.writable && !detection.error;
  const choosing = Boolean(draft) || suggested;
  const changed = choosing ||
    (!provisional && report?.status === 'matched' && (report.same_path ? report.current != null : report.current !== report.visible_root));
  const pathChanged = accepted && report && (accepted.reviewed_path !== report.suggestion?.visible_root ||
    !equalValue(accepted.reviewed_sections, report.reviewed_sections));
  const issue = serverChanged ? libraryCopy.serverChanged : removed ? libraryCopy.sectionChanged :
    pathChanged && settingsCopy.plexReviewChanged;
  function review(acceptance) {
    return acceptance || { endpoint: catalog.endpoint, sections,
      reviewed_path: !choosing && report?.status === 'matched' ? report.visible_root : null, accept_suggestion: false };
  }
  function acceptPath() {
    const snapshot = { endpoint: report.endpoint, sections, reviewed_sections: report.reviewed_sections,
      reviewed_path: report.suggestion.visible_root, accept_suggestion: true };
    setEdit({ catalog, accepted: snapshot });
    if (!data.batch) save(snapshot);
  }
  const ready = report && !pathChanged;
  function adoptSuggestions() {
    if (!draft && !data.batch) { save(review()); return; }
    setEdit({ catalog, sections: { ...suggestions, ...draft } });
  }
  function clearChoices() { setEdit(null); action.closeReview(); }
  const contribute = Boolean(edit || data.batch && choosing);
  const base = useDraftBase(edit, clearChoices);
  function plexGuard() {
    const check = base.guard({}, { keys: ['plex.visible_root', ...(hasChoice ? ['library.libraries'] : [])] });
    return effective => {
      check(effective);
      // A section must be reviewed against the catalog for the revision being saved.
      if (effective.revision !== catalog.revision) throw { code: 'configuration_changed', message: settingsCopy.reviewChanged };
    };
  }
  useContribution(data.batch, contribute, ready ? (_changes, _credentials, options) => {
    if (options.plex_review) throw { message: serverText(settingsCopy.waitForPlexPath, server) };
    options.plex_review = review(accepted);
    return plexGuard();
  } : null, clearChoices, !ready, null, edit ? 'plex' : null, !edit);
  function save(acceptance) {
    action.run(async signal => {
      const fields = review(acceptance);
      try {
        await data.save(expected_revision => invoke('save_plex_libraries', { ...fields, expected_revision }, signal),
          { check: plexGuard(), signal });
      } catch (error) {
        if (acceptance?.accept_suggestion) setEdit(null);
        throw error;
      }
      clearChoices();
      return t('librariesSaved');
    });
  }
  return html`<form aria-label=${serverText(t('plexLibraries'), server)} hidden=${connectionEdited} data-dirty=${contribute}
    onSubmit=${e => { e.preventDefault(); if (data.batch) data.batch.submit(null); else if (draft && report) save(); }}><fieldset disabled=${!fresh || stale || action.busy || !data.file.writable}>
    ${rows.map(row => {
      const { name } = row;
      const match = catalog.libraries[name];
      const edited = draft && Object.hasOwn(draft, name);
      if (match?.indexed && !edited) return html`<p>${name} · ${libraryCopy.plexMatch(match, server)}</p>`;
      const saved = row.plex_section ?? '';
      const preview = suggested && Object.hasOwn(suggestions, name);
      // During manual edits show exactly the changes that will be submitted, including clears.
      const value = edited ? draft[name] ?? '' : preview ? suggestions[name] : readonly && match ? match.section : saved;
      const showError = returnedError && name === Object.keys(sections)[0];
      return html`<div ref=${showError ? errorField : null}>
          <${SectionChoice} server=${server} row=${row} catalog=${menu} value=${value} locked=${libraries.locked || serverChanged}
            hint=${readonly && match && !edited ? libraryCopy.plexMatch(match, server) : preview && (data.batch ? settingsCopy.plexSuggestionUnsaved : libraryCopy.guideSection)}
            onChange=${value => change(row, value)} />
          ${showError && html`<${Notice} message=${returnedError} />`}
        </div>
        ${saved && value === saved && !catalog.choices[name]?.includes(saved) && html`<button type="button" disabled=${libraries.locked || serverChanged}
            onClick=${() => change(row, '')}>${libraryCopy.removeSection(name)}</button>`}`;
    })}
    ${issue && html`<p role="alert" tabindex="-1" ref=${reveal}>
      ${serverText(issue, server)}
      ${serverChanged && data.settings['plex.url']?.value}
      <button type="button" onClick=${clearChoices}>${libraryCopy.resetSections}</button></p>`}
    ${hasChoice && !data.file.writable ? html`<${Notice} message=${serverText(settingsCopy.plexReadOnly, server)} />` :
      html`<${PlexRetry} error=${stale ? serverText(settingsCopy.plexReviewChanged, server) : detection.error} />`}
    <p role="status">${detection.loading ? t('checkingLibrary') : !provisional && report?.status === 'matched'
      ? html`${serverText(t('plexSees'), server)} <code>${report.visible_root}</code> ${t('mediaagentSees')} <code>${data.settings['library.path']?.value}</code> ✓`
      : report?.suggestion || provisional ? '' : serverText(plexReasons[report?.reason === 'empty_section' ? 'no_items' : report?.status] || '', server)}</p>
    <${PlexPathReview} data=${data} provisional=${provisional} suggestion=${report?.suggestion} accepted=${ready && accepted}
      onAccept=${acceptPath} disabled=${choosing || !report || data.settings['plex.visible_root']?.locked} />
    ${(changed && !edit && (!data.batch || hasChoice) || draft && Object.keys(suggestions).some(name => !Object.hasOwn(draft, name))) &&
      html`<button type="button" disabled=${!report} onClick=${adoptSuggestions}>${settingsCopy.useDetection}</button>`}
    ${draft && !data.batch && html`<button type="submit" disabled=${!report}>${t('saveSections')}</button>`}
    </fieldset><${Feedback} action=${returnedError && hasChoice ? { ...action, error: null } : action} /></form>
    ${data.batch && html`<details><summary>${settingsCopy.detectionDetails}</summary>
      <${PlexSettings} data=${data} report=${report || catalog} loading=${detection.loading}
        canAdopt=${changed && !choosing} editing=${connectionEdited || pathEdited} /></details>`}`;
}

export function PlexLibraries({ row, data, version, discoveryRevision, provisional, discardedPlexRevision, checking, connectionEdited, pathEdited }) {
  const catalog = useLoad(async signal => ({
    ...await invoke('list_plex_sections', {}, signal), version
  }), [version], true);
  // Keep the last catalog mounted, but never check a draft against an earlier connection.
  const current = !checking && !catalog.loading && catalog.value?.version === version;
  const error = catalog.error || (current && (discoveryRevision !== data.revision ||
    catalog.value.revision !== data.revision) && settingsCopy.reviewChanged);
  const fresh = !connectionEdited && current && !error &&
    (row.status === 'connected' || row.choose_libraries);
  return html`<${PlexRetry} error=${error} />
    ${catalog.value && html`<${PlexChoices} pathEdited=${pathEdited} connectionEdited=${connectionEdited} catalog=${catalog.value}
      fresh=${fresh} discardedPlexRevision=${discardedPlexRevision} data=${data} provisional=${provisional} />`}`;
}

const advancedFields = {
  qbittorrent: ['category'], tmm: ['request_timeout', 'timeout', 'pending_wait_minutes'], plex: ['visible_root'],
};

export function ServiceCard({ row: result, data, connection, version, discovered, onConnectionEdit, onTestFailed, checking }) {
  const { kind, name } = result;
  const prefix = servicePrefix(kind, name);
  const dependent = useConnectionDraft(data.batch, prefix);
  const [touched, setTouched] = useState(new Set());
  const [replaceEnv, replace] = useState(false);
  const [endpointDirty, setEndpointDirty] = useState(false);
  const [selected, select] = useState(null);
  const [mappings, editMappings] = useState(null);
  const [draftName, editName] = useState('');
  const lockPrefix = servicePrefix(kind, draftName || name);
  const locked = key => data.settings[lockPrefix + '.' + key]?.locked || data.locked_paths.includes(lockPrefix + '.' + key);
  const urlLocked = !!dependent || locked('url');
  const newDownloader = kind === 'qbittorrent' && !result.configured;
  const creationLocked = newDownloader && urlLocked;
  const [ack, setAck] = useState(null);
  const form = useRef(null);
  const action = useAction();
  // Keep edits when switching names, but a disabled field cannot opt a candidate into page Save.
  const editable = key => !newDownloader || key === 'name' ||
    !locked(privateFields[kind].includes(key) ? key + '_file' : key);
  const dirty = [...touched].some(editable) || mappings !== null && editable('mappings');
  const { row, settings: rows, status } = useDraftView(connection, dirty);
  const stored = key => rows[prefix + '.' + key];
  const item = status.integrations.find(i => i.kind === kind && i.name === name);
  const types = serviceTypes[kind];
  const initial = (row.configured && (stored('type')?.value || item?.type)) || row.type || kind;
  const type = selected || initial;
  const switching = type !== initial;
  const title = serviceName({ kind, type });
  const help = t('serviceChoice');
  const readOnlyDownloader = kind === 'qbittorrent' && type !== kind;
  const advanced = readOnlyDownloader ? [] : advancedFields[kind] || [];
  const privateKeys = type === 'deluge' ? ['password'] : privateFields[kind];
  const existing = key => !switching && item?.credentials?.[key]?.status === 'set';
  const replacing = switching && privateFields[kind].some(key => item?.credentials?.[key]?.status === 'set');
  const anonymous = type === 'qbittorrent' && !switching && item?.credentials?.username?.status === 'not_required' && !row.needs_login;
  const connected = !endpointDirty && result.status === 'connected';
  const showDownloadHints = kind === 'qbittorrent' && row.configured;
  function changed(event) {
    const input = event.target;
    if (!form.current) return;
    if (input.name === 'type') {
      if (input.value === type) return;
      const other = input.value !== initial;
      const keep = new Set(touched.has('name') ? ['name'] : []);
      if (other) keep.add('type');
      select(other ? input.value : null);
      setTouched(keep);
      replace(false);
      setAck(null);
      editMappings(null);
      setEndpointDirty(other);
      onConnectionEdit?.(other ? input.value : null);
      return;
    }
    const fields = new FormData(form.current);
    const next = new Set(touched);
    if (input.name === 'name') editName(input.value);
    if (input.name) {
      const original = input.name === 'url' ? address : input.name === 'name' ? name :
        input.type === 'password' ? '' : stored(input.name)?.value ?? (input.name === 'include_adult' ? false : '');
      const value = input.name === 'name' ? input.value || name : input.value;
      if (sameFieldInput(value, original, stored(input.name)?.type)) next.delete(input.name);
      else next.add(input.name);
      setTouched(next);
    }
    if (['plex', 'qbittorrent', 'tmm'].includes(kind)) {
      const connectionChanged = switching || next.has('url') || privateKeys.some(key => fields.get(key));
      setEndpointDirty(Boolean(connectionChanged));
      onConnectionEdit?.(connectionChanged ? type : null);
    }
  }
  const urlEnv = stored('url_env')?.value || item?.settings.url_env;
  const fromEnv = key => stored(key + '_env')?.reference_id && !stored(key + '_file')?.reference_id;
  const configuredUrl = !stored('url')?.default && stored('url')?.value;
  const candidates = (row.candidates || []).filter(url => (row.candidate_types?.[url] || initial) === type);
  const originalAddress = configuredUrl || item?.settings.url || row.address || (kind === 'tmdb' ? examples.tmdb : '');
  const address = switching ? (candidates.length === 1 ? candidates[0] : '') : originalAddress;
  const example = examples[type] || 'http://nas:8080';
  function chooseAddress(url) {
    const input = form.current.elements.namedItem('url');
    input.value = url;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.focus();
  }
  const localTmm = kind === 'tmm' && stored('executable')?.value && !item?.settings.url && !urlEnv;
  function collect() {
    const fields = new FormData(form.current);
    const settings = {};
    if (types && (switching || !row.configured && type !== kind)) settings.type = type;
    if (switching) settings.url = fields.get('url');
    for (const key of ['url', ...advanced]) {
      if (row.configured && !touched.has(key)) continue;
      const value = fields.get(key);
      if (key === 'url' && (row.configured || kind === 'tmdb' && !stored('url')?.default) && value === address) continue;
      if (key !== 'url' && fields.has(key) && !value && stored(key)?.value && data.batch) settings[key] = null;
      if (value && (key === 'url' || value !== String(stored(key)?.value ?? ''))) {
        settings[key] = parseField(value, stored(key)?.type);
      }
    }
    if (kind === 'tmdb' && fields.has('include_adult') && (!row.configured || touched.has('include_adult'))) {
      const adult = fields.get('include_adult') === 'true';
      if (adult !== (stored('include_adult')?.value ?? false)) settings.include_adult = adult;
    }
    if (mappings !== null && !locked('mappings')) settings.mappings = mappings;
    const values = Object.fromEntries(privateKeys.filter(key => fields.get(key)).map(key => [key, fields.get(key)]));
    if (type === 'transmission' && (!row.configured || switching) && !!values.username !== !!values.password) {
      throw { message: help.anonymous };
    }
    const instance = fields.get('name') || name;
    return { kind, name: instance, settings, values };
  }
  function clear() {
    form.current?.reset();
    setTouched(new Set());
    select(null);
    setAck(null); replace(false); editMappings(null); editName('');
    setEndpointDirty(false); onConnectionEdit?.(null);
  }
  const base = useDraftBase(dirty, clear, rows);
  function guard(instance, settings, values) {
    const target = servicePrefix(kind, instance);
    return base.guard(Object.fromEntries(Object.entries(settings).map(([key, value]) => [target + '.' + key, value])),
      { tables: [target], bound: Object.keys(values).length ? credentialTargetKeys(kind, instance) : [],
        creating: !row.configured && kind === 'qbittorrent' ? [target] : [] });
  }
  const editor = useContribution(data.batch, dirty, (changes, credentials) => {
    if (!form.current.reportValidity()) throw { message: settingsCopy.serviceRequired };
    const { name: instance, settings, values } = collect();
    if (!row.configured && kind === 'qbittorrent' && !/^[a-zA-Z0-9_-]{1,32}$/.test(instance)) throw {message: settingsCopy.unusedDownloaderName};
    const target = servicePrefix(kind, instance);
    for (const [field, value] of Object.entries(settings)) changes[target + '.' + field] = value;
    if (Object.keys(values).length) credentials.push({ kind, name: instance, values });
    return guard(instance, settings, values);
  }, connection.onAdded || clear, creationLocked, form);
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
      return [t('connectedSaved'), ...(result.notices || [])].join(' ');
    });
  }
  useLayoutEffect(() => {
    form.current.reset();
    if (types) form.current.elements.namedItem('type').value = type;
  }, [rows, originalAddress]);
  return html`<form ref=${form} data-service=${kind} aria-label=${title + t('connectionSettings')} onInput=${changed} onChange=${changed} data-dirty=${dirty}
    onSubmit=${e => { e.preventDefault(); if (data.batch) data.batch.submit(null); else submit(null); }}>
    <fieldset disabled=${!data.file.writable || action.busy}>
    ${types && html`<label class="field" data-key=${prefix + '.type'}>${help[kind]}
      <select aria-label=${help[kind]} name="type" value=${type} disabled=${urlLocked || !!urlEnv || locked('type')}>
        ${Object.entries(types).map(([key, label]) => html`<option value=${key}>${label}</option>`)}
      </select>
      ${readOnlyDownloader && html`<small>${help[type]} ${help.readonly}</small>`}
      ${switching && row.configured && html`<small>${help.change}</small>`}</label>`}
    ${dependent && html`<p>${settingsCopy.retargetDraft} <button type="button" onClick=${() => dependent.current.reset()}>${settingsCopy.discardDraft}</button></p>`}
    <label class="field" data-key=${prefix + '.url'}>${fieldLabels.url}
      ${urlEnv ? html`<small>${settingsCopy.deploymentValue}</small>` :
        html`<input key=${type} aria-label=${fieldLabels.url} type="url" name="url" required=${!localTmm} disabled=${urlLocked}
          placeholder=${settingsCopy.example(example)} defaultValue=${address} />
          <small>${t('connectionAddress')(example)}</small>`}</label>
    ${!row.address && candidates.length > 0 && html`<div class="field">${settingsCopy.candidateAddresses}
      ${candidates.map(url => html`<button type="button" disabled=${urlLocked} onClick=${() => chooseAddress(url)}>${url}</button>`)}
    </div>`}
      ${!anonymous && privateKeys.map(key => html`<label class="field" key=${type + key} data-key=${prefix + '.' + key + (fromEnv(key) && !replaceEnv && !switching ? '_env' : '_file')}>
        ${label('credentialField', key)}
        ${fromEnv(key) && !replaceEnv && !switching ? html`<small>${settingsCopy.deploymentValue}</small>` :
          html`<input aria-label=${label('credentialField', key)} type="password" autocomplete="new-password" placeholder=${existing(key) ? settingsCopy.storedCredential : undefined} name=${key}
            required=${replacing || (!row.configured || switching) && (type === 'deluge' || !['resource_source', 'qbittorrent'].includes(kind))}
            disabled=${!!dependent || locked(key + '_file')} />
            <small>${existing(key) ? t('keepCredential') : !readOnlyDownloader && serverText(credentialHelp[kind]?.[key] || '', title)}</small>`}</label>`)}
    ${kind === 'tmm' && stored('executable')?.value && html`<p>${settingsCopy.tmmExecutable} <code>${stored('executable').value}</code></p>`}
    <details><summary>${settingsCopy.advanced}</summary>
      ${data.batch && !switching && privateKeys.some(fromEnv) && html`
        <button type="button" onClick=${() => replace(!replaceEnv)}>${settingsCopy.replace}</button>
        <small>${settingsCopy.newCredentialHelp}</small>`}
      ${kind === 'qbittorrent' && html`<label class="field">${settingsCopy.downloaderName}<input name="name" defaultValue=${name}
        disabled=${row.configured} maxlength="32" /><small>${settingsCopy.downloaderNameHelp}</small></label>
        ${(mappings !== null || (data.batch ? !row.configured : connected && item?.verified)) && html`<p>${settingsCopy.manualFolderHelp}</p><${MappingTable} service=${title} rows=${mappings ?? stored('mappings')?.value ?? []} roots=${sourceNames(data)}
          edit=${next => editMappings(equalValue(next, stored('mappings')?.value || []) ? null : next)} disabled=${locked('mappings')} />`}`}
      ${Object.keys(row.environment || {}).length > 0 && html`<details><summary>${t('technicalDetails')}</summary><p>${Object.values(row.environment).join(t('listSeparator'))}</p></details>`}
      ${advanced.map(key => html`<label class="field" key=${type + key} data-key=${prefix + '.' + key}>
        ${serverText(fieldLabels[prefix + '.' + key] || fieldLabels[key] || key, title)}
        <input name=${key} defaultValue=${switching ? '' : stored(key)?.value ?? ''} disabled=${locked(key)} />
        <small>${key === 'visible_root' ? (kind === 'plex' ? settingsCopy.plexFolderHelp : settingsCopy.symlinkVisibility) :
          key === 'pending_wait_minutes' ? settingsCopy.tmmWaitHelp : key === 'category' ? settingsCopy.categoryHelp : t('waitSeconds')}</small></label>`)}
      ${kind === 'tmdb' && html`<label class="field" data-key="tmdb.include_adult">${fieldLabels.include_adult}<select name="include_adult" aria-label=${fieldLabels.include_adult}
        defaultValue=${String(stored('include_adult')?.value ?? false)} disabled=${stored('include_adult')?.locked}>
        <option value="false">${t('off')}</option><option value="true">${t('on')}</option></select><small>${settingsCopy.adultHelp}</small></label>`}
    </details>
    ${discovered && html`<button type="button" class="primary" disabled=${creationLocked || checking} onClick=${() => data.batch.submitEditor(editor)}>${settingsCopy.testAndAddDownloader}</button>`}
    ${!data.batch && html`<button type="submit" class="primary" disabled=${creationLocked}>${t('testSave')}</button>`}
    <${RedirectPrompt} redirect=${{ pending: ack, clear: () => setAck(null) }} confirm=${submit} busy=${action.busy} />
    </fieldset><${Feedback} action=${action} /></form>
    ${!endpointDirty && showDownloadHints && html`<${DownloadPaths} row=${row} data=${data} version=${version} unavailable=${checking || !connected || !data.batch && !item?.verified} />`}
    ${endpointDirty && (kind !== 'qbittorrent' || showDownloadHints) && html`<p role="status">${{ plex: serverText(settingsCopy.plexConnectionEdited, title), tmm: settingsCopy.tmmConnectionEdited, qbittorrent: settingsCopy.downloaderConnectionEdited }[kind]}</p>`}
    ${data.batch && row.configured && kind === 'plex' && html`<${PlexLibraries} pathEdited=${touched.has('visible_root')} connectionEdited=${endpointDirty} row=${result}
      checking=${checking} discoveryRevision=${connection.discoveryRevision} provisional=${item?.provisional} data=${data} version=${version} />`}`;
}
