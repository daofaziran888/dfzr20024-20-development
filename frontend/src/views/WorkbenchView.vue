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

    <PlacementOverview v-if="meta.key === 'book'" kind="book" />
    <PlacementOverview v-else-if="meta.key === 'storage'" kind="storage" />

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

    <div v-if="meta.key === 'book'" class="arrange-bar" data-testid="book-arrange-bar">
      <label class="arrange-field">
        <span>入柜目标库房位置</span>
        <select v-model.number="arrangeStorageId" data-testid="pick-storage">
          <option :value="0" disabled>请选择库房位置</option>
          <option v-for="location in placementLocations" :key="location.id" :value="location.id">
            {{ location.位置 }} · 余量 {{ location.可用余量 }} / 容量 {{ location.容量 }}
          </option>
        </select>
      </label>
      <button class="btn primary" data-testid="batch-arrange" type="button" :disabled="!selectedBookIds.length || !arrangeStorageId || arranging" @click="batchArrange">
        批量安排入柜（{{ selectedBookIds.length }} 册）
      </button>
      <span class="muted">勾选已确认古籍后可批量提交候选层位</span>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-if="meta.key === 'book'" class="select-col">选择</th>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-if="meta.key === 'book'" class="select-col">
            <input
              v-if="row.status === '已确认'"
              v-model="selectedBookIds"
              type="checkbox"
              :value="Number(row.id)"
              :data-testid="`select-book-${row.id}`"
            />
          </td>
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
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2 + (meta.key === 'book' ? 1 : 0)" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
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
      <span v-if="batchNotice" class="notice-text">{{ batchNotice }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import {
  createBatch,
  listLocations,
  resumeBatch,
} from '@/api/placement'
import type { PlacementLocation } from '@/api/placement'
import PlacementOverview from '@/components/PlacementOverview.vue'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const router = useRouter()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.key === 'storage' ? ['库房编号', '架号', '层号'] : meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const selectedBookIds = ref<number[]>([])
const placementLocations = ref<PlacementLocation[]>([])
const arrangeStorageId = ref(0)
const arranging = ref(false)
const batchNotice = ref('')
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

async function batchArrange() {
  errorMessage.value = ''
  batchNotice.value = ''
  if (!selectedBookIds.value.length || !arrangeStorageId.value) {
    errorMessage.value = '请选择库房位置并勾选已确认古籍'
    return
  }
  arranging.value = true
  try {
    const requestKey = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}`
    const result = await createBatch({
      库房位置ID: arrangeStorageId.value,
      book_ids: selectedBookIds.value,
      管理员: '库房管理员',
      请求编号: requestKey,
      备注: '古籍登记页批量安排',
    })
    if (!result.ok) throw new Error(result.message)
    // 断线重试沿用同一请求编号：重新读取原清单，不新增入柜确认。
    const resumed = await resumeBatch(result.batch!.id)
    batchNotice.value = `${resumed.message}（清单 ${result.batch?.清单编号}）`
    selectedBookIds.value = []
    await Promise.all([reload(), loadLocations()])
    // 打开逐册签收清单，按实物逐条确认。
    await router.push(`/placement?batch=${result.batch!.id}`)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量安排入柜失败'
  } finally {
    arranging.value = false
  }
}

async function loadLocations() {
  if (meta.key !== 'book') return
  try {
    placementLocations.value = await listLocations()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '库房位置读取失败'
  }
}

onMounted(async () => {
  await Promise.all([reload(), loadLocations()])
})
</script>
