/** 入柜安排接口封装：库房位置、批量安排、逐册签收、容量调整与回查。 */
import { request } from './client'

export type PlacementLocation = {
  id: number
  库房编号: string
  架号: string
  层号: string
  容量: number
  已签收册数: number
  可用余量: number
  待入柜册数: number
  已领取未签收: number
  位置: string
  status?: string
}

export type PlacementLine = {
  id: number
  batch_id: number
  清单编号: string
  book_id: number
  馆藏编号: string
  书名: string
  候选层位: string
  候选库房位置ID: number
  原库房位置?: string
  状态: string
  领取人?: string
  领取时间?: string
  签收人?: string
  签收时间?: string
  实际位置?: string
  实际库房位置ID?: number | null
  交接人?: string
  交接时间?: string
  生效?: boolean
  剩余位置资格?: string
  资格说明?: string
  需改配?: boolean
  需改配时间?: string
  候选余量?: number
}

export type PlacementBatch = {
  id: number
  清单编号: string
  状态: string
  库房位置ID: number
  位置: string
  容量: number
  古籍数量: number
  管理员: string
  创建时间: string
  备注?: string
  lines: PlacementLine[]
  摘要: {
    总册数: number
    已签收: number
    已领取未签收: number
    待领取: number
    需改配: number
  }
  清单: {
    清单编号: string
    库房位置: string
    管理员: string
    创建时间: string
    逐册位置: {
      古籍ID: number
      馆藏编号: string
      书名: string
      候选层位: string
      实际位置: string
      状态: string
      签收人: string
      签收时间: string
    }[]
  }
}

export type PlacementTodo = {
  id: number
  line_id: number
  batch_id: number
  清单编号: string
  馆藏编号: string
  书名: string
  位置: string
  原领取人: string
  剩余位置资格: string
  原因: string
  需改配时间: string
  状态: string
}

export type CapacityAdjustment = {
  id: number
  位置: string
  原容量: number
  新容量: number
  调整量: number
  调整后余量: number
  已签收册数: number
  管理员: string
  时间: string
  改配截止: string
  结果: string
  接续待办: number[]
  受影响册数: number
}

export type PlacementBook = {
  id: number
  馆藏编号: string
  书名: string
  status: string
  现行位置: string
  库房位置ID: number | null
  库房编号?: string
  架号?: string
  层号?: string
  签收人?: string | null
  签收时间?: string | null
  清单编号?: string | null
  生效入柜记录ID?: number | null
}

export type OperationResult = {
  ok: boolean
  message: string
  idempotent?: boolean
  created_confirmations?: number
  batch?: PlacementBatch
  line?: PlacementLine
  adjustment?: CapacityAdjustment
  受影响待办?: PlacementTodo[]
  位置?: PlacementLocation
  claimed_lines?: PlacementLine[]
  conflicts?: PlacementLine[]
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  if (!response.ok) {
    const detail = await response.text().catch(() => '')
    throw new Error(detail || `接口返回 ${response.status}，入柜数据未更新`)
  }
  return (await response.json()) as T
}

export async function listLocations(): Promise<PlacementLocation[]> {
  const data = await readJson<{ items: PlacementLocation[] }>('/api/placement/locations')
  return data.items
}

export async function listBatches(): Promise<PlacementBatch[]> {
  const data = await readJson<{ items: PlacementBatch[] }>('/api/placement/batches')
  return data.items
}

export async function getBatch(batchId: number): Promise<PlacementBatch> {
  return await readJson<PlacementBatch>(`/api/placement/batches/${batchId}`)
}

export async function createBatch(values: {
  库房位置ID: number
  book_ids: number[]
  管理员: string
  请求编号?: string
  备注?: string
}): Promise<OperationResult> {
  return await readJson<OperationResult>('/api/placement/batches', {
    method: 'POST',
    body: JSON.stringify(values),
  })
}

export async function claimBatch(
  batchId: number,
  lineIds: number[],
  领取人: string,
): Promise<OperationResult> {
  return await readJson<OperationResult>(`/api/placement/batches/${batchId}/claim`, {
    method: 'POST',
    body: JSON.stringify({ line_ids: lineIds, 领取人 }),
  })
}

export async function resumeBatch(batchId: number): Promise<OperationResult> {
  return await readJson<OperationResult>(`/api/placement/batches/${batchId}/resume`, {
    method: 'POST',
    body: '{}',
  })
}

export async function receiveLine(
  batchId: number,
  lineId: number,
  values: { 签收人: string; 交接人?: string; 交接确认?: boolean; 实际位置?: string },
): Promise<OperationResult> {
  return await readJson<OperationResult>(
    `/api/placement/batches/${batchId}/lines/${lineId}/receive`,
    { method: 'POST', body: JSON.stringify(values) },
  )
}

export async function adjustCapacity(
  storageId: number,
  values: { 新容量?: number; 调整量?: number; 管理员: string; 备注?: string },
): Promise<OperationResult> {
  return await readJson<OperationResult>(`/api/placement/locations/${storageId}/capacity`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
}

export async function listAdjustments(storageId: number): Promise<CapacityAdjustment[]> {
  const data = await readJson<{ items: CapacityAdjustment[] }>(
    `/api/placement/locations/${storageId}/capacity`,
  )
  return data.items
}

export async function listTodos(): Promise<PlacementTodo[]> {
  const data = await readJson<{ items: PlacementTodo[] }>('/api/placement/todos')
  return data.items
}

export async function listBookPlacements(): Promise<PlacementBook[]> {
  const data = await readJson<{ items: PlacementBook[] }>('/api/placement/books')
  return data.items
}
