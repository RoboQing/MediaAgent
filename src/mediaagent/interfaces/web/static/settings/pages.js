import { settingsCopy } from '../strings.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { label, settingsPages, t } from '../strings.js';
import { Notice } from '../ui.js';
import { Feedback, Fields, History, useAction, useLoad } from './fields.js';
import { Models } from './models.js';
import { Services } from './services.js';
import { Storage } from './storage.js';
import { matchesPage, Policy, sections } from './policy.js';
import { Engines } from './engines.js';
import { Usage } from './usage.js';

export async function loadSettings(signal, guide) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const [data, status] = await Promise.all([
      invoke('settings_show', {}, signal), invoke('setup_status', { guide }, signal)]);
    if (data.revision === status.revision) return { data, status };
  }
  throw { message: '配置正在变化，请重新加载。' };
}

export function useSettings(guide = false) {
  const [version, setVersion] = useState(0);
  const result = useLoad(signal => loadSettings(signal, guide), [version, guide]);
  return { ...result, version, refresh: () => setVersion(v => v + 1) };
}

function Account({ data, refresh, changePassword }) {
  return html`<button onClick=${changePassword}>${t('changePassword')}</button><h3>网页部署设置</h3>
    <${Fields} credentialStates data=${data} refresh=${refresh} matches=${k => k.startsWith('web.')} />`;
}

function About({ data, versionName, refresh }) {
  const file = data.file;
  const action = useAction();
  const info = [
    ['版本', versionName], ['配置文件路径', file.path], ['配置文件权限', file.writable ? '可写' : '只读'],
    ['最近一次加载错误', file.last_load_error ? file.last_load_error.location + ' · ' + label('message', file.last_load_error.message) : '无'],
    ['最近一次手动修改', file.last_hand_edit ? new Date(file.last_hand_edit * 1000).toLocaleString('zh-CN') : '未记录'],
  ];
  return html`<dl class="facts">${info.map(([k, v]) => html`<div><dt>${k}</dt><dd>${v}</dd></div>`)}</dl>
    <button disabled=${action.busy} onClick=${() => action.run(async signal => {
      const check = await invoke('settings_check', {}, signal);
      return check.valid ? '配置校验通过' : check.error.location + ' · ' + label('message', check.error.message);
    })}>校验当前配置</button> <${Feedback} action=${action} />
    <details><summary>状态与 MCP 设置</summary>
      <${Fields} credentialStates data=${data} refresh=${refresh} matches=${k => matchesPage('about', k)} /></details>`;
}

const components = { models: Models, services: Services, storage: Storage, engines: Engines, usage: Usage,
  automation: Policy, uploads: Policy, organization: Policy, account: Account, about: About };

export function Content({ page, ...props }) {
  const Component = components[page];
  return html`${!props.data.file.writable && html`<${Notice} message=${t('readonlyConfig') + ' · ' +
    label('message', props.data.file.read_only_reason || props.data.file.last_load_error?.message || '')} />`}
    <${Component} page=${page} ...${props} />
    ${page === 'services' && html`<details><summary>下载策略</summary><${Fields} ...${props}
      matches=${k => k.startsWith('download_policy.')} /></details>`}
    ${page === 'storage' && html`<details><summary>路径证据与部署设置</summary><${Fields} ...${props}
      matches=${k => /^(pathspace|path_evidence)\./.test(k)} /></details>`}`;
}

export function SettingsPage({ page, version: versionName, changePassword }) {
  const state = useSettings();
  return html`<div class="page-heading"><h1 tabindex="-1">设置</h1><a href="#/setup">${settingsCopy.firstRun}</a></div>
    <div class="split-layout"><nav class="section-links" aria-label="设置页面">
      ${Object.entries(settingsPages).map(([key, title]) => html`<a key=${key} href=${'#/settings/' + key}
        aria-current=${key === page ? 'page' : undefined}>${title}</a>`)}</nav>
      <section class="panel settings-detail" key=${page}><h2 tabindex="-1" data-route-heading>${settingsPages[page]}</h2>
        <${Notice} message=${state.error} />
        ${state.error && html`<button onClick=${state.refresh}>重新加载设置</button>`}
        ${state.value ? html`<${Content} page=${page} ...${state.value} refresh=${state.refresh} version=${state.version}
          versionName=${versionName} changePassword=${changePassword} />
          <${History} matches=${k => matchesPage(page, k)} prefixes=${page === 'storage' ? [...sections.storage, 'library.path'] : sections[page]}
            settings=${state.value.data.settings} writable=${state.value.data.file.writable} refresh=${state.refresh} version=${state.version} />` : html`<p role="status">正在加载…</p>`}
      </section></div>`;
}
