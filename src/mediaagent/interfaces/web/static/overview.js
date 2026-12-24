import { createContext, html, useCallback, useContext, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { locale, guideSteps, approvalMode, healthMessages, label, libraryCopy, serviceName, serverText, plain, settingsPages, t } from './strings.js';
import { errorText, invoke } from './api.js';
import { Icon, Notice, reveal, settingsHref } from './ui.js';
import { useLoad } from './settings/fields.js';
import { settingsEvents } from './settings/revision.js';
import { WorkList } from './job-review.js';
import { ListMonitor, useListPage } from './list-monitor.js';
import { ReviewStatus, route, useReview } from './review-ui.js';

function formatTime(seconds) {
  if (!Number.isFinite(seconds)) return null;
  const date = new Date(seconds * 1000);
  return Number.isFinite(date.getTime()) ? date.toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' }) : null;
}

const Health = createContext(null);
const healthSetting = /^(sources|mount_markers|path_evidence|pathspace|library|destinations|plex|qbittorrent)(\.|$)/;

// Share the last snapshot for this signed-in session. A save may still be checking
// when the operator returns to an overview. Never replace it with an older read.
export function HealthProvider({ children }) {
  const [state, setState] = useState({});
  const active = useRef(null);
  const load = useCallback(async (refresh = false) => {
    if (active.current) {
      if (!refresh) return;
      if (active.current.refresh) {
        active.current.again = true;
        return;
      }
      active.current.controller.abort();
    }
    const request = { controller: new AbortController(), refresh };
    const { signal } = request.controller;
    active.current = request;
    if (refresh) setState(old => ({ ...old, checking: true }));
    try {
      const report = await invoke('health_report', refresh ? { refresh } : {}, signal);
      if (!signal.aborted) setState(old => ({ report, background: !refresh,
        revision: (old.revision || 0) + Number(refresh) }));
    } catch {
      if (!signal.aborted) setState(old => ({ ...old, checking: false, failed: true }));
    } finally {
      if (active.current === request) {
        active.current = null;
        if (request.again && !signal.aborted) load(true);
      }
    }
  }, []);
  useEffect(() => {
    const saved = event => { if (event.detail.some(key => healthSetting.test(key))) load(true); };
    const proposal = () => load(true);
    window.addEventListener('proposal-saved', proposal);
    settingsEvents.addEventListener('saved', saved);
    return () => {
      window.removeEventListener('proposal-saved', proposal);
      settingsEvents.removeEventListener('saved', saved);
      active.current?.controller.abort();
    };
  }, [load]);
  return html`<${Health.Provider} value=${{ ...state, load }}>${children}<//>`;
}

export function HealthList({ home }) {
  const { report, failed, checking, load } = useContext(Health);
  const summary = useRef(null);
  const [focused, setFocused] = useState(null);
  useEffect(() => {
    const read = () => { if (!document.hidden) load(); };
    read();
    const timer = setInterval(read, 30000);
    document.addEventListener('visibilitychange', read);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', read);
    };
  }, [load]);
  async function recheck() {
    await load(true);
    reveal(summary.current);
  }
  // Moving a keyed article can blur its link. Keep the original slots until blur,
  // emptying resolved rows and appending new findings after the existing ones.
  const rows = new Map((report?.findings || []).map(item => [item.code + item.subject, item]));
  const order = [...new Set([...(focused?.order || []), ...rows.keys()])];
  function keepClickTarget(event) {
    // Collapsing the retired row on mousedown would move the link before mouseup.
    if (event.button === 0 && focused && !rows.has(focused.key)) event.preventDefault();
  }
  function finding(key) {
    const item = rows.get(key);
    if (!item && key !== focused?.key) return html`<article key=${key} hidden></article>`;
    const settings = item ? item.settings : focused.settings;
    return html`<article key=${key} class=${item ? 'explanation' : 'explanation waiting'}>
      <div>${item ? html`<h3>${item.title}</h3><p class="instance">${item.subject_text}</p>
        <p>${item.what} ${item.impact}</p><p>${item.fix}</p>
        <small>${(failed || !item.complete) && healthMessages.incomplete + ' · '}
          ${healthMessages.confirmed} ${formatTime(item.last_seen)}</small>` : t('healthRetired')}</div>
      <div class="explanation-links"><a class="instance" href=${settingsHref(settings)}
        onFocus=${() => setFocused({ key, settings, order })} onBlur=${() => setFocused(null)}
        onMouseDown=${keepClickTarget}>${settings.breadcrumb}</a></div>
    </article>`;
  }
  return html`<section class="panel" aria-label=${t('healthTitle')}>
    <header class="section-header"><h2>${t('healthTitle')}</h2>
      <div class="actions">${home && html`<a href="#/settings">${t('goSettings')}</a>`}
      <button type="button" disabled=${checking} onClick=${recheck}>${t(checking ? 'healthChecking' : 'healthRecheck')}</button></div>
    </header>
    <div ref=${summary} tabindex="-1" role=${failed ? 'alert' : 'status'} class=${failed ? 'notice' : undefined}>
      <span class=${!failed && report?.status === 'clean' ? 'status' : undefined} data-status="reachable">
        ${failed ? t('healthUnavailable') : report?.summary || t('loading')}</span>
      ${report?.last_checked && html`<small> · ${healthMessages.checked} ${formatTime(report.last_checked)}</small>`}
    </div>
    ${order.map(finding)}
  </section>`;
}

