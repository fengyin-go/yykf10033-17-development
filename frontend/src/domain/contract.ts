/**
 * 合同签订模块的纯前端业务规则。
 * 只做可复用的判定与展示计算，不发请求；后端 SigningService 是同一规则的权威实现。
 */
import type { ContractAttachment, SignPackage } from '@/data/types'

/** 只有已生效且具备已核准最新附件的合同才能进入签约批次材料包。 */
export function canJoinSignBatch(input: {
  status: string
  attachments: ContractAttachment[]
}): boolean {
  if (input.status !== '已生效') return false
  return input.attachments.some((att) => att.status === '已核准' && att.是否最新)
}

/** 附件是否处于更换后待重新核准状态。 */
export function isAttachmentPending(att: ContractAttachment): boolean {
  return att.status === '待核准'
}

/** 已失效的旧版次仅留痕，不能再作为放款依据。 */
export function isAttachmentObsolete(att: ContractAttachment): boolean {
  return att.status === '已失效'
}

/** 取某合同某类型当前已核准的最新附件。 */
export function latestApprovedAttachment(
  attachments: ContractAttachment[],
  contractNo: string,
  attachType: string,
): ContractAttachment | undefined {
  return attachments
    .filter(
      (att) =>
        att.合同编号 === contractNo &&
        att.附件类型 === attachType &&
        att.status === '已核准' &&
        att.是否最新,
    )
    .at(-1)
}

export type StaleManifestItem = {
  合同编号: string
  附件类型: string
  包内版次: string
  当前核准版次: string
  已过期: boolean
}

/**
 * 对照材料包固化清单与当前核准附件，判断包内每条材料是否已过期。
 * 旧材料包不能替代更换后的核准：只要版次不一致就必须等新签字号材料包。
 */
export function checkPackageFreshness(
  pkg: SignPackage,
  attachments: ContractAttachment[],
): StaleManifestItem[] {
  return pkg.交付清单.map((item) => {
    const current = latestApprovedAttachment(
      attachments,
      item.合同编号,
      item.附件类型,
    )
    const currentVersion = current?.版次 ?? '—'
    return {
      合同编号: item.合同编号,
      附件类型: item.附件类型,
      包内版次: item.版次,
      当前核准版次: currentVersion,
      已过期: currentVersion !== item.版次,
    }
  })
}

/** 材料包是否包含任一条已过期材料。 */
export function isPackageStale(
  pkg: SignPackage,
  attachments: ContractAttachment[],
): boolean {
  return checkPackageFreshness(pkg, attachments).some((item) => item.已过期)
}
