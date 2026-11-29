<template>
  <section class="signing-panel" data-testid="signing-panel">
    <header class="signing-head">
      <div>
        <h3>签约批次材料交付包</h3>
        <p class="signing-desc">
          按签约批次勾选合同导出材料，交付清单登记时固化并随签字号打包下载；
          刷新或重复下载不会新增任何放款指令。
        </p>
      </div>
      <button class="btn" type="button" data-testid="refresh-signing" @click="reload">刷新材料数据</button>
    </header>

    <div v-if="message" class="signing-message" :class="messageTone" data-testid="signing-message">
      {{ message }}
    </div>

    <!-- 附件版次与核准 -->
    <article class="signing-card">
      <h4>合同附件版次</h4>
      <table class="data-table">
        <thead>
          <tr>
            <th>合同编号</th>
            <th>附件类型</th>
            <th>附件编号</th>
            <th>版次</th>
            <th>核准结果</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="att in attachments" :key="att.id" :data-testid="`att-row-${att.id}`">
            <td>{{ att.合同编号 }}</td>
            <td>{{ att.附件类型 }}</td>
            <td>{{ att.附件编号 }}</td>
            <td>{{ att.版次 }}</td>
            <td>{{ att.核准结果 }}</td>
            <td>
              <span class="tone" :class="attStatusTone(att.status)">{{ att.status }}</span>
            </td>
            <td class="row-actions">
              <button
                v-if="att.status === '待核准'"
                class="link"
                type="button"
                :data-testid="`approve-att-${att.id}`"
                @click="onApprove(att.id)"
              >
                核准附件
              </button>
              <button
                v-if="att.是否最新 && att.附件类型 === '收款账户说明'"
                class="link"
                type="button"
                :data-testid="`replace-att-${att.id}`"
                @click="openReplace(att)"
              >
                更换附件
              </button>
              <span v-else-if="att.status === '已失效'" class="muted-text">旧版留痕</span>
            </td>
          </tr>
        </tbody>
      </table>
    </article>

    <!-- 登记签约批次 -->
    <article class="signing-card">
      <h4>按签约批次导出材料</h4>
      <div class="batch-pick">
        <label
          v-for="option in contractOptions"
          :key="option.contractNo"
          class="batch-option"
          :class="{ disabled: !option.eligible }"
        >
          <input
            type="checkbox"
            :value="option.contractNo"
            :disabled="!option.eligible"
            v-model="selectedContracts"
            :data-testid="`pick-contract-${option.contractNo}`"
          />
          <span>{{ option.contractNo }}</span>
          <small class="muted-text">{{ option.reason }}</small>
        </label>
      </div>
      <div class="panel-actions">
        <button
          class="btn primary"
          type="button"
          data-testid="register-batch"
          :disabled="busy"
          @click="onRegisterBatch"
        >
          登记批次并生成材料包
        </button>
        <span class="muted-text">已勾选 {{ selectedContracts.length }} 份合同</span>
      </div>
    </article>

    <!-- 材料包与下载核对 -->
    <article class="signing-card">
      <h4>材料包下载核对</h4>
      <table class="data-table">
        <thead>
          <tr>
            <th>材料包编号</th>
            <th>签约批次</th>
            <th>签字号</th>
            <th>交付清单（合同/附件/版次）</th>
            <th>下载/失败</th>
            <th>最近下载</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="pkg in packages" :key="pkg.id" :data-testid="`pkg-row-${pkg.id}`">
            <td>{{ pkg.材料包编号 }}</td>
            <td>{{ pkg.批次编号 }}</td>
            <td>{{ pkg.签字号 }}</td>
            <td>
              <ul class="manifest-list">
                <li v-for="item in pkg.交付清单" :key="`${item.合同编号}-${item.附件编号}`">
                  {{ item.合同编号 }} · {{ item.附件类型 }} ·
                  <strong>{{ item.附件编号 }}（{{ item.版次 }}）</strong>
                  <span
                    v-if="isManifestStale(item)"
                    class="tone hold"
                    :data-testid="`stale-${pkg.id}-${item.合同编号}`"
                  >
                    已过期
                  </span>
                </li>
              </ul>
            </td>
            <td>{{ pkg.下载次数 }} / {{ pkg.失败次数 }}</td>
            <td>{{ pkg.最近下载 }}</td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :data-testid="`download-pkg-${pkg.id}`"
                @click="onDownload(pkg.id, false)"
              >
                下载核对
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`fail-pkg-${pkg.id}`"
                @click="onDownload(pkg.id, true)"
              >
                模拟失败重试
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="muted-text hint-text">
        下载失败只累加失败次数，不改变交付清单与拨款资格；可直接重试同一材料包。
      </p>
    </article>

    <!-- 更换附件弹窗 -->
    <div v-if="replaceTarget" class="modal-backdrop" data-testid="replace-modal">
      <form class="modal" @submit.prevent="submitReplace">
        <h3>更换收款附件</h3>
        <p class="muted-text">
          {{ replaceTarget.合同编号 }} · 当前 {{ replaceTarget.版次 }}（{{ replaceTarget.附件编号 }}）
        </p>
        <label class="create-field">
          <span>新附件名称</span>
          <input v-model="replaceName" data-testid="replace-name" required />
        </label>
        <p class="muted-text hint-text">
          更换后生成待核准新版次，旧版在重新核准前保持有效；重新核准后旧材料包失效，
          新核准附件将随新签字号材料包送达。
        </p>
        <div class="panel-actions">
          <button class="btn" type="button" @click="replaceTarget = null">取消</button>
          <button class="btn primary" type="submit" data-testid="submit-replace" :disabled="busy">
            确认更换
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  approveAttachment,
  downloadSignPackage,
  listAttachments,
  listSignPackages,
  registerSignBatch,
  replaceAttachment,
} from '@/api/backend-service'
import type { ContractAttachment, SignPackage } from '@/data/types'
import { canJoinSignBatch } from '@/domain/contract'

