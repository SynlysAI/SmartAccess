/** 工作流编辑器的呈现方式：列表逐行填写，或画布拖拽编排。两种模式共用同一份步骤数据。 */
export type EditorMode = 'list' | 'canvas'

export const EDITOR_MODE_KEY = 'smartaccess.workflowEditorMode'

/** 读取上次使用的编辑模式；未设置或值无效时回退为列表。 */
export function readEditorMode(storage: Pick<Storage, 'getItem'> = window.localStorage): EditorMode {
  return storage.getItem(EDITOR_MODE_KEY) === 'canvas' ? 'canvas' : 'list'
}

/** 记录编辑模式，下次打开工作流时沿用。 */
export function saveEditorMode(mode: EditorMode, storage: Pick<Storage, 'setItem'> = window.localStorage): void {
  storage.setItem(EDITOR_MODE_KEY, mode)
}

export function nextEditorMode(mode: EditorMode): EditorMode {
  return mode === 'canvas' ? 'list' : 'canvas'
}
