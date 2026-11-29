/**
 * 放款管理模块的纯前端业务规则。
 * 拨款资格判定与后端 SigningService._eligibility 保持同一套口径，
 * 页面只负责展示与触发，最终以后端付款请求校验为准。
 */
import type { DisburseTodo } from '@/data/types'

/** 已办理成功的放款，凭据已固化，只能查看回执不能再次拨款。 */
export function isDisbursed(todo: DisburseTodo): boolean {
  return todo.status === '已放款'
}

/** 当前实时资格是否允许发起付款请求。 */
export function canRequestPayment(todo: DisburseTodo): boolean {
  return !isDisbursed(todo) && todo.实时拨款资格 === '可拨款'
}

/**
 * 付款请求必须携带实际合同号与当前核准附件版次；
 * 版次不是当前核准版时，后端会拒绝，前端提前给出提示。
 */
export function validatePaymentRequest(
  todo: DisburseTodo,
  form: { contractNo: string; attachmentVersion: string },
): string | null {
  if (isDisbursed(todo)) return '该放款已办理成功，不能重复发起付款请求'
  if (form.contractNo.trim() !== todo.关联合同) {
    return '合同号与放款单关联合同不一致'
  }
  if (!form.attachmentVersion.trim()) return '请填写发起付款使用的附件版次'
  if (form.attachmentVersion.trim() !== todo.当前核准版次) {
    return `附件版次须为当前核准版次 ${todo.当前核准版次}，旧材料包不能替代更换后的核准`
  }
  if (todo.材料包登记版次 !== todo.当前核准版次) {
    return '材料包登记版次已过期，请先领取新签字号材料包'
  }
  return null
}

/** 资格对应的展示样式标记，供页面渲染徽标。 */
export function eligibilityTone(eligibility: string): 'ok' | 'hold' | 'done' {
  if (eligibility.startsWith('已拨款')) return 'done'
  if (eligibility === '可拨款') return 'ok'
  return 'hold'
}

/** 已拨款回执是否仍保留办理时的附件凭据（用于历史业务查看入口）。 */
export function hasFrozenReceipt(todo: DisburseTodo): boolean {
  return isDisbursed(todo) && Boolean(todo.付款回执号 && todo.付款回执号 !== '—')
}
