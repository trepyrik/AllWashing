<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'

import { ownerApi } from '@/api/owner'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const isAdmin = computed(() => ['PLATFORM_ADMIN', 'SUPER_ADMIN'].includes(auth.user?.role ?? ''))
const equipmentQuery = useQuery({
  queryKey: ['owner-equipment', isAdmin],
  queryFn: () => isAdmin.value ? ownerApi.adminEquipment() : ownerApi.equipment(),
  refetchInterval: 15_000,
})
const items = computed(() => equipmentQuery.data.value ?? [])

function label(value: string): string {
  return { ONLINE: 'Онлайн', OFFLINE: 'Офлайн', UNKNOWN: 'Неизвестно', BUSY: 'Занят', AVAILABLE: 'Свободен' }[value] ?? value
}
</script>

<template>
  <main class="dashboard">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Операционная видимость</p>
        <h1>Оборудование</h1>
        <p class="dashboard-subtitle">Только статус и история команд — без управления сырыми командами.</p>
      </div>
    </header>
    <section v-if="equipmentQuery.isError.value" class="panel data-state error-state">Не удалось загрузить состояние оборудования.</section>
    <section v-else-if="equipmentQuery.isLoading.value" class="panel data-state">Загрузка…</section>
    <section v-else class="panel equipment-table" aria-label="Состояние оборудования">
      <div v-for="item in items" :key="item.station_id" class="equipment-row">
        <div>
          <strong>Пост {{ item.station_number }}{{ item.station_name ? ` · ${item.station_name}` : '' }}</strong>
          <small>Канал: {{ item.controller_station_id ?? 'не настроен' }}</small>
        </div>
        <div><span class="station-badge">Gateway: {{ label(item.gateway_status) }}</span><span class="station-badge">Контроллер: {{ label(item.controller_status) }}</span></div>
        <div>
          <small>Heartbeat: {{ item.last_heartbeat_at ? new Date(item.last_heartbeat_at).toLocaleString() : 'нет' }}</small>
          <small v-if="item.last_command">Последняя команда: {{ item.last_command.operation }} · {{ item.last_command.status }}{{ item.last_command.outcome ? ` · ${item.last_command.outcome}` : '' }}</small>
          <small v-else>Команд ещё не было</small>
        </div>
      </div>
      <p v-if="items.length === 0" class="muted">Посты для отображения не найдены.</p>
    </section>
  </main>
</template>
