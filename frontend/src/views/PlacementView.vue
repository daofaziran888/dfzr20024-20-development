<template>
  <section class="page placement-page" data-testid="placement-page">
    <header class="page-head">
      <div>
        <h2>入柜安排</h2>
        <p class="page-desc">
          选定库房位置与一批已确认古籍，批量安排入柜并生成逐册位置的入柜签收清单；
          按实物逐条签收后才写入古籍登记的现行位置。
        </p>
      </div>
      <div class="page-actions">
        <label class="operator-field">
          <span>当前管理员</span>
          <input v-model="operator" data-testid="operator" placeholder="填写经办人" />
        </label>
        <button class="btn primary" data-testid="open-arrange" type="button" @click="openArrange">
          新增入柜安排
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert" data-testid="placement-error">{{ errorMessage }}</p>
    <p v-if="noticeMessage" class="notice-text" role="status" data-testid="placement-notice">{{ noticeMessage }}</p>

    <div class="stat-row">
      <article v-for="card in summaryCards" :key="card.label" class="stat-card">
        <span class="stat-label">{{ card.label }}</span>
        <strong class="stat-value">{{ card.value }}</strong>
      </article>
    </div>

    <h3 class="section-title">库房位置余量</h3>
    <div class="table-scroll"><table class="data-table" data-testid="location-table">
      <thead>
        <tr>
          <th>位置</th><th>容量</th><th>已签收</th><th>可用余量</th>
          <th>待入柜</th><th>已领取未签收</th><th>调整容量</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="location in locations" :key="location.id" :data-testid="`location-${location.id}`">
          <td>{{ location.位置 }}</td>
          <td>{{ location.容量 }}</td>
          <td>{{ location.已签收册数 }}</td>
          <td :data-testid="`location-${location.id}-remaining`">{{ location.可用余量 }}</td>
          <td>{{ location.待入柜册数 }}</td>
          <td>{{ location.已领取未签收 }}</td>
          <td>
            <input
              v-model="capacityDraft[location.id]"
              class="inline-input"
              :data-testid="`capacity-${location.id}`"
              type="number"
              min="0"
            />
            <button class="link" type="button" :data-testid="`apply-capacity-${location.id}`" @click="applyCapacity(location)">
              提交余量调整
            </button>
          </td>
        </tr>
      </tbody>
    </table></div>

    <h3 class="section-title">入柜安排清单</h3>
    <div class="table-scroll"><table class="data-table" data-testid="batch-table">
      <thead>
        <tr>
          <th>清单编号</th><th>库房位置</th><th>状态</th><th>总册数</th>
          <th>已签收</th><th>已领取未签收</th><th>待领取</th><th>需改配</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="batch in batches" :key="batch.id" :data-testid="`batch-${batch.id}`">
          <td>{{ batch.清单编号 }}</td>
          <td>{{ batch.位置 }}</td>
          <td>{{ batch.状态 }}</td>
          <td>{{ batch.摘要.总册数 }}</td>
          <td>{{ batch.摘要.已签收 }}</td>
          <td>{{ batch.摘要.已领取未签收 }}</td>
          <td>{{ batch.摘要.待领取 }}</td>
          <td>{{ batch.摘要.需改配 }}</td>
          <td class="row-actions">
            <button class="link" type="button" :data-testid="`open-batch-${batch.id}`" @click="openBatch(batch.id)">
              逐册签收
            </button>
            <button class="link" type="button" :data-testid="`resume-batch-${batch.id}`" @click="resume(batch.id)">
              断线重试
            </button>
          </td>
        </tr>
        <tr v-if="!batches.length">
          <td colspan="9" class="empty-state">暂无入柜安排，可先新增一份批量入柜清单</td>
        </tr>
      </tbody>
    </table></div>

    <h3 class="section-title">位置调整与接续待办</h3>
    <div class="panel-grid">
      <div class="panel-card" data-testid="adjustment-panel">
        <h4>最近容量调整</h4>
        <p v-if="!adjustments.length" class="muted">暂无调整记录</p>
        <ul class="plain-list">
          <li v-for="item in adjustments" :key="item.id" :data-testid="`adjustment-${item.id}`">
            <strong>{{ item.位置 }}</strong> {{ item.原容量 }} → {{ item.新容量 }}
            （已签收 {{ item.已签收册数 }} 册，余量 {{ item.调整后余量 }}）
            <span class="muted">by {{ item.管理员 }} · {{ item.时间 }}</span>
            <p class="result-line">{{ item.结果 }}</p>
          </li>
        </ul>
      </div>
      <div class="panel-card" data-testid="todo-panel">
        <h4>接续待办（改配）</h4>
        <p v-if="!todos.length" class="muted">没有需要改配的册</p>
        <div v-else class="table-scroll"><table class="data-table">
          <thead><tr><th>古籍</th><th>位置</th><th>原领取人</th><th>剩余位置资格</th><th>需改配时间</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="todo in todos" :key="todo.id" :data-testid="`todo-${todo.id}`">
              <td>{{ todo.馆藏编号 }} {{ todo.书名 }}</td>
              <td>{{ todo.位置 }}</td>
              <td>{{ todo.原领取人 }}</td>
              <td>{{ todo.剩余位置资格 }}</td>
              <td>{{ todo.需改配时间 }}</td>
              <td>{{ todo.状态 }}</td>
            </tr>
          </tbody>
        </table></div>
      </div>
    </div>

    <div v-if="showArrange" class="modal-backdrop" data-testid="arrange-modal">
      <form class="modal arrange-modal" @submit.prevent="submitArrange">
        <h3>新增入柜安排</h3>
        <label class="create-field">
          <span>库房位置（剩余余量）</span>
          <select v-model.number="arrange.storageId" data-testid="arrange-location">
            <option v-for="location in locations" :key="location.id" :value="location.id">
              {{ location.位置 }} · 余量 {{ location.可用余量 }} / 容量 {{ location.容量 }}
            </option>
          </select>
        </label>
        <p class="muted">选择一批已确认古籍（可多选），安排后按实物逐册签收。</p>
        <div class="book-picker" data-testid="arrange-books">
          <label v-for="book in confirmedBooks" :key="book.id" class="book-option">
            <input v-model="arrange.bookIds" type="checkbox" :value="book.id" :data-testid="`arrange-book-${book.id}`" />
            <span>{{ book.馆藏编号 }} · {{ book.书名 }}</span>
          </label>
          <p v-if="!confirmedBooks.length" class="muted">没有已确认的古籍可安排</p>
        </div>
        <label class="create-field">
          <span>请求编号（断线重试时沿用同一编号）</span>
          <input v-model="arrange.requestKey" data-testid="arrange-request-key" placeholder="可选，用于幂等重试" />
        </label>
        <label class="create-field">
          <span>备注</span>
          <input v-model="arrange.memo" data-testid="arrange-memo" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showArrange = false">取消</button>
          <button class="btn primary" data-testid="submit-arrange" type="submit" :disabled="busy">
            {{ busy ? '提交中…' : '批量安排入柜' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="activeBatch" class="modal-backdrop" data-testid="batch-modal">
      <div class="modal batch-modal">
        <h3>入柜签收清单 {{ activeBatch.清单编号 }}</h3>
        <p class="muted">
          {{ activeBatch.位置 }} · 共 {{ activeBatch.摘要.总册数 }} 册 · 已签收
          {{ activeBatch.摘要.已签收 }} 册 · 待办 {{ activeBatch.lines.filter((l) => l.状态 !== '已签收').length }} 册
        </p>
        <div class="batch-toolbar">
          <label class="operator-field">
            <span>经办管理员</span>
            <input v-model="receiveOperator" data-testid="receive-operator" />
          </label>
          <label class="operator-field">
            <span>交接人（转库时必填）</span>
            <input v-model="handoverBy" data-testid="handover-by" placeholder="原保管人" />
          </label>
          <button class="btn" type="button" data-testid="claim-all" :disabled="busy" @click="claimAll">
            批量领取入柜办理
          </button>
          <button class="btn" type="button" data-testid="close-batch" @click="activeBatch = null">关闭清单</button>
        </div>
        <div class="table-scroll"><table class="data-table" data-testid="manifest-table">
          <thead>
            <tr>
              <th>册</th><th>古籍</th><th>候选层位</th><th>状态</th>
              <th>剩余位置资格</th><th>领取人</th><th>实际位置</th><th>签收人 / 时刻</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="line in activeBatch.lines" :key="line.id" :data-testid="`line-${line.id}`">
              <td>{{ line.id }}</td>
              <td>{{ line.馆藏编号 }} · {{ line.书名 }}</td>
              <td>{{ line.候选层位 }}</td>
              <td>{{ line.状态 }}</td>
              <td :data-testid="`line-${line.id}-qualification`">
                {{ line.状态 === '已签收' ? '已签收' : (line.剩余位置资格 || '—') }}
                <span v-if="line.需改配" class="warn-text">· 需在 {{ line.需改配时间 }} 前改配</span>
                <small v-if="line.资格说明" class="muted block">{{ line.资格说明 }}</small>
              </td>
              <td>{{ line.领取人 || '—' }}</td>
              <td>{{ line.实际位置 || '—' }}</td>
              <td>{{ line.签收人 || '—' }}<small v-if="line.签收时间" class="muted block">{{ line.签收时间 }}</small></td>
              <td class="row-actions">
                <button
                  class="link"
                  type="button"
                  :data-testid="`receive-${line.id}`"
                  :disabled="line.状态 === '已签收' || line.剩余位置资格 === '无'"
                  @click="receive(line)"
                >
                  {{ line.状态 === '已签收' ? '已签收' : '按实物签收' }}
                </button>
              </td>
            </tr>
          </tbody>
        </table></div>
        <p class="muted">
          逐册签收不会重复确认；断线后重新打开此清单或点击“断线重试”，只回读原有逐册结果。
        </p>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import {
  adjustCapacity,
  claimBatch,
  createBatch,
  getBatch,
  listAdjustments,
  listBatches,
  listBookPlacements,
  listLocations,
  listTodos,
  receiveLine,
  resumeBatch,
} from '@/api/placement'
import type {
  CapacityAdjustment,
  PlacementBatch,
  PlacementBook,
  PlacementLine,
  PlacementLocation,
  PlacementTodo,
} from '@/api/placement'

const route = useRoute()
const operator = ref('甲管理员')
const receiveOperator = ref('甲管理员')
const handoverBy = ref('')
const locations = ref<PlacementLocation[]>([])
const batches = ref<PlacementBatch[]>([])
const todos = ref<PlacementTodo[]>([])
const adjustments = ref<CapacityAdjustment[]>([])
const confirmedBooks = ref<PlacementBook[]>([])
const capacityDraft = ref<Record<number, number>>({})
const activeBatch = ref<PlacementBatch | null>(null)
const errorMessage = ref('')
const noticeMessage = ref('')
const busy = ref(false)
const showArrange = ref(false)
const arrange = ref({ storageId: 0, bookIds: [] as number[], requestKey: '', memo: '' })

const summaryCards = computed(() => {
  const openLines = batches.value.reduce((sum, batch) => sum + batch.摘要.已领取未签收, 0)
  const received = batches.value.reduce((sum, batch) => sum + batch.摘要.已签收, 0)
  const needChange = batches.value.reduce((sum, batch) => sum + batch.摘要.需改配, 0)
  return [
    { label: '入柜清单', value: batches.value.length },
    { label: '已签收册数', value: received },
    { label: '已领取未签收', value: openLines },
    { label: '需改配册数', value: needChange },
    { label: '待处理接续待办', value: todos.value.filter((todo) => todo.状态 === '待处理').length },
  ]
})

function reportError(error: unknown, fallback: string) {
  errorMessage.value = error instanceof Error ? error.message : fallback
}

async function reload() {
  errorMessage.value = ''
  try {
    const [locationRows, batchRows, todoRows, bookRows] = await Promise.all([
      listLocations(),
      listBatches(),
      listTodos(),
      listBookPlacements(),
    ])
    locations.value = locationRows
    batches.value = batchRows
    todos.value = todoRows
    confirmedBooks.value = bookRows.filter((book) => book.status === '已确认')
    for (const location of locationRows) {
      if (capacityDraft.value[location.id] === undefined) {
        capacityDraft.value[location.id] = location.容量
      }
    }
    adjustments.value = locationRows.length
      ? (await Promise.all(locationRows.map((location) => listAdjustments(location.id)))
        ).flat().sort((a, b) => b.id - a.id)
      : []
    if (activeBatch.value) {
      activeBatch.value = await getBatch(activeBatch.value.id)
    }
  } catch (error) {
    reportError(error, '入柜数据读取失败')
  }
}

function openArrange() {
  arrange.value = {
    storageId: locations.value[0]?.id ?? 0,
    bookIds: [],
    requestKey: '',
    memo: '',
  }
  errorMessage.value = ''
  showArrange.value = true
}

async function submitArrange() {
  if (!arrange.value.storageId) {
    errorMessage.value = '请选择库房位置'
    return
  }
  if (!arrange.value.bookIds.length) {
    errorMessage.value = '请至少选择一册已确认古籍'
    return
  }
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await createBatch({
      库房位置ID: arrange.value.storageId,
      book_ids: arrange.value.bookIds,
      管理员: operator.value || '库房管理员',
      请求编号: arrange.value.requestKey || undefined,
      备注: arrange.value.memo || undefined,
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    if (result.batch) activeBatch.value = result.batch
    showArrange.value = false
    await reload()
  } catch (error) {
    reportError(error, '批量安排失败')
  } finally {
    busy.value = false
  }
}

async function openBatch(batchId: number) {
  errorMessage.value = ''
  try {
    activeBatch.value = await getBatch(batchId)
  } catch (error) {
    reportError(error, '入柜签收清单读取失败')
  }
}

async function resume(batchId: number) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await resumeBatch(batchId)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    activeBatch.value = result.batch ?? null
    await reload()
  } catch (error) {
    reportError(error, '断线重试失败')
  }
}

async function claimAll() {
  if (!activeBatch.value) return
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const pending = activeBatch.value.lines.filter((line) => line.状态 === '待领取')
    const result = await claimBatch(activeBatch.value.id, pending.map((line) => line.id), receiveOperator.value)
    if (result.batch) activeBatch.value = result.batch
    if (!result.ok) {
      errorMessage.value = result.message
    } else {
      noticeMessage.value = result.message
    }
    await reload()
  } catch (error) {
    reportError(error, '领取入柜办理失败')
  } finally {
    busy.value = false
  }
}

