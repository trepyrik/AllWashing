<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { useRouter } from 'vue-router'

import { api } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()

const healthQuery = useQuery({
  queryKey: ['health'],
  queryFn: async () => (await api.get<{ status: string }>('/health')).data,
  refetchInterval: 15_000,
})

async function logout() {
  try {
    await api.post('/api/v1/auth/logout', auth.refreshToken ? { refresh_token: auth.refreshToken } : undefined)
  } finally {
    auth.clear()
    await router.replace({ name: 'login' })
  }
}
</script>

<template>
  <div class="owner-shell">
    <header class="owner-topbar">
      <div class="owner-topbar-inner">
        <RouterLink class="owner-brand" to="/owner" aria-label="AllWashing — обзор">
          <span class="auth-logo">AW</span>
          <span>
            <strong>AllWashing</strong>
            <small>Owner Console</small>
          </span>
        </RouterLink>

        <nav class="owner-nav" aria-label="Навигация кабинета">
          <RouterLink to="/owner" exact-active-class="is-active">Обзор</RouterLink>
          <RouterLink to="/owner/objects" active-class="is-active">Управление</RouterLink>
          <RouterLink to="/owner/equipment" active-class="is-active">Оборудование</RouterLink>
          <RouterLink to="/owner/moderation" active-class="is-active">Модерация</RouterLink>
          <RouterLink v-if="['PLATFORM_ADMIN', 'SUPER_ADMIN'].includes(auth.user?.role ?? '')" to="/owner/payments" active-class="is-active">Платежи</RouterLink>
          <RouterLink v-if="['PLATFORM_ADMIN', 'SUPER_ADMIN'].includes(auth.user?.role ?? '')" to="/owner/subscriptions" active-class="is-active">Подписки</RouterLink>
        </nav>

        <div class="owner-session">
          <span class="status compact" :class="{ ok: healthQuery.data.value?.status === 'ok' }">
            <span class="status-dot" />
            {{ healthQuery.data.value?.status === 'ok' ? 'Backend: ok' : 'Backend: offline' }}
          </span>
          <div class="owner-identity">
            <span>Владелец</span>
            <strong>{{ auth.user?.phone ?? '—' }}</strong>
          </div>
          <button class="logout-button" type="button" @click="logout">Выйти</button>
        </div>
      </div>
    </header>

    <RouterView />
  </div>
</template>
