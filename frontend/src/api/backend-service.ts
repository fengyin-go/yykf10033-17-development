import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  ContractAttachment,
  DisburseTodo,
  EntryRow,
  OverviewResult,
  PageResult,
  PaymentReceipt,
  SignBatch,
  SignPackage,
} from '@/data/types'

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

// ---------------------------------------------------------------------------
// 签约材料交付包领域接口
// ---------------------------------------------------------------------------

async function readJson<T>(response: Response): Promise<T> {
  const body = (await response.json()) as T & { detail?: string; message?: string }
  if (!response.ok) {
    throw new Error(body.detail || body.message || `接口返回 ${response.status}`)
  }
  return body
}

export async function listAttachments(contractNo?: string): Promise<ContractAttachment[]> {
  const query = contractNo ? `?contract_no=${encodeURIComponent(contractNo)}` : ''
  const response = await request(`/api/signing/attachments${query}`)
  const body = await readJson<{ items: ContractAttachment[] }>(response)
  return body.items
}

export async function replaceAttachment(input: {
  contract_no: string
  attach_type: string
  attachment_name: string
  operator?: string
}): Promise<ActionResult & { entry?: ContractAttachment }> {
  const response = await request('/api/signing/attachments/replace', {
    method: 'POST',
    body: JSON.stringify(input),
  })
  return readJson(response)
}

export async function approveAttachment(
  attachmentId: number,
  approver = '审批主管',
): Promise<ActionResult & { entry?: ContractAttachment }> {
  const response = await request(`/api/signing/attachments/${attachmentId}/approve`, {
    method: 'POST',
    body: JSON.stringify({ approver }),
  })
  return readJson(response)
}

export async function listSignBatches(): Promise<SignBatch[]> {
  const response = await request('/api/signing/batches')
  const body = await readJson<{ items: SignBatch[] }>(response)
  return body.items
}

export async function registerSignBatch(
  contractNos: string[],
  operator = '客户经理',
): Promise<ActionResult & { entry?: SignPackage }> {
  const response = await request('/api/signing/batches', {
    method: 'POST',
    body: JSON.stringify({ contract_nos: contractNos, operator }),
  })
  return readJson(response)
}

export async function listSignPackages(): Promise<SignPackage[]> {
  const response = await request('/api/signing/packages')
  const body = await readJson<{ items: SignPackage[] }>(response)
  return body.items
}

/**
 * 下载材料包 ZIP。下载是只读幂等操作：重复调用不会新增任何放款指令。
 * fail=true 时后端模拟下载失败（409），用于验证失败重试不改变拨款资格。
 */
export async function downloadSignPackage(
  packageId: number,
  opts: { fail?: boolean } = {},
): Promise<void> {
  const query = opts.fail ? '?fail=true' : ''
  const response = await request(`/api/signing/packages/${packageId}/download${query}`)
  if (!response.ok) {
    let message = '材料包下载失败'
    try {
      const body = await response.json()
      message = body.detail || message
    } catch {
      // 非 JSON 错误响应时保留默认提示
    }
    throw new Error(message)
  }
  const blob = await response.blob()
  const signNo = response.headers.get('X-Sign-No') ?? ''
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `sign-package-${packageId}${signNo ? `-${signNo}` : ''}.zip`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function listDisburseTodos(): Promise<DisburseTodo[]> {
  const response = await request('/api/signing/disburse-todos')
  const body = await readJson<{ items: DisburseTodo[] }>(response)
  return body.items
}

export async function createPaymentRequest(input: {
  disburseId: number
  contract_no: string
  attachment_version: string
  operator?: string
}): Promise<ActionResult & { entry?: DisburseTodo }> {
  const response = await request(
    `/api/signing/disburse/${input.disburseId}/payment-request`,
    {
      method: 'POST',
      body: JSON.stringify({
        contract_no: input.contract_no,
        attachment_version: input.attachment_version,
        operator: input.operator ?? '提款经办',
      }),
    },
  )
  return readJson(response)
}

export async function fetchPaymentReceipt(disburseId: number): Promise<PaymentReceipt> {
  const response = await request(`/api/signing/disburse/${disburseId}/receipt`)
  const body = await readJson<{ receipt: PaymentReceipt }>(response)
  return body.receipt
}
