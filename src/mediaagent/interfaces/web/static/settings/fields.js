import { label, pageMetadata, settingsCopy, t } from '../strings.js';
import { html, useEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke, errorText } from '../api.js';
import { Disclosure, Icon, Notice } from '../ui.js';
import { DraftReview, equalValue, useDraftBase } from './draft-base.js';
import { RetargetNotice, useContribution } from './page-draft.js';
import { fieldHelp, fieldLabels, optionLabels, settingExamples } from '../strings.js';

export const segment = value => /^[A-Za-z0-9_-]+$/.test(value) ? value : JSON.stringify(value);
export const servicePrefix = (kind, name) => kind === 'qbittorrent' ? kind + '.' + segment(name) : kind;

export function mappingInstance(field) {
  const part = /^qbittorrent\.(.+)\.mappings$/s.exec(field)?.[1];
  if (!part) return null;
  try {
    const name = part.startsWith('"') ? JSON.parse(part) : part;
    return segment(name) === part ? name : null;
  } catch {
    return null;
  }
}

export function sourceNames(data) {
  return Object.keys(data.settings).filter(key => key.startsWith('sources.')).map(key => {
    const name = key.slice(8);
    return name.startsWith('"') ? JSON.parse(name) : name;
  });
}

export function useLoad(loader, deps, keepOnError = false) {
  const [result, setResult] = useState({ loading: true });
  useEffect(() => {
    const controller = new AbortController();
    setResult(old => ({ value: old.value, loading: true }));
    loader(controller.signal).then(value => {
      if (!controller.signal.aborted) setResult({ value });
    }).catch(error => {
      if (!controller.signal.aborted) setResult(old => ({ value: keepOnError ? old.value : undefined, error: errorText(error), code: error.code }));
    });
    return () => controller.abort();
  }, deps);
  return result;
}

function settingsError(error) {
  return errorText(error)
    .replace(/^web\.allowed_hosts: (?=[\u3400-\u9fff])/, '')
    .replace(/^library\.(?:libraries|exceptions|defaults\.(?:tv|movie)|path): (?=[\u3400-\u9fff])/, '')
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
    const trigger = document.activeElement;
    active.current = controller;
    setState({ busy: true });
    try {
      const message = await fn(controller.signal);
      if (!controller.signal.aborted) setState({ message });
    } catch (error) {
      if (!controller.signal.aborted) {
        if (error.code === 'confirmation_cancelled') {
          setState({ message: error.message });
          requestAnimationFrame(() => trigger?.focus());
        } else if (error.code === 'draft_conflict') setState({ conflict: error });
        else setState({ error: error.message ? settingsError(error) : '操作失败，请重试。' });
      }
    } finally {
      active.current = null;
    }
  }
  return { ...state, run, closeReview: () => setState({}) };
}

// Keep only the dirty flag. Credential text stays in its password input.
export function useFormDraft() {
  const [dirty, change] = useState(false);
  return { props: { 'data-dirty': dirty, onInput: () => change(true), onChange: () => change(true) },
    saved: () => change(false) };
}

export async function connectionFeedback(test, onResult) {
  let result;
  try {
    result = await test();
  } catch (error) {
    if (error.code === 'confirmation_cancelled' || error.name === 'AbortError') throw error;
    result = error;
  }
  const code = result.code || result.status;
  const success = ['ok', 'local', 'verified'].includes(code);
  onResult?.(success);
  const reasons = {
    ok: '模型已调用测试工具', verified: '服务已通过验证', local: '本地程序可用',
    auth_failed: '请检查密钥和访问权限', model_not_found: '找不到指定模型',
    no_tool_support: '模型不支持工具调用', no_tool_call: '模型未调用测试工具',
    unreachable: '无法连接模型服务', invalid_response: '模型响应格式有误',
  };
  return html`<span>${success ? '成功' : '失败'} · ${Object.hasOwn(reasons, code) ? reasons[code] : '请检查连接设置'}</span>
    <details><summary>详情</summary><code>${code}</code>${result.message && html`<p>${result.message}</p>`}</details>`;
}

export function Feedback({ action }) {
  return html`<${DraftReview} conflict=${action.conflict} close=${action.closeReview} /><${Notice} message=${action.error} /><div role="status" aria-busy=${Boolean(action.busy)}>${action.message}</div>`;
}

export function lockedCreation(data, prefix, fields) {
  return fields.map(field => prefix + '.' + field).find(key => data.locked_paths.includes(key));
}

