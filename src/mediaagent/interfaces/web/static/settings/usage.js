import { settingsCopy, settingsPages } from '../strings.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { Notice } from '../ui.js';
import { fieldLabels } from '../strings.js';
import { Field, Feedback, segment, useAction, useLoad } from './fields.js';

const components = ['input', 'output', 'cache_read', 'cache_write'];
const origins = { override: settingsCopy.override, local: '本地', catalog: 'OpenRouter' };
const purposes = { chat: '对话', recognition: '识别', review: '复核' };
function cost(row) {
  return '$' + Number(row.estimated_cost).toLocaleString('zh-CN', { maximumFractionDigits: 8 })
    + (row.unknown_price ? ' · 含未知价格' : '') + (row.unknown_tokens ? ' · 用量不全' : '');
}

export function UsageCost({ overview }) {
  const { value, error } = useLoad(signal => invoke('usage_summary', {}, signal), [overview]);
  return html`<small><a href="#/settings/usage">${value
    ? settingsCopy.today + ' ' + cost(value.today) + ' · ' + settingsCopy.month + ' ' + cost(value.month)
    : settingsPages.usage}</a></small><${Notice} message=${error} />`;
}

export function Usage({ data, refresh, version }) {
  const [by, setBy] = useState('day');
  const [model, setModel] = useState('');
  const result = useLoad(signal => invoke('usage_summary', { group_by: by }, signal), [by, version]);
  const action = useAction();
  const report = result.value;
  const apply = e => { e.preventDefault(); setModel(e.currentTarget.elements.model.value.trim()); };
  const paths = Object.keys(data.settings).filter(k => k.startsWith('pricing.overrides.'));
  const extra = model ? components.map(key => 'pricing.overrides.' + segment(model) + '.' + key) : [];
  return html`<${Notice} message=${result.error} />
    ${report && html`<dl class="facts"><div><dt>${settingsCopy.today}</dt><dd>${cost(report.today)}</dd></div>
      <div><dt>${settingsCopy.month}</dt><dd>${cost(report.month)}</dd></div></dl>`}
    <label class="field">${settingsCopy.pricingGroup}<select aria-label=${settingsCopy.pricingGroup} value=${by} onChange=${e => setBy(e.target.value)}>
      <option value="day">${settingsCopy.byDay}</option><option value="model">${settingsCopy.byModel}</option><option value="purpose">${settingsCopy.byPurpose}</option></select></label>
    ${report && html`<p>${report.since} 至 ${report.until} · 美元</p>
      ${report.rows.length ? html`<div class="table-scroll"><table><thead><tr><th>分组</th><th>调用</th><th>输入 / 输出 token</th><th>估算费用</th></tr></thead>
        <tbody>${report.rows.map(r => html`<tr><th>${r.day || (r.model ? r.provider + ' / ' + r.model : purposes[r.purpose] || r.purpose)}
          ${r.model && html`<details><summary>${settingsCopy.priceSource}</summary>${components.map(k => html`<p>${fieldLabels[k]} ·
            ${r.unit_prices[k] == null ? settingsCopy.unknownPrice : r.unit_prices[k] + ' (' + origins[r.price_sources[k]] + ')'}</p>`)}
            <button onClick=${() => setModel(r.provider + '/' + r.model)}>修改单价</button></details>`}</th>
          <td>${r.calls}</td><td>${r.input_tokens} / ${r.output_tokens}</td><td>${cost(r)}</td></tr>`)}</tbody></table></div>` : html`<p>此期间暂无模型调用。</p>`}`}
    <h3>${settingsCopy.modelPrice}</h3><${Field} path="pricing.fetch" row=${data.settings['pricing.fetch']} file=${data.file} refresh=${refresh} />
    <button disabled=${action.busy || !data.settings['pricing.fetch']?.value} onClick=${() => action.run(async signal => {
      const prices = await invoke('refresh_model_prices', {}, signal); refresh();
      return ({ ok: '价格已更新', refreshing: '正在更新价格', disabled: '已关闭价格拉取' })[prices.status] || '暂时无法获取价格';
    })}>${settingsCopy.refreshPrice}</button> <${Feedback} action=${action} />
    <h3>每百万 token 单价（美元）</h3><form onSubmit=${apply}><label class="field">提供商/模型<input name="model" required placeholder="deepseek/deepseek-chat" /></label>
      <button disabled=${!data.file.writable}>${settingsCopy.savePrice}</button></form>
    ${[...new Set([...paths, ...extra])].map(k => html`<${Field} key=${k} path=${k} row=${data.settings[k] ||
      { type: 'number', locked: data.locked_paths.includes(k) }} file=${data.file} refresh=${refresh} />`)}`;
}
