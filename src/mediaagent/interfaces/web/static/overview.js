import { html } from './vendor/htm-preact.module.js';
import { label, plain, t } from './strings.js';
import { ConfigGuideLink, Icon, Notice } from './ui.js';

const countStates = ['NEEDS_APPROVAL', 'NEEDS_INPUT', 'RUNNING', 'FAILED'];
const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });

export function jobsLink(status) {
  return status === 'NEEDS_APPROVAL' ? '#/approvals' : '#/jobs?status=' + status;
}

function Status({ value }) {
  return html`<span class="status" data-status=${plain(value)}>${label('connection', value)}</span>`;
}

function Connections({ entries }) {
  return html`<section class="panel"><h2>${t('connections')}</h2>
    <p class="composer-hint">${t('settingsHint')}</p>
    <ul class="connections">${entries.map(({ kind, name, status }) => html`
      <li key=${JSON.stringify([kind, name])}>
        <div class="instance"><strong>${label('kind', kind)}</strong>
          ${name != null && html`<span>${plain(name)}</span>`}</div>
        <div class="instance-state"><${Status} value=${status} />
          ${status === 'not_configured' && html`<${ConfigGuideLink} model=${kind === 'model'} />`}</div>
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

function RecentJobs({ jobs }) {
  return html`<section class="panel recent"><header class="section-header"><h2>${t('recent')}</h2>
    <a href="#/jobs">${t('allJobs')}</a></header>
    <div class="table-scroll"><table><thead><tr>
      <th>${t('goal')}</th><th>${t('status')}</th><th>${t('step')}</th><th>${t('updated')}</th>
    </tr></thead><tbody>
    ${jobs.map(job => html`<tr key=${job.id}>
      <td>${plain(job.goal)}</td><td>${label('job', job.status)}</td><td>${label('step', job.step)}</td>
      <td>${formatTime(job.updated ?? job.created) ?? t('unrecorded')}</td>
    </tr>`)}
    </tbody></table></div>
    ${!jobs.length && html`<p class="empty">${t('emptyJobs')}</p>`}
  </section>`;
}

export function Overview({ overview, jobs, busy, error, refresh }) {
  return html`<header class="page-heading"><h1>${t('overview')}</h1>
    <button onClick=${refresh} disabled=${busy}><${Icon} name="refresh" />${busy ? t('refreshing') : t('refresh')}</button>
  </header>
  <${Notice} message=${error} />
  ${overview && html`
    <div class="systems"><${Connections} entries=${overview.integrations} /><${Storage} storage=${overview.storage} /></div>
    <section class="panel"><h2>${t('jobs')}</h2><div class="counts">
      ${countStates.map(status => html`<a key=${status} href=${jobsLink(status)}>
        <span>${label('job', status)}</span><strong>${plain(overview.jobs[status])}</strong>
      </a>`)}
    </div></section>`}
  ${jobs && html`<${RecentJobs} jobs=${jobs} />`}`;
}
