import { useDraftBase } from './draft-base.js';
import { settingsCopy, t } from '../strings.js';
import { html, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { Notice, StorageLayout } from '../ui.js';
import { LibraryEditor } from './libraries.js';
import { CategoryRules } from './categories.js';
import { NamingTemplates } from './naming.js';
import { FolderChoice } from './folder-browser.js';
import { Feedback, Fields, History, lockReason, segment, sourceNames, useAction, useFormDraft, useLoad } from './fields.js';
import { matchesPage, sections } from './policy.js';

function Sample({ checked }) {
  const draft = useFormDraft();
  const action = useAction();
  return html`<details><summary>${settingsCopy.sampleOptional}</summary>
    <p>${t('sampleReceiptHint')}</p>
    ${checked.map(row => html`<p>${row.root} · ${row.consumer} · ${row.visible_path} · ${row.verified_at ? t('checked') : t('guidePending')}</p>`)}
    <form ...${draft.props} onSubmit=${e => {
      e.preventDefault(); const form = e.currentTarget; const values = new FormData(form);
      action.run(async signal => {
        let receipt;
        try { receipt = JSON.parse(values.get('receipt')); } catch { throw { message: t('receiptJson') }; }
        await invoke('verify_path_sample', { ...Object.fromEntries(values), receipt }, signal); form.reset(); draft.saved(); return t('samplePassed');
      });
    }}>
      ${[['root', t('rootId')], ['file', t('videoPath')], ['consumer', t('consumer')]].map(([key, title]) =>
        html`<label class="field" data-key=${key}>${title}<input required name=${key} /></label>`)}
      <label class="field">${t('sampleReceipt')}<textarea required name="receipt" /></label>
      <button disabled=${action.busy}>${settingsCopy.sampleVerify}</button><${Feedback} action=${action} /></form>
  </details>`;
}

// With no library configured, the generated Compose fragment has no library binding yet.
function libraryExample(sharedMount) {
  const target = sharedMount ? '/data' : '/data/media';
  return `${t('composeHint')}
volumes:
  - type: bind
    source: /volume1${target}
    target: ${target}
    bind: {create_host_path: false}`;
}

function Compose({ snippet }) {
  const area = useRef(null);
  const copy = useAction();
  return html`<label class="field">${t('composeSnippet')}<textarea ref=${area} readonly rows="6" value=${snippet} /></label>
    <button type="button" onClick=${() => copy.run(async () => {
      try { await navigator.clipboard.writeText(snippet); return t('copied'); }
      catch { area.current.select(); return t('copySelection'); }
    })}>${settingsCopy.copySnippet}</button><${Feedback} action=${copy} />`;
}

async function saveStorage(data, value, check, signal) {
  try {
    return await data.save(revision => invoke('settings_update', { key: 'storage', value, expected_revision: revision }, signal),
      { check, signal });
  } catch (error) {
    if (error.message?.endsWith(': Invalid configuration value')) {
      throw { ...error, message: t('separatePaths') };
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
  const snippet = useExample ? libraryExample(sharedMount) : mounts.value.compose.replace(/^#.*\n/, t('composeHint') + '\n');
  function manual(key, title) {
    return html`<label class="field" data-key=${key}>${title}<input value=${value(key)} disabled=${Boolean(reason(key)) || sourcesSave.busy}
      onInput=${e => edit(key, e.target.value)} /></label>`;
  }
  function submitSources(event) {
    event.preventDefault();
    sourcesSave.run(async signal => {
      const updates = changes(false);
      for (const row of added) {
        if (!/^[A-Za-z0-9_-]{1,32}$/.test(row.name)) throw { message: t('sourceNameFormat') };
        if (!row.path) throw { message: t('chooseSource') };
        const key = sourceKey(row.name);
        if (Object.hasOwn(updates, key)) throw { message: t('nameTaken') };
        updates[key] = row.path;
        if (row.marker) updates[markerKey(row.name)] = row.marker;
      }
      await saveStorage(data, updates, base.guard(updates, { creating: added.map(row => sourceKey(row.name)) }), signal);
      clearSources();
      return t('downloadsSaved');
    });
  }
  return html`<${Notice} message=${roots.error} />
    ${problem && html`<aside class="notice" aria-label=${t('libraryMount')}>
      <strong>${t('noWritableFolder')}</strong>
      <p>${settingsCopy.shareLibrary}</p>
      <details><summary>${t('technicalDetails')}</summary><${Compose} snippet=${snippet} /></details></aside>`}
    <${LibraryEditor} data=${data} guideStep=${guideStep} version=${version}
      onAdvanced=${e => setLibraryAdvanced(e.currentTarget.open)}
      root=${value(libraryKey) || (guideStep ? roots.value?.recommended_library : '') || ''}
      chooseRoot=${p => edit(libraryKey, p)} markerEdits=${changes(true)} onSaved=${() => clear(true)} />
    <${Notice} message=${status?.library_error} />
    ${!guideStep && html`<${CategoryRules} data=${data} version=${version} /><${NamingTemplates} data=${data} />`}
    ${!guideStep && html`<form class="settings-block" aria-label=${t('downloadFolder')} data-dirty=${sourcesDirty} onSubmit=${submitSources}>
      <h3>${t('downloadFolder')}</h3><p>${Object.keys(data.settings).some(k => k.startsWith('qbittorrent.')) ? t('completedQbit') : t('selectDownloads')}</p>
      <fieldset disabled=${!data.file.writable || sourcesSave.busy}>
        ${names.map(name => html`<div class="setting" key=${name}><strong>${name}</strong>
          <${FolderChoice} value=${value(sourceKey(name))} onChoose=${path => edit(sourceKey(name), path)}
            disabled=${Boolean(reason(sourceKey(name)))} />
          ${reason(sourceKey(name)) && html`<small>${reason(sourceKey(name))}</small>`}</div>`)}
        ${added.map((row, i) => html`<div class="setting"><label class="field">${t('browseName')}<input required maxlength="32"
          value=${row.name} onInput=${e => updateNew(i, 'name', e.target.value)} /></label>
          <${FolderChoice} value=${row.path} onChoose=${path => updateNew(i, 'path', path)} />
          <button type="button" onClick=${() => setAdded(added.filter((_, n) => n !== i))}>${t('removeFile')}</button></div>`)}
        <div class="form-actions"><button type="button" onClick=${() => setAdded([...added, { name: '', path: '', marker: '' }])}>${t('addFolder')}</button>
          ${sourcesDirty && html`<button type="submit" class="primary">${t('saveDownloads')}</button>`}</div></fieldset>
      <${Feedback} action=${sourcesSave} /></form>`}
    <details class="storage-advanced" onToggle=${e => setAdvanced(e.currentTarget.open)}><summary>${guideStep ? settingsCopy.advanced : settingsCopy.mountDetails}</summary>
      <${StorageLayout} />
      ${manual(libraryKey, t('enterLibraryPath'))}${manual(marker, t('libraryMarker'))}
      ${!guideStep && names.map(name => html`${manual(sourceKey(name), t('manualPath') + ' ' + name)}
        ${manual(markerKey(name), t('markerLabel') + ' ' + name)}`)}
      ${!guideStep && added.map((row, i) => html`<label class="field">${t('manualPath')} ${row.name || t('newDirectory')}
        <input disabled=${sourcesSave.busy || !data.file.writable} value=${row.path} onInput=${e => updateNew(i, 'path', e.target.value)} /></label>
        <label class="field">${t('markerLabel')} ${row.name || t('newDirectory')}
        <input disabled=${sourcesSave.busy || !data.file.writable} value=${row.marker} onInput=${e => updateNew(i, 'marker', e.target.value)} /></label>`)}
      <${Notice} message=${mounts.error} />
      ${!problem && html`<${Compose} snippet=${snippet} />`}
      ${mounts.value?.notes.includes('host_path_assumed') && html`<p>${t('checkHostPath')}</p>`}
      ${mounts.value?.unresolved.filter(row => row.reason === 'ambiguous_evidence').map(row =>
        html`<p>${row.root} ${t('unknownMount')}</p>`)}
      ${mounts.value && html`<${Sample} checked=${mounts.value.verification} />`}
      <details><summary>${t('deploymentPaths')}</summary><${Fields} data=${data}
        matches=${key => /^(pathspace|path_evidence)\./.test(key)} /></details>
      ${!guideStep && html`<${History} matches=${key => matchesPage('storage', key)} metadataExplained=${libraryAdvanced}
        prefixes=${[...sections.storage, 'library.path']} settings=${data.settings}
        writable=${data.file.writable} save=${data.save} version=${version} />`}
    </details>`;
}
