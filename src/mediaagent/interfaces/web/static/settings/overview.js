import { html } from '../vendor/htm-preact.module.js';
import { locale, approvalChoices, connectionStatus, descriptions, label, serviceName, settingsPages, settingsCopy, t } from '../strings.js';
import { HealthList } from '../overview.js';
import { automationDraft } from './automation-form.js';
import { cost } from './usage.js';

export function connectionState(services, kind, configured) {
  const rows = services?.filter(row => row.kind === kind) || [];
  if (rows.some(row => row.status === 'failed')) return settingsCopy.connectionFailed;
  if (rows.some(row => row.status === 'connected')) return settingsCopy.connected;
  if (rows.some(row => row.status === 'found')) {
    return kind === 'qbittorrent' ? settingsCopy.serviceUnverified : settingsCopy.signInNeeded;
  }
  return services ? settingsCopy.unset : configured ? settingsCopy.set : settingsCopy.unchecked;
}

export function summaries({data, status}, services, report, version, username, storage, connections = []) {
  const rows = data.settings;
  const {selected, values} = automationDraft(rows, null, {});
  const model = status.integrations.find(i => i.kind === 'model' && i.name === status.chat_backend.name);
  const connection = (kind, fallback) => {
    const instances = status.integrations.filter(row => row.kind === kind);
    const names = [...new Set(instances.filter(i => i.type).map(serviceName))].join(t('listSeparator'));
    return (names || fallback) + ' ' + connectionState(services, kind, instances.length > 0);
  };
  const priceAvailable = model?.settings.price_key && report?.price_key === model.settings.price_key
    ? report.price_available : model?.price_available;
  const names = (rows['library.libraries']?.value || []).map(row => row.name).join(t('listSeparator'));
  const size = new Intl.NumberFormat(locale, {style: 'unit', unit: 'gigabyte', maximumFractionDigits: 1});
  const capacity = info => info.online ? t('free') + ' ' + size.format(info.free_bytes / 1e9) : label('connection', info.status);
  const path = rows['library.path']?.value;
  const library = path && (names || path);
  const models = connections.filter(entry => entry.kind === 'model' && entry.name)
    .map(entry => entry.name + ' ' + label('connection', connectionStatus(entry)));
  return {
    storage: [library || settingsCopy.noLibraryFolder, ...Object.entries(storage || {})
      .filter(([key]) => key !== 'library' || library)
      .map(([key, info]) => (key === 'library' ? '' : key + ' ') + capacity(info))].join(' · '),
    automation: (values['automation.sync_downloads'] ? settingsCopy.startOnDownload : settingsCopy.manualStart) +
      ' · ' + (approvalChoices[selected]?.[0] || settingsCopy.customApproval),
    downloader: connection('qbittorrent', 'qBittorrent'),
    media: ['plex', 'tmm', 'tmdb'].map((kind, i) => connection(kind, ['Plex', 'tinyMediaManager', 'TMDB'][i])).join(' · '),
    models: (model ? [model.name, model.settings.model || settingsCopy.modelNameMissing].join(' ') : settingsCopy.chatModelMissing) +
      (models.length ? ' · ' + t('recentConnections') + t('colon') + models.join(t('listSeparator')) : '') +
      (report ? t('totalCost') + cost(report.total, report.currency) : '') +
      (priceAvailable === false && !report?.rows.some(row => row.unknown_price && row.model === model.settings.model)
        ? ' · ' + settingsCopy.unpriced : ''),
    account: t('administrator') + username + t('signinEnabled'), system: version ? t('versionNumber') + version : settingsCopy.loadingVersion,
  };
}

export function SettingsOverview({summary, report}) {
  const unknown = [...new Set(report?.rows.filter(r => r.unknown_price && !r.catalog_pending).map(r => r.model))];
  return html`<div class="ov-head"><p>${settingsCopy.overviewHelp}</p>
    <a class="outline-action" href="#/setup"><img width="15" height="15" alt="" src="/static/vendor/lucide/refresh-cw.svg" />${settingsCopy.rerunSetup}</a></div>
    <${HealthList} />
    ${summary && html`<nav aria-label=${t('settingsPages')}><ul class="panel ov-list">${Object.keys(descriptions).map(page =>
      html`<li><a href=${'#/settings/' + page} aria-label=${page === 'media' ? settingsPages[page] + ' · ' + t('scrapeHint') : settingsPages[page]}>
        <span class="ov-ic"><img alt="" width="22" height="22" src=${'/static/vendor/lucide/' + descriptions[page][0] + '.svg'} /></span>
        <span class="ov-name"><b>${settingsPages[page]}</b><small>${descriptions[page][1]}</small>${page === 'media' && html`<small>${t('scrapeHint')}</small>`}</span>
        <span class="ov-state">${summary[page]}${page === 'models' && unknown.length > 0 &&
          html`<small class="ov-flag">${unknown.join(t('listSeparator'))} ${settingsCopy.unpriced}</small>`}</span>
        <img class="chev" alt="" src="/static/vendor/lucide/chevron-right.svg" width="18" height="18" /></a></li>`)}</ul></nav>`}`;
}