const props = defineProps<{ contracts: { id: number; status: string; 合同编号: string }[] }>()

const attachments = ref<ContractAttachment[]>([])
const packages = ref<SignPackage[]>([])
const selectedContracts = ref<string[]>([])
const replaceTarget = ref<ContractAttachment | null>(null)
const replaceName = ref('')
const busy = ref(false)
const message = ref('')
const messageTone = ref('ok')

const contractOptions = computed(() =>
  props.contracts.map((contract) => {
    const contractAttachments = attachments.value.filter(
      (att) => att.合同编号 === contract.合同编号,
    )
    const eligible = canJoinSignBatch({ status: contract.status, attachments: contractAttachments })
    return {
      contractNo: contract.合同编号,
      eligible,
      reason: eligible ? '已生效且附件已核准' : '合同未生效或缺少已核准附件',
    }
  }),
)

function isManifestStale(item: SignPackage['交付清单'][number]): boolean {
  const current = attachments.value.find(
    (att) =>
      att.合同编号 === item.合同编号 &&
      att.附件类型 === item.附件类型 &&
      att.status === '已核准' &&
      att.是否最新,
  )
  // 包内固化版次与当前核准版次不一致即为过期，旧材料包不能替代更换后的核准。
  return current?.版次 !== item.版次
}

function attStatusTone(status: string): 'ok' | 'hold' | 'done' {
  if (status === '已核准') return 'ok'
  if (status === '待核准') return 'hold'
  return 'done'
}

function notify(text: string, tone: 'ok' | 'hold' = 'ok') {
  message.value = text
  messageTone.value = tone
}

async function reload() {
  try {
    const [attList, pkgList] = await Promise.all([listAttachments(), listSignPackages()])
    attachments.value = attList
    packages.value = pkgList
  } catch (error) {
    notify(error instanceof Error ? error.message : '签约材料读取失败', 'hold')
  }
}

function openReplace(att: ContractAttachment) {
  replaceTarget.value = att
  replaceName.value = `收款账户说明_${att.合同编号}_新版.pdf`
}

async function submitReplace() {
  if (!replaceTarget.value) return
  busy.value = true
  try {
    const result = await replaceAttachment({
      contract_no: replaceTarget.value.合同编号,
      attach_type: replaceTarget.value.附件类型,
      attachment_name: replaceName.value,
    })
    if (!result.ok) throw new Error(result.message)
    notify(result.message, 'hold')
    replaceTarget.value = null
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '附件更换失败', 'hold')
  } finally {
    busy.value = false
  }
}

async function onApprove(attachmentId: number) {
  busy.value = true
  try {
    const result = await approveAttachment(attachmentId)
    if (!result.ok) throw new Error(result.message)
    notify(result.message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '附件核准失败', 'hold')
  } finally {
    busy.value = false
  }
}

async function onRegisterBatch() {
  if (!selectedContracts.value.length) {
    notify('请先勾选至少一份合同', 'hold')
    return
  }
  busy.value = true
  try {
    const result = await registerSignBatch(selectedContracts.value)
    if (!result.ok) throw new Error(result.message)
    notify(result.message)
    selectedContracts.value = []
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '批次登记失败', 'hold')
  } finally {
    busy.value = false
  }
}

async function onDownload(packageId: number, fail: boolean) {
  try {
    await downloadSignPackage(packageId, { fail })
    notify(fail ? '模拟失败请求已记录，拨款资格未改变' : '材料包已打包下载')
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '下载失败', 'hold')
    await reload()
  }
}

onMounted(reload)
</script>
