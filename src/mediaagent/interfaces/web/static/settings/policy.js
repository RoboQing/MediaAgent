import { html } from '../vendor/htm-preact.module.js';
import { Fields } from './fields.js';

export const sections = {
  models: ['intelligence'], services: ['qbittorrent', 'tmdb', 'tmm', 'plex', 'resource_source', 'download_policy'],
  storage: ['sources', 'mount_markers', 'path_evidence', 'pathspace'], organization: ['destinations', 'library.language', 'library.link_mode', 'library.seed_nfo', 'recognition', 'anidb'],
  automation: ['automation', 'permissions'], uploads: ['uploads'], engines: ['goals', 'goal_mcp'],
  usage: ['pricing'], account: ['web'], about: ['state', 'mcp'],
};

export function matchesPage(page, key) {
  if (key === 'library.path') return page === 'storage';
  return sections[page].some(prefix => key === prefix || key.startsWith(prefix + '.'));
}

const choices = {
  'library.link_mode': ['symlink', 'hardlink'], 'recognition.verify': ['auto', 'always', 'never'],
  'automation.mode': ['consult', 'plan', 'managed', 'autonomous'], 'automation.approval': ['manual', 'auto'],
  'automation.execution': ['dry_run', 'apply'],
};

export function Policy({ page, data, status, refresh }) {
  const roots = Object.keys(data.settings).filter(key => key.startsWith('sources.')).map(key => {
    const segment = key.slice(8);
    return segment.startsWith('"') ? JSON.parse(segment) : segment;
  });
  const instances = status.integrations.filter(item => item.kind === 'qbittorrent').map(item => item.name);
  const groups = page === 'automation' ? [['运行策略', 'automation'], ['授权操作', 'permissions']] :
    page === 'organization' ? [['媒体库与目标目录', 'library', 'destinations'], ['识别与核验', 'recognition', 'anidb']] :
      [['文件大小与保留期限', 'uploads']];
  return groups.map(([title, ...sections]) => html`<section key=${title}><h3>${title}</h3>
    ${title === '运行策略' && html`<p>预演只生成计划。切换为执行后，任务仍需满足审批策略和相应权限。</p>`}
    <${Fields} credentialStates automation=${{ roots, instances }} data=${data} refresh=${refresh} choices=${choices} matches=${k => matchesPage(page, k) && sections.includes(k.split('.')[0])} />
  </section>`);
}
