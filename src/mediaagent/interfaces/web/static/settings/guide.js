import { html, useEffect, useLayoutEffect, useRef, useState } from '../vendor/htm-preact.module.js';
import { invoke } from '../api.js';
import { guideSteps, settingsCopy, t } from '../strings.js';
import { Notice, reveal } from '../ui.js';
import { ServiceGuide } from './service-guide.js';
import { Content, loadSettings, useSettings } from './pages.js';
import { useDirtyForm } from './page-draft.js';
import { Feedback, useAction, useLoad } from './fields.js';

const pages = ['models', 'storage', 'services', 'automation'];

function readiness({ status }, guide) {
  const { serviceVersion, automationVersion } = status.guide_versions;
  const reviewed = guide.serviceVersion === serviceVersion;
  return { automationVersion, done: [
    status.chat_ready, status.storage_ready, reviewed && !status.storage_error, Boolean(guide.completed && guide.automationVersion === automationVersion)] };
}

function ApprovalStep({ state, guide, detection, finish }) {
  const { data } = state.value;
  const report = detection.value;
  const currentCheck = report?.version === state.version;
  const ready = currentCheck && report.revision === data.revision &&
    !state.loading && !state.error && !detection.loading && !detection.error;
  // Keep the last form mounted during a recheck, but only submit a matching report.
  const lastReport = useRef(null);
  if (ready) lastReport.current = report;
  const retry = detection.error || (currentCheck && !state.loading && report.revision !== data.revision && settingsCopy.reviewChanged);
  return html`<${Notice} message=${retry} />
    ${retry && html`<button onClick=${state.refresh}>${settingsCopy.reloadSettings}</button>`}
    ${lastReport.current ? html`<${Content} page="automation" guideStep ...${state.value}
      recommend=${!guide.completed} services=${lastReport.current.services} finish=${finish}
      reportRevision=${ready ? report.revision : null} />` :
      !retry && !state.error && html`<p role="status">${settingsCopy.checkingServices}</p>`}`;
}

