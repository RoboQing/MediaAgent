import { html, useEffect, useLayoutEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke, request } from './api.js';
import { route } from './review-ui.js';
import { ProposalReview } from './proposal-review.js';
import { goalStatus, label, plain, refusalNote, settingsPages, t, toolLabel } from './strings.js';
import { ConfigGuideLink, Notice, reveal, settingsHref, TmdbLink, useModal } from './ui.js';

const storageKey = 'mediaagent.chat.session';
const activeKey = 'mediaagent.chat.active';
const executionKey = 'mediaagent.chat.execution.';

// Only the active turn needs to survive a tab reload. Progress comes from the server.
function restoredTurns(session) {
  try {
    const turn = JSON.parse(sessionStorage.getItem(activeKey + '.' + session) || sessionStorage.getItem(activeKey));
    if (turn?.session === session && /^[0-9a-f]{32}$/.test(turn.id) &&
        typeof turn.args?.message === 'string' && Array.isArray(turn.names)) {
      return [{ ...turn, restore: true }];
    }
  } catch { /* Storage may be disabled. */ }
  return [];
}

function clearRecovery(session, turnId) {
  for (const key of [activeKey + '.' + session, activeKey]) {
    try {
      const record = JSON.parse(sessionStorage.getItem(key));
      if ((key !== activeKey || record?.session === session) && (!turnId || record?.id === turnId)) {
        sessionStorage.removeItem(key);
      }
    } catch { /* Storage may be disabled. */ }
  }
}

function newId() {
  if (crypto.randomUUID) return crypto.randomUUID().replaceAll('-', '');
  // Non-TLS LAN installations still have getRandomValues.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

function newSession(key = storageKey) {
  const id = newId();
  try { localStorage.setItem(key, id); } catch { /* Storage may be disabled. */ }
  return id;
}

export function currentSession(topic) {
  const key = topic ? storageKey + '.' + topic : storageKey;
  try {
    const id = sessionStorage.getItem(key) || localStorage.getItem(key);
    if (/^[0-9a-f]{32}$/.test(id)) return id;
  } catch { /* Use an in-memory session. */ }
  return newSession(key);
}

function Elapsed({ start, end }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (end) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [end]);
  return html`<small class="elapsed">${t('elapsed')} ${Math.max(0, Math.floor(((end ?? now) - start) / 1000))} ${t('seconds')}</small>`;
}

// The chat backend calls one tool at a time. Keep repeated calls to the same tool
// distinct and show a finish even when its start predates the retained events.
function progressRows(events) {
  const rows = [];
  for (const event of events) {
    if (event.type === 'model_waiting' || event.type === 'tool_started') {
      rows.push(event);
    } else if (event.type === 'tool_finished' || event.type === 'tool_failed') {
      const previous = rows.at(-1);
      if (previous?.type === 'tool_started' && previous.tool === event.tool) {
        rows[rows.length - 1] = { ...event, seq: previous.seq };
      } else {
        rows.push(event);
      }
    }
  }
  return rows;
}

// Only the step a failed turn stopped at affected the answer. A tool error in a turn that still
// replied was handed to the model, so it is shown as a calm note instead of a failure.
function stepState(event, last, end) {
  const pending = event.type === 'model_waiting' || event.type === 'tool_started';
  if (pending && !end && last) return 'active';
  const calm = event.error === 'not_found' ? 'empty' : event.error === 'permission_denied' ? 'refused' : null;
  if (last && end && end.status !== 'done' && (pending || event.type === 'tool_failed' && !calm)) return 'failed';
  if (event.type !== 'tool_failed') return 'done';
  return calm || 'incomplete';
}

const stepMarks = {
  active: ['progress-spinner', 'inProgress', ''], done: ['progress-done', 'finished', '✓'],
  failed: ['progress-error', 'failed', '×'], empty: ['progress-neutral', 'stepNotFound', '–'],
  refused: ['progress-neutral', 'stepNeedsPermission', '–'], incomplete: ['progress-neutral', 'stepIncomplete', '–'],
};

function stepName(event, state) {
  if (event.type !== 'model_waiting') return toolLabel(event.tool);
  return t(state === 'active' ? 'thinking' : state === 'failed' ? 'thinkingStopped' : 'thought');
}

