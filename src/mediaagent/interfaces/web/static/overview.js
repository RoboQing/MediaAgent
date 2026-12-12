import { html, useEffect, useState } from './vendor/htm-preact.module.js';
import { guideSteps, approvalMode, label, libraryCopy, mentionsScrape, plain, settingsPages, t } from './strings.js';
import { errorText, invoke } from './api.js';
import { ConfigGuideLink, followRow, Icon, Notice, PlanInfo, reveal } from './ui.js';
import { useLoad } from './settings/fields.js';
import { UsageCost } from './settings/usage.js';

// The pending page lists these groups in this order from the same query as these counts and the badge.
const countGroups = [['failed', 'failedJobs'], ['jobs', 'pendingJobs'], ['proposals', 'setupProposals'], ['decisions', 'goalProposals']];
const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });

function Status({ value }) {
  return html`<span class="status" data-status=${plain(value)}>${label('connection', value)}</span>`;
}

function Connections({ entries }) {
  return html`<section class="panel"><h2>${t('connections')}</h2>
    <ul class="connections">${entries.map(({ kind, name, status }) => html`
      <li key=${JSON.stringify([kind, name])}>
        <div class="instance"><strong>${label('kind', kind)}</strong>
          ${name != null && html`<span>${plain(name)}</span>`}</div>
        <div class="instance-state"><${Status} value=${status} />
          ${status === 'not_configured' && html`<${ConfigGuideLink} kind=${kind} />`}</div>
      </li>`)}
    </ul></section>`;
}

function capacity(bytes) {
  const units = t('byteUnits');
  let unit = 0;
  while (bytes >= 1000 && unit < units.length - 1) {
    bytes /= 1000;
    unit++;
  }
  return bytes.toLocaleString('zh-CN', { maximumFractionDigits: 1 }) + ' ' + units[unit];
}

function Storage({ storage }) {
  const roots = Object.entries(storage);
  return html`<section class="panel storage"><h2>${t('storage')}</h2>
    ${roots.length === 0 && html`<p class="empty">${t('emptyStorage')}</p>`}
    ${roots.map(([name, info]) => html`<div class="volume" key=${name}>
      <div class="volume-title"><${Icon} name="storage" /><strong>${name === 'library' ? t('library') : name}</strong></div>
      <div class="instance-state"><${Status} value=${info.online ? 'reachable' : info.status || 'offline'} />
        ${info.status === 'not_configured' && html`<${ConfigGuideLink} />`}</div>
      ${info.online && Number.isFinite(info.free_bytes) && html`
        <div class="capacity">${t('free')} <b>${capacity(info.free_bytes)}</b></div>`}
    </div>`)}
  </section>`;
}

function formatTime(seconds) {
  if (!Number.isFinite(seconds)) return null;
  const date = new Date(seconds * 1000);
  return Number.isFinite(date.getTime()) ? dateFormat.format(date) : null;
}

function RecentJobs({ jobs, explainPlan }) {
  const firstPlan = explainPlan && jobs.find(job => ['plan', 'apply', 'rollback'].includes(job.step));
  return html`<section class="panel recent"><header class="section-header"><h2>${t('recent')}</h2>
    <a href="#/workbench/history">${t('allJobs')}</a></header>
    ${jobs.some(mentionsScrape) && html`<small>${t('scrapeHint')}</small>`}
    <div class="table-scroll"><table><thead><tr>
      <th>${t('goal')}</th><th>${t('status')}</th><th>${t('step')}</th><th>${t('updated')}</th>
    </tr></thead><tbody>
    ${jobs.map(job => html`<tr key=${job.id} class="row-link" onClick=${event => followRow(event, '#/workbench/jobs/' + job.id)}>
      <td><a href=${'#/workbench/jobs/' + job.id}>${plain(job.title)}</a></td><td>${plain(job.status_text)}</td><td>${label('step', job.step)}${job === firstPlan && html`<${PlanInfo} />`}</td>
      <td>${formatTime(job.updated ?? job.created) ?? t('unrecorded')}</td>
    </tr>`)}
    </tbody></table></div>
    ${!jobs.length && html`<p class="empty">${t('emptyJobs')}</p>`}
  </section>`;
}

export function Workbench({ overview, jobs, busy, file, refresh, banner, dismiss, completedSync }) {
  const [action, setAction] = useState(null);
  const connected = overview?.integrations.some(entry => entry.kind === 'plex' && entry.status === 'reachable');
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
  return html`<header class="page-heading"><div><h1 tabindex="-1">${t('workbench')}</h1>
    ${overview && html`<${UsageCost} overview=${overview} />`}</div>
    <div><button onClick=${() => run('refresh', refresh, t('refreshed'))} disabled=${busy || action?.pending}>
      <${Icon} name="refresh" />${t(busy || action?.at === 'refresh' && action.pending ? 'refreshing' : 'refresh')}</button>
      ${result('refresh')}</div>
  </header>
  ${completedSync != null && html`<aside class="panel" ref=${reveal} tabindex="-1">
    <p>${completedSync === 'manual' ? html`${t('guideCompletion').manual[0]}<a href="#/workbench/browse/downloads">${t('downloads')}</a>${t('guideCompletion').manual[1]}` : t('guideCompletion')[completedSync]}</p>
    <a href="#/workbench/history">${t('viewProgress')}</a></aside>`}
  ${file?.last_load_error && html`<${Notice} message=${t('configProblem') + ' ' + fileError(file.last_load_error)} />`}
  ${file?.read_only_reason && html`<${Notice} message=${t('readonlyConfig') + ' · ' + label('message', file.read_only_reason)} />`}
  ${banner && html`<aside class="guide-banner"><p>${t('guideBanner')} <a href="#/setup">${t('resumeGuide')}</a></p>
    <button disabled=${action?.pending} onClick=${() => run('dismiss', dismiss, '提示已关闭。')}>
      ${action?.at === 'dismiss' && action.pending ? '正在关闭…' : t('dismiss')}</button></aside>`}
  ${result('dismiss')}
  ${[...pendingTypes].map(kind => html`<aside class="panel">
    <a href="#/settings/storage?field=library.libraries">${libraryCopy.sectionNotice[kind]}</a></aside>`)}
  ${overview && html`
    <p class="policy-summary">${t('policyTitle')} · ${approvalMode(overview)}</p>
    <div class="systems"><${Connections} entries=${overview.integrations} /><${Storage} storage=${overview.storage} /></div>
    <section class="panel"><h2>${t('jobs')}</h2><div class="counts">
      ${countGroups.map(([group, name]) => html`<a key=${group} href="#/workbench/pending">
        <span>${t(name)}</span><strong>${plain(overview.pending_groups[group])}</strong>
      </a>`)}
      <a href="#/workbench/history"><span>${t('inProgressJobs')}</span><strong>${plain(overview.in_progress)}</strong></a>
    </div></section>`}
  ${jobs && html`<${RecentJobs} jobs=${jobs} explainPlan=${overview?.mode !== 'plan'} />`}
  <div class="work-sections">${['pending', 'history', 'browse'].map(key => html`<section key=${key}>
    <h2><a href=${'#/workbench/' + key}>${t(key)}</a></h2>
    ${key === 'browse' && html`<p>${t('browseHint')}</p>`}</section>`)}</div>`;
}

function fileError(error) {
  return [error.path, error.location, label('message', error.message)].filter(Boolean).join(' · ');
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
    [t('lastEdit'), file.last_hand_edit ? new Date(file.last_hand_edit * 1000).toLocaleString('zh-CN') : t('unrecorded')],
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
