import { createContext, html, useContext, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { t } from './strings.js';
import { reveal } from './ui.js';

export const statusInterval = 1000;
const Monitor = createContext(null);
const topics = {
  historyJobs: ['jobs', 'plans', 'owners', 'settings'], goals: ['goals', 'decisions', 'jobs'],
  changes: ['settings'], setupProposals: ['settings'], audit: ['audit', 'plans', 'owners'],
  failed: ['failed', 'settings'], jobs: ['pending', 'settings'], proposals: ['settings'], decisions: ['decisions', 'goals'],
};
function stamp(topic, versions) {
  return topics[topic].map(key => versions?.[key] || 0).join('/');
}

// All groups on a page share one inexpensive check and one visibility timer.
export function ListMonitor({ children }) {
  const root = useRef(null);
  const versions = useRef(null);
  const listeners = useRef(new Set());
  const [ready, setReady] = useState(false);
  const [stale, setStale] = useState(false);
  const [, redraw] = useState(0);
  const [monitor] = useState(() => ({
    register(entry) {
      entry.stamp = versions.current && stamp(entry.topic, versions.current);
      listeners.current.add(entry);
      return () => { listeners.current.delete(entry); redraw(n => n + 1); };
    },
    engaged() {
      return root.current?.matches(':hover, :focus-within') ||
        root.current?.querySelector('details[open], input:checked, .rollback-preview, [data-batch-confirm]');
    },
    notify() { redraw(n => n + 1); },
  }));
  useEffect(() => {
    let initial = true;
    let timer, request, failures = 0, delay = statusInterval;
    function stop() { clearTimeout(timer); request?.abort(); }
    async function poll() {
      if (document.hidden) return;
      const current = new AbortController();
      request = current;
      try {
        const next = await invoke('task_list_versions', {}, current.signal);
        current.signal.throwIfAborted();
        versions.current = next;
        let updated = false;
        for (const entry of listeners.current) {
          const version = stamp(entry.topic, next);
          if (version !== entry.stamp && await entry.refresh(current.signal)) {
            entry.stamp = version;
            updated = true;
          }
        }
        delay = initial || updated ? statusInterval : Math.min(delay * 2, 30000);
        failures = 0;
        setStale(false);
      } catch {
        if (current.signal.aborted) return;
        setStale(++failures >= 2);
        delay = Math.min(delay * 2, 30000);
      } finally {
        if (!current.signal.aborted) {
          initial = false;
          setReady(true);
          timer = setTimeout(poll, delay);
        }
      }
    }
    function wake() {
      stop();
      delay = statusInterval;
      if (!document.hidden) poll();
    }
    wake();
    document.addEventListener('visibilitychange', wake);
    return () => { stop(); document.removeEventListener('visibilitychange', wake); };
  }, []);
  const held = [...listeners.current].filter(entry => entry.count);
  const count = held.reduce((sum, entry) => sum + entry.count, 0);
  function showUpdates() {
    held.forEach(entry => entry.apply());
    requestAnimationFrame(() => reveal(root.current));
  }
  return html`<div ref=${root} tabindex="-1"><${Monitor.Provider} value=${monitor}>${ready && children}</${Monitor.Provider}>
    ${stale && html`<p role="status">${t('listMayBeStale')}</p>`}
    ${count > 0 && html`<button class="list-updates" onClick=${showUpdates}>${t('listUpdates')(count)}</button>`}
  </div>`;
}

// Keep the displayed page intact when a background read would move interactive rows.
export function useListPage(topic, review) {
  const monitor = useContext(Monitor);
  const latest = useRef(review);
  latest.current = review;
  const [, redraw] = useState(0);
  const display = useRef(null);
  const previous = useRef(null);
  const [entry] = useState(() => ({
    topic, count: 0,
    async refresh(signal) {
      if (latest.current.busy || latest.current.signal.aborted) return false;
      await latest.current.reload(signal, true);
      return true;
    },
    apply() {
      display.current = latest.current.data;
      this.count = 0;
      redraw(n => n + 1);
      monitor.notify();
    },
  }));
  useEffect(() => monitor.register(entry), [entry]);
  if (previous.current !== review.data) {
    previous.current = review.data;
    const before = display.current;
    const after = review.data;
    entry.count = 0;
    if (review.background && before && after && before.offset === after.offset && monitor.engaged()) {
      const oldIds = before.rows.map(row => row.id);
      const newIds = after.rows.map(row => row.id);
      entry.count = oldIds.filter(id => !newIds.includes(id)).length + newIds.filter(id => !oldIds.includes(id)).length;
      if (!entry.count) entry.count = newIds.filter((id, index) => id !== oldIds[index]).length;
    }
    if (!entry.count) display.current = after;
  }
  useEffect(() => { monitor.notify(); }, [entry.count]);
  return display.current;
}
