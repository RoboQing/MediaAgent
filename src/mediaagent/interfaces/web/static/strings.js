const strings = {
  product: 'MediaAgent',
  overview: '概览',
  downloads: '下载',
  approvals: '审批',
  jobs: '任务',
  subtitles: '字幕',
  library: '媒体库',
  assistant: 'AI 助手',
  newConversation: '新对话',
  conversation: '对话记录',
  recentMemory: '助手只记得最近三轮对话。',
  yourMessage: '你',
  messageBox: '消息',
  messageHint: '描述要整理的媒体或需要检查的问题…',
  executionMode: '执行方式',
  approvalHint: '选择执行后，创建的整理任务仍需批准。',
  attachments: '附件',
  attachFiles: '添加附件',
  uploading: '正在上传…',
  removeFile: '移除',
  sendMessage: '发送',
  sending: '正在发送…',
  thinking: '正在思考…',
  progress: '本轮进度',
  callingTool: '调用',
  inProgress: '进行中',
  finished: '已完成',
  failed: '失败',
  interrupted: '本轮已中断',
  turnFailed: '本轮对话失败，请稍后重试。',
  chatSetup: '聊天模型尚未配置就绪。请在 config.toml 的 [intelligence] 中配置并选用 model_api 后端（如 DeepSeek、OpenAI 兼容接口或 Ollama），重启服务后再试。',
  configGuide: '查看配置方法',
  reconnecting: '连接中断，正在重连…',
  elapsed: '已用时',
  seconds: '秒',
  credential: '提案凭据',
  credentialHint: '凭据直接保存到服务器，AI 助手不可见，提案仍需批准。',
  saveCredential: '保存',
  credentialSaved: '已保存',
  credentialMissing: '提案尚未确认收到此凭据，请重新录入。',
  goals: '目标',
  settings: '设置',
  navigation: '页面导航',
  menu: '导航菜单',
  account: '账户菜单',
  upcoming: '即将推出',
  settingsHint: '目前通过 config.toml 配置；网页设置向导将在后续版本提供。',
  firstConfiguration: '首次配置',
  modelConfiguration: '模型后端配置',
  mode: '模式',
  connections: '连接状态',
  storage: '存储状态',
  free: '可用空间',
  emptyStorage: '暂无存储位置',
  recent: '最近任务',
  allJobs: '查看任务',
  goal: '任务目标',
  status: '状态',
  step: '步骤',
  updated: '更新时间',
  unrecorded: '未记录',
  created: '创建于',
  emptyJobs: '暂无最近任务',
  refresh: '刷新',
  refreshing: '正在刷新…',
  loading: '正在加载…',
  retry: '重试',
  setup: '创建管理员',
  login: '登录',
  logout: '退出',
  username: '用户名',
  password: '密码',
  confirm: '确认密码',
  minLength: '密码至少需要 10 个字符',
  mismatch: '两次输入的密码不一致',
  setupCode: '一次性设置码',
  setupHint: '设置码只在服务启动时打印一次。请运行 docker compose logs web 查看。',
  remember: '记住我',
  changePassword: '修改密码',
  currentPassword: '当前密码',
  newPassword: '新密码',
  passwordHint: '修改后，所有设备都需要重新登录。',
  passwordChanged: '密码已修改，请重新登录。',
  cancel: '取消',
  saving: '正在提交…',
  expired: '请重新登录。',
  rateLimited: '尝试次数过多，请稍候再试。',
  networkError: '无法连接到服务，请检查连接后重试。',
  invalidResponse: '服务响应异常，请重试。',
  missing: '—',
  byteUnits: ['B', 'KB', 'MB', 'GB', 'TB', 'PB'],
};