function WorkPanels({ changed }) {
  const { report, revision = 0, background } = useContext(Health);
  const review = useReview(async signal => {
    const { pending, proposals, decisions, findings, recent, remaining } = await invoke('work_summary', {}, signal);
    return { remaining, rows: [...pending,
      ...proposals.map(p => ({ id: p.id, title: p.key, status: t('setupProposals'), reason: label('proposalStatus', p.status), href: route('proposals', p.id) })),
      ...decisions.map(d => ({ id: d.id, title: d.objective, status: t('goalProposals'), reason: label('decision', d.kind), href: route('goals', d.goal_id) + '/' + d.id })),
      ...findings.map(f => ({ id: JSON.stringify([f.code, f.subject]), title: f.subject_text, status: f.title,
        reason: f.what, href: settingsHref(f.settings), settings: f.settings })), ...recent] };
  }, changed, [revision, report?.last_checked].join('/'), background);
  const page = useListPage('home', review);
  if (!page) return html`<${ReviewStatus} review=${review} />`;
  const pending = page.rows.filter(row => !row.href && row.kind !== 'result');
  const links = page.rows.filter(row => row.href);
  const results = new Map();
  for (const row of page.rows) {
    if (row.kind !== 'result') continue;
    if (!results.has(row.job_id)) results.set(row.job_id, { id: row.job_id, work_rows: [] });
    results.get(row.job_id).work_rows.push(row);
  }
  return html`<section class="panel" aria-label=${t('todo')}>
    <header class="section-header"><h2>${t('todo')}</h2><a href="#/workbench/pending">${t('pending')}</a></header>
    <${ReviewStatus} review=${review} />
    <${WorkList} caption=${t('todo')} jobs=${pending} review=${review}>
    ${links.length > 0 && links.map(item => html`<article class="entry" key=${item.id}>
      <strong>${item.title}</strong>
      <div><span class="status" data-status="offline">${item.status}</span>${item.reason && html`<p>${item.reason}</p>`}</div>
      <div class="actions"><a href=${item.href} title=${item.settings?.breadcrumb}>${t(item.settings ? 'goSettings' : 'reviewProposal')}</a></div>
    </article>`)}
    </${WorkList}>
    ${page.remaining > 0 && html`<p><a href="#/workbench/pending">${t('remainingWork')(page.remaining)}</a></p>`}
  </section>
  <section class="panel" aria-label=${t('recent')}>
    <header class="section-header"><h2>${t('recent')}</h2><a href="#/workbench/history">${t('viewHistory')}</a></header>
    <${WorkList} caption=${t('recent')} jobs=${[...results.values()]} review=${review} at="recent" />
  </section>`;
}

