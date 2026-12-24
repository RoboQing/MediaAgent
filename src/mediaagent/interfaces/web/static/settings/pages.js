import { html, useEffect, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { SettingsChat } from '../chat.js';
import { descriptions, locale, plain, settingsCopy, settingsPages, t, tmmSourceCopy } from '../strings.js';
import { Notice } from '../ui.js';
import { Feedback, Field, Fields, History, useAction, useLoad } from './fields.js';
import { AutomationForm } from './automation-form.js';
import { Models } from './models.js';
import { Storage } from './storage.js';
import { matchesPage, sections } from './policy.js';
import { Engines } from './engines.js';
import { Plugins } from './plugins.js';
import { usageReport } from './usage.js';
import { ServicePage } from './service-pages.js';
import { DraftScope, PageSave, useDirtyForm, useDraftRegistry, useDraftView, usePageDraft } from './page-draft.js';
import { SettingsRows } from './draft-base.js';
import { getRevision, readSettings, saveSettings } from './revision.js';
import { SettingsOverview, summaries } from './overview.js';

export async function loadSettings(signal, guide, scrapeTest = guide) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const [data, status] = await Promise.all([
      invoke('settings_show', {}, signal), invoke('setup_status', { guide, scrape_test: scrapeTest }, signal)]);
    if (data.revision === status.revision) return { data, status, revision: data.revision };
  }
  throw { message: t('reloadingConfig') };
}

export function useSettings(guide = false, scrapeTest = guide, connectionsChanged) {
  const [version, setVersion] = useState(0);
  const [saving, setSaving] = useState(false);
  const [awaitingRows, waitForRows] = useState(false);
  const [effective, setEffective] = useState(null);
  function refresh() {
    setVersion(v => v + 1);
  }
  useEffect(() => {
    window.addEventListener('language-changed', refresh);
    return () => window.removeEventListener('language-changed', refresh);
  }, []);
  const result = useLoad(async signal => {
    try {
      const loaded = await readSettings(() => loadSettings(signal, guide, scrapeTest), signal);
      if (!signal.aborted && getRevision() === loaded.revision) {
        setEffective({ data: loaded.data, status: loaded.status });
        waitForRows(false);
      }
      return loaded;
    } catch (error) {
      if (!signal.aborted) waitForRows(false);
      throw error;
    }
  }, [version, guide, scrapeTest], true);
  async function save(write, { reviewedRevision, check, signal } = {}) {
    setSaving(true);
    try {
      const result = await saveSettings(write, reviewedRevision, check, signal);
      if (result) {
        // Guide readiness and its service identities come from the same guide status read.
        if (!guide && result.effective && result.effective.revision === result.revision) {
          setEffective({data: result.effective, status: result.status});
        } else if (check && result.revision) {
          // A receipt has no normalized values. Keep inputs locked until the reload supplies them.
          waitForRows(true);
        }
        refresh();
      }
      return result;
    } catch (error) {
      if (error.code === 'configuration_changed' || error.code === 'draft_conflict' ||
          (guide && error.code === 'verification_failed')) refresh();
      throw error;
    } finally {
      setSaving(false);
      if (!signal?.aborted) connectionsChanged?.();
    }
  }
  const value = result.value && { ...result.value, status: effective?.status || result.value.status,
    data: { ...(effective?.data || result.value.data), loading: result.loading, getRevision, refresh, save } };
  function recheck() {
    refresh();
    connectionsChanged?.();
  }
  return { ...result, value, version, refresh, recheck, saving: saving || awaitingRows };
}

function Account({ data, changePassword }) {
  const access = key => ['web.allowed_hosts', 'web.https_reverse_proxy'].includes(key);
  return html`<button onClick=${changePassword}>${t('changePassword')}</button>
    <${Fields} data=${data} matches=${access} /><details><summary>${settingsCopy.webDeployment}</summary>
    <${Fields} credentialStates data=${data} matches=${k => k.startsWith('web.') && !access(k)} /></details>`;
}

