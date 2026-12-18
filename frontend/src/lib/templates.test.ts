import { describe, expect, it } from 'vitest'
import { deleteScopeOptions, statusText } from './templates'

describe('templates', () => {
  it('never offers cloud deletion for cloud-created templates', () => {
    expect(deleteScopeOptions({ source: 'cloud', platform_source: 'web' }).map((o) => o.value)).toEqual(['local'])
    expect(deleteScopeOptions({ source: 'local', platform_source: null }).map((o) => o.value)).toEqual(['local'])
    expect(deleteScopeOptions({ source: 'smartaccess', platform_source: 'smartaccess' }).map((o) => o.value)).toEqual(['local', 'cloud_first'])
  })

  it('status text distinguishes cloud templates', () => {
    expect(statusText({ source: 'cloud', runnable: true, status: 'Published' })).toBe('云端 · 可运行')
    expect(statusText({ source: 'local', runnable: false, status: 'Draft' })).toBe('草稿')
  })
})
