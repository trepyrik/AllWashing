<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import axios from 'axios'
import { computed } from 'vue'
import { useRoute } from 'vue-router'

import { publicApi } from '@/api/public'

const route = useRoute()
const token = computed(() => String(route.params.token ?? ''))
const customerAppUrl = computed(() => {
  const base = import.meta.env.VITE_CUSTOMER_APP_URL ?? 'http://localhost:8081'
  return `${base.replace(/\/$/, '')}/#/q/${encodeURIComponent(token.value)}`
})
const qrQuery = useQuery({
  queryKey: computed(() => ['client-qr', token.value]),
  queryFn: () => publicApi.resolveQr(token.value),
  enabled: computed(() => Boolean(token.value) && token.value !== 'demo'),
  retry: false,
})
const errorMessage = computed(() => {
  const error = qrQuery.error.value
  if (axios.isAxiosError(error) && error.response?.status === 403) {
    return 'Для этой мойки требуется более высокий план. Откройте приложение для входа и повышения плана.'
  }
  if (axios.isAxiosError(error) && error.response?.status === 404) return 'QR-код не найден или отозван.'
  return 'Не удалось открыть QR-код. Проверьте соединение.'
})

function openCustomerApp() {
  window.location.assign(customerAppUrl.value)
}
</script>

<template>
  <main class="auth-shell">
    <section class="panel auth-card">
      <div class="auth-brand">
        <span class="auth-logo">AW</span>
        <div><p class="eyebrow">AllWashing</p><strong>QR поста</strong></div>
      </div>
      <div v-if="token === 'demo'">
        <h1>Демонстрационный QR</h1>
        <p class="muted">Этот адрес показывает только переход в клиентское приложение и не запускает мойку.</p>
      </div>
      <div v-else-if="qrQuery.isLoading.value">
        <h1>Проверяем QR…</h1>
      </div>
      <div v-else-if="qrQuery.isError.value">
        <h1>QR недоступен</h1>
        <p class="notice notice-error">{{ errorMessage }}</p>
        <button type="button" @click="qrQuery.refetch()">Повторить</button>
      </div>
      <div v-else-if="qrQuery.data.value">
        <p class="eyebrow">{{ qrQuery.data.value.car_wash.city }}</p>
        <h1>{{ qrQuery.data.value.car_wash.name }}</h1>
        <p>{{ qrQuery.data.value.car_wash.address }}</p>
        <p><strong>Пост №{{ qrQuery.data.value.station.number }}</strong> · {{ qrQuery.data.value.station.status }}</p>
        <p class="muted">Тариф и доступ проверены backend. Оплата и запуск выполняются только после входа в клиентском приложении.</p>
      </div>
      <button type="button" @click="openCustomerApp">Открыть клиентское приложение</button>
    </section>
  </main>
</template>
