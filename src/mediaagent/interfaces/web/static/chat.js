import { html, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { errorText, invoke, request } from './api.js';
import { ProposalCredentials } from './credentials.js';
import { label, plain, t, toolLabel } from './strings.js';
import { ConfigGuideLink, Notice } from './ui.js';

const storageKey = 'mediaagent.chat.session';
const activeKey = 'mediaagent.chat.active';

// Only the active turn needs to survive a tab reload. Progress comes from the server.
function restoredTurns(session) {
  try {
    const turn = JSON.parse(sessionStorage.getItem(activeKey));
    if (turn?.session === session && /^[0-9a-f]{32}$/.test(turn.id) &&
        typeof turn.args?.message === 'string' && Array.isArray(turn.names)) {
      return [{ ...turn, restore: true }];
    }
  } catch { /* Storage may be disabled. */ }
  return [];
}

function newId() {
  if (crypto.randomUUID) return crypto.randomUUID().replaceAll('-', '');
  // Non-TLS LAN installations still have getRandomValues.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

function newSession() {
  const id = newId();
  try { localStorage.setItem(storageKey, id); } catch { /* Storage may be disabled. */ }
  return id;
}

function currentSession() {
  try {
    const id = localStorage.getItem(storageKey);
    if (/^[0-9a-f]{32}$/.test(id)) return id;
  } catch { /* Use an in-memory session. */ }
  return newSession();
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

function Progress({ events, end }) {
  const rows = progressRows(events);
  if (!rows.length) return null;
  return html`<ol class="chat-progress" aria-label=${t('progress')} aria-live="polite">
    ${rows.map((event, index) => {
      const thinking = event.type === 'model_waiting';
      const pending = thinking || event.type === 'tool_started';
      const active = pending && !end && index === rows.length - 1;
      const failed = event.type === 'tool_failed' || (pending && end && end.status !== 'done' && index === rows.length - 1);
      const details = [event.result?.id, event.result?.status, event.error].filter(value => value != null);
      return html`<li key=${event.seq}>
        <span class=${active ? 'progress-spinner' : failed ? 'progress-error' : 'progress-done'}
          role="img" aria-label=${active ? t('inProgress') : failed ? t('failed') : t('finished')}>
          ${active ? '' : failed ? '×' : '✓'}</span>
        <span>${thinking ? t('thinking') : toolLabel(event.tool)}</span>
        ${details.length > 0 && html`<small>${details.map(plain).join(' · ')}</small>`}
      </li>`;
    })}
  </ol>`;
}

function ChatSetupNotice() {
  return html`<p class="notice" role="status">${t('chatSetup')} <${ConfigGuideLink} model /></p>`;
}

function Turn({ turn, session, retry, sending, signal }) {
  const [events, setEvents] = useState([]);
  const [end, setEnd] = useState(null);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    const path = '/api/chat/' + encodeURIComponent(session) + '/' + encodeURIComponent(turn.id) + '/events';
    const stream = new AbortController();
    const stop = () => stream.abort();
    let timer, cursor = 0;
    function progress(event) {
      if (event.seq <= cursor) return;
      cursor = event.seq;
      setEvents(list => [...list, event]);
    }
    function finish({ status, reply, error }) {
      stop();
      try {
        if (JSON.parse(sessionStorage.getItem(activeKey))?.id === turn.id) sessionStorage.removeItem(activeKey);
      } catch { /* Storage may be disabled. */ }
      setReconnecting(false);
      setEnd({ status, reply, error, at: Date.now() });
    }
    async function resume() {
      // Rebuild the rows on reload and handle sign-in or completion during an outage.
      try {
        const snapshot = await invoke('get_chat_turn', { session, turn: turn.id, after: cursor }, stream.signal);
        snapshot.events.forEach(progress);
        if (snapshot.status === 'running') connect();
        else finish(snapshot);
      } catch (failure) {
        if (stream.signal.aborted || failure.code === 'authentication') return;
        if (failure.code === 'not_found') finish({ status: 'failed', error: failure.code });
        else timer = setTimeout(resume, 3000);
      }
    }
    async function connect() {
      try {
        // Native EventSource cannot set Last-Event-ID on a newly opened page.
        const headers = { Accept: 'text/event-stream' };
        if (cursor) headers['Last-Event-ID'] = String(cursor);
        const response = await fetch(path, { headers, signal: stream.signal });
        if (!response.ok) throw new Error('Stream unavailable');
        setReconnecting(false);
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = '';
        while (!stream.signal.aborted) {
          const { done, value } = await reader.read();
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

  const proposals = new Set(events.filter(e => e.type === 'tool_finished'
    && ['propose_service', 'propose_credential_rotation'].includes(e.tool)
    && typeof e.result?.id === 'string').map(e => e.result.id));
  const first = events.find(event => event.type === 'turn_started');
  const last = events.at(-1);
  const timed = end && Number.isFinite(first?.at) && Number.isFinite(last?.at) && ['reply', 'turn_failed'].includes(last.type);
  return html`<article class="chat-turn">
    <header class="chat-author">${t('yourMessage')} · ${label('execution', turn.args.execution)}</header>
    <p class="chat-message">${turn.args.message}</p>
    ${turn.names.length > 0 && html`<p class="chat-files">${turn.names.join(' · ')}</p>`}
    <section class="chat-reply">
      <header class="chat-author">${t('assistant')}
        <${Elapsed} start=${timed ? first.at * 1000 : turn.start} end=${timed ? last.at * 1000 : end?.at} /></header>
      <${Progress} events=${events} end=${end} />
      ${reconnecting && html`<p role="status">${t('reconnecting')}</p>`}
      ${end?.status === 'done' && html`<p class="chat-message" role="status">${plain(end.reply)}</p>`}
      ${Array.from(proposals, id => html`<${ProposalCredentials} key=${id} id=${id} signal=${signal} />`)}
      ${end?.error === 'configuration' && html`<${ChatSetupNotice} />`}
      ${end && end.status !== 'done' && end.error !== 'configuration' && html`
        <p class="notice" role="alert">${label('turnError', end.error,
          end.status === 'interrupted' ? t('interrupted') : t('turnFailed'))}
          ${end.error && html`<small>${plain(end.error)}</small>`}</p>
        <button onClick=${() => retry(turn.args, turn.names)} disabled=${sending}>${t('retry')}</button>`}
    </section>
  </article>`;
}

function Conversation({ session, available }) {
  const [turns, setTurns] = useState(() => restoredTurns(session));
  const [message, setMessage] = useState('');
  const [execution, setExecution] = useState('dry_run');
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
  useEffect(() => () => controller.abort(), []);
  useEffect(() => {
    const log = transcript.current;
    const observer = new ResizeObserver(() => {
      if (following.current && !log.contains(document.activeElement)) log.scrollTop = log.scrollHeight;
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

  async function send(args, names) {
    if (!available) return false;
    setError('');
    setSending(true);
    const start = Date.now();
    try {
      const input = JSON.stringify(args);
      if (pending.current?.input !== input) pending.current = { input, id: newId() };
      const result = await invoke('start_chat', { ...args, session, turn: pending.current.id }, signal);
      pending.current = null;
      following.current = true;
      const accepted = { id: result.turn, session, args, names, start };
      try { sessionStorage.setItem(activeKey, JSON.stringify(accepted)); } catch { /* Storage may be disabled. */ }
      setTurns(list => [...list, accepted]);
      return true;
    } catch (failure) {
      if (!signal.aborted) setError(errorText(failure));
      return false;
    } finally {
      setSending(false);
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (sending || uploading || !message.trim() || files.some(file => !file.ref)) return;
    const args = { message, execution, files: files.map(file => file.ref) };
    if (await send(args, files.map(file => file.name))) {
      setMessage('');
      setFiles([]);
    }
  }

  return html`<div class="conversation">
    <div class="transcript" ref=${transcript} hidden=${!turns.length} role="region" tabIndex="0"
      aria-label=${t('conversation')} onScroll=${event => {
        const log = event.currentTarget;
        following.current = log.scrollHeight - log.clientHeight - log.scrollTop < 24;
      }}>
      <div>${turns.map(turn => html`<${Turn} key=${turn.id} turn=${turn} session=${session} signal=${signal}
        retry=${send} sending=${sending || !available} />`)}</div>
    </div>
    <form class="panel composer" onSubmit=${submit}>
      ${available === false && html`<${ChatSetupNotice} />`}
      <label class="message-field">${t('messageBox')}
        <textarea name="message" required maxLength="3000" rows="3" disabled=${sending}
          placeholder=${t('messageHint')} value=${message} onInput=${event => setMessage(event.currentTarget.value)}></textarea>
      </label>
      <fieldset class="execution-mode"><legend>${t('executionMode')}</legend>
        ${['dry_run', 'apply'].map(mode => html`<label key=${mode}><input type="radio" name="execution" value=${mode}
          checked=${execution === mode} onChange=${() => setExecution(mode)} />${label('execution', mode)}</label>`)}
      </fieldset>
      <p class="composer-hint">${t('approvalHint')}</p>
      ${files.length > 0 && html`<ul class="attachment-list" aria-label=${t('attachments')}>
        ${files.map((file, index) => html`<li><span>${file.name}</span>
          ${file.error && html`<${Notice} message=${file.error} />`}
          <button type="button" disabled=${sending} aria-label=${t('removeFile') + ' ' + file.name}
            onClick=${() => setFiles(list => list.filter((_, i) => i !== index))}>${t('removeFile')}</button>
        </li>`)}
      </ul>`}
      <${Notice} message=${error} />
      <div class="composer-actions">
        <input ref=${picker} type="file" multiple hidden onChange=${attach} />
        <button type="button" disabled=${uploading || sending} onClick=${() => picker.current.click()}>
          ${uploading ? t('uploading') : t('attachFiles')}</button>
        <button type="submit" class="primary" disabled=${!available || sending || uploading || !message.trim() || files.some(file => !file.ref)}>
          ${sending ? t('sending') : t('sendMessage')}</button>
      </div>
    </form>
  </div>`;
}

export function ChatPage({ available }) {
  const [session, setSession] = useState(currentSession);
  return html`<header class="page-heading"><div><h1>${t('assistant')}</h1>
    <p class="composer-hint">${t('recentMemory')}</p></div>
    <button onClick=${() => setSession(newSession())}>${t('newConversation')}</button></header>
    <${Conversation} key=${session} session=${session} available=${available} />`;
}
