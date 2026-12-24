import * as zh from './strings.zh.js';
import * as en from './strings.en.js';

// ES module bindings let open forms keep their drafts when the display language changes.
export let locale, proposalReview, downloadFiles, healthMessages, fileReviewReasons;
export let fieldLabels, settingsPages, guideSteps, metadataFile, tmmSourceCopy;
export let fieldHelp, optionLabels, permissionNotes, settingsCopy, languages, descriptions;
export let libraryCopy, approvalChoices, serviceInfo, credentialHelp, plexReasons, automationHelp;
export let navigation, settingsNav;
let settingsCatalog, strings, labels, refusalNotes, browseReasons, toolLabels;
export const approvalPresets = zh.settingsCatalog.approvalPresets;
export const serviceTypes = zh.settingsCatalog.serviceTypes;

export function serviceName({ kind, type }) {
  return serviceTypes[kind]?.[type || kind] || serviceInfo[kind]?.[0] || label('kind', kind);
}

export function mediaServer(settings) {
  return serviceName({ kind: 'plex', type: settings['plex.type']?.value });
}

// Only use the interface's fixed copy here. Paths, section titles and instance names are supplied separately.
export const serverText = (copy, name) => copy.replaceAll('Plex', name);
export const t = key => strings[key] ?? zh.strings[key] ?? String(key);

export function setLanguage(language) {
  const next = language === 'en' ? 'en' : 'zh-CN';
  if (locale === next) return;
  locale = next;
  const messages = language === 'en' ? en : zh;
  ({ settingsCatalog, strings, labels, refusalNotes, browseReasons, toolLabels,
    proposalReview, downloadFiles, healthMessages, fieldLabels, settingsPages, guideSteps,
    metadataFile, tmmSourceCopy, fieldHelp, optionLabels, permissionNotes, settingsCopy,
    languages, descriptions, libraryCopy, serviceInfo, credentialHelp, plexReasons, automationHelp } = messages);
  fileReviewReasons = downloadFiles.skipReasons;
  approvalChoices = Object.fromEntries(Object.entries(approvalPresets).map(([name, policy]) => {
    const mode = policy.execution === 'dry_run' ? 'dry_run' : policy.approval;
    return [name, [messages.approvalNames[mode], settingsCatalog.approvalHelp[mode]]];
  }));
  navigation = {
    chat: t('chat'), workbench: t('home'),
    overview: t('overview'), downloads: t('downloads'), approvals: t('approvals'), jobs: t('jobs'),
    subtitles: t('subtitles'), library: t('library'), assistant: t('assistant'), goals: t('goals'), settings: t('settings'),
  };
  settingsNav = [
    ['workbench', t('home'), 'house'], ['workbench/pending', t('organize'), 'folders'],
    ['workbench/browse/downloads', t('downloads'), 'download'], ['workbench/browse/library', t('library'), 'library-big'],
    ['chat', t('chat'), 'message-square'], ['settings', t('settings'), 'settings'],
  ];
}
setLanguage(globalThis.document?.documentElement?.lang);

export function refusalNote(reason, permission) {
  if (reason === 'permission' && Object.hasOwn(permissionNotes, permission)) {
    return t('enablePermission')(fieldLabels['permissions.' + permission] || fieldLabels[permission]);
  }
  return Object.hasOwn(refusalNotes, reason) ? refusalNotes[reason] : refusalNotes.policy;
}

export const problemText = code => settingsCatalog.jobExplanations[code]?.[0];
export function mentionsScrape(row) {
  const code = row.explanation?.code || row.error || row.action?.split(':').at(-1) || '';
  return row.step === 'scrape' || code === 'skip_scrape' || code === 'scrape' ||
    code.startsWith('scrape_') || code.startsWith('tmm_');
}
export const taskError = code => problemText(code) || browseReason(code);
export const browseReason = code => Object.hasOwn(browseReasons, code) ? browseReasons[code] : strings.browseFailed;
export const placementStatus = { placed: 'organized', absent: 'notOrganized', skipped: 'skippedFile', uncertain: 'placementUncertain' };

