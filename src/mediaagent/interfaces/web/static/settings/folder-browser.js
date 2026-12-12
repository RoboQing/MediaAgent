import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { Notice, useModal } from '../ui.js';
import { useLoad } from './fields.js';

function FolderBrowser({ writable, choose, close, base }) {
  const dialog = useModal();
  const [trail, setTrail] = useState(base ? [base] : []);
  const [create, setCreate] = useState(false);
  const [name, setName] = useState('');
  const path = trail.at(-1) ?? null;
  const listing = useLoad(signal => invoke('browse_storage', path === null ? {} : { path }, signal), [path]);
  const current = listing.value?.path === path ? listing.value : null;
  const selectable = current?.readable && (!writable || current.writable);
  const leaf = value => value.split(/[/\\]/).filter(Boolean).at(-1) || value;
  return html`<dialog class="folder-browser" ref=${dialog} aria-label="选择文件夹" onCancel=${close}>
    <h2>选择文件夹</h2>
    <nav class="folder-trail" aria-label="当前位置">
      <button type="button" disabled=${base || !trail.length} onClick=${() => setTrail([])}>可用文件夹</button>
      ${trail.map((part, index) => html`<span> / <button type="button" disabled=${index === trail.length - 1}
        onClick=${() => setTrail(trail.slice(0, index + 1))}>${index ? leaf(part) : part}</button></span>`)}
    </nav>
    <${Notice} message=${listing.error} />
    ${!current && !listing.error && html`<p role="status">正在读取文件夹…</p>`}
    ${current && html`<ul class="folder-list">${current.folders.map(folder => html`<li key=${folder.path}>
      <button type="button" disabled=${!folder.readable} onClick=${() => setTrail([...trail, folder.path])}>
        <span>${path ? leaf(folder.path) : folder.path}</span><small>（${!folder.readable ? '无法访问' : folder.writable ? '可写' : '只读'}）</small>
      </button></li>`)}</ul>
      ${!current.folders.length && html`<p>${path ? '没有子文件夹。' : '尚未发现可选文件夹。'}</p>`}
      ${path && html`<div class="folder-preview"><strong>视频预览</strong>
        <p>${current.truncated ? '已看到' : '共'} ${current.video_count} 个视频</p>
        ${current.examples.length > 0 && html`<ul>${current.examples.map(name => html`<li>${name}</li>`)}</ul>`}</div>
        ${writable && !current.writable && html`<p>此文件夹只读，请选择可写文件夹作为媒体库。</p>`}`}
      ${current.truncated && html`<p>此处条目较多，仅显示部分内容。</p>`}`}
    ${base && current && html`<button type="button" onClick=${() => setCreate(true)}>新建文件夹</button>`}
    ${create && html`<label class="field">新文件夹名称<input autofocus value=${name} onInput=${e => setName(e.target.value)} /></label>
      <small>保存媒体库时创建。</small>`}
    <div class="form-actions"><button type="button" onClick=${close}>取消</button>
      <button type="button" class="primary" disabled=${!selectable || (create ? !name.trim() || /[\\/]/.test(name) : base && path === base)} onClick=${() => choose(create ? path + '/' + name : path)}>选择此文件夹</button></div>
  </dialog>`;
}

export function FolderChoice({ value, onChoose, caption, base, writable = false, disabled = false }) {
  const [open, setOpen] = useState(false);
  return html`<div class="folder-choice">${value && html`<span>${value}</span>`}
    <button type="button" disabled=${disabled} onClick=${() => setOpen(true)}>${caption || (value ? '更改' : '选择文件夹')}</button>
    ${open && html`<${FolderBrowser} base=${base} writable=${writable} close=${() => setOpen(false)}
      choose=${path => { onChoose(path); setOpen(false); }} />`}</div>`;
}