async function receive(line: PlacementLine) {
  if (!activeBatch.value) return
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await receiveLine(activeBatch.value.id, line.id, {
      签收人: receiveOperator.value || line.领取人 || operator.value,
      交接人: handoverBy.value || undefined,
      交接确认: Boolean(handoverBy.value),
    })
    if (result.batch) activeBatch.value = result.batch
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    reportError(error, '签收入柜失败')
  } finally {
    busy.value = false
  }
}

async function applyCapacity(location: PlacementLocation) {
  errorMessage.value = ''
  noticeMessage.value = ''
  const value = Number(capacityDraft.value[location.id])
  if (!Number.isFinite(value) || value < 0) {
    errorMessage.value = '容量必须是非负数字'
    return
  }
  try {
    const result = await adjustCapacity(location.id, {
      新容量: value,
      管理员: operator.value || '库房管理员',
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = `${result.message}；${result.adjustment?.结果 ?? ''}`
    await reload()
  } catch (error) {
    reportError(error, '余量调整失败')
  }
}

async function focusBatchFromRoute() {
  const batchId = Number(route.query.batch)
  if (Number.isFinite(batchId) && batchId > 0) {
    await openBatch(batchId)
  }
}

onMounted(async () => {
  await reload()
  await focusBatchFromRoute()
})
</script>
