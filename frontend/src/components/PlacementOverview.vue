<template>
  <section v-if="kind === 'book'" class="panel-card placement-overview" data-testid="book-placement-panel">
    <header class="panel-head">
      <h3>入柜签收清单 · 现行保存位置</h3>
      <RouterLink class="link" to="/placement">前往入柜安排</RouterLink>
    </header>
    <p class="muted">按入柜签收清单确认实际保存位置；未签收的册不显示为已入柜。</p>
    <div class="table-scroll"><table class="data-table" data-testid="book-placement-table">
      <thead>
        <tr><th>馆藏编号</th><th>书名</th><th>现行位置</th><th>签收人</th><th>签收时刻</th><th>入柜清单</th></tr>
      </thead>
      <tbody>
        <tr v-for="book in placementBooks" :key="book.id" :data-testid="`book-placement-${book.id}`">
          <td>{{ book.馆藏编号 }}</td>
          <td>{{ book.书名 }}</td>
          <td :data-testid="`book-position-${book.id}`">{{ book.现行位置 }}</td>
          <td>{{ book.签收人 || '—' }}</td>
          <td>{{ book.签收时间 || '—' }}</td>
          <td>{{ book.清单编号 || '—' }}</td>
        </tr>
        <tr v-if="!placementBooks.length"><td colspan="6" class="empty-state">暂无古籍入柜记录</td></tr>
      </tbody>
    </table></div>
  </section>

  <section v-else-if="kind === 'storage'" class="panel-card placement-overview" data-testid="storage-placement-panel">
    <header class="panel-head">
      <h3>库房余量与入柜待办</h3>
      <RouterLink class="link" to="/placement">前往入柜安排 / 容量调整</RouterLink>
    </header>
    <p class="muted">已签收册数按实际入柜事实统计；调整余量不改写既有签收记录。</p>
    <div class="table-scroll"><table class="data-table" data-testid="storage-capacity-table">
      <thead>
        <tr><th>位置</th><th>容量</th><th>已签收</th><th>可用余量</th><th>待入柜</th><th>已领取未签收</th></tr>
      </thead>
      <tbody>
        <tr v-for="location in placementLocations" :key="location.id" :data-testid="`storage-capacity-${location.id}`">
          <td>{{ location.位置 }}</td>
          <td>{{ location.容量 }}</td>
          <td>{{ location.已签收册数 }}</td>
          <td :data-testid="`storage-remaining-${location.id}`">{{ location.可用余量 }}</td>
          <td>{{ location.待入柜册数 }}</td>
          <td>{{ location.已领取未签收 }}</td>
        </tr>
      </tbody>
    </table></div>
    <div v-if="todos.length" class="todo-callout" data-testid="storage-todo-callout">
      <strong>{{ todos.filter((todo) => todo.状态 === '待处理').length }} 条接续改配待办：</strong>
      <span v-for="todo in todos" :key="todo.id" class="todo-chip">
        {{ todo.馆藏编号 }}（{{ todo.位置 }}，{{ todo.需改配时间 }} 前）
      </span>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listBookPlacements, listLocations, listTodos } from '@/api/placement'
import type { PlacementBook, PlacementLocation, PlacementTodo } from '@/api/placement'

const props = defineProps<{ kind: 'book' | 'storage' }>()
const placementBooks = ref<PlacementBook[]>([])
const placementLocations = ref<PlacementLocation[]>([])
const todos = ref<PlacementTodo[]>([])

onMounted(async () => {
  try {
    if (props.kind === 'book') {
      placementBooks.value = await listBookPlacements()
    } else {
      placementLocations.value = await listLocations()
      todos.value = (await listTodos()).filter((todo) => todo.状态 === '待处理')
    }
  } catch {
    // 面板读取失败时保留普通列表，不阻塞工作台。
  }
})
</script>
