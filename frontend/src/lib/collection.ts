/** 数据采集配置的前端模型与表单互转（规则移植自旧采集页与 data_collection/config.py）。 */

export interface WatcherDraft {
  name: string
  type: string
  path: string
  patterns: string
  recursive: boolean
  data_type: string
  settle_seconds: number
  watch_updates: boolean
  update_debounce_seconds: number | null
  site: string
}

export interface CollectionConfig {
  collector: { collector_id: string; device_id: string; site: string }
  server: { base_url: string; api_token: string; timeout_seconds: number }
  queue: { sqlite_path: string; retry_interval_seconds: number; max_retry_count: number }
  watchers: WatcherDraft[]
  site_choices?: string[]
  config_path?: string
}

/** 监听器类型：文件或目录资产。 */
export const WATCHER_TYPES: { value: string; label: string }[] = [
  { value: 'file', label: '文件' },
  { value: 'directory_asset', label: '目录资产' },
]

/** 数据类型选项，与后端 DATA_TYPE_OPTIONS 一致。 */
export const DATA_TYPES: { value: string; label: string }[] = [
  { value: 'device_log', label: '日志类' },
  { value: 'sample_record', label: '样品类' },
  { value: 'report', label: '报告类' },
  { value: 'result_data', label: '数据结果类' },
  { value: 'other', label: '其它' },
]

/** 各数据类型的默认匹配模式；未列出的类型匹配所有文件。 */
const DEFAULT_PATTERNS: Record<string, string[]> = {
  device_log: ['*.log', '*.txt', '*.csv'],
  report: ['*.txt', '*.csv', '*.doc', '*.docx', '*.pdf'],
}

export const LEGACY_DATA_TYPE_ALIASES: Record<string, string> = { raw_file: 'other' }

/** 某数据类型的默认匹配模式。 */
export function defaultPatternsFor(dataType: string): string[] {
  return [...(DEFAULT_PATTERNS[dataType] ?? ['*'])]
}

/** 新建监听器的默认值。 */
export function newWatcher(siteChoices: string[] = [], existing: WatcherDraft[] = []): WatcherDraft {
  let index = existing.length + 1
  const names = new Set(existing.map((item) => item.name))
  while (names.has(`watcher_${index}`)) index += 1
  return {
    name: `watcher_${index}`,
    type: 'file',
    path: '',
    patterns: defaultPatternsFor('other').join('; '),
    recursive: true,
    data_type: 'other',
    settle_seconds: 5,
    watch_updates: false,
    update_debounce_seconds: null,
    site: siteChoices[0] ?? '',
  }
}

/** 接口配置 → 表单草稿；匹配模式合并成一行，兼容旧数据类型别名。 */
export function configToDraft(raw: Record<string, unknown>): CollectionConfig {
  const collector = (raw.collector ?? {}) as Record<string, unknown>
  const server = (raw.server ?? {}) as Record<string, unknown>
  const queue = (raw.queue ?? {}) as Record<string, unknown>
  const watchers = (raw.watchers ?? []) as Record<string, unknown>[]
  return {
    collector: {
      collector_id: String(collector.collector_id ?? ''),
      device_id: String(collector.device_id ?? ''),
      site: String(collector.site ?? ''),
    },
    server: {
      base_url: String(server.base_url ?? ''),
      api_token: String(server.api_token ?? ''),
      timeout_seconds: Number(server.timeout_seconds ?? 30),
    },
    queue: {
      sqlite_path: String(queue.sqlite_path ?? ''),
      retry_interval_seconds: Number(queue.retry_interval_seconds ?? 30),
      max_retry_count: Number(queue.max_retry_count ?? 3),
    },
    watchers: watchers.map((watcher) => {
      const dataType = String(watcher.data_type ?? 'other')
      return {
        name: String(watcher.name ?? ''),
        type: String(watcher.type ?? 'file'),
        path: String(watcher.path ?? ''),
        patterns: ((watcher.patterns as string[] | undefined) ?? ['*']).join('; '),
        recursive: Boolean(watcher.recursive ?? true),
        data_type: LEGACY_DATA_TYPE_ALIASES[dataType] ?? dataType,
        settle_seconds: Number(watcher.settle_seconds ?? 5),
        watch_updates: Boolean(watcher.watch_updates ?? false),
        update_debounce_seconds: watcher.update_debounce_seconds == null ? null : Number(watcher.update_debounce_seconds),
        site: String(watcher.site ?? ''),
      }
    }),
    site_choices: raw.site_choices as string[] | undefined,
    config_path: raw.config_path as string | undefined,
  }
}

/** 表单草稿 → 接口配置；保留 sqlite_path 等只读字段。 */
export function draftToConfig(draft: CollectionConfig): Record<string, unknown> {
  return {
    collector: draft.collector,
    server: { ...draft.server, api_token: draft.server.api_token || '由 .env 提供' },
    queue: draft.queue,
    watchers: draft.watchers.map((watcher) => ({
      ...watcher,
      patterns: parsePatterns(watcher.patterns),
    })),
  }
}

/** 匹配模式输入：分号或逗号分隔，去空白。 */
export function parsePatterns(text: string): string[] {
  const patterns = text
    .split(/[;,\n]/)
    .map((item) => item.trim())
    .filter(Boolean)
  return patterns.length ? patterns : ['*']
}

/** 校验监听器草稿，返回给用户看的错误；无错时为 null。 */
export function validateWatcher(watcher: WatcherDraft): string | null {
  if (!watcher.name.trim()) return '请填写监听器名称'
  if (!watcher.path.trim()) return '请填写监听目录'
  if (watcher.settle_seconds < 0) return '稳定等待秒数不能为负'
  if (watcher.watch_updates && watcher.update_debounce_seconds != null && watcher.update_debounce_seconds < 0) return '更新去抖秒数不能为负'
  return null
}
