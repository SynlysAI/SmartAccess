import { describe, expect, it } from 'vitest'
import { validateDeviceId, validateIncrementTemplate } from './validation'

describe('validateDeviceId', () => {
  it('accepts four-part ascii id', () => {
    expect(validateDeviceId('氟基-2236实验室-元能极片电阻仪-01').ok).toBe(true)
  })

  it('rejects wrong part count', () => {
    expect(validateDeviceId('a-b-c').ok).toBe(false)
    expect(validateDeviceId('a-b-c-d-e').message).toContain('四段')
  })

  it('rejects whitespace and path characters', () => {
    expect(validateDeviceId(' a-b-c-d').ok).toBe(false)
    expect(validateDeviceId('a-b-c-d ').ok).toBe(false)
    expect(validateDeviceId('a/b-c-d-e').message).toContain('/')
  })
})

describe('validateIncrementTemplate', () => {
  it('requires counter and known placeholders', () => {
    expect(validateIncrementTemplate('{device_id}-{counter:03d}').ok).toBe(true)
    expect(validateIncrementTemplate('{device_id}').message).toContain('{counter}')
    expect(validateIncrementTemplate('{counter}-{unknown}').message).toContain('unknown')
  })
})