function About({ data, versionName, version }) {
  const file = data.file;
  const action = useAction();
  const info = [
    [t('version'), versionName], [t('configPath'), file.path], [t('fileAccess'), file.writable ? t('writable') : t('readonly')],
    [t('lastLoadError'), file.last_load_error ? file.last_load_error.location + ' · ' + plain(file.last_load_error.message) : t('noError')],
    [t('lastEdit'), file.last_hand_edit ? new Date(file.last_hand_edit * 1000).toLocaleString(locale) : t('unrecorded')],
  ];
  return html`<section class="panel">
    <${Field} path="ui.language" row=${data.settings['ui.language']} file=${data.file} save=${data.save}
      choices=${['auto', 'zh', 'en']} choiceLabels=${t('languageNames')} />
    <p role="status">${t('activeLanguage')(t('languageNames')[locale === 'en' ? 'en' : 'zh'])}</p>
  </section>
    <${Plugins} data=${data} version=${version} />
    <section class="panel"><h3>${settingsCopy.uploads}</h3><${Fields} data=${data} matches=${k => k.startsWith('uploads.')} /></section>
    <section class="panel"><h3>${settingsCopy.externalAssistants}</h3><${Engines} data=${data} /></section>
    <section class="panel"><a href="#/setup">${settingsCopy.rerunSetup}</a><h3>${settingsCopy.runtimeInfo}</h3><dl class="facts">${info.map(([k, v]) => html`<div><dt>${k}</dt><dd>${v}</dd></div>`)}</dl>
    <button disabled=${action.busy} onClick=${() => action.run(async signal => {
      const check = await invoke('settings_check', {}, signal);
      const summary = check.valid ? t('configValid') : check.error.location + ' · ' + plain(check.error.message);
      return [summary, ...check.warnings].join(' ');
    })}>${t('validateNow')}</button> <${Feedback} action=${action} />
    <details><summary>${settingsCopy.runtimeDeployment}</summary>
      <${Fields} credentialStates data=${data} matches=${k => /^(state|mcp)\./.test(k)} /></details></section>`;
}

const components = { models: Models, storage: Storage, downloader: ServicePage, media: ServicePage, system: About,
  automation: AutomationForm, account: Account };

export function Content({ page, ...props }) {
  const Component = components[page];
  const standalone = useDraftRegistry();
  const dirty = !['models', 'downloader', 'media'].includes(page) && (standalone.dirty || props.data.batch?.dirty);
  const original = useDraftView(props, dirty);
  // Keep editors for removed dynamic rows mounted until their drafts are resolved.
  const missing = original.status.integrations.filter(old => !props.status.integrations.some(
    item => item.kind === old.kind && item.name === old.name));
  const status = missing.length ? { ...props.status, integrations: [...props.status.integrations, ...missing] } : props.status;
  const data = dirty ? { ...props.data, settings: { ...original.data.settings, ...props.data.settings } } : props.data;
  return html`<${SettingsRows.Provider} value=${data.settings}>${!props.data.file.writable && html`<${Notice} message=${t('readonlyConfig') + ' · ' +
    plain(props.data.file.read_only_reason || props.data.file.last_load_error?.message || '')} />`}
    ${page === 'automation' && props.status.download_sync_wait && html`<p>${settingsCopy.finishGuideToSync}</p>`}
    <${DraftScope.Provider} value=${standalone}><${Component} page=${page} ...${props} data=${data} status=${status} /></${DraftScope.Provider}></${SettingsRows.Provider}>`;
}