// Protocol values and known server messages. Unknown text is displayed literally.
const labels = {
  mode: { consult: '咨询', plan: '计划', managed: '托管', autonomous: '自主' },
  approval: { manual: '人工审批', auto: '自动审批' },
  execution: { dry_run: '预演', apply: '执行' },
  kind: { qbittorrent: 'qBittorrent', tmdb: 'TMDB', tmm: 'TMM', plex: 'Plex', model: '模型' },
  credentialService: { qbittorrent: 'qBittorrent', tmm: 'tinyMediaManager 刮削器', plex: 'Plex 媒体服务器' },
  credentialField: { username: strings.username, password: strings.password, key: 'API 密钥', token: '访问令牌' },
  connection: {
    reachable: '在线', local: '本地', configured: '已配置', unreachable: '无法连接',
    error: '异常', not_configured: '未配置', unknown: '未知', offline: '离线',
  },
  job: {
    NEEDS_APPROVAL: '待批准', NEEDS_INPUT: '需输入', RUNNING: '运行中', FAILED: '失败',
    READY: '就绪', WAITING_EVENT: '等待事件', DRY_RUN: '已预演', COMPLETED: '已完成', CANCELLED: '已取消',
  },
  step: {
    download: '下载', download_wait: '等待下载', added_wait: '等待添加', plan: '制定计划',
    apply: '执行计划', scrape: '刮削', refresh: '刷新媒体库', verify: '核验', done: '结束',
  },
  turnError: {
    interrupted: strings.interrupted,
    remote_unavailable: '无法连接到模型服务，请检查服务地址和网络连接后重试。',
    remote_quota: '模型服务额度不足，请检查账户余额或配额。',
    remote_error: '模型服务返回异常，请检查服务状态后重试。',
    invalid_decision: '模型回复格式有误，请重试。',
    decision_budget: '本轮对话超出处理限额，请缩小请求范围后再发送。',
    invalid_data: '本轮对话的数据无法处理，请检查输入后重试。',
    io_error: '读写失败，请检查服务的存储空间和访问权限。',
    not_found: '找不到这轮对话的记录。',
  },
  message: {
    'Invalid username or password': '用户名或密码错误',
    'Credential is in use. Propose a credential change instead.': '凭据正在使用。请先提出更换凭据的配置提案。',
    'Invalid current password': '当前密码错误',
    'Invalid setup code': '设置码无效',
    'Use a password of at least 10 characters': strings.minLength,
    'Use a username of 1–128 printable characters': '用户名需要包含 1 到 128 个可打印字符',
    'An administrator already exists': '管理员已存在，请刷新页面并登录',
    'Invalid CSRF token': '验证已失效，请刷新页面后重试',
    'Sign in to continue': strings.expired,
    'Internal server error': '服务内部错误，请重试。',
  },
};

export const t = key => strings[key];

const toolLabels = {
  compare_episode_titles: '比对分集标题',
  discover_subtitles: '查找字幕',
  get_episode_group: '读取剧集分组',
  get_episode_groups: '列出剧集分组',
  get_episodes: '查询分集信息',
  get_harness_goal: '查看目标状态',
  get_job_status: '查看任务状态',
  get_setup_proposal: '查看配置提案',
  inspect_collection: '检查媒体合集',
  inspect_download: '检查下载内容',
  inspect_movie: '查看电影信息',
  inspect_paths: '检查路径',
  inspect_qbit_paths: '检查下载器路径',
  inspect_series: '查看剧集信息',
  inspect_subtitle_inputs: '检查字幕文件',
  inspect_uploads: '检查附件',
  library_search: '搜索媒体库',
  list_downloads: '列出下载任务',
  list_seasons: '列出季信息',
  list_sources: '列出媒体来源',
  mapping_history: '查询映射历史',
  probe_source_media: '检查源媒体信息',
  probe_subtitle_tracks: '检查字幕轨道',
  propose_service: '生成配置提案',
  propose_credential_rotation: '生成凭据更换提案',
  propose_subtitles: '生成字幕提案',
  queue_harness_goal: '提交目标',
  search_metadata: '查询 TMDB',
  setup_status: '查看配置状态',
  storage_status: '查看存储状态',
  submit_organization: '创建整理任务',
  subtitle_inventory: '检查字幕库存',
  suggest_mounts: '生成挂载建议',
};

export function toolLabel(name) {
  const key = plain(name);
  return Object.hasOwn(toolLabels, key) ? toolLabels[key] : t('callingTool') + ' ' + key;
}

export function plain(value) {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : t('missing');
}

export function label(group, value, fallback) {
  const key = plain(value);
  return Object.hasOwn(labels[group], key) ? labels[group][key] : fallback ?? key;
}

export function credentialTitle(kind, name) {
  return `需要填写 ${label('credentialService', kind)}（${plain(name)}）的凭据`;
}

export const navigation = {
  overview: t('overview'), downloads: t('downloads'), approvals: t('approvals'), jobs: t('jobs'),
  subtitles: t('subtitles'), library: t('library'), assistant: t('assistant'), goals: t('goals'), settings: t('settings'),
};

export function pageTitle(page) {
  if (page === 'login') return t('login');
  if (page === 'setup') return t('setup');
  return navigation[page];
}
