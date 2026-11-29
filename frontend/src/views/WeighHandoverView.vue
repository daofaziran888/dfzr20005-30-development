<template>
  <section class="page" data-testid="weigh-handover-page">
    <header class="page-head">
      <div>
        <h2>野外离线称重交班</h2>
        <p class="page-desc">
          导入采蜜队长的离线称重单，逐桶核对桶号、采收日期和重量，把净重确定的可领桶清单交给过滤工段。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="refresh-weigh" @click="reloadAll">刷新</button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p v-if="errorMessage" class="error-text" data-testid="weigh-error">{{ errorMessage }}</p>
    <p v-if="successMessage" class="success-text" data-testid="weigh-success">{{ successMessage }}</p>

    <!-- ================= 交班文件导入 / 续传 ================= -->
    <section class="weigh-block">
      <h3>导入队长交班文件</h3>
      <form class="weigh-form" @submit.prevent="submitImport">
        <label class="create-field">
          <span>交班单号</span>
          <input v-model="form.交班单号" data-testid="handover-number" required />
        </label>
        <label class="create-field">
          <span>队长</span>
          <input v-model="form.队长" data-testid="handover-captain" />
        </label>
        <label class="create-field">
          <span>交班日期</span>
          <input v-model="form.交班日期" type="date" data-testid="handover-date" required />
        </label>
        <label class="create-field">
          <span>文件名</span>
          <input v-model="form.文件名" data-testid="handover-file" />
        </label>
        <label class="create-field">
          <span>上传状态</span>
          <select v-model="form.上传状态" data-testid="handover-upload-state">
            <option value="已传完">已传完</option>
            <option value="上传中断">上传中断（待续传补录）</option>
          </select>
        </label>
        <label class="create-field weigh-lines">
          <span>
            逐桶明细（每行：桶号,采收日期,毛重,皮重,净重,称重来源；后三项可留空）
          </span>
          <textarea
            v-model="form.明细文本"
            rows="4"
            data-testid="handover-lines"
            placeholder="07,2026-11-20,26,,,队长手抄单&#10;08,2026-11-20,17,2,15,电子秤"
          />
        </label>
        <div class="page-actions">
          <button class="btn primary" type="submit" data-testid="import-handover" :disabled="busy">
            {{ busy ? '提交中…' : '导入交班单' }}
          </button>
          <button class="btn ghost" type="button" data-testid="resume-handover" :disabled="busy" @click="submitResume">
            按同一单号续传/重投
          </button>
        </div>
      </form>
      <p class="hint-text">
        同一单号再次提交视为补录缺件或重投：不会重复登记桶，也不会重复开立领用。上传中断时请选择“上传中断”。
      </p>
    </section>

    <!-- ================= 队长交班单 ================= -->
    <section class="weigh-block">
      <h3>队长交班单</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>交班单号</th><th>队长</th><th>交班日期</th><th>文件名</th>
            <th>上传状态</th><th>桶数</th><th>完整/缺件</th><th>状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in handovers" :key="String(row.id)" :data-testid="`handover-row-${row.交班单号}`">
            <td>{{ row.交班单号 }}</td>
            <td>{{ row.队长 || '—' }}</td>
            <td>{{ row.交班日期 }}</td>
            <td>{{ row.文件名 || '—' }}</td>
            <td>{{ row.上传状态 }}</td>
            <td>{{ row.收到明细数 }}</td>
            <td>{{ row.完整明细数 }} / {{ row.缺件明细数 }}</td>
            <td>{{ row.status }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`handover-detail-${row.交班单号}`" @click="loadDetail(row)">
                明细
              </button>
            </td>
          </tr>
          <tr v-if="!handovers.length">
            <td colspan="9" class="empty-state">暂无交班单，先导入队长交班文件</td>
          </tr>
        </tbody>
      </table>
      <div v-if="detailLines.length" class="detail-box" data-testid="handover-detail">
        <h4>交班明细（原始凭据原样可查）</h4>
        <table class="data-table">
          <thead>
            <tr><th>桶号</th><th>采收日期</th><th>毛重</th><th>皮重</th><th>净重</th><th>来源</th><th>行状态</th><th>说明</th></tr>
          </thead>
          <tbody>
            <tr v-for="line in detailLines" :key="String(line.id)">
              <td>{{ line.桶号 }}</td><td>{{ line.采收日期 }}</td>
              <td>{{ show(line.毛重) }}</td><td>{{ show(line.皮重) }}</td><td>{{ show(line.净重) }}</td>
              <td>{{ line.称重来源 || '—' }}</td>
              <td>{{ line.行状态 }}</td>
              <td>{{ line.缺件说明 || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ================= 可领桶清单 ================= -->
    <section class="weigh-block">
      <h3>可领桶清单（交过滤工段）</h3>
      <table class="data-table">
        <thead>
          <tr><th>清单编号</th><th>桶号</th><th>采收日期</th><th>净重(kg)</th><th>称重凭据</th><th>来源交班单</th><th>状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in eligible" :key="String(row.id)" :data-testid="`eligible-${row.桶号}`">
            <td>{{ row.清单编号 }}</td><td>{{ row.桶号 }}</td><td>{{ row.采收日期 }}</td>
            <td>{{ show(row.净重) }}</td><td>#{{ row.称重凭据ID }}</td>
            <td>{{ row.来源交班单号 || '—' }}</td><td>{{ row.状态 }}</td>
          </tr>
          <tr v-if="!eligible.length">
            <td colspan="7" class="empty-state">当前没有可领桶：净重未确定的桶不会发出</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- ================= 称重凭据 ================= -->
    <section class="weigh-block">
      <h3>桶级称重凭据（含历史版本）</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>凭据</th><th>桶号</th><th>采收日期</th><th>毛重</th><th>皮重</th><th>净重</th>
            <th>来源</th><th>来源交班单</th><th>版本</th><th>当前有效</th><th>使用状态</th><th>领用净重</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in records" :key="String(row.id)" :data-testid="`record-${row.桶号}-${row.id}`">
            <td>#{{ row.id }}</td><td>{{ row.桶号 }}</td><td>{{ row.采收日期 }}</td>
            <td>{{ show(row.毛重) }}</td><td>{{ show(row.皮重) }}</td><td>{{ show(row.净重) }}</td>
            <td>{{ row.称重来源 || '—' }}</td><td>{{ row.来源交班单号 }}</td>
            <td>V{{ row.版本 }}</td><td>{{ row.当前有效 }}</td><td>{{ row.使用状态 }}</td>
            <td>{{ show(row.领用净重) }}</td>
          </tr>
          <tr v-if="!records.length">
            <td colspan="12" class="empty-state">尚未形成有效净重</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- ================= 冲突单与补证 ================= -->
    <section class="weigh-block">
      <h3>称重冲突单</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>冲突单号</th><th>桶号</th><th>采收日期</th><th>原单</th><th>新单</th>
            <th>原毛/皮/净</th><th>新毛/皮/净</th><th>差异</th><th>处理状态</th><th>补证</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in conflicts" :key="String(row.id)" :data-testid="`conflict-${row.桶号}`">
            <td>{{ row.冲突单号 }}</td><td>{{ row.桶号 }}</td><td>{{ row.采收日期 }}</td>
            <td>{{ row.原来源交班单 }}</td><td>{{ row.新来源交班单 }}</td>
            <td>{{ show(row.原毛重) }}/{{ show(row.原皮重) }}/{{ show(row.原净重) }}</td>
            <td>{{ show(row.新毛重) }}/{{ show(row.新皮重) }}/{{ show(row.新净重) }}</td>
            <td>{{ row.差异说明 }}</td>
            <td>{{ row.处理状态 }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`evidence-${row.桶号}`" @click="startEvidence(row)">
                补证
              </button>
            </td>
          </tr>
          <tr v-if="!conflicts.length">
            <td colspan="10" class="empty-state">暂无称重冲突</td>
          </tr>
        </tbody>
      </table>
      <form v-if="evidenceFor" class="weigh-form" @submit.prevent="submitEvidence">
        <p class="hint-text">为冲突单 {{ evidenceFor.冲突单号 }}（桶 {{ evidenceFor.桶号 }}）补交材料，争议未结前可继续补证。</p>
        <label class="create-field">
          <span>材料说明</span>
          <input v-model="evidence.材料说明" data-testid="evidence-note" required />
        </label>
        <label class="create-field">
          <span>提交人</span>
          <input v-model="evidence.提交人" data-testid="evidence-author" />
        </label>
        <label class="create-field">
          <span>依据文件</span>
          <input v-model="evidence.依据文件" data-testid="evidence-file" />
        </label>
        <label class="create-field">
          <span>主张净重(kg)</span>
          <input v-model="evidence.主张净重" data-testid="evidence-weight" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="evidenceFor = null">取消</button>
          <button class="btn primary" type="submit" data-testid="submit-evidence">提交补证</button>
        </div>
      </form>
    </section>

    <!-- ================= 过滤当班领料 ================= -->
    <section class="weigh-block">
      <h3>过滤工段当班领料</h3>
      <form class="weigh-form" @submit.prevent="submitRequisition">
        <label class="create-field">
          <span>领料单号</span>
          <input v-model="requisitionForm.领料单号" data-testid="requisition-number" required />
        </label>
        <label class="create-field">
          <span>领料日期</span>
          <input v-model="requisitionForm.领料日期" type="date" data-testid="requisition-date" required />
        </label>
        <label class="create-field">
          <span>班次</span>
          <input v-model="requisitionForm.班次" data-testid="requisition-shift" />
        </label>
        <label class="create-field">
          <span>负责人</span>
          <input v-model="requisitionForm.负责人" data-testid="requisition-owner" />
        </label>
        <div class="page-actions">
          <button class="btn primary" type="submit" data-testid="create-requisition" :disabled="busy">
            按可领桶清单开立领料单
          </button>
        </div>
      </form>

      <table class="data-table">
        <thead>
          <tr>
            <th>领料单号</th><th>班次</th><th>领料日期</th><th>明细数</th>
            <th>应领总净重</th><th>实际领用</th><th>核销总净重</th><th>关联可领清单</th><th>状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in requisitions" :key="String(row.id)" :data-testid="`requisition-row-${row.领料单号}`">
            <td>{{ row.领料单号 }}</td><td>{{ row.班次 }}</td><td>{{ row.领料日期 }}</td>
            <td>{{ row.明细数 }}</td><td>{{ show(row.应领总净重) }}</td>
            <td>{{ show(row.实际领用总净重) }}</td><td>{{ show(row.核销总净重) }}</td>
            <td>{{ row.关联可领桶清单 || '—' }}</td><td>{{ row.status }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`pick-${row.领料单号}`" @click="actOnRequisition(row, '领料')">
                领料
              </button>
              <button class="link" type="button" :data-testid="`writeoff-${row.领料单号}`" @click="startWriteOff(row)">
                核销
              </button>
              <button class="link" type="button" :data-testid="`detail-${row.领料单号}`" @click="loadRequisition(row)">
                明细
              </button>
            </td>
          </tr>
          <tr v-if="!requisitions.length">
            <td colspan="10" class="empty-state">还没有当班领料单</td>
          </tr>
        </tbody>
      </table>

      <div v-if="requisitionDetail" class="detail-box" data-testid="requisition-detail">
        <h4>领料单 {{ requisitionDetail.领料单号 }} 明细</h4>
        <table class="data-table">
          <thead>
            <tr><th>桶号</th><th>采收日期</th><th>称重凭据</th><th>应领净重</th><th>实际领用</th><th>核销净重</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in requisitionDetail.明细" :key="String(item.id)" :data-testid="`requisition-item-${item.桶号}`">
              <td>{{ item.桶号 }}</td><td>{{ item.采收日期 }}</td><td>#{{ item.称重凭据ID }}</td>
              <td>{{ show(item.应领净重) }}</td><td>{{ show(item.实际领用净重) }}</td>
              <td>{{ show(item.核销净重) }}</td><td>{{ item.状态 }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <form v-if="writeOffFor" class="weigh-form" @submit.prevent="submitWriteOff">
        <p class="hint-text">按过滤实际办成的重量核销；未填写的桶按领用净重核销。</p>
        <label v-for="item in writeOffFor.明细" :key="String(item.id)" class="create-field">
          <span>桶 {{ item.桶号 }} 实际核销净重(kg)</span>
          <input v-model="writeOffValues[String(item.桶号)]" :data-testid="`writeoff-weight-${item.桶号}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="writeOffFor = null">取消</button>
          <button class="btn primary" type="submit" data-testid="submit-writeoff">提交核销</button>
        </div>
      </form>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  addEvidence,
  createRequisition,
  getRequisition,
  importHandover,
  listConflicts,
  listEligibleBuckets,
  listHandovers,
  listRequisitions,
  listWeightLines,
  listWeightRecords,
  requisitionAction,
  resumeHandover,
  type WeighLineInput,
} from '@/api/weigh'
import type { EntryRow } from '@/data/types'

const handovers = ref<EntryRow[]>([])
const detailLines = ref<EntryRow[]>([])
const eligible = ref<EntryRow[]>([])
const records = ref<EntryRow[]>([])
const conflicts = ref<EntryRow[]>([])
const requisitions = ref<EntryRow[]>([])
const requisitionDetail = ref<(EntryRow & { 明细: EntryRow[] }) | null>(null)
const busy = ref(false)
const errorMessage = ref('')
const successMessage = ref('')

const form = reactive({
  交班单号: '',
  队长: '刘队长',
  交班日期: '',
  文件名: '',
  上传状态: '已传完',
  明细文本: '',
})
const evidenceFor = ref<EntryRow | null>(null)
const evidence = reactive({ 材料说明: '', 提交人: '', 依据文件: '', 主张净重: '' })
const requisitionForm = reactive({
  领料单号: '',
  领料日期: '',
  班次: '当班',
  负责人: '过滤班-王工',
})
const writeOffFor = ref<(EntryRow & { 明细: EntryRow[] }) | null>(null)
const writeOffValues = ref<Record<string, string>>({})

const stats = computed(() => [
  { label: '可领桶', value: eligible.value.length },
  { label: '有效净重凭据', value: records.value.filter((row) => row.当前有效 === '是').length },
  { label: '待补证冲突', value: conflicts.value.filter((row) => row.处理状态 === '待补证' || row.处理状态 === '已补证').length },
  { label: '当班领料单', value: requisitions.value.length },
])

function show(value: unknown) {
  if (value === null || value === undefined || value === '') return '—'
  return String(value)
}

function parseLines(text: string): WeighLineInput[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [bucket, date, gross, tare, net, source, note] = line.split(',').map((part) => part.trim())
      return {
        桶号: bucket,
        采收日期: date,
        毛重: gross,
        皮重: tare,
        净重: net,
        称重来源: source,
        备注: note,
      }
    })
}

function payloadFromForm() {
  return {
    交班单号: form.交班单号,
    队长: form.队长,
    交班日期: form.交班日期,
    文件名: form.文件名,
    上传状态: form.上传状态,
    明细: parseLines(form.明细文本),
  }
}

function report(result: { ok: boolean; message: string }) {
  if (result.ok) {
    successMessage.value = result.message
    errorMessage.value = ''
  } else {
    errorMessage.value = result.message
    successMessage.value = ''
  }
}

async function submitImport() {
  busy.value = true
  try {
    report(await importHandover(payloadFromForm()))
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交班文件导入失败'
  } finally {
    busy.value = false
  }
}

async function submitResume() {
  const target = handovers.value.find((row) => row.交班单号 === form.交班单号)
  if (!target) {
    errorMessage.value = `没有找到交班单 ${form.交班单号}，请先导入`
    return
  }
  busy.value = true
  try {
    report(await resumeHandover(Number(target.id), {
      文件名: form.文件名,
      明细: parseLines(form.明细文本),
    }))
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交班文件续传失败'
  } finally {
    busy.value = false
  }
}

async function loadDetail(row: EntryRow) {
  try {
    const payload = await listWeightLines()
    detailLines.value = payload.items.filter(
      (line) => String(line.交班单ID) === String(row.id),
    )
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交班明细读取失败'
  }
}

function startEvidence(row: EntryRow) {
  evidenceFor.value = row
  evidence.材料说明 = ''
  evidence.提交人 = ''
  evidence.依据文件 = ''
  evidence.主张净重 = ''
}

async function submitEvidence() {
  if (!evidenceFor.value) return
  busy.value = true
  try {
    report(await addEvidence(Number(evidenceFor.value.id), { ...evidence }))
    evidenceFor.value = null
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补证材料提交失败'
  } finally {
    busy.value = false
  }
}

async function submitRequisition() {
  busy.value = true
  try {
    report(await createRequisition({
      领料单号: requisitionForm.领料单号,
      领料日期: requisitionForm.领料日期,
      班次: requisitionForm.班次,
      负责人: requisitionForm.负责人,
      可领桶: eligible.value.map((row) => ({ 桶号: String(row.桶号), 采收日期: String(row.采收日期) })),
    }))
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '当班领料单开立失败'
  } finally {
    busy.value = false
  }
}

async function actOnRequisition(row: EntryRow, action: string) {
  busy.value = true
  try {
    report(await requisitionAction(Number(row.id), action))
    await reloadAll()
    if (requisitionDetail.value) await loadRequisition(row)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领料单操作失败'
  } finally {
    busy.value = false
  }
}

async function loadRequisition(row: EntryRow) {
  try {
    requisitionDetail.value = await getRequisition(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领料单读取失败'
  }
}

async function startWriteOff(row: EntryRow) {
  try {
    writeOffFor.value = await getRequisition(Number(row.id))
    writeOffValues.value = {}
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领料单读取失败'
  }
}

async function submitWriteOff() {
  if (!writeOffFor.value) return
  busy.value = true
  try {
    const actual = writeOffFor.value.明细
      .filter((item) => item.状态 !== '已撤回')
      .map((item) => ({
        桶号: String(item.桶号),
        核销净重: writeOffValues.value[String(item.桶号)] || '',
      }))
    report(await requisitionAction(Number(writeOffFor.value.id), '核销', { 实际领用: actual }))
    writeOffFor.value = null
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '核销失败'
  } finally {
    busy.value = false
  }
}

async function reloadAll() {
  try {
    const [handoverPage, recordPage, conflictPage, requisitionPage] = await Promise.all([
      listHandovers(),
      listWeightRecords(),
      listConflicts(),
      listRequisitions(),
    ])
    handovers.value = handoverPage.items
    records.value = recordPage.items
    conflicts.value = conflictPage.items
    requisitions.value = requisitionPage.items
    eligible.value = await listEligibleBuckets()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务数据读取失败'
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.weigh-block { margin: 18px 0; }
.weigh-block h3 { font-size: 15px; margin: 0 0 10px; }
.weigh-form { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-start; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 14px; margin-bottom: 12px; }
.weigh-form .create-field { width: 180px; }
.weigh-form .weigh-lines { width: 100%; }
.weigh-form textarea { width: 100%; border: 1px solid var(--border); border-radius: 6px; padding: 8px; font-family: monospace; }
.weigh-form .page-actions { width: 100%; }
.hint-text { width: 100%; color: var(--muted); font-size: 12px; margin: 0; }
.detail-box { background: #fafbfc; border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-top: 12px; }
.detail-box h4 { margin: 0 0 8px; font-size: 14px; }
.success-text { color: #067647; }
</style>
