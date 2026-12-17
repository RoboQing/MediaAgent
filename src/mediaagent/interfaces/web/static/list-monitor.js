import { createContext, html, useContext, useEffect, useRef, useState } from './vendor/htm-preact.module.js';
import { invoke } from './api.js';
import { t } from './strings.js';

export const statusInterval = 1000;
const Monitor = createContext(null);
const jobTopics = ['jobs', 'plans', 'owners', 'settings'];
const topics = {
  badge: ['pending', 'failed', 'settings', 'goals', 'decisions'],
  home: ['jobs', 'plans', 'owners', 'settings', 'goals', 'decisions'],
  downloads: jobTopics, downloadFiles: jobTopics, historyJobs: jobTopics, goals: ['goals', 'decisions', 'jobs'],
  changes: ['settings'], setupProposals: ['settings'], audit: ['audit', 'plans', 'owners'],
  failed: ['failed', 'plans', 'owners', 'settings'], jobs: ['pending', 'plans', 'owners', 'settings'], proposals: ['settings'], decisions: ['decisions', 'goals'],
};
function stamp(topic, versions) {
  return topics[topic].map(key => versions?.[key] || 0).join('/');
}

// All groups on a page share one inexpensive check and one visibility timer.
export function ListMonitor({ children, onVersionChange }) {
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
        root.current?.querySelector('details[open]:not(.download-group), input:checked, .rollback-preview, [data-batch-confirm]');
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
        if (versions.current && stamp('badge', versions.current) !== stamp('badge', next)) onVersionChange();
        versions.current = next;
        const results = await Promise.allSettled([...listeners.current].map(async entry => {
          const version = stamp(entry.topic, next);
          if (version !== entry.stamp && await entry.refresh(current.signal)) {
            entry.stamp = version;
            return true;
          }
        }));
        current.signal.throwIfAborted();
        const updated = results.some(result => result.value);
        failures = results.some(result => result.status === 'rejected') ? failures + 1 : 0;
        setStale(failures >= 2);
        delay = initial || updated ? statusInterval : Math.min(delay * 2, 30000);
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
  const entries = [...listeners.current];
  const held = entries.filter(entry => entry.count);
  const count = held.reduce((sum, entry) => sum + entry.count, 0);
  function showUpdates() {
    // Each list registers once, in the order its section is mounted.
    const panels = root.current.querySelectorAll(':scope > section');
    const target = held.find(entry => entry.added >= 0) || held[0];
    const panel = target.group ? target.group.current : panels[entries.indexOf(target)];
    const index = target.added >= 0 ? target.added : target.changed;
    held.forEach(entry => entry.apply());
    requestAnimationFrame(() => {
      if (!root.current || !panel?.isConnected) return;
      const rows = target.topic === 'home' ? root.current.querySelectorAll('article.entry') :
        target.topic === 'downloadFiles' ? panel.querySelectorAll('article.entry') :
        target.topic === 'downloads' ? panel.querySelectorAll('.download-group') :
        panel.querySelectorAll('[data-job] > article:first-child, tbody tr:not(.expanded-row)');
      root.current.focus({ preventScroll: true });
      (rows[index] || rows[rows.length - 1] || panel).scrollIntoView({ block: 'nearest', behavior: 'instant' });
    });
  }
  return html`<div ref=${root} tabindex="-1"><${Monitor.Provider} value=${monitor}>${ready && children}</${Monitor.Provider}>
    ${stale && html`<p role="status">${t('listMayBeStale')}</p>`}
    ${count > 0 && html`<button class="list-updates" onClick=${showUpdates}>${t('listUpdates')(count)}</button>`}
  </div>`;
}

// A job can gain files in history or change its representative in pending.
function videoIds(job) {
  return JSON.stringify(job.work_rows?.filter(row => row.video).map(row => row.id) || []);
}

// Keep the displayed page intact when a background read would move interactive rows.
export function useListPage(topic, review, group) {
  const monitor = useContext(Monitor);
  const latest = useRef(review);
  latest.current = review;
  const [, redraw] = useState(0);
  const display = useRef(null);
  const previous = useRef(null);
  const [entry] = useState(() => ({
    topic, group, count: 0,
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
    const current = new Map();
    if (review.background && before && after && before.offset === after.offset && monitor.engaged()) {
      const oldIds = before.rows.map(row => row.id);
      const newIds = after.rows.map(row => row.id);
      entry.count = oldIds.filter(id => !newIds.includes(id)).length + newIds.filter(id => !oldIds.includes(id)).length;
      if (!entry.count) entry.count = newIds.filter((id, index) => id !== oldIds[index]).length;
      // A deletion can pull older rows onto the page after the last retained ID.
      // Pending groups report totals, history only tells us whether another page existed.
      const mayRefill = before.more || (before.offset + oldIds.length < before.total && after.total < before.total);
      const end = mayRefill ? newIds.findLastIndex(id => oldIds.includes(id)) : newIds.length;
      entry.added = newIds.findIndex((id, i) => i < end && !oldIds.includes(id));
      entry.changed = oldIds.findIndex((id, i) => id !== newIds[i]);
      for (const row of after.rows) {
        const i = oldIds.indexOf(row.id);
        if (i >= 0 && videoIds(before.rows[i]) !== videoIds(row)) {
          entry.count++;
          if (entry.changed < 0) entry.changed = i;
          const files = new Map((row.work_rows || []).map(file => [file.id, file]));
          current.set(row.id, { ...row, work_rows: before.rows[i].work_rows?.map(file => files.get(file.id) || file) });
        } else current.set(row.id, row);
      }
    }
    if (!entry.count) display.current = after;
    else if (['home', 'downloads', 'downloadFiles', 'historyJobs', 'failed', 'jobs'].includes(topic)) {
      // Hold membership and order, but let the worker update jobs that stayed on the page.
      display.current = { ...topic === 'downloadFiles' ? after : before,
        rows: before.rows.map(row => current.get(row.id) || row) };
    }
  }
  useEffect(() => { monitor.notify(); }, [entry.count]);
  return display.current;
}