function stepNote(event, state) {
  if (state === 'empty' || state === 'incomplete') return t(stepMarks[state][1]);
  if (state === 'refused') return t('stepNeedsPermission') + t('colon') + refusalNote(event.reason, event.permission);
  const { id, status } = event.result || {};
  const caption = status && label('proposalStatus', status, goalStatus(status));
  if (event.tool === 'inspect_movie' && id) return html`<${TmdbLink} kind="movie" id=${id} />`;
  return [id, caption].filter(Boolean).map(plain).join(' · ');
}

function Progress({ events, end }) {
  const rows = progressRows(events);
  if (!rows.length) return null;
  const states = rows.map((event, index) => stepState(event, index === rows.length - 1, end));
  const current = states.at(-1) === 'active' ? rows.at(-1) : null;
  // Steps stay collapsed unless the turn failed; the running step is shown above them.
  return html`<div class="chat-steps">
    <p class="chat-activity" role="status">${current && html`<span class="progress-spinner" role="img"
      aria-label=${t('inProgress')}></span><span>${stepName(current, 'active')}</span>`}</p>
    <details open=${end && end.status !== 'done' ? true : undefined}><summary>${t('stepsSummary')}</summary>
      <ol class="chat-progress" aria-label=${t('progress')}>
        ${rows.map((event, index) => {
          const state = states[index];
          const [style, name, mark] = stepMarks[state];
          const note = stepNote(event, state);
          return html`<li key=${event.seq}>
            <span class=${style} role="img" aria-label=${t(name)}>${mark}</span>
            <span>${stepName(event, state)}</span>
            ${note && html`<small>${note}</small>`}
          </li>`;
        })}
      </ol></details></div>`;
}

function ChatSetupNotice() {
  return html`<p class="notice" role="status">${t('chatUnavailable')} <${ConfigGuideLink} kind="model" /></p>`;
}

function ChatProposal({ id, archived, changed }) {
  // Keep history reads on demand. New proposals are ready to review when the turn ends.
  const [open, setOpen] = useState(!archived);
  return open ? html`<${ProposalReview} id=${id} changed=${changed} />`
    : html`<button type="button" onClick=${() => setOpen(true)}>${t('proposalDetail')}</button>`;
}

const groups = { propose_service: 'proposals', propose_credential_rotation: 'proposals', get_setup_proposal: 'proposals',
  submit_organization: 'jobs', get_job_status: 'jobs', queue_harness_goal: 'goals', get_harness_goal: 'goals' };

function relatedItems(steps) {
  const related = new Map();
  for (const step of steps) {
    const owner = step.tool === 'submit_organization' && (step.type === 'tool_failed' || step.status === 'failed');
    const item = { tool: step.tool, id: owner ? step.owner_job_id : step.type === 'tool_finished' ? step.result?.id : step.id };
    if (/^[0-9a-f]{32}$/.test(item.id) || item.tool === 'inspect_movie' && Number.isSafeInteger(item.id)) related.set((groups[item.tool] || item.tool) + '/' + item.id, item);
  }
  return related;
}

