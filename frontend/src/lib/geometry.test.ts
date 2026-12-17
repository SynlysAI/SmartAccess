import { describe, expect, it } from 'vitest'
import { clampRect, fitScale, imageToScreen, moveRect, normalize, resizeRect, screenToImage } from './geometry'

describe('geometry', () => {
  it('fitScale fits image inside container', () => {
    expect(fitScale({ width: 2000, height: 1000 }, { width: 1000, height: 1000 })).toBe(0.5)
    expect(fitScale({ width: 500, height: 1000 }, { width: 1000, height: 500 })).toBe(0.5)
  })

  it('converts between screen and image coordinates', () => {
    const scale = 0.5
    const offset = { x: 100, y: 50 }
    expect(screenToImage({ x: 200, y: 100 }, scale, offset)).toEqual({ x: 200, y: 100 })
    expect(imageToScreen({ x: 200, y: 100, width: 400, height: 200 }, scale, offset)).toEqual({
      x: 200,
      y: 100,
      width: 200,
      height: 100,
    })
  })

  it('moveRect keeps size and resizeRect respects min size', () => {
    expect(moveRect({ x: 10, y: 10, width: 50, height: 50 }, 5, -5)).toEqual({ x: 15, y: 5, width: 50, height: 50 })
    expect(resizeRect({ x: 10, y: 10, width: 50, height: 50 }, 'se', -100, -100, 12)).toEqual({
      x: 10,
      y: 10,
      width: 12,
      height: 12,
    })
    expect(resizeRect({ x: 10, y: 10, width: 50, height: 50 }, 'nw', 20, 20, 12)).toEqual({
      x: 30,
      y: 30,
      width: 30,
      height: 30,
    })
  })

  it('clampRect clamps to origin and normalize divides by size', () => {
    expect(clampRect({ x: -5, y: -10, width: 50, height: 50 }, { width: 100, height: 100 })).toEqual({
      x: 0,
      y: 0,
      width: 45,
      height: 40,
    })
    expect(normalize({ x: 50, y: 25, width: 50, height: 50 }, { width: 100, height: 100 })).toEqual({
      x: 0.5,
      y: 0.25,
      width: 0.5,
      height: 0.5,
    })
  })
})
