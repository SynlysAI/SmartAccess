export interface Rect {
  x: number
  y: number
  width: number
  height: number
}

export interface Point {
  x: number
  y: number
}

export interface Size {
  width: number
  height: number
}

export type Handle = 'nw' | 'ne' | 'sw' | 'se'

export const MIN_ROI_SIZE = 12

/** 让图片完整放入容器的缩放比例。 */
export function fitScale(image: Size, container: Size): number {
  if (image.width <= 0 || image.height <= 0) return 1
  return Math.min(container.width / image.width, container.height / image.height)
}

/** 屏幕坐标 → 图片源像素坐标。 */
export function screenToImage(point: Point, scale: number, offset: Point): Point {
  return { x: (point.x - offset.x) / scale, y: (point.y - offset.y) / scale }
}

/** 图片源像素矩形 → 屏幕矩形。 */
export function imageToScreen(rect: Rect, scale: number, offset: Point): Rect {
  return {
    x: rect.x * scale + offset.x,
    y: rect.y * scale + offset.y,
    width: rect.width * scale,
    height: rect.height * scale,
  }
}

export function moveRect(rect: Rect, dx: number, dy: number): Rect {
  return { ...rect, x: rect.x + dx, y: rect.y + dy }
}

/** 按四角手柄缩放，保持对角锚点不动，最小尺寸 min。 */
export function resizeRect(rect: Rect, handle: Handle, dx: number, dy: number, min = MIN_ROI_SIZE): Rect {
  let { x, y } = rect
  let right = rect.x + rect.width
  let bottom = rect.y + rect.height
  if (handle === 'nw' || handle === 'ne') y = Math.min(y + dy, bottom - min)
  if (handle === 'sw' || handle === 'se') bottom = Math.max(bottom + dy, y + min)
  if (handle === 'nw' || handle === 'sw') x = Math.min(x + dx, right - min)
  if (handle === 'ne' || handle === 'se') right = Math.max(right + dx, x + min)
  return { x, y, width: right - x, height: bottom - y }
}

/** 把矩形裁到图片范围内（原点 ≥ 0，右/下不超出，越界部分从宽高里扣掉）。 */
export function clampRect(rect: Rect, image: Size): Rect {
  const x = Math.max(0, Math.min(rect.x, image.width))
  const y = Math.max(0, Math.min(rect.y, image.height))
  const right = Math.min(rect.x + rect.width, image.width)
  const bottom = Math.min(rect.y + rect.height, image.height)
  return { x, y, width: Math.max(0, right - x), height: Math.max(0, bottom - y) }
}

/** 像素矩形 → 0~1 归一化矩形（展示用；保存时以服务端计算为准）。 */
export function normalize(rect: Rect, size: Size): Rect {
  if (size.width <= 0 || size.height <= 0) return { x: 0, y: 0, width: 0, height: 0 }
  return {
    x: Math.min(1, Math.max(0, rect.x / size.width)),
    y: Math.min(1, Math.max(0, rect.y / size.height)),
    width: Math.min(1, rect.width / size.width),
    height: Math.min(1, rect.height / size.height),
  }
}
