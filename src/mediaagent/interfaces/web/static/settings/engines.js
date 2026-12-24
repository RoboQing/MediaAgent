import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { t, label, settingsCopy } from '../strings.js';
import { Notice } from '../ui.js';
import { Fields, useLoad } from './fields.js';

export function Engines({ data }) {
  const [revision, refresh] = useState(0);
  const status = useLoad(signal => invoke('harness_status', {}, signal), [revision]);
  return html`<p>${settingsCopy.engineHelp}</p>
    <h3>${settingsCopy.connectionState}</h3><${Notice} message=${status.error} />
    ${status.loading ? t('healthChecking') : status.value?.length ? html`<ul>${status.value.map(r =>
      html`<li>${r.name} · ${label('connection', r.status)}</li>`)}</ul>` : settingsCopy.noEngines}
    <div class="form-actions"><button onClick=${() => refresh(n => n + 1)} disabled=${status.loading}>${t('healthRecheck')}</button></div>
    <details><summary>${settingsCopy.installationSettings}</summary><${Fields} credentialStates data=${data} matches=${k => k.startsWith('goals.') || k.startsWith('goal_mcp.')} /></details>`;
}
