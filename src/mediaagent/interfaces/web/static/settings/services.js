import { fieldLabels, settingsCopy } from '../strings.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke, request } from '../api.js';
import { CredentialEditor, privateFields, SecretInputs } from './secrets.js';
import { Feedback, Fields, lockedCreation, lockReason, servicePrefix, useAction, useFormDraft } from './fields.js';

const kinds = { qbittorrent: 'qBittorrent', tmdb: 'TMDB', tmm: 'TMM', plex: 'Plex', resource_source: '资源源' };

function AddService({ data, existing, refresh }) {
  const draft = useFormDraft();
  const [kind, choose] = useState('qbittorrent');
  const [name, setName] = useState('');
  const prefix = servicePrefix(kind, name);
  const locked = lockedCreation(data, prefix, ['url', ...(kind === 'plex' ? ['sections.movie', 'sections.tv'] : []), ...(kind === 'resource_source' ? [] : privateFields[kind].map(f => f + '_file'))]);
  const optionalLocked = field => data.locked_paths.includes(prefix + '.' + field);
  const action = useAction();
  function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    action.run(async signal => {
      const fields = new FormData(form);
      const name = kind === 'qbittorrent' ? fields.get('name') : 'default';
      const values = Object.fromEntries(privateFields[kind].map(k => [k, fields.get(k)]));
      if (kind === 'resource_source' && !values.token) delete values.token;
      const settings = { url: fields.get('url') };
      for (const field of ['category', 'visible_root', 'sections.movie', 'sections.tv', 'language',
                           'request_timeout', 'timeout', 'mappings', 'include_adult']) {
        const value = fields.get(field);
        if (!value) continue;
        if (field === 'mappings') {
          try { settings.mappings = JSON.parse(value); }
          catch { throw { message: prefix + '.mappings：请使用 JSON 数组填写路径映射。' }; }
        } else if (field === 'include_adult') settings[field] = value === 'true';
        else if (field.startsWith('sections.') || field.endsWith('timeout')) settings[field] = Number(value);
        else settings[field] = value;
      }
      await request('/api/services/add', { kind, name, settings, values }, signal);
      form.reset(); draft.saved(); setName(''); choose('qbittorrent'); refresh(); return settingsCopy.serviceSaved;
    });
  }
  return html`<form ...${draft.props} onSubmit=${submit}><h3>${settingsCopy.addService}</h3><fieldset disabled=${action.busy || !data.file.writable}>
    <label class="field">${settingsCopy.serviceType}<select aria-label=${settingsCopy.serviceType} value=${kind} onChange=${e => choose(e.target.value)}>
      ${Object.entries(kinds).map(([id, title]) => html`<option key=${id} value=${id}
        disabled=${id !== 'qbittorrent' && existing.some(i => i.kind === id)}>${title}</option>`)}</select></label>
    <div key=${kind}>
    ${kind === 'qbittorrent' && html`<label class="field">${settingsCopy.instanceName}<input required name="name" maxlength="32" value=${name} onInput=${e => setName(e.target.value)} /></label>`}
    ${locked && html`<p class="lock-note">🔒 ${locked} 已被 web.locked 锁定</p>`}
    <fieldset disabled=${Boolean(locked)}>
    <label class="field">${settingsCopy.serviceUrl}<input required type="url" name="url" value=${kind === 'tmdb' ? data.settings['tmdb.url']?.value : undefined} /></label>
    ${kind === 'qbittorrent' && html`<label class="field">${settingsCopy.category}<input name="category" disabled=${optionalLocked('category')} />${optionalLocked('category') && '🔒 已被 web.locked 锁定'}</label>`}
    ${['tmm', 'plex'].includes(kind) && html`<label class="field">${settingsCopy.visibleRoot}<input name="visible_root" disabled=${optionalLocked('visible_root')} />${optionalLocked('visible_root') && '🔒 已被 web.locked 锁定'}</label>`}
    ${kind === 'plex' && ['movie', 'tv'].map(k => html`<label class="field">${k === 'tv' ? '剧集分区 ID' : '电影分区 ID'}
      <input required type="number" min="1" name=${'sections.' + k} /></label>`)}
    ${['qbittorrent', 'tmdb', 'tmm'].includes(kind) && html`<details><summary>更多公开设置</summary>
      ${(kind === 'tmm' ? ['request_timeout', 'timeout'] : kind === 'tmdb' ? ['language', 'include_adult'] : ['mappings']).map(field => {
        const row = data.settings[prefix + '.' + field];
        const denied = data.locked_paths.includes(prefix + '.' + field);
        return html`<label class="field">${fieldLabels[field]}${denied && ' · 🔒 已被 web.locked 锁定'}
          ${field === 'include_adult' ? html`<select aria-label=${fieldLabels[field]} name=${field} disabled=${denied}><option value="">使用默认值</option>
            <option value="true">开启</option><option value="false">关闭</option></select>` :
            html`<input name=${field} disabled=${denied} placeholder=${row?.value == null ? '' : '默认值 · ' + row.value} />`}
        </label>`;
      })}</details>`}
    ${kind === 'resource_source' && optionalLocked('token_file') ? html`<p class="lock-note">🔒 凭据已锁定，将匿名连接。</p>` :
      html`<${SecretInputs} required=${kind !== 'resource_source'} fields=${privateFields[kind]} />`}</fieldset></div>
    <button class="primary" disabled=${Boolean(locked)}>${settingsCopy.addVerified}</button></fieldset><${Feedback} action=${action} /></form>`;
}

