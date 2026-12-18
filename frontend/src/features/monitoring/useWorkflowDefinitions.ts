import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { indexStepDefinitions, type StepDefinitions, type WorkflowContract } from '../../lib/runStepInfo'

// 按工作流 ID 缓存定义：同一工作流的多次运行不必重复拉取
const CACHE = new Map<string, StepDefinitions>()

/** 按工作流 ID 取步骤定义（锚点名、输入内容等），用于给运行时间线补充说明；取不到时为空表。 */
export function useWorkflowDefinitions(workflowId: string | null | undefined): StepDefinitions {
  const [definitions, setDefinitions] = useState<StepDefinitions>(() => new Map())

  useEffect(() => {
    if (!workflowId) {
      setDefinitions(new Map())
      return
    }
    const cached = CACHE.get(workflowId)
    if (cached) {
      setDefinitions(cached)
      return
    }
    let cancelled = false
    api
      .get<WorkflowContract>(`/api/workflows/${encodeURIComponent(workflowId)}`)
      .then((contract) => {
        const next = indexStepDefinitions(contract)
        CACHE.set(workflowId, next)
        if (!cancelled) setDefinitions(next)
      })
      .catch(() => {
        // 工作流被删除或读取失败时，时间线退回到只显示序号与动作
        if (!cancelled) setDefinitions(new Map())
      })
    return () => {
      cancelled = true
    }
  }, [workflowId])

  return definitions
}
