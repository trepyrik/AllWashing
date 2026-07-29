<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'

const healthQuery = useQuery({
  queryKey: ['health'],
  queryFn: async () => (await api.get<{ status: string }>('/health')).data,
  refetchInterval: 15_000,
})
</script>

<template>
  <main class="dashboard">
    <header>
      <div>
        <p class="eyebrow">Owner / Admin MVP</p>
        <h1>Панель AllWashing</h1>
      </div>
      <span class="status" :class="{ ok: healthQuery.data.value?.status === 'ok' }">
        Backend: {{ healthQuery.data.value?.status ?? (healthQuery.isLoading.value ? 'checking' : 'offline') }}
      </span>
    </header>

    <section class="metrics">
      <article><span>Мойки</span><strong>0</strong><small>Добавление в Sprint 2</small></article>
      <article><span>Посты</span><strong>0</strong><small>Интеграция после выбора пилота</small></article>
      <article><span>GMV</span><strong>0 BYN</strong><small>Платежи в Sprint 4</small></article>
      <article><span>Ошибки</span><strong>0</strong><small>Monitoring foundation</small></article>
    </section>

    <section class="panel roadmap">
      <h2>Ближайшие вертикальные срезы</h2>
      <ol>
        <li>Компании, роли, приглашения владельцев.</li>
        <li>Мойки, посты, услуги и версии тарифов.</li>
        <li>Карта Минска и QR checkout.</li>
        <li>Платёжная sandbox state machine.</li>
        <li>Один реальный equipment adapter.</li>
      </ol>
    </section>
  </main>
</template>
