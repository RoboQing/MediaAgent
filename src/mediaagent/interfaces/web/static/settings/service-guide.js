import { libraryCopy, serviceInfo, settingsCopy, t } from '../strings.js';
import { html, useEffect, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { Notice, reveal } from '../ui.js';
import { segment, sourceNames } from './fields.js';
import { DraftScope, useDraftRegistry } from './page-draft.js';
import { SettingsRows } from './draft-base.js';
import { TmmSource } from './services.js';
import { DownloadFolder, PlexLibraries, ServiceCard } from './service-card.js';

// A retained connection card and its draft base must describe the same discovery result.
export function useServiceView(detection, data, status, dirty, refresh) {
  const report = detection.value;
  const paired = report && report.revision === data.revision && status.revision === data.revision;
  const view = useRef(null);
  if (paired && (!dirty || !view.current)) {
    view.current = { services: report.services, settings: data.settings, revision: data.revision, status };
  }
  useEffect(() => {
    if (report && report.revision !== data.revision && status.revision === data.revision &&
        !detection.loading && !data.loading) refresh();
  }, [report?.revision, data.revision, status.revision, detection.loading, data.loading]);
  return view.current;
}

export function statusText(row) {
  if (row.status === 'connected') {
    return '✓ 已连接' + (row.libraries == null ? '' : ' · ' + row.libraries + ' 个媒体库');
  }
  if (row.status === 'found') return row.kind === 'qbittorrent' ? '需要登录' : '需要令牌或密钥';
  if (row.status === 'unverified') return settingsCopy.serviceUnverified;
  if (row.status === 'failed') return '连接失败 · ' + row.message;
  return row.kind === 'tmdb' ? '未设置访问令牌' : '未找到';
}

function ServiceRow({ row, ...props }) {
  const [opened, open] = useState(false);
  const [endpointDirty, setEndpointDirty] = useState(false);
  const [visited, visit] = useState(false);
  const panel = useRef(null);
  const login = useRef(false);
  function openLogin() {
    login.current = true;
    if (opened) reveal(panel.current?.querySelector('[name="username"]'));
    else { visit(true); open(true); }
  }
  useLayoutEffect(() => {
    if (opened && login.current) reveal(panel.current?.querySelector('[name="username"]') || panel.current);
    else if (opened) panel.current?.scrollIntoView({block: 'nearest'});
    login.current = false;
  }, [opened]);
  const [failure, setFailure] = useState(null);
  function testFailed(error) {
    setFailure({ row, result: { ...row, status: 'failed', message: error.message, choose_libraries: false } });
  }
  const checkedRow = failure?.row === row ? failure.result : row;
  const showPlex = row.kind === 'plex' && checkedRow.status === 'connected';
  const [title, purpose] = serviceInfo[row.kind];
  return html`<li><button type="button" class="service-row" aria-expanded=${opened}
    onClick=${() => { open(!opened); visit(true); }}>
    <span><strong>${title}</strong><small>${purpose}</small></span>
    <span>${statusText(checkedRow)}</span></button>
    ${row.kind === 'qbittorrent' && (checkedRow.status === 'found' || checkedRow.needs_login) && html`<button type="button"
      onClick=${openLogin}>${t('login')}</button>`}
    <div ref=${panel} hidden=${!opened}>${visited && html`<${ServiceCard} row=${checkedRow} ...${props}
      onTestFailed=${testFailed} separatePlexChoices=${showPlex} onConnectionEdit=${setEndpointDirty} />`}</div>
    ${showPlex && !endpointDirty && html`<${PlexLibraries} ...${props}
      provisional=${props.connection.status.integrations.find(item => item.kind === 'plex')?.provisional} />`}
    ${row.kind === 'tmm' && checkedRow.status === 'connected' && html`<${TmmSource} data=${props.data} connection=${props.connection} connectionEdited=${endpointDirty} />`}</li>`;
}

export function ServiceGuide({ data, status, refresh, detection, onSummary, continuePlex }) {
  const report = detection.value;
  const scope = useDraftRegistry();
  const view = useServiceView(detection, data, status, scope.dirty, refresh);
  const roots = sourceNames(data);
  useEffect(() => {
    if (!report || report.revision !== data.revision) {
      onSummary('服务尚未核对，可以稍后在设置中继续。');
      return;
    }
    const missing = Object.keys(serviceInfo).filter(kind => report.services.some(row => row.kind === kind) &&
      !report.services.some(row => row.kind === kind && row.status === 'connected'));
    const notes = missing.map(kind => '未连接 ' + serviceInfo[kind][0] + '：' + serviceInfo[kind][2]);
    if (!roots.length) notes.push('尚未选择下载目录，暂时不会扫描下载内容');
    if (report.services.some(row => row.kind === 'plex' && row.status === 'connected') &&
        !data.settings['library.libraries']?.value.some(row => row.plex_section)) {
      notes.push(libraryCopy.checkPlexSections);
    }
    onSummary(notes.length ? notes.join('；') + '。可以稍后在设置中添加。' : '已连接所有服务。');
  }, [report, data.revision]);
  return html`<${DraftScope.Provider} value=${scope}><${SettingsRows.Provider} value=${data.settings}><div class="service-guide">
    ${report?.offline_folders.map(name => html`<p role="alert">${settingsCopy.offlineDownloads(name)}</p>`)}
    ${status.storage_error && html`<div role="alert"><p>${settingsCopy.separateFolders}</p>
      <details><summary>查看存储错误详情</summary><p>${status.storage_error.message}</p></details></div>`}
    <button type="button" onClick=${refresh} disabled=${detection.loading}>重新检查</button>
    ${detection.loading && html`<p role="status">${settingsCopy.checkingServices}</p>`}
    <${Notice} message=${detection.error} />
    ${view && html`<ul class="service-list">${view.services.map(row =>
      html`<${ServiceRow} key=${row.kind + ':' + row.name} row=${row} data=${data} continuePlex=${continuePlex} connection=${view} version=${report?.version} />`)}</ul>`}
    <${DownloadFolder} data=${data} caption="不使用下载器：选择下载目录" />
    <small>选定的下载目录用于扫描影片，整理结果写入媒体库。</small>
    ${roots.length > 0 && html`<p>下载目录：${roots.map(name => data.settings['sources.' + segment(name)].value).join('、')}</p>`}
  </div></${SettingsRows.Provider}></${DraftScope.Provider}>`;
}
