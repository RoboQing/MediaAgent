import { DraftOwner } from './page-draft.js';
import { SettingsRows, useDraftBase } from './draft-base.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { libraryCopy, mediaServer, serverText, serviceInfo, serviceName, settingsCopy, t } from '../strings.js';
import { Feedback, Field, Fields, mappingInstance, sourceNames, servicePrefix, useAction } from './fields.js';
import { ServiceCard } from './service-card.js';
import { Metadata } from './metadata.js';
import { statusText, serviceRows } from './service-guide.js';
import { MappingEditor, TmmSource, TestScrape } from './services.js';

function Connection({ data, onMetadata, refresh, recheck, version, connection, discovery }) {
  const { row, status, settings } = connection;
  const action = useAction();
  const [removing, remove] = useState(false);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [pendingType, setPendingType] = useState(null);
  const connectionEdited = Boolean(pendingType);
  const title = serviceName({ kind: row.kind, type: pendingType || row.type });
  const prefix = servicePrefix(row.kind, row.name);
  const base = useDraftBase(removing, () => remove(false), settings);
  const mappingKey = prefix + '.mappings';
  const mapping = { Editor: MappingEditor, service: title, setting: settings[mappingKey], key: mappingKey,
    roots: sourceNames(data), refresh, revision: data.revision, instance: row.name, connectionEdited, batch: data.batch };
  const item = status.integrations.find(i => i.kind === row.kind && i.name === row.name);
  const discovered = row.kind === 'qbittorrent' && !row.configured && row.status === 'found' && !!row.address;
  const keepExecutable = row.kind === 'tmm' && data.settings['tmm.executable']?.value;
  return html`<section class="settings-block panel"><header><h3>${title}${row.kind === 'qbittorrent' && row.configured && ' · ' + row.name}</h3>
    <p>${serviceInfo[row.kind][1]} · ${discovered && row.type !== 'deluge' ? settingsCopy.discoveredDownloader : statusText(row)}</p></header>
    <${ServiceCard} ...${{row, data, connection, version, discovered}} checking=${discovery.loading || discovery.error || data.loading} onConnectionEdit=${setPendingType} />
    ${row.kind === 'plex' && html`<p><a href="#/settings/storage?field=library.libraries">${serverText(libraryCopy.manageSections, title)}</a></p>`}
    ${data.batch.dirty && html`<small>${settingsCopy.verifyOnSave}</small>`}
    ${row.configured && row.kind === 'qbittorrent' && html`<details><summary>${settingsCopy.manualMappings}</summary>
      <p>${settingsCopy.manualMappingsHelp}</p>
      ${mapping.setting ? html`<${SettingsRows.Provider} value=${settings}>
        <${Field} path=${mappingKey} row=${mapping.setting} file=${data.file} batch=${data.batch} mapping=${mapping} />
      </${SettingsRows.Provider}>`
        : html`<p class="lock-note" tabindex="-1" data-key=${mappingKey}>${t('missingMapping')}</p>`}</details>`}
    ${row.configured && html`<button type="button" disabled=${action.busy || data.batch.dirty} onClick=${() => action.run(async signal => {
      try {
        await invoke('test_service', {kind: row.kind, name: row.name}, signal);
        return settingsCopy.connectionPassed;
      } finally {
        if (!signal.aborted) recheck();
      }
    })}>${settingsCopy.testConnection}</button>`}
    ${row.kind === 'tmm' && html`<${TmmSource} onOpen=${setSourceOpen} data=${data} connection=${connection} connectionEdited=${connectionEdited} />`}
    ${row.kind === 'tmm' && item && data.settings['library.metadata']?.value === 'tmm' &&
      html`<${TestScrape} onMetadata=${onMetadata} explained=${sourceOpen} key=${item.test_scrape_stamp} availability=${item.test_scrape} libraryWide=${!item.path_confirmed} draftPending=${data.batch.dirty}
      allowed=${status.permissions.scrape_metadata && status.automation.mode !== 'consult'} />`}
    ${row.configured && html`<details><summary>${settingsCopy.manageConnection}</summary>
      ${removing ? html`<p>${keepExecutable ? settingsCopy.removeTmmQuestion : settingsCopy.removeQuestion}</p><button type="button" onClick=${() => remove(false)}>${t('cancel')}</button>
        <button type="button" disabled=${action.busy || data.batch.dirty} onClick=${() => action.run(async signal => {
          await data.save(expected_revision => invoke('settings_update', { key: prefix, unset: true, expected_revision }, signal),
            { check: base.guard({}, { tables: [prefix] }), signal });
          remove(false); return keepExecutable ? settingsCopy.tmmRetained : settingsCopy.removed;
        })}>${settingsCopy.confirmRemove}</button>` : html`<button type="button" disabled=${!data.file.writable || data.batch.dirty}
        onClick=${() => remove(true)}>${settingsCopy.removeService}</button>`}</details>`}
    <${Feedback} action=${action} /></section>`;
}

export function ServicePage(props) {
  const { page, data, discovery } = props;
  const [extra, add] = useState(null);
  const rows = serviceRows(discovery, data, props.status, data.batch);
  const kinds = page === 'downloader' ? ['qbittorrent'] : ['plex', 'tmdb', 'tmm'];
  const configured = rows.map(c => c.row).filter(row => row.kind === 'qbittorrent' && row.configured);
  const target = page === 'downloader' ? mappingInstance(props.settingField) : null;
  function addDownloader() {
    let suffix = configured.length + 1;
    while (configured.some(r => r.name === 'qbit-' + suffix)) suffix++;
    add({kind: 'qbittorrent', name: 'qbit-' + suffix, status: 'missing'});
  }
  const manual = row => ({ row, settings: data.settings, status: props.status });
  const connection = item => html`<${DraftOwner.Provider} key=${servicePrefix(item.row.kind, item.row.name)} value=${item}>
    <${Connection} connection=${item} ...${props} /></${DraftOwner.Provider}>`;
  return html`
    ${discovery.loading && html`<p role="status">${settingsCopy.checkingServices}</p>`}
    ${target !== null && !configured.some(row => row.name === target) && html`<details class="panel">
      <summary class="instance">${serviceInfo.qbittorrent[0]} · ${target || JSON.stringify(target)} · ${settingsCopy.manualMappings}</summary>
      <p class="lock-note" tabindex="-1" data-key=${props.settingField}>${t('missingDownloader')}</p></details>`}
    ${page === 'media' && data.settings['library.metadata'] && html`<${Metadata} data=${data} status=${props.status} />`}
    ${kinds.map(kind => html`${rows.filter(c => c.row.kind === kind).map(connection)}
    ${kind === 'plex' && html`<section class="panel"><${Field} path="permissions.refresh_plex" title=${serverText(settingsCopy.refreshPlex, mediaServer(data.settings))}
      row=${data.settings['permissions.refresh_plex']} file=${data.file} batch=${data.batch} /></section>`}`)}
    ${page === 'downloader' && html`<details class="panel"><summary>${settingsCopy.downloadPolicy}</summary>
      ${configured.some(row => row.features?.submit === false) && html`<p>${t('serviceChoice').readonly}</p>`}
      <${Fields} data=${data} matches=${k => k.startsWith('download_policy.')} />
      ${extra ? connection({ ...manual(extra), onAdded: () => add(null) }) : configured.length > 0 &&
        html`<button onClick=${addDownloader}>${settingsCopy.addDownloader}</button>`}
      ${connection(rows.find(c => c.row.kind === 'resource_source') || manual({kind: 'resource_source', name: 'default', status: 'missing'}))}
    </details>`}`;
}
