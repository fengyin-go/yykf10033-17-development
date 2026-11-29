/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

/** 合同附件：按合同号 + 附件类型管理版次与核准结果。 */
export type ContractAttachment = {
  id: number
  status: string
  合同编号: string
  合同ID?: number
  附件类型: string
  附件编号: string
  版次: string
  附件名称: string
  核准结果: string
  核准人员: string
  核准日期: string
  是否最新: boolean
  备注说明?: string
}

/** 签约批次：一次勾选的若干合同。 */
export type SignBatch = {
  id: number
  status: string
  批次编号: string
  签约日期: string
  合同编号列表: string
  合同数量: number
  登记人员: string
  备注说明?: string
}

/** 材料交付包：交付清单登记时固化，下载/刷新不改变清单。 */
export type SignPackage = {
  id: number
  status: string
  材料包编号: string
  批次编号: string
  签字号: string
  合同数量: number
  交付清单: PackageManifestItem[]
  下载次数: number
  失败次数: number
  最近下载: string
  生成时间: string
  备注说明?: string
}

export type PackageManifestItem = {
  合同编号: string
  附件类型: string
  附件编号: string
  版次: string
  核准结果: string
}

/** 放款待办：带实时拨款资格与材料包快照。 */
export type DisburseTodo = EntryRow & {
  关联合同: string
  放款金额: number
  收款账户: string
  附件编号: string
  附件版次: string
  材料包编号: string
  签字号: string
  拨款资格: string
  付款回执号: string
  当前核准附件编号: string
  当前核准版次: string
  当前核准结果: string
  材料包登记版次: string
  实时拨款资格: string
}

/** 付款回执：办理时采用的核准证明。 */
export type PaymentReceipt = {
  放款单ID: number
  关联合同: string
  付款回执号: string
  采用附件编号: string
  采用附件版次: string
  签字号: string
  材料包编号: string
  实际放款: string
  经办人员: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