function Turn({ turn, session, retry, retryDisabled, active, refreshOverview, onFinish, onMissing, card }) {
  const [verified, setVerified] = useState(!turn.restore);
  const [events, setEvents] = useState(turn.history?.events || []);
  const [end, setEnd] = useState(turn.history || null);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    if (turn.history) return;
    const path = '/api/chat/' + encodeURIComponent(session) + '/' + encodeURIComponent(turn.id) + '/events';
    const stream = new AbortController();
    const stop = () => stream.abort();
    let timer, cursor = 0;
    const received = [];
    function progress(event) {
      if (event.seq <= cursor) return;
      cursor = event.seq;
      received.push(event);
      setEvents([...received]);
    }
    function finish({ status, reply, error }) {
      stop();
      clearRecovery(session, turn.id);
      setReconnecting(false);
      setEnd({ status, reply, error, at: Date.now() });
      onFinish(relatedItems(received));
    }
    async function resume() {
      // Rebuild the rows on reload and handle sign-in or completion during an outage.
      try {
        const snapshot = await invoke('get_chat_turn', { session, turn: turn.id, after: cursor }, stream.signal);
        if (stream.signal.aborted) return;
        setVerified(true);
        snapshot.events.forEach(progress);
        if (snapshot.status === 'running') connect();
        else finish(snapshot);
      } catch (failure) {
        if (stream.signal.aborted || failure.code === 'authentication') return;
        if (failure.code === 'not_found') {
          stop();
          clearRecovery(session, turn.id);
          onMissing();
        }
        else timer = setTimeout(resume, 3000);
      }
    }
    async function connect() {
      try {
        // Native EventSource cannot set Last-Event-ID on a newly opened page.
        const headers = { Accept: 'text/event-stream' };
        if (cursor) headers['Last-Event-ID'] = String(cursor);
        const response = await fetch(path, { headers, signal: stream.signal });
        if (!response.ok) throw new Error(t('networkError'));
        setReconnecting(false);
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = '';
        while (!stream.signal.aborted) {
          const { done, value } = await reader.read();
          if (stream.signal.aborted) return;
          if (done) break;
          buffer += value;
          let boundary;
          while ((boundary = buffer.indexOf('\n\n')) !== -1) {
            // The local SSE endpoint emits LF-delimited frames with single-line JSON.
            const lines = buffer.slice(0, boundary).split('\n');
            buffer = buffer.slice(boundary + 2);
            const data = lines.find(line => line.startsWith('data: '));
            if (!data) continue; // keepalive
            if (lines.includes('event: progress')) progress(JSON.parse(data.slice(6)));
            if (lines.includes('event: end')) return finish(JSON.parse(data.slice(6)));
          }
        }
      } catch {
        if (stream.signal.aborted) return;
      }
      if (!stream.signal.aborted) {
        setReconnecting(true);
        timer = setTimeout(resume, 3000);
      }
    }
    if (turn.restore) resume();
    else connect();
    return () => { clearTimeout(timer); stop(); };
  }, [session, turn.id]);

  const related = turn.related || relatedItems(events);
  const first = events.find(event => event.type === 'turn_started');
  const last = events.at(-1);
  const timed = end && Number.isFinite(first?.at) && Number.isFinite(last?.at) && ['reply', 'turn_failed'].includes(last.type);
  const showResult = turn.args.topic && !turn.history ? reveal : null;
  if (!verified) return null;
  return html`<article class="chat-turn">
    <header class="chat-author">${t('yourMessage')} · ${turn.args.topic ? t(turn.args.propose ? 'askChange' : 'askSettings') :
      turn.args.execution === 'follow' ? t('followSettings') : label('execution', turn.args.execution)}</header>
    <p class="chat-message">${turn.args.message}</p>
    ${turn.names.length > 0 && html`<p class="chat-files">${turn.names.join(' · ')}</p>`}
    <section class="chat-reply">
      <header class="chat-author">${t('assistant')}
        <${Elapsed} start=${timed ? first.at * 1000 : turn.start} end=${timed ? last.at * 1000 : end?.at} /></header>
      <${Progress} events=${events} end=${end} />
      ${reconnecting && html`<p role="status">${t('reconnecting')}</p>`}
      ${end?.status === 'done' && html`<p ref=${showResult} class="chat-message" role="status">${plain(end.reply)}</p>`}
      ${related.size > 0 && html`<ul class="related-items" aria-label=${t('related')}>
        ${Array.from(related, ([key, item]) => html`<li key=${key}>${toolLabel(item.tool)} · ${item.tool === 'inspect_movie'
          ? html`<${TmdbLink} kind="movie" id=${item.id} />` : html`<code>${item.id}</code>`}
          ${Object.hasOwn(groups, item.tool) && html`<a href=${route(groups[item.tool], item.id)}>${t('handle')}</a>`}
          ${active && end && groups[item.tool] === 'proposals' && (turn.args.topic ? card(item.id) :
            html`<${ChatProposal} id=${item.id} archived=${turn.history} changed=${refreshOverview} />`)}</li>`)}
      </ul>`}
      ${end?.error === 'configuration' && html`<${ChatSetupNotice} />`}
      ${end && end.status !== 'done' && end.error !== 'configuration' && html`
        <p ref=${showResult} class="notice" role="alert">${last?.message || label('turnError', end.error,
          end.status === 'interrupted' ? t('interrupted') : t('turnFailed'))}
          ${end.error && html`<small>${plain(end.error)}</small>`}</p>
        <button onClick=${() => retry(turn.args, turn.names, turn.args.topic && turn.id)} disabled=${retryDisabled}>${t('retry')}</button>`}
    </section>
  </article>`;
}

// Remember only explicit choices. The server resolves a following turn when its task is submitted.
function storedExecution(session) {
  try {
    const value = sessionStorage.getItem(executionKey + session);
    if (['dry_run', 'apply'].includes(value)) return value;
  } catch { /* Storage may be disabled. */ }
  return null;
}

