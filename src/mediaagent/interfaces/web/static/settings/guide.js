import { html, useEffect, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { guideSteps, settingsCopy, t } from '../strings.js';
import { Notice } from '../ui.js';
import { Content, loadSettings, useSettings } from './pages.js';
import { Feedback, useAction } from './fields.js';

const pages = ['models', 'storage', 'services', 'automation'];

function readiness({ data, status }, guide) {
  const chat = data.settings['intelligence.routing.chat']?.value;
  const backend = status.integrations.find(i => i.kind === 'model' && i.name === chat);
  const services = status.integrations.filter(i => i.kind !== 'model');
  const serviceVersion = JSON.stringify(services.map(i => [i.kind, i.name, i.verification_stamp]).sort());
  const servicesReady = services.length > 0 && services.every(i => i.verified && Object.values(i.credentials_ready).every(Boolean));
  const automationVersion = JSON.stringify([status.automation, status.permissions]);
  const reviewed = guide.serviceVersion === serviceVersion && (guide.skippedServices || servicesReady);
  return { serviceVersion, servicesReady, automationVersion, done: [
    Boolean(backend?.verified && backend.credentials_ready.key), status.storage_ready, reviewed, Boolean(guide.completed && guide.automationVersion === automationVersion)] };
}

function Steps({ state, guide, update, leaveGuard }) {
  const { serviceVersion, servicesReady, automationVersion, done } = readiness(state.value, guide);
  const [step, select] = useState(() => Math.max(0, done.indexOf(false)));
  const [pending, setPending] = useState(null);
  const [navigationError, setNavigationError] = useState('');
  const [reset, remount] = useState(0);
  const region = useRef(null);
  const action = useAction();
  useEffect(() => { if (!done.every(Boolean)) update({ inProgress: true, dismissed: false }); }, []);
  const dirty = () => region.current?.querySelector('[data-dirty="true"]');
  function canMove(target, discard = false) {
    if (action.busy || state.loading || region.current.querySelector('[aria-busy="true"]')) {
      setPending(null);
      setNavigationError('正在验证或保存，请稍候。');
      return false;
    }
    setNavigationError('');
    if (dirty() && !discard) {
      setPending(target);
      return false;
    }
    setPending(null);
    return true;
  }
  useLayoutEffect(() => {
    leaveGuard.current = canMove;
    return () => { leaveGuard.current = null; };
  });
  function move(target, discard = false) {
    if (!canMove(target, discard)) return;
    if (discard) remount(n => n + 1);
    if (target.leave) { target.leave(); return; }
    action.run(async signal => {
      if (typeof target === 'number') { select(target); return; }
      if (step === 0 && !done[0]) throw { message: '请为对话选择后端，检查凭据并通过连接测试。' };
      if (step === 1 && !done[1]) throw { message: '请核验下载源、媒体库路径和挂载标记。' };
      if (step === 2) {
        if (target !== 'skip' && !servicesReady) throw { message: '请添加并测试服务，或选择跳过服务。' };
        update({ serviceVersion, skippedServices: target === 'skip' });
      }
      if (step === 3) {
        const latest = await loadSettings(signal, true);
        const checked = readiness(latest, guide);
        const first = checked.done.slice(0, 3).indexOf(false);
        if (first >= 0) {
          state.refresh(); select(first); throw { message: '当前配置尚未通过核验，请完成此步骤。' };
        }
        if (checked.automationVersion !== automationVersion) {
          state.refresh(); throw { message: '自动化与权限已更改，请核对新设置。' };
        }
        const check = await invoke('settings_check', {}, signal);
        if (!check.valid) throw { message: '配置未通过校验，请检查「关于」中的配置状态。' };
        update({ completed: true, automationVersion, dismissed: true, inProgress: false });
        location.hash = '/workbench';
      } else select(step + 1);
    });
  }
  function saveDraft() {
    setPending(null);
    const form = dirty();
    if (!form) return;
    const save = form.querySelector('button[type="submit"], button:not([type])');
    if (form.tagName === 'FORM' && save && !save.matches(':disabled')) {
      form.requestSubmit(save);
    } else {
      form.scrollIntoView({ block: 'center' });
      form.querySelector('input, button')?.focus();
    }
  }
  return html`<div class="page-heading"><h1 tabindex="-1">${settingsCopy.firstRun}</h1>
    <a href="#/workbench">${settingsCopy.later}</a></div>
    <div class="split-layout"><ol class="guide-steps" aria-label="引导步骤">
    ${guideSteps.map(([name], index) => html`<li><button aria-current=${index === step ? 'step' : undefined}
      onClick=${() => move(index)}>${index + 1}. ${name}<small>${t(done[index] ? 'guideReady' : 'guideMissing')}</small></button></li>`)}
    </ol><section class="panel settings-detail"><h2 tabindex="-1">${guideSteps[step][0]}</h2>
      <p>${guideSteps[step][1]}</p>
      <div ref=${region}><${Content} key=${step + '-' + reset} page=${pages[step]} ...${state.value}
        refresh=${state.refresh} version=${state.version} /></div>
      ${pending !== null && html`<div role="group" aria-label="未保存的修改"><p>此步骤有未保存的修改。</p>
        <button onClick=${saveDraft}>返回表单并保存</button>
        <button onClick=${() => move(pending, true)}>放弃修改并继续</button>
        <button onClick=${() => setPending(null)}>取消</button></div>`}
      <div class="form-actions"><button disabled=${step === 0} onClick=${() => move(step - 1)}>${settingsCopy.back}</button>
        ${step === 2 && html`<button onClick=${() => move('skip')}>跳过服务</button>`}
        <button class="primary" disabled=${action.busy || state.loading} onClick=${() => move('next')}>
          ${step === 3 ? settingsCopy.finish : step === 2 ? '继续' : settingsCopy.next}</button></div>
      <${Feedback} action=${{ ...action, error: navigationError || action.error }} />
    </section></div>`;
}

export function SetupPage({ guide, update, leaveGuard }) {
  const state = useSettings(true);
  return html`<${Notice} message=${state.error} />
    ${state.error && html`<button onClick=${state.refresh}>重新加载引导</button>`}
    ${state.value ? html`<${Steps} state=${state} guide=${guide} update=${update} leaveGuard=${leaveGuard} />` : html`<p role="status">正在加载…</p>`}`;
}