export function lockReason(row, file) {
  if (!row) return '正在加载…';
  if (row.override) return '由 ' + row.override + ' 提供';
  if (!file.writable) return '配置文件只读';
  if (row.locked) return settingsCopy.adminLocked;
  if (row.deployment) return settingsCopy.deployment;
  if (row.tier === 'read_only') return settingsCopy.managedField;
  if (row.tier === 'propose_only') return '需要提交提案';
  return '';
}

function format(value) {
  if (value == null) return '';
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
}

export function parseField(raw, type) {
  if (type === 'bool') return raw === 'true';
  if (type === 'int' || type === 'number') {
    const number = Number(raw);
    if (raw.trim() && Number.isFinite(number)) return number;
    throw { message: settingsCopy.invalidNumber };
  }
  if (type === 'list') {
    try { const value = JSON.parse(raw); if (Array.isArray(value)) return value; } catch {}
    throw { message: '请使用 JSON 数组格式。' };
  }
  return raw;
}

export function sameFieldInput(raw, current, type) {
  if (typeof raw !== 'string') return equalValue(raw, current);
  if (raw === format(current)) return true;
  if (!raw) return false;
  try { return equalValue(parseField(raw, type), current); }
  catch { return false; } // Keep incomplete input editable until submission.
}

export function Field(props) {
  return props.row ? html`<${SettingField} key=${props.path} ...${props} />` : html`<p role="status">正在加载…</p>`;
}