function Service({ item, data, refresh }) {
  const action = useAction();
  const [removing, setRemoving] = useState(false);
  const prefix = servicePrefix(item.kind, item.name);
  const matches = k => k.startsWith(prefix + '.');
  const row = data.settings[prefix + '.' + privateFields[item.kind][0] + '_file'];
  const blocked = lockReason(row, data.file);
  const removalBlocked = !data.file.writable || Object.entries(data.settings).some(([key, r]) => matches(key) && r.locked);
  if (!row) return html`<p role="status">正在加载…</p>`;
  return html`<section class="settings-block"><h3>${kinds[item.kind]}${item.kind === 'qbittorrent' && ' · ' + item.name}</h3>
    <p>${data.settings[prefix + '.url']?.override || data.settings[prefix + '.url']?.value}</p>
    <button disabled=${action.busy} onClick=${() => action.run(async signal => {
      const result = await invoke('test_service', { kind: item.kind, name: item.name }, signal);
      refresh(); return result.status === 'local' ? '本地执行模式' : '连接验证成功';
    })}>${settingsCopy.testConnection}</button><${Feedback} action=${action} />
    <${CredentialEditor} integration=${item} disabled=${blocked} refresh=${refresh} />
    <details><summary>${settingsCopy.connectionSettings}</summary><${Fields} data=${data} refresh=${refresh} matches=${matches} /></details>
    ${removing ? html`<form data-dirty="true" onSubmit=${e => {
      e.preventDefault();
      action.run(async signal => {
        await invoke('settings_update', { key: prefix, unset: true }, signal);
        setRemoving(false); refresh(); return '已移除';
      });
    }}><p>${settingsCopy.removeQuestion}</p><div class="form-actions">
      <button type="button" disabled=${action.busy} onClick=${() => setRemoving(false)}>取消</button>
      <button disabled=${action.busy || removalBlocked}>${settingsCopy.confirmRemove}</button></div></form>` : html`<button disabled=${removalBlocked} onClick=${() => setRemoving(true)}>${settingsCopy.removeService}</button>`}
  </section>`;
}

export function Services({ data, status, refresh }) {
  const existing = status.integrations.filter(item => Object.hasOwn(kinds, item.kind));
  return html`<p>「来自环境变量」表示凭据由部署提供。更新环境变量并重启后，请点击「测试连接」验证当前凭据。上次的验证结果只适用于当时的值。</p>
    ${existing.map(item => html`<${Service} key=${servicePrefix(item.kind, item.name)} item=${item} data=${data} refresh=${refresh} />`)}
    <${AddService} data=${data} existing=${existing} refresh=${refresh} />`;
}