function Conversation({ session, active, available, defaultExecution, changed, refreshOverview, settings }) {
  const [turns, setTurns] = useState([]);
  const { topic, field } = settings || turns.at(-1)?.args || {};
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const replying = turns.some(turn => !turn.history && !turn.finished);
  const [message, setMessage] = useState('');
  const [chosen, setChosen] = useState(() => storedExecution(session));
  const configured = ['dry_run', 'apply'].includes(defaultExecution) ? defaultExecution : null;
  function choose(mode) {
    setChosen(mode);
    try {
      if (mode) sessionStorage.setItem(executionKey + session, mode);
      else sessionStorage.removeItem(executionKey + session);
    } catch { /* Storage may be disabled. */ }
  }
  const [files, setFiles] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [controller] = useState(() => new AbortController());
  const { signal } = controller;
  const pending = useRef(null);
  const picker = useRef(null);
  const transcript = useRef(null);
  const following = useRef(true);
  const [before, setBefore] = useState(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [historyError, setHistoryError] = useState('');
  async function loadHistory(cursor) {
    setLoadingOlder(true);
    setHistoryError('');
    const [cached] = cursor ? [] : restoredTurns(session);
    try {
      const result = await invoke('get_chat_session', { session, ...(cursor && { before: cursor }) }, signal);
      if (signal.aborted) return;
      setBefore(result.next_before);
      if (cached && cached.id !== result.active?.id) clearRecovery(session, cached.id);
      const records = !cursor && result.active ? [...result.turns, result.active] : result.turns;
      const loaded = records.map(row => !row.status && row.id === cached?.id ? cached : ({
        id: row.id, args: row.request, related: row.status && relatedItems([...(row.related || []), ...row.events]),
        names: (row.request.files || []).map(file =>
          file.root === 'uploads' ? file.path.replace(/^[a-f0-9]{32}-/, '') : file.path),
        start: row.updated * 1000, restore: !row.status,
        history: row.status ? { ...row, at: row.updated * 1000 } : null,
      }));
      // A locally accepted or restored turn owns its stream, including when history arrives later.
      setTurns(local => [...loaded.filter(row => !local.some(turn => turn.id === row.id)), ...local]);
      if (!cursor) setHistoryLoaded(true);
    } catch (failure) {
      if (signal.aborted) return;
      setHistoryError(errorText(failure));
      if (cached && failure.code === 'network_error') {
        setTurns(local => local.some(turn => turn.id === cached.id) ? local : [cached, ...local]);
      }
    } finally {
      if (!signal.aborted) setLoadingOlder(false);
    }
  }
  useEffect(() => () => controller.abort(), []);
  useLayoutEffect(() => {
    // A settings dialog can continue this same session while the history route is hidden.
    if (active && !historyLoaded) loadHistory();
    if (!active && topic) {
      setTurns([]);
      setHistoryLoaded(false);
    }
  }, [active]);
  useEffect(() => {
    if (!historyLoaded) return;
    if (!topic) {
      try {
        sessionStorage.setItem(storageKey, session);
        localStorage.setItem(storageKey, session);
      } catch { /* Storage may be disabled. */ }
    } else if (settings && topic === 'guide' && !turns.length) {
      send({ topic, message: t('beginSetup') }, []);
    }
  }, [historyLoaded]);
  useEffect(() => {
    const log = transcript.current;
    const observer = new ResizeObserver(() => {
      if (!following.current || log.contains(document.activeElement)) return;
      // A set of approval cards can be taller than the entire transcript.
      const reply = log.querySelector(settings ? '.chat-turn:last-of-type .chat-reply > .chat-message' :
        '.chat-turn:last-child .chat-reply:has(.panel) > .chat-message');
      if (reply) reply.scrollIntoView({ block: 'start' });
      else log.scrollTop = log.scrollHeight;
    });
    observer.observe(log.firstElementChild);
    return () => observer.disconnect();
  }, []);

  async function attach(event) {
    const selected = Array.from(event.currentTarget.files);
    event.currentTarget.value = '';
    setUploading(true);
    for (const file of selected) {
      if (signal.aborted) break;
      let item;
      try {
        const ref = await request('/api/uploads?name=' + encodeURIComponent(file.name), file, signal);
        item = { name: file.name, ref };
      } catch (failure) {
        item = { name: file.name, error: errorText(failure) };
      }
      setFiles(list => [...list, item]);
    }
    setUploading(false);
  }

  const turnBlocked = !available || !historyLoaded || sending || replying;

  async function send(args, names, retryId) {
    if (turnBlocked) return false;
    setError('');
    setSending(true);
    const start = Date.now();
    try {
      const input = JSON.stringify(args);
      if (retryId || pending.current?.input !== input) pending.current = { input, id: retryId || newId() };
      const result = await invoke('start_chat', { ...args, session, turn: pending.current.id }, signal);
      if (signal.aborted) return false;
      pending.current = null;
      following.current = true;
      const accepted = { id: result.turn, session, args: args.topic ? { ...args, message: result.message } : args, names, start };
      try { sessionStorage.setItem(activeKey + '.' + session, JSON.stringify(accepted)); } catch { /* Storage may be disabled. */ }
      setTurns(list => [...list.filter(turn => turn.id !== accepted.id), accepted]);
      changed();
      return true;
    } catch (failure) {
      if (!signal.aborted) setError(errorText(failure));
      return false;
    } finally {
      setSending(false);
    }
  }

  const sendDisabled = turnBlocked || uploading ||
    !message.trim() || files.some(file => !file.ref);

  async function submit(event) {
    event.preventDefault();
    if (sendDisabled) return;
    const args = topic ? { message, topic, field, propose: event.submitter?.value === 'propose' }
      : { message, execution: chosen || 'follow', files: files.map(file => file.ref) };
    if (await send(args, files.map(file => file.name))) {
      setMessage('');
      setFiles([]);
    }
  }

  const cards = new Map();
  if (topic) for (const turn of turns) {
    for (const { id } of turn.related?.values() || []) if (!cards.has(id)) cards.set(id, turn.id);
  }
  const manual = ['account', 'system', 'models'].includes(topic);
  return html`<div class="conversation">
    <div class="transcript" ref=${transcript} hidden=${!turns.length} role="region" tabIndex="0"
      aria-label=${t('conversation')} onScroll=${event => {
        const log = event.currentTarget;
        following.current = log.scrollHeight - log.clientHeight - log.scrollTop < 24;
      }}>
      <div>${before && html`<button type="button" disabled=${loadingOlder}
        onClick=${() => { following.current = false; loadHistory(before); }}>${t('olderTurns')}</button>`}
        ${turns.map(turn => html`<${Turn} key=${turn.id + ':' + turn.start} turn=${turn} session=${session} active=${active} refreshOverview=${refreshOverview}
        onMissing=${() => setTurns(list => list.filter(item => item.id !== turn.id))}
        card=${id => cards.get(id) === turn.id && html`<${ProposalReview} id=${id} inSettings changed=${settings?.refresh || refreshOverview} />`}
        onFinish=${related => {
          setTurns(list => list.map(item => item.id === turn.id ? { ...item, finished: true, related } : item));
          settings?.onTurn?.();
          changed(); refreshOverview();
        }} retry=${send} retryDisabled=${turnBlocked} />`)}
        ${!turnBlocked && settings?.actions}</div>
    </div>
    <form class="panel composer" onSubmit=${submit}>
      <${Notice} message=${historyError} />
      ${historyError && !historyLoaded && html`<button type="button" onClick=${() => loadHistory()}>${t('retryHistory')}</button>`}
      ${available === false && html`<${ChatSetupNotice} />`}
      <label class="message-field">${t('messageBox')}
        <textarea name="message" required maxLength="3000" rows=${topic ? 2 : 3} disabled=${sending}
          onKeyDown=${event => {
            if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return;
            event.preventDefault();
            if (!sendDisabled) event.currentTarget.form.requestSubmit();
          }} placeholder=${t(topic ? 'settingsQuestion' : 'messageHint')} value=${message} onInput=${event => setMessage(event.currentTarget.value)}></textarea>
      </label>
      ${topic ? html`<p class="composer-hint">${t('privateInputHint')} ${t(manual ? 'reviewOnly' : 'proposalHint')}</p>` : historyLoaded && html`
      <fieldset class="execution-mode"><legend>${t('executionMode')}</legend>
        <label><input type="radio" name="execution" value="follow" checked=${!chosen}
          onChange=${() => choose(null)} />${t('followSettings')}</label>
        ${['dry_run', 'apply'].map(mode => html`<label key=${mode}><input type="radio" name="execution" value=${mode}
          checked=${chosen === mode} onChange=${() => choose(mode)} />${label('execution', mode)}</label>`)}
      </fieldset>
      <p class="composer-hint execution-source">${chosen && t('executionOverride')}
        ${chosen && configured && ' · '}${configured && t('settingsValue') + label('execution', configured)}</p>
      <p class="composer-hint">${t('approvalHint')}</p>
      ${files.length > 0 && html`<ul class="attachment-list" aria-label=${t('attachments')}>
        ${files.map((file, index) => html`<li><span>${file.name}</span>
          ${file.error && html`<${Notice} message=${file.error} />`}
          <button type="button" disabled=${sending} aria-label=${t('removeFile') + ' ' + file.name}
            onClick=${() => setFiles(list => list.filter((_, i) => i !== index))}>${t('removeFile')}</button>
        </li>`)}
      </ul>`}`}
      <${Notice} message=${error} />
      <div class="composer-actions">
        ${!topic && historyLoaded && html`
          <input ref=${picker} type="file" multiple hidden onChange=${attach} />
          <button type="button" disabled=${uploading || sending} onClick=${() => picker.current.click()}>
            ${uploading ? t('uploading') : t('attachFiles')}</button>`}
        <button type="submit" class="primary" disabled=${sendDisabled}>
          ${sending ? t('sending') : t('sendMessage')}</button>
        ${topic && html`
        ${!manual && html`<button type="submit" value="propose" disabled=${sendDisabled}>${t('askChange')}</button>`}
        ${turns.length > 0 && html`<button type="button" disabled=${turnBlocked}
          onClick=${() => send({ topic, field, message: t('continueSetup') }, [])}>${t('continueSetup')}</button>`}`}
      </div>
    </form>
  </div>`;
}

function SettingsDialog({ settings, close }) {
  const modal = useModal();
  const { topic, field, available, refreshOverview } = settings;
  const [session] = useState(() => currentSession(topic));
  return html`<dialog ref=${modal} class="settings-chat" aria-labelledby="settings-chat-title" onCancel=${close}
    onClick=${event => { if (event.target.closest('a[href^="#/"]')) close(); }}>
    <header class="section-header"><h2 id="settings-chat-title">${topic === 'guide' ? t('helpSetup') : settingsPages[topic] + ' · ' + t('askSettings')}</h2>
      <button type="button" onClick=${close}>${t('close')}</button></header>
    ${field && html`<a href=${settingsHref({page: topic, field})} onClick=${() => requestAnimationFrame(() => settings.revealSetting(field))}>${field}</a>`}
    <${Conversation} session=${session} active available=${available} settings=${settings}
      changed=${() => {}} refreshOverview=${refreshOverview} />
  </dialog>`;
}

export function SettingsChat(props) {
  const [open, setOpen] = useState(false);
  function toggle(value) {
    setOpen(value);
    props.onOpen?.(value);
  }
  return html`<button class="ask-settings" type="button" onClick=${() => toggle(true)}>
    ${t(props.topic === 'guide' ? 'helpSetup' : 'askSettings')}</button>
    ${open && html`<${SettingsDialog} settings=${props} close=${() => toggle(false)} />`}`;
}

export function ChatPage({ active, available, defaultExecution, selected, refreshOverview }) {
  const [open, setOpen] = useState(false);
  const [revision, setRevision] = useState(0);
  const session = selected;
  const changed = () => setRevision(n => n + 1);
  useEffect(() => {
    if (session === 'invalid') return;
    setOpen(false);
  }, [session]);
  function startNew() {
    location.hash = '#/chat/' + newSession();
    setOpen(false);
  }
  return html`<header class="page-heading"><div><h1 tabindex="-1">${t('chat')}</h1>
    <p class="composer-hint">${t('recentMemory')}</p></div>
    <button class="primary" onClick=${startNew}>${t('newConversation')}</button></header>
    <button class="sessions-toggle" aria-expanded=${open} aria-controls="sessions"
      onClick=${() => setOpen(!open)}>${t('sessions')}</button>
    <div class="split-layout chat-layout">
      <aside id="sessions" class=${open ? 'sessions open' : 'sessions'} aria-label=${t('sessions')}>
        <${SessionList} session=${session} revision=${revision} active=${active} onDeleted=${startNew} collapse=${() => setOpen(false)} /></aside>
      ${session === 'invalid' ? html`<${Notice} message=${t('invalidSession')} />` : html`<${Conversation} key=${session}
        session=${session} active=${active} available=${available} defaultExecution=${defaultExecution}
        changed=${changed} refreshOverview=${refreshOverview} />`}
    </div>`;
}

const pageSize = 30;

function SessionDialog({ item, rename, close, saved }) {
  const modal = useModal();
  const [title, setTitle] = useState(item.title);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const action = t(rename ? 'renameSession' : 'deleteSession');

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      if (rename) await invoke('rename_chat_session', { session: item.id, title });
      else await invoke('delete_chat_session', { session: item.id });
      saved();
    } catch (failure) {
      setBusy(false);
      setError(errorText(failure));
    }
  }
  return html`<dialog ref=${modal} aria-labelledby="session-action" onCancel=${close}>
    <h2 id="session-action">${action}</h2><form onSubmit=${submit}>
      ${rename ? html`<label class="field">${t('titleField')}<input value=${title} required maxlength="80"
        onInput=${e => setTitle(e.currentTarget.value)} /></label>`
        : html`<p>${item.title}</p><p>${t('confirmDelete')}</p>`}
      <${Notice} message=${error} /><div class="form-actions">
        <button type="button" onClick=${close}>${t('cancel')}</button>
        <button type="submit" disabled=${busy || (rename && !title.trim())}>${rename ? t('save') : action}</button>
      </div></form></dialog>`;
}

