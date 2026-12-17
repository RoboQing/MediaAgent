import { html } from '../vendor/htm-preact.module.js';
import { fieldLabels, optionLabels } from '../strings.js';

const events = {
  manual: '手动', download_added: '添加下载', download_completed: '下载完成',
  file_changed: '文件变化', scheduled: '定时扫描', goal: '目标任务',
};

// Use the draft list, including matcher edits that have not been saved yet.
export function triggerRules(raw) {
  try {
    const rules = typeof raw === 'string' ? JSON.parse(raw) : raw;
    if (Array.isArray(rules) && rules.every(rule => rule && typeof rule === 'object' && !Array.isArray(rule))) return rules;
  } catch { /* The advanced editor keeps incomplete JSON for correction. */ }
  return [];
}

export function describeOverride(rule, values) {
  const filters = [];
  if (rule.instance != null) filters.push('下载器为 ' + rule.instance);
  if (rule.source != null) filters.push('来源为 ' + rule.source);
  if (rule.category != null) filters.push(rule.category ? '分类为 ' + rule.category : '没有分类');
  if (Array.isArray(rule.tags) && rule.tags.length) filters.push('带有标签 ' + rule.tags.join('、'));
  const event = events[rule.event] || '未指定事件';
  const subject = filters.length ? filters.join('、') + ' 的任务（' + event + '）' : event + '任务';
  const approval = rule.approval || values['automation.approval'];
  const execution = rule.execution || values['automation.execution'];
  const mode = values['automation.mode'];
  let result;
  if (!rule.event) result = '未选择触发事件，这条规则不会生效';
  else if (mode === 'consult') result = '咨询模式下不会整理';
  else if (execution === 'dry_run') result = '直接演练，不动文件';
  else {
    result = mode === 'plan' || approval === 'manual' ? '等你批准后整理' : '直接整理，不等你批准';
    if (!values['permissions.create_links']) result += `（「${fieldLabels.create_links}」已关闭，无法在媒体库中创建链接）`;
  }
  return subject + '：' + result;
}

export function inheritRulePolicy(rules) {
  return rules.map(({ approval, execution, ...matchers }) => matchers);
}

function Choice({ label, value, choices, change, optional = false, emptyLabel = '不限 / 使用默认值', labels = {} }) {
  return html`<label class="field">${label}<select aria-label=${label} required=${!optional} value=${value ?? ''}
    onChange=${e => change(e.target.value)}>
    <option value="">${optional ? emptyLabel : '请选择'}</option>
    ${choices.map(choice => html`<option key=${choice} value=${choice}>${labels[choice] || choice}</option>`)}
  </select></label>`;
}

function Trigger({ row, change, roots, instances }) {
  const tags = row.tags || [];
  return html`<${Choice} label="触发事件" choices=${Object.keys(events)} labels=${events} optional emptyLabel="未指定事件"
      value=${row.event} change=${v => change('event', v)} />
    <${Choice} label="匹配下载源" choices=${roots} value=${row.source} optional change=${v => change('source', v)} />
    <${Choice} label="下载器实例" choices=${instances} value=${row.instance} optional change=${v => change('instance', v)} />
    <label class="field">下载分类<input value=${row.category ?? ''} onInput=${e => change('category', e.target.value || undefined)} /></label>
    ${!row.category && html`<label class="field">未填写分类时<select aria-label="未填写分类时"
      value=${row.category === '' ? 'empty' : 'any'}
      onChange=${e => change('category', e.target.value === 'empty' ? '' : undefined)}>
      <option value="any">不限分类</option><option value="empty">仅匹配空分类</option></select></label>`}
    ${tags.map((tag, i) => html`<div><label class="field">匹配标签<input value=${tag} onInput=${e =>
      change('tags', tags.map((old, n) => n === i ? e.target.value : old))} /></label>
      <button type="button" onClick=${() => change('tags', tags.filter((_, n) => n !== i))}>移除标签</button></div>`)}
    <button type="button" onClick=${() => change('tags', [...tags, ''])}>添加标签</button>
    <${Choice} label="审批方式" choices=${['manual', 'auto']} labels=${optionLabels} value=${row.approval}
      optional change=${v => change('approval', v)} />
    <${Choice} label="执行方式" choices=${['dry_run', 'apply']} labels=${optionLabels} value=${row.execution}
      optional change=${v => change('execution', v)} />`;
}

export function AutomationList({ path, raw, edit, disabled, roots, instances }) {
  const field = path.slice('automation.'.length);
  const scan = field === 'scan_sources';
  const trigger = field === 'triggers';
  const title = trigger ? '整理规则' : fieldLabels[field];
  let rows;
  try {
    const value = JSON.parse(raw || '[]');
    if (Array.isArray(value) && value.every(row => scan ? typeof row === 'string' :
        row && typeof row === 'object' && !Array.isArray(row) && (!trigger || row.tags == null || Array.isArray(row.tags)))) rows = value;
  } catch { /* Keep incomplete JSON available in the advanced editor. */ }
  const write = next => edit(JSON.stringify(next, null, 2));
  const replace = (index, next) => write(rows.map((row, i) => i === index ? next : row));
  function change(index, key, value) {
    const next = { ...rows[index], [key]: value };
    if (value === undefined || (value === '' && key !== 'category')) delete next[key];
    replace(index, next);
  }
  const newRow = () => trigger ? { event: 'download_completed' } : scan ? '' : { source: '', every_seconds: 3600 };
  return html`<fieldset disabled=${disabled}>
    ${rows ? html`${rows.map((row, i) => html`<fieldset class="automation-row"><legend>${title} ${i + 1}</legend>
      ${trigger ? html`<${Trigger} row=${row} roots=${roots} instances=${instances} change=${(k, v) => change(i, k, v)} />` :
        html`<${Choice} label="下载源" value=${scan ? row : row.source} choices=${roots}
          change=${v => scan ? replace(i, v) : change(i, 'source', v)} />
          ${!scan && html`<label class="field">扫描间隔（秒）<input type="number" min="60" max=${366 * 86400} step="1" required
            value=${row.every_seconds ?? ''} onInput=${e => change(i, 'every_seconds', e.target.value === '' ? '' : Number(e.target.value))} /></label>`}`}
      <button type="button" onClick=${() => write(rows.filter((_, n) => n !== i))}>移除${title}</button>
    </fieldset>`)}
      <button type="button" onClick=${() => write([...rows, newRow()])}>添加${title}</button>` :
      html`<p role="status">请在高级编辑器中修正列表格式。</p>`}
    <details><summary>高级：以 JSON 编辑</summary>
      <textarea id=${path} aria-label=${fieldLabels[field] + ' JSON'} rows="4" value=${raw} onInput=${e => edit(e.target.value)} />
    </details></fieldset>`;
}
