<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import axios from 'axios'

import { ownerApi } from '@/api/owner'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const queryClient = useQueryClient()
const isAdmin = computed(() => ['PLATFORM_ADMIN', 'SUPER_ADMIN'].includes(auth.user?.role ?? ''))
const note = ref('')
const selectedCompany = ref('')
const message = ref('')
const error = ref('')

const companiesQuery = useQuery({ queryKey: ['owner-companies'], queryFn: ownerApi.companies })
const requestsQuery = useQuery({
  queryKey: ['owner-moderation', isAdmin],
  queryFn: () => isAdmin.value ? ownerApi.adminModeration() : ownerApi.moderation(),
})
const catalogQuery = useQuery({ queryKey: ['owner-osm-catalog'], queryFn: ownerApi.catalog })
const companies = computed(() => companiesQuery.data.value ?? [])
const requests = computed(() => requestsQuery.data.value ?? [])
const catalog = computed(() => catalogQuery.data.value ?? [])

function describeError(reason: unknown): string {
  if (!axios.isAxiosError(reason)) return 'Операция не выполнена.'
  return ((reason.response?.data as { detail?: string } | undefined)?.detail)
    ?? `Backend вернул ошибку ${reason.response?.status ?? 0}.`
}

async function claim(washId: string) {
  message.value = ''
  error.value = ''
  try {
    await ownerApi.claimCatalog(washId, selectedCompany.value || companies.value[0]?.id || null, note.value)
    message.value = 'Заявка на привязку OSM отправлена администратору.'
    await queryClient.invalidateQueries({ queryKey: ['owner-moderation'] })
  } catch (reason) {
    error.value = describeError(reason)
  }
}

async function review(requestId: string, decision: 'approve' | 'reject') {
  message.value = ''
  error.value = ''
  try {
    await ownerApi.reviewModeration(requestId, decision, note.value)
    message.value = decision === 'approve' ? 'Заявка одобрена.' : 'Заявка отклонена.'
    await queryClient.invalidateQueries({ queryKey: ['owner-moderation'] })
    await queryClient.invalidateQueries({ queryKey: ['owner-car-washes'] })
  } catch (reason) {
    error.value = describeError(reason)
  }
}
</script>

<template>
  <main class="dashboard management-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Owner Portal MVP</p>
        <h1>{{ isAdmin ? 'Очередь модерации' : 'Статус публикации' }}</h1>
        <p class="dashboard-subtitle">OSM-объекты проходят проверку до появления в интегрированной карте.</p>
      </div>
    </header>

    <div v-if="message" class="notice notice-success">{{ message }}</div>
    <div v-if="error" class="notice notice-error">{{ error }}</div>

    <section v-if="!isAdmin" class="panel">
      <div class="section-heading"><div><p class="eyebrow">OpenStreetMap</p><h2>Найти мойку и заявить права</h2></div></div>
      <div class="management-form">
        <label v-if="companies.length">Компания
          <select v-model="selectedCompany"><option value="">Первая доступная компания</option><option v-for="company in companies" :key="company.id" :value="company.id">{{ company.name }}</option></select>
        </label>
        <label>Комментарий
          <input v-model="note" maxlength="1000" placeholder="Документы или контакт владельца" />
        </label>
      </div>
      <div class="station-list">
        <div v-for="wash in catalog" :key="wash.id" class="station-row">
          <div><strong>{{ wash.name }}</strong><small>{{ wash.city }}, {{ wash.address }}</small></div>
          <button type="button" @click="claim(wash.id)">Заявить права</button>
        </div>
        <p v-if="!catalog.length" class="muted">Доступных OSM-объектов нет.</p>
      </div>
    </section>

    <section class="panel">
      <div class="section-heading"><div><p class="eyebrow">Workflow</p><h2>{{ isAdmin ? 'Заявки в работе' : 'Мои заявки' }}</h2></div><span class="section-count">{{ requests.length }}</span></div>
      <div class="station-list">
        <div v-for="request in requests" :key="request.id" class="station-row">
          <div><strong>{{ request.request_type }} · {{ request.status }}</strong><small>{{ request.car_wash_id }} · {{ request.note || 'Без комментария' }}</small></div>
          <div v-if="isAdmin && request.status === 'PENDING'" class="card-actions"><button type="button" @click="review(request.id, 'approve')">Одобрить</button><button class="button-secondary" type="button" @click="review(request.id, 'reject')">Отклонить</button></div>
        </div>
        <p v-if="!requests.length" class="muted">Заявок пока нет.</p>
      </div>
    </section>
  </main>
</template>