function SessionList({ session, revision, active, onDeleted, collapse }) {
  const [query, setQuery] = useState('');
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [dialog, setDialog] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const search = useRef(null);
  const focusSearch = useRef(false);
  const reload = () => setRefresh(value => value + 1);

  useEffect(() => {
    window.addEventListener('focus', reload);
    return () => window.removeEventListener('focus', reload);
  }, []);
  useLayoutEffect(() => {
    if (!active) return;
    const request = new AbortController();
    setError('');
    invoke('list_chat_sessions', { query, offset, limit: pageSize + 1 }, request.signal).then(result => {
      if (request.signal.aborted) return;
      if (!result.length && offset) setOffset(Math.max(0, offset - pageSize));
      else setRows(result);
    }).catch(failure => { if (!request.signal.aborted) setError(errorText(failure)); });
    return () => request.abort();
  }, [active, query, offset, revision, refresh]);

  useLayoutEffect(() => {
    if (focusSearch.current && !dialog) {
      focusSearch.current = false;
      search.current.focus();
    }
  }, [dialog, rows]);

  function saved() {
    if (!dialog.rename) {
      clearRecovery(dialog.item.id);
      setRows(list => list.filter(item => item.id !== dialog.item.id));
      if (dialog.item.id === session) onDeleted();
      else focusSearch.current = true;
    }
    setDialog(null);
    reload();
  }

  return html`<label class="field">${t('searchSessions')}<input ref=${search} type="search" value=${query} maxlength="200"
    onInput=${e => { setQuery(e.currentTarget.value); setOffset(0); }} /></label>
    <${Notice} message=${error} />
    ${rows === null && !error && html`<p role="status">${t('loading')}</p>`}
    ${rows && !rows.length && html`<p class="composer-hint">${t(query ? 'noMatches' : 'emptySessions')}</p>`}
    <ul class="session-list">${rows?.slice(0, pageSize).map(item => html`<li key=${item.id}>
      <a href=${'#/chat/' + item.id} onClick=${collapse} aria-current=${session === item.id ? 'page' : undefined}>${item.title}</a>
      <div>${[true, false].map(rename => html`<button key=${String(rename)}
        aria-label=${t(rename ? 'renameSession' : 'deleteSession') + ' · ' + item.title}
        onClick=${() => setDialog({ item, rename })}>${t(rename ? 'renameSession' : 'deleteSession')}</button>`)}</div>
    </li>`)}</ul>
    ${(offset > 0 || rows?.length > pageSize) && html`<div class="form-actions">
      <button disabled=${offset === 0} onClick=${() => setOffset(offset - pageSize)}>${t('newer')}</button>
      <button disabled=${rows?.length <= pageSize} onClick=${() => setOffset(offset + pageSize)}>${t('older')}</button>
    </div>`}
    ${dialog && html`<${SessionDialog} item=${dialog.item} rename=${dialog.rename}
      close=${() => setDialog(null)} saved=${saved} />`}`;
}