export function SettingsPage({ page, settingField, version: versionName, username, changePassword, leaveGuard, connectionsChanged, connections,
                               available, refreshOverview, revealSetting }) {
  const chatField = settingField === 'plugins' ? 'plugins.installed' : settingField;
  const connectionPage = ['models', 'media', 'downloader'].includes(page);
  const state = useSettings(false, page === 'media', connectionPage ? connectionsChanged : null);
  const status = state.value?.status;
  const priceKey = status?.integrations.find(row => row.kind === 'model' && row.name === status.chat_backend.name)?.settings.price_key;
  const [priceCheck, recheckPrices] = useState(0);
  const needsCost = Boolean(state.value) && (!page || page === 'models');
  const cost = useLoad(signal => needsCost ? usageReport(signal, priceKey) : Promise.resolve(null),
    [state.version, needsCost, priceKey, priceCheck]);
  useEffect(() => {
    if (!needsCost || cost.loading || cost.value?.prices_status !== 'refreshing') return;
    const timer = setTimeout(() => recheckPrices(n => n + 1), 5000);
    return () => clearTimeout(timer);
  }, [needsCost, cost]);
  const detection = useLoad(signal => !page || ['media', 'downloader'].includes(page) ?
    invoke('detect_services', {}, signal) : Promise.resolve(null), [state.version], true);
  const storage = useLoad(signal => !page || page === 'storage' ? invoke('storage_status', {}, signal) : Promise.resolve(null), [state.version]);
  const root = useRef(null);
  const [pending, setPending] = useState(null);
  const batch = usePageDraft(page, state.value?.data);
  const [metadataExplained, setMetadataExplained] = useState(false);
  const feedback = metadataExplained && batch.action.error
    ? { ...batch, action: { ...batch.action, error: tmmSourceCopy.feedback(batch.action.error) } } : batch;
  const dirty = useDirtyForm(root);
  useLayoutEffect(() => {
    leaveGuard.current = target => {
      if (root.current?.querySelector('[aria-busy="true"]')) return false;
      if (!dirty()) return true;
      setPending(target); return false;
    };
    return () => { leaveGuard.current = null; };
  }, []);
  const title = settingsPages[page] || t('settings');
  const summary = state.value && summaries(state.value, detection.value?.services, cost.value, versionName, username, storage.value, connections);
  const edits = ['models', 'system', 'downloader', 'media', 'account'].includes(page);
  const footer = (targetGuard, retargets) => html`
    ${page === 'models' && !batch.dirty && html`<${Feedback} action=${batch.action} />`}
      ${edits && (page !== 'models' || batch.dirty) && html`<${PageSave} batch=${feedback} writable=${state.value.data.file.writable && !state.saving} />`}
      ${page !== 'storage' && html`<${History} matches=${k => page === 'system' || matchesPage(page, k)} prefixes=${page === 'system' ? undefined : sections[page]}
        targetGuard=${targetGuard} retargets=${retargets} dirty=${batch.dirty} settings=${state.value.data.settings}
        writable=${state.value.data.file.writable && !state.saving} save=${state.value.data.save} version=${state.version} />`}`;
  return html`<div class="settings-workspace" ref=${root}>
    <div class="page-heading"><h1 tabindex="-1" data-route-heading>${title}</h1>
      <${SettingsChat} topic=${page || 'overview'} field=${chatField || undefined} available=${available}
        revealSetting=${revealSetting} refreshOverview=${refreshOverview}
        refresh=${() => { state.refresh(); connectionsChanged(); }} /></div>
    ${['media', 'automation'].includes(page) && html`<p>${t('scrapeHint')}</p>`}
    <${Notice} message=${state.error || cost.error || detection.error} />
    ${(detection.error || page === 'media') && html`<button disabled=${detection.loading} onClick=${state.recheck}>${t('healthRecheck')}</button>`}
    ${state.error && html`<button onClick=${state.refresh}>${settingsCopy.reloadSettings}</button>`}
    ${pending && html`<section role="alertdialog" aria-label=${settingsCopy.discardTitle} class="discard panel">
      <strong>${settingsCopy.hasDraft}</strong><p>${settingsCopy.discardOnLeave}</p>
      <button autofocus onClick=${() => setPending(null)}>${settingsCopy.keepEditing}</button>
      <button onClick=${() => { leaveGuard.current = null; pending.leave(); }}>${settingsCopy.discardAndContinue}</button></section>`}
    ${!state.value && state.loading && html`<p role="status">${settingsCopy.readingSettings}</p>`}
    ${!page ? html`<${SettingsOverview} summary=${summary} report=${cost.value} />` : state.value && html`
      ${descriptions[page] && html`<p class="effective">${t('effective')}${summary[page]}</p>`}
      <section class="settings-detail"><fieldset class="page-editors" disabled=${state.saving || batch.action.busy}>
        <${Content} page=${page} onMetadata=${setMetadataExplained} settingField=${settingField} modelFooter=${page === 'models' && footer} ...${state.value} data=${{...state.value.data, batch: edits ? batch : null}}
          report=${cost.value} discovery=${detection} recheck=${state.recheck} refresh=${state.refresh} version=${state.version} versionName=${versionName} changePassword=${changePassword} />
      </fieldset>
      ${page !== 'models' && footer()}</section>`}</div>`;
}
