import { settingsCopy } from '../strings.js';
import { html, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { Notice } from '../ui.js';
import { t } from '../strings.js';
import { Feedback, lockReason, segment, useAction, useFormDraft, useLoad } from './fields.js';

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
        html`<label class="field">${title}<input required name=${key} /></label>`)}
      <label class="field">样本收据（JSON）<textarea required name="receipt" /></label>
      <button disabled=${action.busy}>${settingsCopy.sampleVerify}</button><${Feedback} action=${action} /></form>
  </details>`;
}

function StorageRoots({ data, candidates, refresh }) {
  const action = useAction();
  const [edits, setEdits] = useState({});
  const [added, setAdded] = useState([]);
  const names = Object.keys(data.settings).filter(k => k.startsWith('sources.')).map(k => k.slice(8));
  const fields = [...new Set(['library.path', ...names.map(n => 'sources.' + n),
    'mount_markers.library', ...names.map(n => 'mount_markers.' + n),
    ...Object.keys(data.settings).filter(k => k.startsWith('mount_markers.'))])];
  const current = key => data.settings[key]?.value || '';
  const change = (key, value) => setEdits(previous => {
    const next = { ...previous };
    if (value === current(key)) delete next[key];
    else next[key] = value || null;
    return next;
  });
  const editNew = (index, field, value) => setAdded(rows => rows.map((row, i) =>
    i === index ? { ...row, [field]: value } : row));
  function field(key) {
    const row = data.settings[key] || { locked: data.locked_paths.includes(key) };
    const reason = lockReason(row, data.file);
    const marker = key.startsWith('mount_markers.');
    const title = marker ? '挂载标记 · ' + key.slice('mount_markers.'.length) : key === 'library.path' ? settingsCopy.libraryPath : '下载源 · ' + key.slice(8);
    return html`<div class="setting" key=${key} data-key=${key}><label for=${key}>${title}</label>
      <small><code>${key}</code> · ${row.default ? settingsCopy.defaultValue : current(key) ? settingsCopy.set : settingsCopy.unset}</small>
      <input id=${key} value=${Object.hasOwn(edits, key) ? edits[key] || '' : current(key)}
        list=${marker ? undefined : 'source-candidates'} disabled=${Boolean(reason)} onInput=${e => change(key, e.target.value)} />
      ${reason && html`<small class="lock-note">🔒 ${reason}</small>`}</div>`;
  }
  const dirty = Boolean(Object.keys(edits).length || added.length);
  return html`<form data-dirty=${dirty} onSubmit=${e => {
    e.preventDefault();
    action.run(async signal => {
      const value = { ...edits };
      for (const row of added) {
        const name = segment(row.name);
        const key = 'sources.' + name;
        if (Object.hasOwn(value, key) || names.includes(name)) throw { message: '此下载源标识已存在。' };
        value[key] = row.path;
        if (row.marker) value['mount_markers.' + name] = row.marker;
      }
      await invoke('settings_update', { key: 'storage', value }, signal);
      setEdits({}); setAdded([]); refresh(); return '存储路径已核验并保存';
    });
  }}><fieldset disabled=${action.busy || !data.file.writable}><legend>存储路径</legend>
    <datalist id="source-candidates">${candidates.map(v => html`<option value=${v} />`)}</datalist>
    ${fields.filter(k => !k.startsWith('mount_markers.')).map(field)}
    <details><summary>${settingsCopy.mountMarkers}</summary>${fields.filter(k => k.startsWith('mount_markers.')).map(field)}</details>
    ${added.map((row, i) => html`<fieldset><legend>新下载源</legend>
      <label class="field">${settingsCopy.sourceId}<input required maxlength="32" value=${row.name} onInput=${e => editNew(i, 'name', e.target.value)} /></label>
      <label class="field">${settingsCopy.sourcePath}<input required list="source-candidates" value=${row.path} onInput=${e => editNew(i, 'path', e.target.value)} /></label>
      <label class="field">挂载标记（可选）<input value=${row.marker} onInput=${e => editNew(i, 'marker', e.target.value)} /></label>
      <button type="button" onClick=${() => setAdded(added.filter((_, n) => n !== i))}>移除新下载源</button></fieldset>`)}
    <button type="button" onClick=${() => setAdded([...added, { name: '', path: '', marker: '' }])}>添加下载源</button>
    <button disabled=${!dirty} class="primary">核验并保存存储路径</button></fieldset>
    <${Feedback} action=${action} /></form>`;
}

export function Storage({ data, refresh, version }) {
  const result = useLoad(signal => Promise.all(['inspect_paths', 'suggest_mounts', 'storage_status']
    .map(cap => invoke(cap, {}, signal))), [version]);
  const compose = useRef(null);
  const copy = useAction();
  if (!result.value) return html`<${Notice} message=${result.error} />`;
  const [paths, mounts, volumes] = result.value;
  const roots = Object.entries(paths.roots);
  const candidates = [...new Set([...(paths.mount_candidates || []).map(m => m.path),
    ...roots.map(([, r]) => r.local), ...paths.declared_mounts.filter(m => m.service === 'mediaagent').map(m => m.visible)].filter(Boolean))];
  return html`<h3>检测到的路径</h3>
    ${!candidates.length && html`<p>${t('noPaths')} 在 NAS 容器的存储空间设置中，将下载目录映射为只读，将媒体库映射为可写。应用挂载并重建容器后，在这里选择容器内路径。</p>`}
    <ul class="paths">${(paths.mount_candidates || []).map(m => html`<li><code>${m.path}</code> · 挂载 ID ${m.id}</li>`)}
      ${roots.map(([name, root]) => html`<li><b>${name}</b> · ${root.local || root.error}
        · ${volumes[name]?.online ? '在线' : '离线'} ${root.mount && ' · 挂载 ID ' + root.mount.id}
        <ul>${root.candidates?.map(c => html`<li>${c.service} · ${c.visible_path}</li>`)}</ul></li>`)}</ul>
    <${StorageRoots} data=${data} candidates=${candidates} refresh=${refresh} />
    <details><summary>Compose 挂载片段</summary><textarea ref=${compose} aria-label="Compose 挂载片段" readonly rows="8" value=${mounts.compose} />
      <button onClick=${() => copy.run(async () => {
        try { await navigator.clipboard.writeText(mounts.compose); return '已复制'; }
        catch { compose.current.select(); return '已选中片段，可使用系统复制操作。'; }
      })}>${settingsCopy.copySnippet}</button><${Feedback} action=${copy} />
      ${mounts.notes.includes('host_path_assumed') && html`<p>请核对宿主机路径，当前片段假设它与容器内路径相同。</p>`}
      ${mounts.unresolved.map(r => html`<p>${r.root} · ${r.reason === 'hardlink_needs_one_mount' ? '硬链接需要同一个挂载点。' : '挂载信息不唯一，请核对。'}</p>`)}
    </details><${Sample} checked=${mounts.verification} />`;
}