export function Workbench({ onVersionChange, overview, changed, file, banner, dismiss, completedSync }) {
  const [action, setAction] = useState(null);
  const connected = overview?.integrations.find(entry => entry.kind === 'plex' && entry.status === 'reachable');
  const plex = useLoad(signal => connected ? invoke('list_plex_sections', {}, signal) : Promise.resolve(null), [overview]);
  const catalog = connected && plex.value;
  const pendingTypes = new Set(Object.values(catalog?.candidates || {}).map(ids =>
    catalog.sections.find(s => s.id === ids[0])?.type).filter(Boolean));
  async function run(at, work, done) {
    setAction({ at, pending: true });
    try {
      const error = await work();
      setAction({ at, error, message: error || done });
    } catch (failure) {
      setAction({ at, error: true, message: errorText(failure) });
    }
  }
  const result = at => action?.at === at && !action.pending && html`<p tabindex="-1" ref=${reveal}
    class=${action.error ? 'notice' : undefined} role=${action.error ? 'alert' : 'status'}>${action.message}</p>`;
  return html`
  ${completedSync != null && html`<aside class="panel" ref=${reveal} tabindex="-1">
    <p>${completedSync === 'manual' ? html`${t('guideCompletion').manual[0]}<a href="#/workbench/browse/downloads">${t('downloads')}</a>${t('guideCompletion').manual[1]}` : t('guideCompletion')[completedSync]}</p>
    ${completedSync === 'no_mapping' ? html`<a href=${settingsHref({page: 'downloader'})}>${settingsPages.downloader}</a>` :
      html`<a href="#/workbench/history">${t('viewProgress')}</a>`}</aside>`}
  ${file?.last_load_error && html`<${Notice} message=${t('configProblem') + ' ' + fileError(file.last_load_error)} />`}
  ${file?.read_only_reason && html`<${Notice} message=${t('readonlyConfig') + ' · ' + plain(file.read_only_reason)} />`}
  ${banner && html`<aside class="guide-banner"><p>${t('guideBanner')} <a href="#/setup">${t('resumeGuide')}</a></p>
    <button disabled=${action?.pending} onClick=${() => run('dismiss', dismiss, t('dismissed'))}>
      ${action?.at === 'dismiss' && action.pending ? t('dismissing') : t('dismiss')}</button></aside>`}
  ${result('dismiss')}
  <${ListMonitor} onVersionChange=${onVersionChange}><${WorkPanels} changed=${changed} /></${ListMonitor}>
  <${HealthList} home />
  ${[...pendingTypes].map(kind => html`<aside class="panel">
    <a href="#/settings/storage?field=library.libraries">${serverText(libraryCopy.sectionNotice[kind], serviceName(connected))}</a></aside>`)}`;
}

function fileError(error) {
  return [error.path, error.location, plain(error.message)].filter(Boolean).join(' · ');
}

function Facts({ rows }) {
  return html`<dl class="facts">${rows.map(([name, value]) => html`<div key=${name}>
    <dt>${name}</dt><dd>${value}</dd></div>`)}</dl>`;
}

function About({ file, version }) {
  return html`<${Facts} rows=${[
    [t('version'), plain(version)], [t('configPath'), file.path],
    [t('fileAccess'), t(file.writable ? 'writable' : 'readonly')],
    [t('lastLoadError'), file.last_load_error ? fileError(file.last_load_error) : t('noError')],
    [t('lastEdit'), file.last_hand_edit ? new Date(file.last_hand_edit * 1000).toLocaleString(locale) : t('unrecorded')],
  ]} />`;
}

function Account({ settings, changePassword }) {
  const rows = Object.entries(settings).filter(([key]) => key.startsWith('web.'))
    .map(([key, row]) => [key, typeof row.value === 'string' ? row.value : JSON.stringify(row.value)]);
  return html`<button onClick=${changePassword}>${t('changePassword')}</button>
    <h3>${t('webSection')}</h3><p class="lock-note"><${Icon} name="lock" /> ${t('webLock')}</p>
    <${Facts} rows=${rows} />`;
}

export function SettingsPage({ page, details, version, showGuide, changePassword }) {
  let body = html`<p>${t('settingsComing')}</p>`;
  if (page === 'about' || page === 'account') {
    if (!details) body = html`<p role="status">${t('loading')}</p>`;
    else if (page === 'about') body = html`<${About} file=${details.file} version=${version} />`;
    else body = html`<${Account} settings=${details.settings} changePassword=${changePassword} />`;
  }
  return html`<div class="page-heading"><h1 tabindex="-1">${t('settings')}</h1>
      ${showGuide && html`<a href="#/setup">${t('guide')}</a>`}</div>
    <div class="split-layout">
      <nav class="section-links" aria-label=${t('settingsPages')}>
        ${Object.entries(settingsPages).map(([key, name]) => html`<a key=${key} href=${'#/settings/' + key}
          aria-current=${page === key ? 'page' : undefined}>${name}</a>`)}
      </nav>
      <section class="panel settings-detail"><h2 tabindex="-1" data-route-heading>${settingsPages[page]}</h2>
        ${body}
      </section>
    </div>`;
}

