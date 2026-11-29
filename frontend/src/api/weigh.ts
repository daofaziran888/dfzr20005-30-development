/** 离线称重交班与过滤领料的接口封装；页面不直接拼接后端地址。 */
import { request } from './client'
import type { ActionResult, EntryRow, PageResult } from '@/data/types'

export type WeighLineInput = {
  桶号: string
  采收日期: string
  毛重?: string
  皮重?: string
  净重?: string
  称重来源?: string
  备注?: string
}

export type HandoverResult = ActionResult & { entry?: EntryRow | null }

async function readJson<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) throw new Error(fallback)
  return (await response.json()) as T
}

export async function listHandovers(): Promise<PageResult> {
  return readJson(await request('/api/weigh_handover?size=50'), '交班单读取失败')
}

export async function listWeightRecords(): Promise<PageResult> {
  return readJson(await request('/api/weigh_record?size=200'), '称重凭据读取失败')
}

export async function listWeightLines(): Promise<PageResult> {
  return readJson(await request('/api/weigh_line?size=200'), '交班明细读取失败')
}

export async function listConflicts(): Promise<PageResult> {
  return readJson(await request('/api/weigh_conflict?size=100'), '冲突单读取失败')
}

export async function listEligibleBuckets(): Promise<EntryRow[]> {
  const response = await request('/api/bucket_available/eligible')
  if (!response.ok) throw new Error('可领桶清单读取失败')
  return (await response.json()) as EntryRow[]
}

export async function listRequisitions(): Promise<PageResult> {
  return readJson(await request('/api/filter_requisition?size=50'), '过滤领料单读取失败')
}

export async function getRequisition(id: number): Promise<EntryRow & { 明细: EntryRow[] }> {
  return readJson(await request(`/api/filter_requisition/${id}`), '领料单读取失败')
}

export async function importHandover(values: {
  交班单号: string
  队长?: string
  交班日期: string
  文件名?: string
  上传状态?: string
  备注说明?: string
  明细: WeighLineInput[]
}): Promise<ActionResult> {
  const response = await request('/api/weigh_handover/import', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return readJson(response, '交班文件导入失败')
}

export async function resumeHandover(
  id: number,
  values: { 文件名?: string; 备注说明?: string; 明细: WeighLineInput[] },
): Promise<ActionResult> {
  const response = await request(`/api/weigh_handover/${id}/resume`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return readJson(response, '交班文件续传失败')
}

export async function createRequisition(values: {
  领料单号: string
  领料日期: string
  班次?: string
  负责人?: string
  可领桶?: { 桶号: string; 采收日期: string }[]
}): Promise<ActionResult> {
  const response = await request('/api/filter_requisition', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return readJson(response, '当班领料单开立失败')
}

export async function requisitionAction(
  id: number,
  action: string,
  values: Record<string, unknown> = {},
): Promise<ActionResult> {
  const response = await request(`/api/filter_requisition/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
  })
  return readJson(response, '领料单操作失败')
}

export async function addEvidence(
  conflictId: number,
  values: { 材料说明: string; 提交人?: string; 依据文件?: string; 主张净重?: string },
): Promise<ActionResult> {
  const response = await request(`/api/weigh_conflict/${conflictId}/evidence`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return readJson(response, '补证材料提交失败')
}
