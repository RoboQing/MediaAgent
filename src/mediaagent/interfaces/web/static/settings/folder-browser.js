import { t } from '../strings.js';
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
  return html`<dialog class="folder-browser" ref=${dialog} aria-label=${t('chooseFolder')} onCancel=${close}>
    <h2>${t('chooseFolder')}</h2>
    <nav class="folder-trail" aria-label=${t('currentLocation')}>
      <button type="button" disabled=${base || !trail.length} onClick=${() => setTrail([])}>${t('availableFolders')}</button>
      ${trail.map((part, index) => html`<span> / <button type="button" disabled=${index === trail.length - 1}
        onClick=${() => setTrail(trail.slice(0, index + 1))}>${index ? leaf(part) : part}</button></span>`)}
    </nav>
    <${Notice} message=${listing.error} />
    ${!current && !listing.error && html`<p role="status">${t('loadingFolders')}</p>`}
    ${current && html`<ul class="folder-list">${current.folders.map(folder => html`<li key=${folder.path}>
      <button type="button" disabled=${!folder.readable} onClick=${() => setTrail([...trail, folder.path])}>
        <span>${path ? leaf(folder.path) : folder.path}</span><small>${t('parentheses')(!folder.readable ? t('inaccessible') : folder.writable ? t('writable') : t('readonly'))}</small>
      </button></li>`)}</ul>
      ${!current.folders.length && html`<p>${path ? t('noChildren') : t('noFolders')}</p>`}
      ${path && html`<div class="folder-preview"><strong>${t('videoPreview')}</strong>
        <p>${t('videoCount')(current.video_count, current.truncated)}</p>
        ${current.examples.length > 0 && html`<ul>${current.examples.map(name => html`<li>${name}</li>`)}</ul>`}</div>
        ${writable && !current.writable && html`<p>${t('readOnlyFolder')}</p>`}`}
      ${current.truncated && html`<p>${t('partialListing')}</p>`}`}
    ${base && current && html`<button type="button" onClick=${() => setCreate(true)}>${t('newFolder')}</button>`}
    ${create && html`<label class="field">${t('folderName')}<input autofocus value=${name} onInput=${e => setName(e.target.value)} /></label>
      <small>${t('createOnSave')}</small>`}
    <div class="form-actions"><button type="button" onClick=${close}>${t('cancel')}</button>
      <button type="button" class="primary" disabled=${!selectable || (create ? !name.trim() || /[\\/]/.test(name) : base && path === base)} onClick=${() => choose(create ? path + '/' + name : path)}>${t('chooseHere')}</button></div>
  </dialog>`;
}

export function FolderChoice({ value, onChoose, caption, base, writable = false, disabled = false }) {
  const [open, setOpen] = useState(false);
  return html`<div class="folder-choice">${value && html`<span>${value}</span>`}
    <button type="button" disabled=${disabled} onClick=${() => setOpen(true)}>${caption || (value ? t('change') : t('chooseFolder'))}</button>
    ${open && html`<${FolderBrowser} base=${base} writable=${writable} close=${() => setOpen(false)}
      choose=${path => { onChoose(path); setOpen(false); }} />`}</div>`;
}
