import { libraryCopy, mediaServer, serverText, serviceInfo, serviceName, settingsCopy, t } from '../strings.js';
import { html, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { reveal } from '../ui.js';
import { segment, servicePrefix, sourceNames } from './fields.js';
import { DraftOwner, DraftScope, useDraftRegistry } from './page-draft.js';
import { SettingsRows } from './draft-base.js';
import { TmmSource } from './services.js';
import { DownloadFolder, PlexLibraries, ServiceCard } from './service-card.js';

// Settings own the editors. Discovery only supplies status and address suggestions.
export function serviceRows(detection, data, status, registry) {
  const services = detection.value?.services || [];
  const rows = new Map();
  function add(row) {
    // Several addresses can be discovered without any instance of the default type.
    if (!row.type && row.candidates?.length && row.candidate_types) {
      row = { ...row, type: row.candidate_types[row.candidates[0]] };
    }
    rows.set(servicePrefix(row.kind, row.name), { row, settings: data.settings, status, discoveryRevision: detection.value?.revision });
  }
  for (const kind of Object.keys(serviceInfo)) {
    const instances = status.integrations.filter(item => item.kind === kind);
    if (!instances.length && kind !== 'resource_source') {
      add(services.find(r => r.kind === kind && !r.configured) ||
        { kind, name: kind === 'qbittorrent' ? kind : 'default', configured: false, status: 'missing' });
    }
    for (const { name, type } of instances) {
      add(services.find(r => r.configured && r.kind === kind && r.name === name) ||
        { kind, name, type, configured: true, status: 'unverified' });
    }
  }
  for (const entry of registry.entries) {
    const owner = entry.current.owner;
    if (!owner || owner.row.configured === undefined) continue;
    const { kind, name, configured } = owner.row;
    const key = servicePrefix(kind, name);
    if (rows.get(key)?.row.configured !== configured) rows.set(key, owner);
  }
  return [...rows.values()];
}

export function statusText(row) {
  if (row.status === 'failed') return t('connectFailed') + row.message;
  if (row.complete === false) return settingsCopy.discoveryIncomplete + ' · ' + row.message;
  if (row.candidates?.length > 1) return settingsCopy.chooseAddress;
  if (row.status === 'connected') {
    return t('connectedService') + (row.libraries == null ? '' : ' · ' + t('libraryCount')(row.libraries));
  }
  if (row.status === 'found' && row.type === 'transmission') return settingsCopy.serviceUnverified;
  if (row.status === 'found') return row.kind === 'qbittorrent' ? settingsCopy.signInNeeded : t('tokenNeeded');
  if (row.status === 'unverified') return settingsCopy.serviceUnverified;
  return row.kind === 'tmdb' ? t('missingToken') : t('notFound');
}

function ServiceRow({ connection, ...props }) {
  const { row, status } = connection;
  const [opened, open] = useState(false);
  const [pendingType, setPendingType] = useState(null);
  const [visited, visit] = useState(false);
  const panel = useRef(null);
  const login = useRef(false);
  function openLogin() {
    login.current = true;
    if (opened) reveal(panel.current?.querySelector('[name="username"],[name="password"]'));
    else { visit(true); open(true); }
  }
  useLayoutEffect(() => {
    if (opened && login.current) reveal(panel.current?.querySelector('[name="username"],[name="password"]') || panel.current);
    else if (opened) panel.current?.scrollIntoView({block: 'nearest'});
    login.current = false;
  }, [opened]);
  const [failure, setFailure] = useState(null);
  function testFailed(error) {
    setFailure({ row, message: error.message });
  }
  const checkedRow = failure?.row === row ? { ...row, status: 'failed', message: failure.message, choose_libraries: false } : row;
  const failedCheck = row.kind === 'plex' && checkedRow.status === 'failed';
  const result = useRef(null);
  useLayoutEffect(() => {
    if (failedCheck) result.current?.scrollIntoView({ block: 'nearest' });
  }, [row]);
  const title = serviceName({ kind: row.kind, type: pendingType || row.type });
  const purpose = serviceInfo[row.kind][1];
  return html`<li><button type="button" class="service-row" aria-expanded=${opened}
    onClick=${() => { open(!opened); visit(true); }}>
    <span><strong>${title}</strong><small>${purpose}</small></span>
    <span ref=${result} role=${failedCheck ? 'alert' : undefined}>${statusText(checkedRow)}</span></button>
    ${row.kind === 'qbittorrent' && (checkedRow.status === 'found' && checkedRow.type !== 'transmission' || checkedRow.needs_login) && html`<button type="button"
      onClick=${openLogin}>${t('login')}</button>`}
    <div ref=${panel} hidden=${!opened}>${visited && html`<${ServiceCard} row=${checkedRow} connection=${connection} ...${props}
      onTestFailed=${testFailed} onConnectionEdit=${setPendingType} />`}</div>
    ${row.kind === 'plex' && row.configured && !pendingType && html`<${PlexLibraries} ...${props} row=${checkedRow} discoveryRevision=${connection.discoveryRevision}
      provisional=${status.integrations.find(item => item.kind === 'plex')?.provisional} />`}
    ${row.kind === 'tmm' && row.configured && html`<${TmmSource} data=${props.data} connection=${connection} connectionEdited=${pendingType} />`}</li>`;
}

export function serviceSummary(data, report) {
  if (!report || report.revision !== data.revision) return t('unverifiedServices');
  const missing = Object.keys(serviceInfo).filter(kind => report.services.some(row => row.kind === kind) &&
    !report.services.some(row => row.kind === kind && row.status === 'connected'));
  const notes = missing.map(kind => {
    const name = serviceName(report.services.find(row => row.kind === kind));
    return t('notConnected') + name + t('colon') + serverText(serviceInfo[kind][2], name);
  });
  if (!sourceNames(data).length) notes.push(t('noFolderSelected'));
  if (notes.length) notes.push(t('addLater'));
  if (report.services.some(row => row.kind === 'plex' && row.status === 'connected') &&
      !data.settings['library.libraries']?.value.some(row => row.plex_section)) {
    notes.push(serverText(libraryCopy.checkPlexSections, mediaServer(data.settings)));
  }
  return notes.length ? t('serviceNotes')(notes) : t('allConnected');
}

export function ServiceGuide({ data, status, refresh, version, detection, discardedPlexRevision }) {
  const [folder, chooseFolder] = useState(null);
  const report = detection.value;
  const scope = useDraftRegistry();
  const rows = serviceRows(detection, data, status, scope);
  const roots = sourceNames(data);
  return html`<${DraftScope.Provider} value=${scope}><${SettingsRows.Provider} value=${data.settings}><div class="service-guide">
    ${report?.offline_folders.map(name => html`<p role="alert">${settingsCopy.offlineDownloads(name)}</p>`)}
    ${status.storage_error && html`<div role="alert"><p>${settingsCopy.separateFolders}</p>
      <details><summary>${t('storageError')}</summary><p>${status.storage_error.message}</p></details></div>`}
    <button type="button" onClick=${refresh} disabled=${detection.loading}>${t('healthRecheck')}</button>
    ${detection.loading && html`<p role="status">${settingsCopy.checkingServices}</p>`}
    ${detection.error && html`<p role="alert" class="notice" tabindex="-1" ref=${reveal}>${detection.error} ${libraryCopy.retrySections}</p>`}
    <ul class="service-list">${rows.map(connection => html`
      <${DraftOwner.Provider} key=${servicePrefix(connection.row.kind, connection.row.name)} value=${connection}>
        <${ServiceRow} connection=${connection} data=${data} discardedPlexRevision=${discardedPlexRevision}
          version=${version} checking=${!detection.ready} />
      </${DraftOwner.Provider}>`)}</ul>
    <${DownloadFolder} data=${data} chosen=${folder} choose=${chooseFolder} caption=${t('chooseWithoutDownloader')} />
    <small>${t('folderPurpose')}</small>
    ${roots.length > 0 && html`<p>${t('downloadPathLabel')}${roots.map(name => data.settings['sources.' + segment(name)].value).join(t('listSeparator'))}</p>`}
  </div></${SettingsRows.Provider}></${DraftScope.Provider}>`;
}
