import { locale, t, fieldLabels, settingsCopy, settingsPages } from '../strings.js';
import { html, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { Notice } from '../ui.js';
import { Field, Feedback, segment, useAction, useLoad } from './fields.js';

const components = ['input', 'output', 'cache_read', 'cache_write'];
export function cost(row, currency = 'USD') {
  return new Intl.NumberFormat(locale, { style: 'currency', currency, currencyDisplay: 'narrowSymbol',
    minimumFractionDigits: 2, maximumFractionDigits: 8 }).format(row.estimated_cost);
}

export function usageReport(signal, priceKey) {
  return invoke('usage_summary', { since: '1970-01-01', group_by: 'model', ...(priceKey ? {price_key: priceKey} : {}) }, signal);
}

export function CostPanel({ report, editPrice }) {
  if (!report) return html`<p role="status">${settingsCopy.readingCost}</p>`;
  return html`<section class="panel cost-panel"><h3>${settingsCopy.costTitle} <small>${report.currency === 'USD' || !report.currency ? settingsCopy.usd : report.currency}</small></h3><dl class="cost-grid">
    ${[[settingsCopy.costTotal, report.total], [settingsCopy.costMonth, report.month], [settingsCopy.costToday, report.today]].map(([title, row]) =>
      html`<div><dt>${title}</dt><dd>${cost(row, report.currency)}</dd><small>${t('costCalls')(row.calls)}${row.unknown_tokens ? ' · ' + settingsCopy.partialUsage : ''}</small></div>`)}
    </dl>${report.rows.filter(r => r.unknown_price && !r.catalog_pending).map(r => html`<p class="price-warning">${r.model} ${settingsCopy.unpriced}
      <button type="button" onClick=${() => editPrice(r.provider + '/' + r.model)}>${settingsCopy.enterPrice}</button></p>`)}</section>`;
}

export function UsageCost({ overview }) {
  const { value, error } = useLoad(signal => invoke('usage_summary', {}, signal), [overview]);
  return html`<small><a href="#/settings/models">${value
    ? settingsCopy.today + ' ' + cost(value.today) + ' · ' + settingsCopy.month + ' ' + cost(value.month)
    : settingsPages.models}</a></small><${Notice} message=${error} />`;
}

export function priceFields(settings, models) {
  const opened = models.flatMap(model => components.map(key => 'pricing.overrides.' + segment(model) + '.' + key));
  const saved = Object.keys(settings).filter(key => key.startsWith('pricing.overrides.'));
  return [...new Set([...opened, ...saved])];
}

export function Usage({ data, refresh, version, priceModels, editPrice }) {
  const origins = { override: settingsCopy.override, local: t('localPrice'), catalog: 'OpenRouter' };
  const purposes = { chat: t('chat'), recognition: t('matching'), review: t('reviewPurpose') };
  const [by, setBy] = useState('day');
  const result = useLoad(signal => invoke('usage_summary', { group_by: by }, signal), [by, version]);
  const action = useAction();
  const report = result.value;
  const apply = e => { e.preventDefault(); editPrice(e.currentTarget.elements.model.value.trim()); };
  return html`<${Notice} message=${result.error} />
    <label class="field">${settingsCopy.pricingGroup}<select aria-label=${settingsCopy.pricingGroup} value=${by} onChange=${e => setBy(e.target.value)}>
      <option value="day">${settingsCopy.byDay}</option><option value="model">${settingsCopy.byModel}</option><option value="purpose">${settingsCopy.byPurpose}</option></select></label>
    ${report && html`<p>${report.since} ${t('toDate')} ${report.until} · ${settingsCopy.usd}</p>
      ${report.rows.length ? html`<div class="table-scroll"><table><thead><tr><th>${t('group')}</th><th>${t('calls')}</th><th>${t('tokens')}</th><th>${t('estimatedCost')}</th></tr></thead>
        <tbody>${report.rows.map(r => html`<tr><th>${r.day || (r.model ? r.provider + ' / ' + r.model : purposes[r.purpose] || r.purpose)}
          ${r.model && html`<details><summary>${settingsCopy.priceSource}</summary>${components.map(k => html`<p>${fieldLabels[k]} ·
            ${r.unit_prices[k] == null ? settingsCopy.unknownPrice : r.unit_prices[k] + ' (' + origins[r.price_sources[k]] + ')'}</p>`)}
            <button onClick=${() => editPrice(r.provider + '/' + r.model)}>${t('editPrice')}</button></details>`}</th>
          <td>${r.calls}</td><td>${r.input_tokens} / ${r.output_tokens}</td><td>${cost(r)}</td></tr>`)}</tbody></table></div>` : html`<p>${t('noCalls')}</p>`}`}
    <h3>${settingsCopy.modelPrice}</h3><${Field} path="pricing.fetch" row=${data.settings['pricing.fetch']} file=${data.file} save=${data.save} batch=${data.batch} />
    <button disabled=${action.busy || !data.settings['pricing.fetch']?.value} onClick=${() => action.run(async signal => {
      const prices = await invoke('refresh_model_prices', {}, signal); refresh();
      return ({ ok: t('pricesRefreshed'), refreshing: t('pricesRefreshing'), disabled: t('pricesDisabled') })[prices.status] || t('pricesUnavailable');
    })}>${settingsCopy.refreshPrice}</button> <${Feedback} action=${action} />
    <h3 tabindex="-1" id="unit-prices">${settingsCopy.unitPrice}</h3><form onSubmit=${apply}><label class="field">${settingsCopy.providerModel}<input name="model" required placeholder=${settingsCopy.example('deepseek/deepseek-chat')} /></label>
      <button disabled=${!data.file.writable}>${settingsCopy.savePrice}</button></form>
    ${priceFields(data.settings, priceModels).map(k => html`<${Field} key=${k} title=${k.slice('pricing.overrides.'.length, k.lastIndexOf('.')).replace(/^"|"$/g, '') + ' · ' + fieldLabels[k.split('.').at(-1)]} path=${k} row=${data.settings[k] ||
      { type: 'number', locked: data.locked_paths.includes(k) }} file=${data.file} save=${data.save} batch=${data.batch} />`)}`;
}
