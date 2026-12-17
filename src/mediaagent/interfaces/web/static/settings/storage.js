import { useDraftBase } from './draft-base.js';
import { settingsCopy, t } from '../strings.js';
import { html, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { Notice, StorageLayout } from '../ui.js';
import { LibraryEditor } from './libraries.js';
import { FolderChoice } from './folder-browser.js';
import { Feedback, Fields, History, lockReason, segment, sourceNames, useAction, useFormDraft, useLoad } from './fields.js';
import { matchesPage, sections } from './policy.js';

function Sample({ checked }) {
  const draft = useFormDraft();
  const action = useAction();
  return html`<details><summary>${settingsCopy.sampleOptional}</summary>
    <p>如需确认两个环境看到同一份视频，可在 TMM 或 Plex 环境中取得路径样本收据。不影响本页保存。</p>
    ${checked.map(row => html`<p>${row.root} · ${row.consumer} · ${row.visible_path} · ${row.verified_at ? '已核对' : '待核对'}</p>`)}
    <form ...${draft.props} onSubmit=${e => {
      e.preventDefault(); const form = e.currentTarget; const values = new FormData(form);
      action.run(async signal => {
        let receipt;
        try { receipt = JSON.parse(values.get('receipt')); } catch { throw { message: '收据需要使用 JSON 格式。' }; }
        await invoke('verify_path_sample', { ...Object.fromEntries(values), receipt }, signal); form.reset(); draft.saved(); return '样本核对成功';
      });
    }}>
      ${[['root', '根目录标识'], ['file', '视频相对路径'], ['consumer', '使用服务']].map(([key, title]) =>
        html`<label class="field" data-key=${key}>${title}<input required name=${key} /></label>`)}
      <label class="field">样本收据（JSON）<textarea required name="receipt" /></label>
      <button disabled=${action.busy}>${settingsCopy.sampleVerify}</button><${Feedback} action=${action} /></form>
  </details>`;
}

// With no library configured, the generated Compose fragment has no library binding yet.
function libraryExample(sharedMount) {
  const target = sharedMount ? '/data' : '/data/media';
  return `# 加入 compose.yaml 中的 x-mediaagent
volumes:
  - type: bind
    source: /volume1${target}
    target: ${target}
    bind: {create_host_path: false}`;
}

function Compose({ snippet }) {
  const area = useRef(null);
  const copy = useAction();
  return html`<label class="field">Compose 挂载片段<textarea ref=${area} readonly rows="6" value=${snippet} /></label>
    <button type="button" onClick=${() => copy.run(async () => {
      try { await navigator.clipboard.writeText(snippet); return '已复制'; }
      catch { area.current.select(); return '已选中片段，可使用系统复制操作。'; }
    })}>${settingsCopy.copySnippet}</button><${Feedback} action=${copy} />`;
}

async function saveStorage(data, value, check, signal) {
  try {
    return await data.save(revision => invoke('settings_update', { key: 'storage', value, expected_revision: revision }, signal),
      { check, signal });
  } catch (error) {
    if (error.message?.endsWith(': Invalid configuration value')) {
      throw { ...error, message: '请检查文件夹位置。媒体库、待整理文件夹和状态目录必须互相独立。' };
    }
    const message = error.message?.replace(/^(?:library\.path|mount_markers\.[^:]+|sources\.[^:]+): /, '');
    throw { ...error, message };
  }
}

export function Storage({ data, status, version, guideStep }) {
  const roots = useLoad(signal => invoke('browse_storage', {}, signal), [version]);
  const [advanced, setAdvanced] = useState(false);
  const [libraryAdvanced, setLibraryAdvanced] = useState(false);
  const problem = roots.value?.needs_writable_mount;
  const diagnostics = Boolean(advanced || problem);
  const mounts = useLoad(signal => diagnostics ? invoke('suggest_mounts', {}, signal) : Promise.resolve(null), [version, diagnostics]);
  const sourcesSave = useAction();
  const [edits, setEdits] = useState({});
  const [added, setAdded] = useState([]);
  const names = sourceNames(data);
  const sourceKey = name => 'sources.' + segment(name);
  const markerKey = name => 'mount_markers.' + segment(name);
  const libraryKey = 'library.path';
  const marker = 'mount_markers.library';
  const isLibrary = key => key === libraryKey || key === marker;
  const saved = key => data.settings[key]?.value ?? '';
  const value = key => Object.hasOwn(edits, key) ? edits[key] || '' : saved(key);
  const reason = key => lockReason(data.settings[key] || { locked: data.locked_paths.includes(key) }, data.file);
  const edit = (key, next) => setEdits(previous => {
    const result = { ...previous, [key]: next || null };
    if (next === saved(key)) delete result[key];
    return result;
  });
  const updateNew = (index, field, next) => setAdded(rows => rows.map((row, i) => i === index ? { ...row, [field]: next } : row));
  const changes = library => Object.fromEntries(Object.entries(edits).filter(([key]) => isLibrary(key) === library));
  const clear = library => setEdits(previous => Object.fromEntries(Object.entries(previous).filter(([key]) => isLibrary(key) !== library)));
  const sourcesDirty = Boolean(Object.keys(changes(false)).length || added.length);
  function clearSources() { clear(false); setAdded([]); }
  const base = useDraftBase(sourcesDirty, clearSources);
  const sharedMount = data.settings['library.link_mode']?.value === 'hardlink';
  const useExample = !mounts.value?.mounts.some(mount => mount.roots.includes('library'))
    || sharedMount && (problem || mounts.value.notes.includes('hardlink_needs_one_mount'));
  const snippet = useExample ? libraryExample(sharedMount) : mounts.value.compose.replace(/^#.*\n/, '# 加入 compose.yaml 中的 x-mediaagent\n');
  function manual(key, title) {
    return html`<label class="field" data-key=${key}>${title}<input value=${value(key)} disabled=${Boolean(reason(key)) || sourcesSave.busy}
      onInput=${e => edit(key, e.target.value)} /></label>`;
  }
  function submitSources(event) {
    event.preventDefault();
    sourcesSave.run(async signal => {
      const updates = changes(false);
      for (const row of added) {
        if (!/^[A-Za-z0-9_-]{1,32}$/.test(row.name)) throw { message: '名称请使用 1 至 32 个英文字母、数字、短横线或下划线。' };
        if (!row.path) throw { message: '请为待整理文件夹选择位置。' };
        const key = sourceKey(row.name);
        if (Object.hasOwn(updates, key)) throw { message: '文件夹名称已存在，请换一个名称。' };
        updates[key] = row.path;
        if (row.marker) updates[markerKey(row.name)] = row.marker;
      }
      await saveStorage(data, updates, base.guard(updates, { creating: added.map(row => sourceKey(row.name)) }), signal);
      clearSources();
      return '下载目录已保存。';
    });
  }
  return html`<${Notice} message=${roots.error} />
    ${problem && html`<aside class="notice" aria-label="媒体库挂载">
      <strong>尚未发现可写的媒体库文件夹</strong>
      <p>${settingsCopy.shareLibrary}</p>
      <details><summary>${t('technicalDetails')}</summary><${Compose} snippet=${snippet} /></details></aside>`}
    <${LibraryEditor} data=${data} guideStep=${guideStep} version=${version}
      onAdvanced=${e => setLibraryAdvanced(e.currentTarget.open)}
      root=${value(libraryKey) || (guideStep ? roots.value?.recommended_library : '') || ''}
      chooseRoot=${p => edit(libraryKey, p)} markerEdits=${changes(true)} onSaved=${() => clear(true)} />
    <${Notice} message=${status?.library_error} />
    ${!guideStep && html`<form class="settings-block" aria-label="下载目录" data-dirty=${sourcesDirty} onSubmit=${submitSources}>
      <h3>下载目录</h3><p>${Object.keys(data.settings).some(k => k.startsWith('qbittorrent.')) ? 'qBittorrent 下载完成的文件' : '请选择要整理的文件夹。'}</p>
      <fieldset disabled=${!data.file.writable || sourcesSave.busy}>
        ${names.map(name => html`<div class="setting" key=${name}><strong>${name}</strong>
          <${FolderChoice} value=${value(sourceKey(name))} onChoose=${path => edit(sourceKey(name), path)}
            disabled=${Boolean(reason(sourceKey(name)))} />
          ${reason(sourceKey(name)) && html`<small>${reason(sourceKey(name))}</small>`}</div>`)}
        ${added.map((row, i) => html`<div class="setting"><label class="field">名称<input required maxlength="32"
          value=${row.name} onInput=${e => updateNew(i, 'name', e.target.value)} /></label>
          <${FolderChoice} value=${row.path} onChoose=${path => updateNew(i, 'path', path)} />
          <button type="button" onClick=${() => setAdded(added.filter((_, n) => n !== i))}>移除</button></div>`)}
        <div class="form-actions"><button type="button" onClick=${() => setAdded([...added, { name: '', path: '', marker: '' }])}>添加文件夹</button>
          ${sourcesDirty && html`<button type="submit" class="primary">保存下载目录</button>`}</div></fieldset>
      <${Feedback} action=${sourcesSave} /></form>`}
    <details class="storage-advanced" onToggle=${e => setAdvanced(e.currentTarget.open)}><summary>${guideStep ? settingsCopy.advanced : settingsCopy.mountDetails}</summary>
      <${StorageLayout} />
      ${manual(libraryKey, '手动填写媒体库路径')}${manual(marker, '媒体库挂载标记')}
      ${!guideStep && names.map(name => html`${manual(sourceKey(name), '手动填写路径 · ' + name)}
        ${manual(markerKey(name), '挂载标记 · ' + name)}`)}
      ${!guideStep && added.map((row, i) => html`<label class="field">手动填写路径 · ${row.name || '新文件夹'}
        <input disabled=${sourcesSave.busy || !data.file.writable} value=${row.path} onInput=${e => updateNew(i, 'path', e.target.value)} /></label>
        <label class="field">挂载标记 · ${row.name || '新文件夹'}
        <input disabled=${sourcesSave.busy || !data.file.writable} value=${row.marker} onInput=${e => updateNew(i, 'marker', e.target.value)} /></label>`)}
      <${Notice} message=${mounts.error} />
      ${!problem && html`<${Compose} snippet=${snippet} />`}
      ${mounts.value?.notes.includes('host_path_assumed') && html`<p>请核对宿主机路径，片段假定它与容器内路径相同。</p>`}
      ${mounts.value?.unresolved.filter(row => row.reason === 'ambiguous_evidence').map(row =>
        html`<p>${row.root} 的挂载信息不唯一，请核对路径证据。</p>`)}
      ${mounts.value && html`<${Sample} checked=${mounts.value.verification} />`}
      <details><summary>路径证据与部署设置</summary><${Fields} data=${data}
        matches=${key => /^(pathspace|path_evidence)\./.test(key)} /></details>
      ${!guideStep && html`<${History} matches=${key => matchesPage('storage', key)} metadataExplained=${libraryAdvanced}
        prefixes=${[...sections.storage, 'library.path']} settings=${data.settings}
        writable=${data.file.writable} save=${data.save} version=${version} />`}
    </details>`;
}
