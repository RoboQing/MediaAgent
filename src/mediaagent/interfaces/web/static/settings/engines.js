import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { label } from '../strings.js';
import { Notice } from '../ui.js';
import { Fields, useLoad } from './fields.js';

export function Engines({ data }) {
  const [revision, refresh] = useState(0);
  const status = useLoad(signal => invoke('harness_status', {}, signal), [revision]);
  return html`<p>Codex、Claude Code 和 DSH 的执行引擎由部署环境管理，在 .env 中配置引擎密钥并启用对应容器。</p>
    <h3>连接状态</h3><${Notice} message=${status.error} />
    ${status.loading ? '正在检查…' : status.value?.length ? html`<ul>${status.value.map(r =>
      html`<li>${r.name} · ${label('connection', r.status)}</li>`)}</ul>` : '尚未配置执行引擎。'}
    <div class="form-actions"><button onClick=${() => refresh(n => n + 1)} disabled=${status.loading}>重新检查</button></div>
    <details><summary>部署设置</summary><${Fields} credentialStates data=${data} matches=${k => k.startsWith('goals.') || k.startsWith('goal_mcp.')} /></details>`;
}
