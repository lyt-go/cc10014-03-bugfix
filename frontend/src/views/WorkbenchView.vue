<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
        >
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="isReviewModule"
              class="link"
              type="button"
              :data-testid="`review-detail-${row.id}`"
              @click="openReview(row)"
            >
              评审轮次
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <section v-if="isReviewModule && selectedId" class="review-panel" data-testid="review-panel">
      <header class="review-head">
        <h3>{{ reviewTitle }}</h3>
        <button class="btn ghost" type="button" @click="selectedId = null">收起</button>
      </header>

      <template v-if="planReview">
        <p class="review-summary" data-testid="approval-summary">
          <strong>审批结论：</strong>{{ planReview.approval.结论说明 }}
          <span v-if="planReview.approval.审批待办">；{{ planReview.approval.审批待办 }}</span>
        </p>
        <p class="review-meta">
          当前评审轮次：第 {{ planReview.approval.当前评审轮次 }} 轮 ·
          采用轮次：第 {{ planReview.approval.采用轮次 }} 轮 ·
          汇总回执：{{ planReview.approval.汇总回执 || '—' }}
        </p>

        <h4>汇总回执</h4>
        <p v-if="!planReview.receipts.length" class="empty-state">本轮尚未汇总</p>
        <table v-else class="data-table" data-testid="receipt-table">
          <thead>
            <tr><th>回执编号</th><th>轮次</th><th>结论</th><th>意见数</th><th>专家</th><th>发布时间</th></tr>
          </thead>
          <tbody>
            <tr v-for="receipt in planReview.receipts" :key="receipt.回执编号">
              <td>{{ receipt.回执编号 }}</td>
              <td>第 {{ receipt.评审轮次 }} 轮</td>
              <td>{{ receipt.汇总结论 }}</td>
              <td>{{ receipt.意见数 }}</td>
              <td>{{ receipt.专家意见.map((x) => x.专家姓名).join('、') }}</td>
              <td>{{ receipt.发布时间 }}</td>
            </tr>
          </tbody>
        </table>

        <h4>各轮评审意见</h4>
        <table class="data-table" data-testid="round-table">
          <thead>
            <tr><th>专家</th><th>专业领域</th><th>轮次</th><th>状态</th><th>评审结论</th></tr>
          </thead>
          <tbody>
            <tr v-for="opinion in planReview.opinions" :key="String(opinion.id)">
              <td>{{ opinion.专家姓名 }}</td>
              <td>{{ opinion.专业领域 }}</td>
              <td>第 {{ opinion.评审轮次 }} 轮</td>
              <td>{{ opinion.status }}</td>
              <td>{{ opinion.评审结论 || '—' }}</td>
            </tr>
          </tbody>
        </table>

        <h4>监理撤回</h4>
        <p v-if="!planReview.withdrawals.length" class="empty-state">暂无撤回记录</p>
        <table v-else class="data-table">
          <thead>
            <tr><th>轮次</th><th>状态</th><th>采用轮次</th><th>重复次数</th></tr>
          </thead>
          <tbody>
            <tr v-for="(item, index) in planReview.withdrawals" :key="index">
              <td>第 {{ item.评审轮次 }} 轮</td>
              <td>{{ item.status }}</td>
              <td>{{ item.采用轮次 ? `第 ${item.采用轮次} 轮` : '—' }}</td>
              <td>{{ item.重复次数 ?? 0 }}</td>
            </tr>
          </tbody>
        </table>
      </template>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  createEntry,
  downloadEntries,
  fetchPlanReview,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ReviewRoundInfo } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

const isReviewModule = computed(() => ['expert_review', 'restoration_plan'].includes(meta.key))
const selectedId = ref<number | null>(null)
const planReview = ref<ReviewRoundInfo | null>(null)
const reviewTitle = computed(() =>
  planReview.value
    ? `评审轮次 · ${planReview.value.plan.方案编号 ?? planReview.value.plan.id}`
    : '评审轮次',
)

async function openReview(row: EntryRow) {
  errorMessage.value = ''
  selectedId.value = Number(row.id)
  planReview.value = null
  try {
    const planId = meta.key === 'restoration_plan'
      ? Number(row.id)
      : Number(row.评审方案)
    if (!Number.isFinite(planId) || planId <= 0) throw new Error('该评审意见未关联修缮方案')
    planReview.value = await fetchPlanReview(planId)
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '评审轮次读取失败'
  }
}

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((r) => r.status === meta.statuses[1]).length },
  { label: meta.metrics[2], value: rows.value.filter((r) => r.status === meta.statuses[meta.statuses.length - 1]).length },
])

const statusSummary = computed(() =>
  meta.statuses.map((s) => ({ status: s, count: rows.value.filter((r) => String(r.status) === s).length })),
)

function resetFilters() { filters.value = {}; void reload() }

async function exportRows() {
  errorMessage.value = ''
  try { await downloadEntries(meta.key, filters.value) }
  catch (e) { errorMessage.value = e instanceof Error ? e.message : '导出失败' }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((f) => [f, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true; errorMessage.value = ''
  try {
    const r = await createEntry(meta.key, createValues.value)
    if (!r.ok) throw new Error(r.message)
    showCreate.value = false; await reload()
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '登记失败' }
  finally { creating.value = false }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const r = await applyAction(meta.key, Number(row.id), action)
    if (!r.ok) throw new Error(r.message)
    await reload()
    if (selectedId.value === Number(row.id)) await openReview(row)
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '操作失败' }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items; total.value = payload.total
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '业务列表读取失败' }
}

onMounted(reload)
</script>

<style scoped>
.modal-backdrop { position:fixed; inset:0; background:rgba(0,0,0,.35); display:flex; align-items:center; justify-content:center; z-index:100; }
.modal { background:#fff; border-radius:8px; padding:24px; width:480px; max-height:80vh; overflow-y:auto; }
.create-field { display:flex; flex-direction:column; gap:4px; margin-bottom:12px; }
.create-field span { font-size:13px; color:var(--text-secondary,#4a5568); }
.create-field input { padding:6px 8px; border:1px solid var(--border-color,#e2e8f0); border-radius:4px; font-size:13px; }
.review-panel { margin-top:24px; border:1px solid var(--border-color,#e2e8f0); border-radius:8px; padding:16px; }
.review-head { display:flex; align-items:center; justify-content:space-between; }
.review-summary { margin:8px 0 4px; font-size:14px; }
.review-meta { margin:0 0 12px; font-size:13px; color:var(--text-secondary,#4a5568); }
.review-panel h4 { margin:16px 0 8px; font-size:14px; }
</style>