export function toolLabel(name) {
  const key = plain(name);
  return Object.hasOwn(toolLabels, key) ? toolLabels[key] : t('callingTool') + ' ' + key;
}

export function plain(value) {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : t('missing');
}

export function connectionStatus({ kind, status, verified }) {
  if (kind === 'model' && ['configured', 'reachable'].includes(status)) return verified ? 'reachable' : 'configured';
  return status;
}

export function label(group, value, fallback) {
  const key = plain(value);
  return Object.hasOwn(labels[group], key) ? labels[group][key] : fallback ?? key;
}

export const goalStatus = value => label('goalPhase', value, label('job', value));

export function categoryText(values) {
  const copy = t('categories');
  return ['genres', 'countries', 'languages'].filter(key => values?.[key]?.length)
    .map(key => copy[key] + t('colon') + values[key].join(', ')).join(' · ') || copy.unknown;
}

export function correctionTitle({ type, title, year, tmdb_id, season }) {
  const parts = [t('matchTitle')(title, year), label('mediaType', type), t('tmdbId') + ' ' + tmdb_id];
  if (season != null) parts.push(t('season') + ' ' + season);
  return parts.join(' · ');
}

export function credentialTitle(kind, name) {
  return t('credentialTitle')(label('credentialService', kind), plain(name));
}

export function pageTitle(page) {
  if (page === 'login') return t('login');
  if (page === 'setup') return t('setup');
  return navigation[page];
}

export function sectionOptions(options, server) {
  const locations = options.flatMap(s => s.locations.map(path => ({ id: s.id, path: path.replaceAll('\\', '/') })));
  function shortPath(id, path) {
    const parts = path.split(/[\\/]+/).filter(Boolean);
    for (let depth = 2; depth < parts.length; depth++) {
      const suffix = '/' + parts.slice(-depth).join('/');
      if (!locations.some(other => other.id !== id && other.path.endsWith(suffix))) return '…' + suffix;
    }
    return path;
  }
  const paths = options.map(s => s.locations.map(path => shortPath(s.id, path)).join(' · '));
  return options.map((row, i) => [
    options.length > 1 && libraryCopy.sectionId(row.id, [], server), row.title || row.id, paths[i],
  ].filter(Boolean).join(' · '));
}

export function metadataText(text, explained) {
  return explained ? text.replace(metadataFile, settingsCatalog.taskMessages.metadataShort) : text;
}

export function metadataDiagnostic(code, text) {
  const summary = problemText(code);
  return summary?.includes(metadataFile) && text?.startsWith(summary) ? metadataText(text, true) : text;
}

// Count only visible, authored labels and explanations, never paths or raw errors.
export function pageMetadata(explained = false) {
  return text => {
    if (!text.includes(metadataFile)) return text;
    const label = metadataText(text, explained);
    explained = true;
    return label;
  };
}

export function pageProblems() {
  const format = pageMetadata();
  return (code, what = problemText(code)) => problemText(code)?.includes(metadataFile) ? format(what) : what;
}

export const settingExamples = {
  // Match the setup guide. New folder names follow metadata language, not interface language.
  defaultFolder: (type, language) => (language.startsWith('zh') ? zh : en).libraryCopy.defaultFolder[type],
  destinations: [{ type: 'movie', path: 'Movies' }],
  triggers: [{ event: 'download_completed', approval: 'manual', execution: 'dry_run' }],
  schedules: [{ source: 'downloads', every_seconds: 3600 }],
  mappings: [{ remote: '/downloads', source: 'downloads' }],
};

export function approvalMode(policy, override = false) {
  const mode = approvalChoices[policy.execution === 'dry_run' ? 'practice' : policy.approval === 'auto' ? 'direct' : 'review'][0];
  return override ? mode + t('reviewOverride') : mode;
}

export function jobApprovalMode(job) {
  const policy = job.resolved_policy;
  if (policy.approval === 'auto' && policy.execution === 'apply' &&
      ['NEEDS_INPUT', 'NEEDS_APPROVAL'].includes(job.status) && ['plan', 'apply'].includes(job.step)) {
    return t('automaticPaused');
  }
  return approvalMode(policy, job.mode_override);
}
