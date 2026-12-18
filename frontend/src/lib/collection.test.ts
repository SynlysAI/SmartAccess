import { describe, expect, it } from 'vitest'
import { configToDraft, defaultPatternsFor, draftToConfig, newWatcher, parsePatterns, validateWatcher } from './collection'

const RAW = {
  collector: { collector_id: 'col-1', device_id: 'dev-1', site: '' },
  server: { base_url: 'http://hub', api_token: 'k', timeout_seconds: 30 },
  queue: { sqlite_path: 'q.db', retry_interval_seconds: 30, max_retry_count: 3 },
  site_choices: ['dev-1', 'dev-2'],
  watchers: [
    { name: 'logs', type: 'file', path: 'C:/logs', patterns: ['*.log', '*.txt'], recursive: true, data_type: 'device_log', settle_seconds: 5, watch_updates: false, update_debounce_seconds: null, site: 'dev-1' },
    { name: 'legacy', type: 'file', path: 'C:/old', patterns: ['*'], recursive: false, data_type: 'raw_file', settle_seconds: 1, watch_updates: true, update_debounce_seconds: 2, site: '' },
  ],
}

describe('采集配置', () => {
  it('接口配置转草稿：匹配模式合并、旧数据类型别名归一', () => {
    const draft = configToDraft(RAW)
    expect(draft.watchers[0]).toMatchObject({ name: 'logs', patterns: '*.log; *.txt', data_type: 'device_log' })
    expect(draft.watchers[1]).toMatchObject({ data_type: 'other', recursive: false, update_debounce_seconds: 2 })
    expect(draft.site_choices).toEqual(['dev-1', 'dev-2'])
  })

  it('草稿转回接口配置：匹配模式拆成数组，空 token 标注来源', () => {
    const draft = configToDraft(RAW)
    const config = draftToConfig({ ...draft, server: { ...draft.server, api_token: '' } })
    const watchers = config.watchers as Array<Record<string, unknown>>
    expect(watchers[0]?.patterns).toEqual(['*.log', '*.txt'])
    expect((config.server as Record<string, unknown>).api_token).toBe('由 .env 提供')
  })

  it('新建监听器名称不重复，站点默认取第一个可选设备', () => {
    const first = newWatcher(['dev-1', 'dev-2'], [])
    expect(first).toMatchObject({ name: 'watcher_1', site: 'dev-1', data_type: 'other', patterns: '*' })
    const second = newWatcher(['dev-1'], [first])
    expect(second.name).toBe('watcher_2')
  })

  it('各数据类型的默认匹配模式', () => {
    expect(defaultPatternsFor('device_log')).toEqual(['*.log', '*.txt', '*.csv'])
    expect(defaultPatternsFor('report')).toContain('*.pdf')
    expect(defaultPatternsFor('other')).toEqual(['*'])
  })

  it('匹配模式按分号或逗号拆分，空输入回退为全匹配', () => {
    expect(parsePatterns('*.log; *.txt,*.csv')).toEqual(['*.log', '*.txt', '*.csv'])
    expect(parsePatterns('  ')).toEqual(['*'])
  })

  it('校验监听器必填项与非负数', () => {
    const base = newWatcher([], [])
    expect(validateWatcher(base)).toBe('请填写监听目录')
    expect(validateWatcher({ ...base, path: 'C:/data' })).toBeNull()
    expect(validateWatcher({ ...base, path: 'C:/data', settle_seconds: -1 })).toBe('稳定等待秒数不能为负')
    expect(validateWatcher({ ...base, path: 'C:/data', name: '' })).toBe('请填写监听器名称')
  })
})