export function useRedirect() {
  const [pending, setPending] = useState(null);
  async function write(name, args, signal, acknowledgement) {
    try {
      const result = await invoke(name, acknowledgement ? { ...args, confirm_redirect: acknowledgement } : args, signal);
      setPending(null);
      return result;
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
  const action = { set: '保存', list: settingsCopy.listModels, unset: settingsCopy.reset, revert: settingsCopy.revert }[ack.action];
  return html`<div role="group" aria-label="确认凭据端点"><p>${action}后，现有凭据将发送到以下端点。</p>
    <ul>${ack.endpoints.map(url => html`<li><code>${url}</code></li>`)}</ul>
    <button type="button" disabled=${busy} onClick=${() => confirm(ack)}>允许发送并${action}</button>
    <button type="button" disabled=${busy} onClick=${redirect.clear}>取消</button></div>`;
}

function HostList({ value, edit, disabled }) {
  const hosts = JSON.parse(value || '[]');
  const save = rows => edit(format(rows));
  return html`<fieldset disabled=${disabled}><legend>${fieldLabels['web.allowed_hosts']}</legend>
    ${hosts.map((host, index) => html`<div class="form-actions">
      <input aria-label=${'访问地址 ' + (index + 1)} value=${host} placeholder=${settingsCopy.example('nas.example.com')}
        onInput=${e => save(hosts.map((v, i) => i === index ? e.target.value : v))} />
      <button type="button" aria-label=${settingsCopy.removeHost + ' ' + (index + 1)}
        onClick=${() => save(hosts.filter((_, i) => i !== index))}>移除</button></div>`)}
    <button type="button" disabled=${hosts.length >= 64} onClick=${() => save([...hosts, ''])}>${settingsCopy.addHost}</button></fieldset>`;
}

function SettingField({ path, row, file, save, batch, choices, choiceLabels, suggestions, title, mapping, targetGuard }) {
  const form = useRef(null);
  const hosts = path === 'web.allowed_hosts';
  const current = format(row.value);
  const [reset, setReset] = useState(false);
  const [override, setOverride] = useState(null);
  const draft = override ?? current;
  const action = useAction();
  const redirect = useRedirect();
  const [needsReview, setNeedsReview] = useState(false);
  function edit(value) {
    redirect.clear();
    setOverride(sameFieldInput(value, row.value, row.type) ? null : value);
    setReset(false);
  }
  // Clean controls follow the loaded row in the same render. An unrelated reload
  // must never register the previous displayed value as a page-save contribution.
  useEffect(() => {
    redirect.clear();
    setOverride(value => value === current ? null : value);
  }, [current]);
  const locked = lockReason(row, file);
  const field = path.split('.').at(-1);
  const caption = title || fieldLabels[path] || fieldLabels[field] || '设置值';
  const dirty = draft !== current || reset;
  function resetToEffective() {
    setReset(false);
    setOverride(null);
  }
  const base = useDraftBase(dirty, resetToEffective);
  const editor = useContribution(batch, dirty, (changes, _credentials, _options, saving) => {
    // A batch resolves its own drafts together in one write.
    if (targetGuard && !targetGuard.allow(path, editor, saving)) return false;
    changes[path] = reset || draft === '' ? null : parseField(draft, row.type);
    return base.guard({ [path]: changes[path] });
  }, resetToEffective, needsReview, form);
  const help = fieldHelp[path] || fieldHelp[field];
  const options = choices;
  const listId = path + '-choices';
  const disabled = Boolean(locked || action.busy);
  const store = (unset, acknowledgement) => action.run(async signal => {
    if (needsReview || targetGuard && !targetGuard.allow(path, editor)) return;
    const args = unset || draft === '' ? { key: path, unset: true } : { key: path, value: parseField(draft, row.type) };
    const result = await save(revision => redirect.write('settings_update',
      { ...args, expected_revision: revision }, signal, acknowledgement), { check: base.guard({ [path]: args.value }), signal });
    if (!result) return;
    resetToEffective();
    return settingsCopy.saved;
  });
  return html`<form ref=${form} class="setting" role="group" aria-label=${caption} data-key=${path} data-dirty=${dirty || undefined} onSubmit=${e => { e.preventDefault(); if (batch) batch.submit(null); else store(false); }}>
    ${hosts ? null : mapping ? html`<strong>${caption}</strong>` : html`<label for=${path}><strong>${caption}</strong></label>`}
    ${help && html`<small>${help}</small>`}
    <div class="setting-meta"> ${row.override ? '由外部配置提供' : row.default ? settingsCopy.defaultValue : row.value == null ? settingsCopy.unset : settingsCopy.set}
      ${row.restart && ' · 需重启'} ${!locked && row.tier === 'confirm' && ' · 需验证管理员密码'}</div>
    ${mapping && row.warnings?.map(message => html`<p role="status">${message}</p>`)}
    ${reset && html`<small>${settingsCopy.resetOnSave}</small>`}
    ${!hosts && !mapping && draft !== current && html`<small>当前生效：${choiceLabels?.[current] || optionLabels[current] || current || settingsCopy.unset}</small>`}
    ${!hosts && row.type === 'list' && !mapping && !locked && html`<small>使用 JSON 数组填写，可用 [] 清空。${settingExamples[field] && html`<details><summary>格式示例</summary><pre>${JSON.stringify(settingExamples[field], null, 2)}</pre></details>`}</small>`}
    ${locked && html`<p class="lock-note"><${Icon} name="lock" /> ${row.deployment || row.override ? settingsCopy.deploymentValue : locked}</p>`}
    ${hosts ? html`<${HostList} value=${draft} edit=${edit} disabled=${disabled} />` : row.type === 'bool' ? html`<input id=${path} type="checkbox" role="switch" checked=${draft === 'true'}
      disabled=${disabled} onChange=${e => edit(String(e.target.checked))} />` : options ? html`<select id=${path} value=${draft} disabled=${disabled} onChange=${e => edit(e.target.value)}>
      <option value="">${choiceLabels?.[''] || '使用默认值'}</option>${[...new Set([...options, ...(draft ? [draft] : [])])].map(v =>
        html`<option key=${v} value=${v}>${choiceLabels?.[v] || optionLabels[v] || v}</option>`)}</select>` :
      mapping ? html`<${mapping.Editor} mapping=${mapping} rows=${JSON.parse(draft || '[]')}
        edit=${rows => edit(format(rows))} syncRows=${rows => edit(format(rows))} disabled=${disabled}
        needsReview=${needsReview} setNeedsReview=${setNeedsReview} acceptReview=${() => base.accept(path)} />` :
      row.type === 'list' && locked ? html`<span>${(row.value || []).join('、') || '未设置'}</span>` :
      row.type === 'list' ? html`<textarea id=${path} disabled=${disabled} rows="3" value=${draft}
        onInput=${e => edit(e.target.value)} />` :
      html`<input id=${path} list=${suggestions ? listId : undefined} disabled=${disabled}
        value=${draft} placeholder=${locked ? '未设置' : settingsCopy.resetPlaceholder} onInput=${e => edit(e.target.value)} />
        ${suggestions && html`<datalist id=${listId}>${suggestions.map(v => html`<option value=${v} />`)}</datalist>`}`}
    <${RedirectPrompt} redirect=${redirect} busy=${disabled} confirm=${ack => store(ack.action === 'unset', ack)} />
    ${!locked && html`<div class="form-actions">${!batch && html`<button type="submit" disabled=${disabled || needsReview || draft === current}>保存</button>`}
      ${!row.default && row.value != null && html`<button type="button" disabled=${disabled || needsReview}
        onClick=${() => batch ? setReset(!reset) : store(true)}>${reset ? settingsCopy.cancelReset : settingsCopy.reset}</button>`}</div>`}
    ${targetGuard && html`<${RetargetNotice} guard=${targetGuard} location=${path} writable=${file.writable} />`}
    <${Feedback} action=${action} />
  </form>`;
}

export function Fields({ data, matches, choices = {}, choiceLabels, mapping, credentialStates = false }) {
  return Object.entries(data.settings).filter(([key, row]) => matches(key, row) && (!row.credential || credentialStates))
    .map(([key, row]) => row.credential ? html`<div class="setting" key=${key} data-key=${key}><strong>${fieldLabels[key.split('.').at(-1)] || '服务凭据'}</strong>
      <small>${settingsCopy.credentialUsage}</small><p>${label('credentialStatus', row.status)}
        ${row.updated && ' · ' + new Date(row.updated * 1000).toLocaleString('zh-CN')}</p>
      ${(row.locked || row.deployment) && html`<p><${Icon} name="lock" /> ${lockReason(row, data.file)}
        ${row.restart && ' · 需重启'}</p>`}</div>` :
      html`<${Field} key=${key} path=${key} row=${row} file=${data.file} save=${data.save} batch=${data.batch} choices=${choices[key]}
        choiceLabels=${choiceLabels?.[key]}
        mapping=${mapping && key === mapping.key && mapping} />`);

}

export function canRevertSettings(row, settings) {
  return !row.proposal_id && row.keys?.length > 0 && row.keys.every(key =>
    !settings[key]?.deployment && !settings[key]?.locked && (!settings[key]?.credential || row.credential_subject || row.credential_subjects?.length));
}

export function HistoryComparison({ row, format = text => text }) {
  if (!row.comparison.length) return html`<p>${row.source === 'legacy' &&
    (row.action === 'approve_setup' ? t('approveProposal') : t('rollbackProposal'))} ${t('unavailable')}</p>`;
  return html`${row.comparison.map(change => html`<p class="setting-comparison" key=${change.key}>
    <strong>${format(change.label)}</strong><br />
    ${t('before')}：${change.before}<br />${t('after')}：${change.after}</p>`)}
    <${Disclosure} title=${settingsCopy.configFields}><code>${row.keys.join('、')}</code></${Disclosure}>`;
}

export function History({ matches, prefixes, save, version, writable, settings, targetGuard, retargets, dirty, metadataExplained }) {
  const format = pageMetadata(metadataExplained);
  const [open, setOpen] = useState(false);
  const redirect = useRedirect();
  const action = useAction();
  const result = useLoad(signal => open ? invoke('settings_history', { prefixes }, signal) : Promise.resolve([]), [open, version]);
  const rows = prefixes ? result.value?.filter(row => row.keys.some(matches)) : result.value;
  const base = useDraftBase(Boolean(redirect.pending), redirect.clear, settings);
  const revert = (row, ack) => action.run(async signal => {
    if (retargets?.(row) && !targetGuard.allow(row.id)) return;
    if (await save(expected_revision => redirect.write('settings_revert', { entry_id: row.id, expected_revision }, signal, ack),
      { check: base.guard({}, { keys: row.keys }), signal })) return '已撤回';
  });
  return html`<details class="change-history" onToggle=${e => setOpen(e.currentTarget.open)}>
    <summary>${settingsCopy.changeHistory}</summary><${Notice} message=${result.error} />
    ${open && (result.loading ? '正在加载…' : rows?.length ? html`<ol>${rows.map(row => html`<li key=${row.id}>
      <time>${new Date(row.time * 1000).toLocaleString('zh-CN')}</time> · ${label('historySource', row.interface)}
      <${HistoryComparison} row=${row} format=${format} />
      ${redirect.pending?.entry_id === row.id && html`<${RedirectPrompt} redirect=${redirect}
        busy=${action.busy || !writable || dirty && !retargets?.(row)} confirm=${ack => revert(row, ack)} />`}
      ${row.proposal_id && html`<a href=${'#/workbench/proposals/' + encodeURIComponent(row.proposal_id)}>${t('proposalDetail')}</a>`}
      ${canRevertSettings(row, settings) && html`<button disabled=${action.busy || !writable || dirty && !retargets?.(row)}
        onClick=${() => revert(row)}>${settingsCopy.revert}</button>`}
      ${targetGuard && html`<${RetargetNotice} guard=${targetGuard} location=${row.id} writable=${writable} />`}</li>`)}</ol>` : settingsCopy.noHistory)}
    <${Feedback} action=${action} /></details>`;
}
