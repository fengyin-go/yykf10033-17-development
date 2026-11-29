<template>
  <section class="signing-panel" data-testid="disburse-panel">
    <header class="signing-head">
      <div>
        <h3>放款核验与付款请求</h3>
        <p class="signing-desc">
          附件核准结果已同步为放款待办：按实际合同号与当前核准附件版次发起付款请求，
          回执可查核准时采用的证明；已办理成功的业务只展示办理时固化的凭据。
        </p>
      </div>
      <button class="btn" type="button" data-testid="refresh-disburse" @click="reload">刷新待办</button>
    </header>

    <div v-if="message" class="signing-message" :class="messageTone" data-testid="disburse-message">
      {{ message }}
    </div>

    <table class="data-table">
      <thead>
        <tr>
          <th>放款单</th>
          <th>合同编号</th>
          <th>放款金额</th>
          <th>材料包/签字号</th>
          <th>包内登记版次</th>
          <th>当前核准附件</th>
          <th>实时拨款资格</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="todo in todos" :key="todo.id" :data-testid="`todo-row-${todo.id}`">
          <td>#{{ todo.id }}</td>
          <td>{{ todo.关联合同 }}</td>
          <td>{{ todo.放款金额 }}</td>
          <td>
            <div>{{ todo.材料包编号 }}</div>
            <small class="muted-text">{{ todo.签字号 }}</small>
          </td>
          <td>{{ todo.材料包登记版次 }}</td>
          <td>
            <div>{{ todo.当前核准附件编号 }}</div>
            <small class="muted-text">{{ todo.当前核准版次 }} · {{ todo.当前核准结果 }}</small>
          </td>
          <td>
            <span class="tone" :class="eligibilityTone(todo.实时拨款资格)">
              {{ todo.实时拨款资格 }}
            </span>
          </td>
          <td class="row-actions">
            <button
              v-if="canRequestPayment(todo)"
              class="link"
              type="button"
              :data-testid="`pay-${todo.id}`"
              @click="openPay(todo)"
            >
              发起付款请求
            </button>
            <button
              v-if="hasFrozenReceipt(todo)"
              class="link"
              type="button"
              :data-testid="`receipt-${todo.id}`"
              @click="onReceipt(todo.id)"
            >
              查核准证明
            </button>
            <span v-else-if="!canRequestPayment(todo)" class="muted-text">核验中</span>
          </td>
        </tr>
      </tbody>
    </table>

    <!-- 付款请求弹窗：实际合同号 + 附件版次 -->
    <div v-if="payTarget" class="modal-backdrop" data-testid="pay-modal">
      <form class="modal" @submit.prevent="submitPay">
        <h3>发起付款请求</h3>
        <dl class="receipt-grid">
          <dt>放款单</dt>
          <dd>#{{ payTarget.id }}</dd>
          <dt>关联合同</dt>
          <dd>{{ payTarget.关联合同 }}</dd>
          <dt>当前核准版次</dt>
          <dd>{{ payTarget.当前核准版次 }}（{{ payTarget.当前核准附件编号 }}）</dd>
          <dt>材料包签字号</dt>
          <dd>{{ payTarget.签字号 }}</dd>
        </dl>
        <label class="create-field">
          <span>实际合同号</span>
          <input v-model="payForm.contractNo" data-testid="pay-contract-no" required />
        </label>
        <label class="create-field">
          <span>附件版次</span>
          <input v-model="payForm.attachmentVersion" data-testid="pay-version" required />
        </label>
        <p class="muted-text hint-text">
          放款使用的附件必须是对应合同已经核准的版本；旧材料包不能替代更换后的核准。
        </p>
        <div class="panel-actions">
          <button class="btn" type="button" @click="payTarget = null">取消</button>
          <button class="btn primary" type="submit" data-testid="submit-pay" :disabled="busy">
            确认付款请求
          </button>
        </div>
      </form>
    </div>

    <!-- 回执弹窗：办理时采用的证明 -->
    <div v-if="receipt" class="modal-backdrop" data-testid="receipt-modal">
      <div class="modal">
        <h3>付款回执与核准证明</h3>
        <dl class="receipt-grid">
          <dt>付款回执号</dt>
          <dd>{{ receipt.付款回执号 }}</dd>
          <dt>合同编号</dt>
          <dd>{{ receipt.关联合同 }}</dd>
          <dt>采用附件编号</dt>
          <dd data-testid="receipt-attachment-no">{{ receipt.采用附件编号 }}</dd>
          <dt>采用附件版次</dt>
          <dd>{{ receipt.采用附件版次 }}</dd>
          <dt>签字号</dt>
          <dd>{{ receipt.签字号 }}</dd>
          <dt>材料包编号</dt>
          <dd>{{ receipt.材料包编号 }}</dd>
          <dt>实际放款</dt>
          <dd>{{ receipt.实际放款 }}</dd>
          <dt>经办人员</dt>
          <dd>{{ receipt.经办人员 }}</dd>
        </dl>
        <div class="panel-actions">
          <button class="btn primary" type="button" @click="receipt = null">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  createPaymentRequest,
  fetchPaymentReceipt,
  listDisburseTodos,
} from '@/api/backend-service'
import type { DisburseTodo, PaymentReceipt } from '@/data/types'
import {
  canRequestPayment,
  eligibilityTone,
  hasFrozenReceipt,
  validatePaymentRequest,
} from '@/domain/disburse'

const todos = ref<DisburseTodo[]>([])
const payTarget = ref<DisburseTodo | null>(null)
const payForm = ref({ contractNo: '', attachmentVersion: '' })
const receipt = ref<PaymentReceipt | null>(null)
const busy = ref(false)
const message = ref('')
const messageTone = ref('ok')

function notify(text: string, tone: 'ok' | 'hold' = 'ok') {
  message.value = text
  messageTone.value = tone
}

async function reload() {
  try {
    todos.value = await listDisburseTodos()
  } catch (error) {
    notify(error instanceof Error ? error.message : '放款待办读取失败', 'hold')
  }
}

function openPay(todo: DisburseTodo) {
  payTarget.value = todo
  payForm.value = {
    contractNo: todo.关联合同,
    attachmentVersion: todo.当前核准版次,
  }
}

async function submitPay() {
  if (!payTarget.value) return
  const validationError = validatePaymentRequest(payTarget.value, payForm.value)
  if (validationError) {
    notify(validationError, 'hold')
    return
  }
  busy.value = true
  try {
    const result = await createPaymentRequest({
      disburseId: payTarget.value.id,
      contract_no: payForm.value.contractNo.trim(),
      attachment_version: payForm.value.attachmentVersion.trim(),
    })
    if (!result.ok) throw new Error(result.message)
    notify(result.message)
    payTarget.value = null
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '付款请求失败', 'hold')
  } finally {
    busy.value = false
  }
}

async function onReceipt(disburseId: number) {
  try {
    receipt.value = await fetchPaymentReceipt(disburseId)
  } catch (error) {
    notify(error instanceof Error ? error.message : '回执读取失败', 'hold')
  }
}

onMounted(reload)
</script>
