import { useDraftBase } from './draft-base.js';
import { html, useEffect, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { libraryCopy, serviceInfo, settingsCopy } from '../strings.js';
import { Feedback, Field, Fields, sourceNames, servicePrefix, useAction } from './fields.js';
import { ServiceCard } from './service-card.js';
import { statusText, useServiceView } from './service-guide.js';
import { MappingEditor, PlexSettings, TmmSource, TestScrape } from './services.js';

function Connection({ row, data, status, refresh, recheck, version, connection }) {
  const action = useAction();
  const [removing, remove] = useState(false);
  const [connectionEdited, setConnectionEdited] = useState(false);
  const prefix = servicePrefix(row.kind, row.name);
  const base = useDraftBase(removing, () => remove(false), connection.settings);
  const mappingKey = prefix + '.mappings';
  const mapping = { Editor: MappingEditor, setting: data.settings[mappingKey], key: mappingKey,
    roots: sourceNames(data), refresh, revision: data.revision, instance: row.name, connectionEdited, batch: data.batch };
  const item = status.integrations.find(i => i.kind === row.kind && i.name === row.name);
  const keepExecutable = row.kind === 'tmm' && data.settings['tmm.executable']?.value;
  // Discovery can see a newly saved service before setup_status returns its connection fields.
  if (row.configured && !item) return html`<p role="status">${settingsCopy.readingSettings}</p>`;
  return html`<section class="settings-block panel"><header><h3>${serviceInfo[row.kind][0]}${row.kind === 'qbittorrent' && row.configured && ' · ' + row.name}</h3>
    <p>${serviceInfo[row.kind][1]} · ${statusText(row)}</p></header>
    <${ServiceCard} ...${{row, data, connection, version}} onConnectionEdit=${setConnectionEdited} />
    ${row.kind === 'plex' && html`<p><a href="#/settings/storage?field=library.libraries">${libraryCopy.manageSections}</a></p>`}
    ${data.batch.dirty && html`<small>${settingsCopy.verifyOnSave}</small>`}
    ${row.configured && row.kind === 'qbittorrent' && html`<details><summary>${settingsCopy.manualMappings}</summary>
      <p>${settingsCopy.manualMappingsHelp}</p><${Fields} data=${data} matches=${k => k === mappingKey} mapping=${mapping} /></details>`}
    ${row.configured && row.kind === 'plex' && html`<details><summary>${settingsCopy.detectionDetails}</summary>
      <${PlexSettings} connectionEdited=${connectionEdited} data=${data} test=${version} provisional=${item?.provisional} /></details>`}
    ${row.configured && html`<button type="button" disabled=${action.busy || data.batch.dirty} onClick=${() => action.run(async signal => {
      try {
        await invoke('test_service', {kind: row.kind, name: row.name}, signal);
        return settingsCopy.connectionPassed;
      } finally {
        if (!signal.aborted) recheck();
      }
    })}>${settingsCopy.testConnection}</button>`}
    ${row.kind === 'tmm' && html`<${TmmSource} data=${data} connection=${connection} connectionEdited=${connectionEdited} />`}
    ${row.kind === 'tmm' && item && html`<${TestScrape} key=${item.test_scrape_stamp} availability=${item.test_scrape} libraryWide=${!item.path_confirmed} draftPending=${data.batch.dirty}
      allowed=${status.permissions.scrape_metadata && status.automation.mode !== 'consult'} />`}
    ${row.configured && html`<details><summary>${settingsCopy.manageConnection}</summary>
      ${removing ? html`<p>${keepExecutable ? settingsCopy.removeTmmQuestion : settingsCopy.removeQuestion}</p><button type="button" onClick=${() => remove(false)}>取消</button>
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
  const [adding, add] = useState(false);
  const view = useServiceView(discovery, data, props.status, data.batch.dirty, props.refresh);
  const waiting = !data.batch.dirty && (!view || view.revision !== data.revision || view.revision !== discovery.value?.revision);
  const rows = view?.services || [];
  const kinds = page === 'downloader' ? ['qbittorrent'] : ['plex', 'tmdb', 'tmm'];
  const configured = rows.filter(row => row.kind === 'qbittorrent' && row.configured);
  useEffect(() => { add(false); }, [configured.length]);
  let suffix = configured.length + 1;
  while (configured.some(r => r.name === 'qbit-' + suffix)) suffix++;
  const extra = {kind: 'qbittorrent', name: 'qbit-' + suffix, status: 'missing'};
  const connection = row => html`<${Connection} key=${servicePrefix(row.kind, row.name)} row=${row} connection=${view} ...${props} />`;
  return html`
    ${discovery.loading && html`<p role="status">${settingsCopy.checkingServices}</p>`}
    ${waiting && html`<p role="status">${settingsCopy.readingSettings}</p>`}
    <div hidden=${waiting}>${kinds.map(kind => html`${rows.filter(row => row.kind === kind).map(connection)}
    ${kind === 'plex' && html`<section class="panel"><${Field} path="permissions.refresh_plex" title=${settingsCopy.refreshPlex}
      row=${data.settings['permissions.refresh_plex']} file=${data.file} batch=${data.batch} /></section>`}`)}
    ${page === 'downloader' && html`<details class="panel"><summary>${settingsCopy.downloadPolicy}</summary>
      <${Fields} data=${data} matches=${k => k.startsWith('download_policy.')} />
      ${configured.length > 0 && (adding ? connection(extra) :
        html`<button onClick=${() => add(true)}>${settingsCopy.addDownloader}</button>`)}
      ${view && connection(rows.find(row => row.kind === 'resource_source') || {kind: 'resource_source', name: 'default', status: 'missing'})}
    </details>`}</div>`;
}