function Steps({ state, guide, update, leaveGuard, onFinished }) {
  const { automationVersion, done } = readiness(state.value, guide);
  const [step, select] = useState(() => Math.max(0, done.indexOf(false)));
  const [summary, setSummary] = useState('');
  const [showSummary, setShowSummary] = useState(false);
  const [pending, setPending] = useState(null);
  const [navigationError, setNavigationError] = useState('');
  const [modelState, setModelState] = useState({issue: settingsCopy.modelInstructions, label: t('guidePending')});
  const modelIssue = modelState.issue;
  const checkServices = step >= 2;
  const detection = useLoad(async signal => checkServices ?
    { ...await invoke('detect_services', {}, signal), version: state.version } : null, [checkServices, state.version]);
  const heading = useRef(null);
  const previousStep = useRef(step);
  useLayoutEffect(() => {
    if (step !== previousStep.current) {
      heading.current.focus({preventScroll: true});
      heading.current.scrollIntoView({block: 'start'});
      previousStep.current = step;
    }
  }, [step]);
  const [reset, remount] = useState(0);
  useEffect(() => { setNavigationError(''); }, [modelIssue]);
  const region = useRef(null);
  const continuePlex = useRef(null);
  const action = useAction();
  useEffect(() => {
    if (state.value.data.file.writable && !done.every(Boolean) && !guide.inProgress && !guide.dismissed) {
      update({ inProgress: true }, { expected_revision: guide.revision ?? 0 }).catch(() => setNavigationError('引导进度保存失败，请重新加载。'));
    }
  }, []);
  const dirty = useDirtyForm(region);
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
  async function saveReview(values, expectedVersions, options = {}) {
    try {
      return await update(values, { expected_versions: expectedVersions, ...options });
    } catch (error) {
      if (error.code === 'configuration_changed') state.refresh();
      throw error;
    }
  }
  function move(target, discard = false) {
    if (step === 0 && target === 'next' && modelIssue && !state.loading && !region.current.querySelector('[aria-busy="true"]')) {
      setNavigationError(modelIssue);
      return;
    }
    if (!canMove(target, discard)) return;
    if (discard) {
      if (step === 2) continuePlex.discardedRevision = state.value.data.revision;
      remount(n => n + 1);
    }
    if (target.leave) { target.leave(); return; }
    action.run(async signal => {
      if (typeof target === 'number' && !(step === 2 && target > step)) { select(target); return; }
      if (target === 'later') {
        if (!done.every(Boolean)) {
          await update({ inProgress: true, dismissed: false }, { expected_revision: guide.revision ?? 0 });
        }
        location.hash = '/workbench';
        return;
      }
      if (step === 0 && !done[0]) throw { message: modelIssue || settingsCopy.modelInstructions };
      if (step === 1 && !done[1]) throw { message: '请选择可写的媒体库文件夹，然后保存并检查。' };
      if (step === 2) {
        if (state.value.status.storage_error) throw { message: state.value.status.storage_error.message };
        setShowSummary(target !== 'skip');
        let status = state.value.status;
        if (target !== 'skip' && !discard && continuePlex.current) {
          let receipt;
          try {
            receipt = await continuePlex.current.save(signal);
          } catch (error) {
            setPending(target);
            throw error;
          }
          const latest = await loadSettings(signal, true);
          if (latest.revision !== receipt.revision) throw { message: settingsCopy.reviewChanged };
          status = latest.status;
        }
        await saveReview({ skippedServices: target === 'skip' }, { serviceVersion: status.guide_versions.serviceVersion });
      }
      select(step + 1);
    });
  }
  async function finish(automation, revision, signal) {
    const latest = await loadSettings(signal, true);
    if (latest.revision !== revision) {
      throw { code: 'configuration_changed', message: settingsCopy.reviewChanged };
    }
    const checked = readiness(latest, guide);
    const first = checked.done.slice(0, 3).indexOf(false);
    if (first >= 0) {
      state.refresh(); throw { message: '请先核对前面步骤的配置，再保存并完成。' };
    }
    if (checked.automationVersion !== automationVersion) {
      state.refresh(); throw { message: settingsCopy.guidePolicyChanged };
    }
    const check = await invoke('settings_check', {}, signal);
    if (!check.valid) throw { message: settingsCopy.guideConfigInvalid };
    const saved = await saveReview({ completed: true, dismissed: true, inProgress: false }, state.value.status.guide_versions,
      { automation, settings_revision: revision });
    onFinished(saved.downloadStatus);
    location.hash = '/workbench';
    return saved;
  }
  function saveDraft() {
    setPending(null);
    const form = dirty();
    if (!form) {
      const error = action.error || action.conflict?.message;
      if (error && continuePlex.current) {
        continuePlex.current.returnToForm(error);
        action.closeReview();
      }
      return;
    }
    const save = form.querySelector('button[type="submit"], button:not([type])');
    if (form.tagName === 'FORM' && save && !save.matches(':disabled')) {
      form.requestSubmit(save);
    } else {
      form.scrollIntoView({ block: 'center' });
      form.querySelector('input, button')?.focus();
    }
  }
  return html`<div class="page-heading"><h1 tabindex="-1">${settingsCopy.firstRun}</h1>
    <a href="#/workbench" onClick=${event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); move('later');
    }}>${settingsCopy.later}</a></div>
    <div class="split-layout"><ol class="guide-steps" aria-label="引导步骤">
    ${guideSteps.map(([name], index) => html`<li><button aria-current=${index === step ? 'step' : undefined}
      onClick=${() => move(index)}>${index + 1}. ${name}<small>${index === 0 && step === 0 ? modelState.label : t(done[index] ? 'guideReady' : 'guidePending')}</small></button></li>`)}
    </ol><section class="panel settings-detail guide-step"><h2 ref=${heading} class="guide-step-heading" tabindex="-1">${guideSteps[step][0]}</h2>
      ${![0, 3].includes(step) && html`<p>${guideSteps[step][1]}</p>`}
      ${step >= 2 && html`<small>${t('scrapeHint')}</small>`}
      ${step === 3 && showSummary && html`<p role="status">${summary}</p>`}
      <fieldset ref=${region} class="page-editors" disabled=${state.saving}>${step === 2 ? html`<${ServiceGuide} key=${reset} ...${state.value}
        refresh=${state.recheck} detection=${detection} onSummary=${setSummary} continuePlex=${continuePlex} />` : step === 3 ?
        html`<${ApprovalStep} key=${reset} state=${state} guide=${guide} detection=${detection} finish=${finish} />` :
        html`<${Content} guideStep onModelIssue=${setModelState} key=${step + '-' + reset} page=${pages[step]} ...${state.value}
          refresh=${state.refresh} version=${state.version} />`}</fieldset>
      ${pending !== null && html`<div role="group" tabindex="-1" ref=${reveal} aria-label="未保存的修改"><p>此步骤有未保存的修改。</p>
        <button onClick=${saveDraft}>返回表单并保存</button>
        <button onClick=${() => move(pending, true)}>放弃修改并继续</button>
        <button onClick=${() => setPending(null)}>取消</button></div>`}
      <div class="form-actions"><button disabled=${step === 0} onClick=${() => move(step - 1)}>${settingsCopy.back}</button>
        ${step === 2 && html`<button disabled=${action.busy || state.loading} onClick=${() => move('skip')}>全部跳过</button>`}
        ${step < 3 && html`<button class="primary" disabled=${action.busy || state.loading} onClick=${() => move('next')}>
          ${step === 2 ? '继续' : settingsCopy.next}</button>`}</div>
      <${Feedback} action=${{ ...action, error: navigationError || action.error }} />
    </section></div>`;
}

export function SetupPage({ guide, update, leaveGuard, connectionsChanged, onFinished }) {
  const state = useSettings(true, true, connectionsChanged);
  return html`<${Notice} message=${state.error} />
    ${state.error && html`<button onClick=${state.refresh}>重新加载引导</button>`}
    ${state.value ? html`<${Steps} onFinished=${onFinished} state=${state} guide=${guide} update=${update} leaveGuard=${leaveGuard} />` : html`<p role="status">正在加载…</p>`}`;
}
