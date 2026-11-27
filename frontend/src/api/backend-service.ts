import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export type DependentStatus = {
  module: string
  entry_id: number
  entry: Record<string, unknown>
  upstream: { module: string; id: number; name: string; status: string }[]
  downstream: { module: string; id: number; name: string; status: string }[]
}

export async function fetchDependentStatus(
  moduleKey: string,
  entryId: number,
): Promise<DependentStatus> {
  const response = await request(`/api/cross-module/dependent-status/${moduleKey}/${entryId}`)
  if (!response.ok) throw new Error('跨模块状态查询失败')
  return await response.json()
}

export async function fetchDependencyGraph(): Promise<{ nodes: unknown[]; edges: unknown[] }> {
  const response = await request('/api/cross-module/dependency-graph')
  if (!response.ok) throw new Error('依赖图加载失败')
  return await response.json()
}

// ── 专家评审轮次 / 汇总回执 ──

export type ReviewApproval = {
  方案ID: number
  方案编号: string
  方案状态: string
  采用轮次: number
  评审轮次: number
  当前评审轮次: number
  已发布轮次: number
  审批结论: string
  汇总回执: string
  审批待办: string
  回执: ReviewReceipt | null
  结论说明: string
}

export type ReviewReceipt = {
  回执编号: string
  评审轮次: number
  汇总结论: string
  意见数: number
  原始意见数: number
  专家意见: { 专家姓名: string; 专业领域: string; 评审结论: string; 评审轮次: number }[]
  发布时间: string
}

export type ReviewRoundInfo = {
  plan: EntryRow & Record<string, unknown>
  approval: ReviewApproval
  rounds: Record<string, unknown>[]
  receipts: ReviewReceipt[]
  withdrawals: Record<string, unknown>[]
  opinions: EntryRow[]
}

export async function fetchPlanReview(planId: number): Promise<ReviewRoundInfo> {
  const response = await request(`/api/cross-module/review-rounds/${planId}`)
  if (!response.ok) throw new Error('评审轮次读取失败')
  return await response.json()
}

export async function fetchReviewApproval(planId: number): Promise<ReviewApproval> {
  const response = await request(`/api/cross-module/review-approval/${planId}`)
  if (!response.ok) throw new Error('审批结论读取失败')
  return await response.json()
}

export async function withdrawPlanReview(planId: number, remark = ''): Promise<ActionResult> {
  const response = await request(`/api/cross-module/review-approval/${planId}/withdraw`, {
    method: 'POST',
    body: JSON.stringify({ action: '撤回评审', remark }),
  })
  return await response.json()
}
