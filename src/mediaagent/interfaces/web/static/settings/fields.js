import { AutomationList } from './automation.js';
import { settingsCopy, t } from '../strings.js';
import { html, useEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke, errorText } from '../api.js';
import { Icon, Notice } from '../ui.js';
import { fieldLabels, optionLabels, permissionNotes, settingExamples } from '../strings.js';

export const segment = value => /^[A-Za-z0-9_-]+$/.test(value) ? value : JSON.stringify(value);
export const servicePrefix = (kind, name) => kind === 'qbittorrent' ? kind + '.' + segment(name) : kind;

export function useLoad(loader, deps) {
  const [result, setResult] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    setResult(old => ({ value: old.value, loading: true }));
    loader(controller.signal).then(value => {
      if (!controller.signal.aborted) setResult({ value });
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ error: errorText(error) });
    });
    return () => controller.abort();
  }, deps);
  return result;
}

function settingsError(error) {
  return errorText(error)
    .replace(/: Invalid configuration value$/, '：设置值无效，请检查格式或取值范围。')
    .replace(/: Invalid configuration reference$/, '：引用的配置不存在或有冲突。');
}

export function useAction() {
  const [state, setState] = useState({});
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);
  async function run(fn) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setState({ busy: true });
    try {
      const message = await fn(controller.signal);
      if (!controller.signal.aborted) setState({ message });
    } catch (error) {
      if (!controller.signal.aborted) setState({ error: error.message ? settingsError(error) : '操作失败，请重试。' });
    } finally {
      active.current = null;
    }
  }
  return { ...state, run };
}

// Keep only the dirty flag. Credential text stays in its password input.
export function useFormDraft() {
  const [dirty, change] = useState(false);
  return { props: { 'data-dirty': dirty, onInput: () => change(true), onChange: () => change(true) },
    saved: () => change(false) };
}

export function Feedback({ action }) {
  return html`<${Notice} message=${action.error} /><span role="status" aria-busy=${Boolean(action.busy)}>${action.message}</span>`;
}

export function lockedCreation(data, prefix, fields) {
  return fields.map(field => prefix + '.' + field).find(key => data.locked_paths.includes(key));
}

export function lockReason(row, file) {
  if (!row) return '正在加载…';
  if (row.override) return '由 ' + row.override + ' 提供';
  if (!file.writable) return '配置文件只读';
  if (row.locked) return settingsCopy.locked;
  if (row.deployment) return settingsCopy.deployment;
  if (row.tier === 'read_only') return settingsCopy.managedField;
  if (row.tier === 'propose_only') return '需要提交提案';
  return '';
}

function format(value) {
  if (value == null) return '';
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
}

function parsed(raw, type) {
  if (type === 'bool') return raw === 'true';
  if (type === 'int' || type === 'number') {
    const number = Number(raw);
    if (raw.trim() && Number.isFinite(number)) return number;
    throw { message: '请填写有效数字。' };
  }
  if (type === 'list') {
    try { const value = JSON.parse(raw); if (Array.isArray(value)) return value; } catch {}
    throw { message: '请使用 JSON 数组格式。' };
  }
  return raw;
}

export function Field(props) {
  return props.row ? html`<${SettingField} ...${props} />` : html`<p role="status">正在加载…</p>`;
}

export function useRedirect() {
  const [pending, setPending] = useState(null);
  async function write(name, args, signal, acknowledgement) {
    setPending(null);
    try {
      await invoke(name, acknowledgement ? { ...args, confirm_redirect: acknowledgement } : args, signal);
      return true;
    } catch (error) {
      if (!error.redirect) throw error;
      setPending(error.redirect);
      return false;
    }
  }
  return { pending, clear: () => setPending(null), write };
}

export function RedirectPrompt({ redirect, confirm, busy }) {
  const ack = redirect.pending;
  if (!ack) return null;
  const action = { set: '保存', unset: settingsCopy.reset, revert: settingsCopy.revert }[ack.action];
  return html`<div role="group" aria-label="确认凭据端点"><p>${action}后，现有凭据将发送到以下端点。</p>
    <ul>${ack.endpoints.map(url => html`<li><code>${url}</code></li>`)}</ul>
    <button type="button" disabled=${busy} onClick=${() => confirm(ack)}>允许发送并${action}</button>
    <button type="button" disabled=${busy} onClick=${redirect.clear}>取消</button></div>`;
}