const guideKey = 'mediaagent.setup';
function legacyGuideValues() {
  const values = {};
  try {
    const legacy = JSON.parse(localStorage.getItem(guideKey));
    for (const key of ['seen', 'inProgress', 'completed', 'dismissed', 'skippedServices']) {
      if (typeof legacy?.[key] === 'boolean') values[key] = legacy[key];
    }
    if (Number.isInteger(legacy?.step) && legacy.step >= 0 && legacy.step < guideSteps.length) values.step = legacy.step;
  } catch { /* Storage is unavailable or the old record is malformed. */ }
  return values;
}

export async function initializeGuide(signal) {
  let state = await invoke('get_guide_state', {}, signal);
  let firstVisit = false;
  const needsMigration = state && ['serviceVersion', 'automationVersion'].some(
    key => Object.hasOwn(state, key) && !/^[0-9a-f]{64}$/.test(state[key]));
  if (!state || needsMigration) {
    const values = state ? {} : legacyGuideValues();
    const result = await invoke('update_guide_state', { values, initialize: true }, signal);
    state = result.state;
    firstVisit = result.created && !values.seen && !state.dismissed && !state.completed;
  }
  try { localStorage.removeItem(guideKey); } catch { /* Storage may be disabled. */ }
  return { state, firstVisit };
}

export function needsSetup(overview) {
  return !overview.chat.available || !overview.storage_configured;
}

function Paths() {
  const [paths, setPaths] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const request = new AbortController();
    invoke('inspect_paths', {}, request.signal).then(setPaths).catch(failure => {
      if (!request.signal.aborted) setError(errorText(failure));
    });
    return () => request.abort();
  }, []);
  const roots = Object.entries(paths?.roots || {});
  return html`<h3>${t('pathPreview')}</h3><${Notice} message=${error} />
    ${!paths && !error && html`<p role="status">${t('loading')}</p>`}
    ${paths && (roots.length || paths.declared_mounts.length
      ? html`<ul class="paths">${roots.map(([name, root]) => html`<li key=${name}>
          <b>${name}</b> · <code>${root.local || root.error}</code>
          ${root.mount && html`<p>${t('mountPoint')} <code>${root.mount.path}</code> ·
            ${t('mountId')} <code>${root.mount.id}</code></p>`}
          ${root.candidates?.length > 0 && html`<ul>${root.candidates.map(view => html`<li>
            ${view.service} · <code>${view.visible_path}</code></li>`)}</ul>`}
        </li>`)}
        ${paths.declared_mounts.map(mount => html`<li>${mount.service} · ${mount.storage} · ${mount.visible}</li>`)}</ul>`
      : html`<p>${t('noPaths')}</p>`)}`;
}

export function SetupPage({ overview, guide, update }) {
  const step = Number.isInteger(guide.step) && guideSteps[guide.step] ? guide.step : 0;
  const done = overview && [overview.chat.available, overview.storage_configured, overview.services_configured,
    Boolean(overview.mode && overview.approval && overview.execution)];
  const select = index => update({ step: index });
  return html`<div class="page-heading"><h1 tabindex="-1">${t('guide')}</h1>
    <a href="#/workbench" onClick=${() => update({ dismissed: false })}>${t('later')}</a></div>
    <div class="split-layout"><ol class="guide-steps" aria-label=${t('guideSteps')}>
      ${guideSteps.map(([name], index) => html`<li key=${name}><button aria-current=${step === index ? 'step' : undefined}
        onClick=${() => select(index)}>${index + 1}. ${name}
        <small>${done ? t(done[index] ? 'guideReady' : 'guideMissing') : t('loading')}</small></button></li>`)}
    </ol><section class="panel settings-detail"><h2>${guideSteps[step][0]}</h2>
      <p>${guideSteps[step][1]}</p>
      ${step === 1 && html`<${Paths} />`}
      ${step === 3 && overview && html`<p>${approvalMode(overview)}</p>`}
      <p class="composer-hint">${t('guideForms')}</p>
      <div class="form-actions"><button disabled=${step === 0} onClick=${() => select(step - 1)}>${t('back')}</button>
        ${step < guideSteps.length - 1 ? html`<button class="primary" onClick=${() => select(step + 1)}>${t('next')}</button>`
          : html`<a href="#/workbench">${t('backWorkbench')}</a>`}</div>
    </section></div>`;
}
