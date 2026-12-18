import { describe, expect, it } from 'vitest'
import { EDITOR_MODE_KEY, nextEditorMode, readEditorMode, saveEditorMode } from './editorMode'

function fakeStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial))
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    data,
  }
}

describe('工作流编辑模式', () => {
  it('未设置时默认为列表', () => {
    expect(readEditorMode(fakeStorage())).toBe('list')
  })

  it('记住上次选择，非法值回退为列表', () => {
    expect(readEditorMode(fakeStorage({ [EDITOR_MODE_KEY]: 'canvas' }))).toBe('canvas')
    expect(readEditorMode(fakeStorage({ [EDITOR_MODE_KEY]: 'graph' }))).toBe('list')
  })

  it('保存后可读回，并在两种模式间切换', () => {
    const storage = fakeStorage()
    saveEditorMode('canvas', storage)
    expect(storage.data.get(EDITOR_MODE_KEY)).toBe('canvas')
    expect(readEditorMode(storage)).toBe('canvas')
    expect(nextEditorMode('canvas')).toBe('list')
    expect(nextEditorMode('list')).toBe('canvas')
  })
})