function SettingField({ path, row, file, refresh, choices, suggestions, title, automation }) {
  const current = format(row.value);
  const [draft, setDraft] = useState(current);
  const action = useAction();
  const redirect = useRedirect();
  function edit(value) {
    redirect.clear();
    setDraft(value);
  }
  // Follow a new effective value only while the field still shows the previous one, so a reload never
  // discards what the user is typing. Effects run after paint; input that arrives before the first
  // effect must survive it too, hence no reset on mount and a functional update.
  const shown = useRef({ current, path });
  useEffect(() => {
    const previous = shown.current;
    shown.current = { current, path };
    if (previous.path !== path) edit(current);
    else if (previous.current !== current) {
      redirect.clear();
      setDraft(value => value === previous.current ? current : value);
    }
  }, [current, path]);
  const locked = lockReason(row, file);
  const field = path.split('.').at(-1);
  const caption = title || fieldLabels[path] || fieldLabels[field] || field;
  const options = choices;
  const listId = path + '-choices';
  const disabled = Boolean(locked || action.busy);
  const store = (unset, acknowledgement) => action.run(async signal => {
    const args = unset || draft === '' ? { key: path, unset: true } : { key: path, value: parsed(draft, row.type) };
    if (!await redirect.write('settings_update', args, signal, acknowledgement)) return;
    if (args.unset) edit(current);
    refresh();
    return settingsCopy.saved;
  });
  return html`<form class="setting" role="group" aria-label=${caption} data-key=${path} data-dirty=${draft !== current || undefined} onSubmit=${e => { e.preventDefault(); store(false); }}>
    <label for=${path}><strong>${caption}</strong></label>
    <div class="setting-meta"><code>${path}</code> · ${row.override ? '由外部配置提供' : row.default ? settingsCopy.defaultValue : row.value == null ? settingsCopy.unset : settingsCopy.set}
      ${row.restart && ' · 需重启'} ${!locked && row.tier === 'confirm' && ' · 需验证管理员密码'}</div>
    ${draft !== current && html`<small>当前生效：${optionLabels[current] || current || settingsCopy.unset}</small>`}
    ${row.type === 'list' && !automation && !locked && html`<small>使用 JSON 数组填写，可用 [] 清空。${settingExamples[field] && html`<details><summary>格式示例</summary><pre>${JSON.stringify(settingExamples[field], null, 2)}</pre></details>`}</small>`}
    ${permissionNotes[field] && html`<p>${permissionNotes[field]}</p>`}
    ${locked && html`<p class="lock-note"><${Icon} name="lock" /> ${locked}</p>`}
    ${row.type === 'bool' ? html`<input id=${path} type="checkbox" role="switch" checked=${draft === 'true'}
      disabled=${disabled} onChange=${e => edit(String(e.target.checked))} />` : options ? html`<select id=${path} value=${draft} disabled=${disabled} onChange=${e => edit(e.target.value)}>
      <option value="">使用默认值</option>${[...new Set([...options, ...(draft ? [draft] : [])])].map(v =>
        html`<option key=${v} value=${v}>${optionLabels[v] || v}</option>`)}</select>` :
      automation ? html`<${AutomationList} path=${path} raw=${draft} edit=${edit} disabled=${disabled} ...${automation} />` :
      row.type === 'list' ? html`<textarea id=${path} disabled=${disabled} rows="3" value=${draft}
        onInput=${e => edit(e.target.value)} />` :
      html`<input id=${path} list=${suggestions ? listId : undefined} disabled=${disabled}
        value=${draft} onInput=${e => edit(e.target.value)} />
        ${suggestions && html`<datalist id=${listId}>${suggestions.map(v => html`<option value=${v} />`)}</datalist>`}`}
    <${RedirectPrompt} redirect=${redirect} busy=${disabled} confirm=${ack => store(ack.action === 'unset', ack)} />
    ${!locked && html`<div class="form-actions"><button disabled=${disabled || draft === current}>保存</button>
      ${!row.default && row.value != null && html`<button type="button" disabled=${disabled}
        onClick=${() => store(true)}>${settingsCopy.reset}</button>`}</div>`}
    <${Feedback} action=${action} />
  </form>`;
}

export function Fields({ data, matches, refresh, choices = {}, automation, credentialStates = false }) {
  return Object.entries(data.settings).filter(([key, row]) => matches(key, row) && (!row.credential || credentialStates))
    .map(([key, row]) => row.credential ? html`<div class="setting" key=${key}><code>${key}</code>
      <p>${({ missing: settingsCopy.unset, set: '已设置', from_env: '来自环境变量' })[row.status]}
        ${row.updated && ' · ' + new Date(row.updated * 1000).toLocaleString('zh-CN')}</p>
      ${(row.locked || row.deployment) && html`<p><${Icon} name="lock" /> ${lockReason(row, data.file)}
        ${row.restart && ' · 需重启'}</p>`}</div>` :
      html`<${Field} key=${key} path=${key} row=${row} file=${data.file} refresh=${refresh} choices=${choices[key]}
        automation=${['automation.triggers', 'automation.schedules', 'automation.scan_sources'].includes(key) && automation} />`);

}

export function canRevertSettings(row, settings) {
  return !row.proposal_id && row.keys?.length > 0 && row.keys.every(key =>
    !settings[key]?.deployment && !settings[key]?.locked && (!settings[key]?.credential || row.credential_subject));
}

export function History({ matches, prefixes, refresh, version, writable, settings }) {
  const [open, setOpen] = useState(false);
  const redirect = useRedirect();
  const action = useAction();
  const result = useLoad(signal => open ? invoke('settings_history', { prefixes }, signal) : Promise.resolve([]), [open, version]);
  const rows = result.value?.filter(row => row.keys?.some(matches));
  const revert = (id, ack) => action.run(async signal => {
    if (!await redirect.write('settings_revert', { entry_id: id }, signal, ack)) return;
    refresh(); return '已撤回';
  });
  return html`<details class="change-history" onToggle=${e => setOpen(e.currentTarget.open)}>
    <summary>${settingsCopy.changeHistory}</summary><${Notice} message=${result.error} />
    ${open && (result.loading ? '正在加载…' : rows?.length ? html`<ol>${rows.map(row => html`<li key=${row.id}>
      <time>${new Date(row.time * 1000).toLocaleString('zh-CN')}</time> · ${row.interface}
      <p><code>${row.keys.join('、')}</code></p>
      ${redirect.pending?.entry_id === row.id && html`<${RedirectPrompt} redirect=${redirect}
        busy=${action.busy || !writable} confirm=${ack => revert(row.id, ack)} />`}
      ${row.proposal_id && html`<a href=${'#/workbench/proposals/' + encodeURIComponent(row.proposal_id)}>${t('proposalDetail')}</a>`}
      ${canRevertSettings(row, settings) && html`<button disabled=${action.busy || !writable}
        onClick=${() => revert(row.id)}>${settingsCopy.revert}</button>`}</li>`)}</ol>` : settingsCopy.noHistory)}
    <${Feedback} action=${action} /></details>`;
}
