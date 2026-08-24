<script setup lang="ts">
import axios from 'axios'
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '@/api/client'
import { type AuthUser, useAuthStore } from '@/stores/auth'

type TokenPair = { access_token: string; refresh_token: string; token_type: string }

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const phone = ref('')
const code = ref('')
const codeRequested = ref(false)
const isSubmitting = ref(false)
const errorMessage = ref('')
const notice = computed(() =>
  route.query.expired === '1' ? 'Сессия истекла. Войдите ещё раз.' : '',
)

function describeError(error: unknown): string {
  if (!axios.isAxiosError(error)) return 'Произошла неизвестная ошибка.'
  if (error.response?.status === 401) return 'Код недействителен или истёк.'
  if (error.response?.status === 403) return 'У пользователя нет роли владельца.'
  return 'Не удалось связаться с backend. Попробуйте ещё раз.'
}

async function submit() {
  errorMessage.value = ''
  isSubmitting.value = true
  try {
    if (!codeRequested.value) {
      await api.post('/api/v1/auth/request-code', { phone: phone.value.trim() })
      codeRequested.value = true
      return
    }
    const { data: tokens } = await api.post<TokenPair>('/api/v1/auth/verify-code', {
      phone: phone.value.trim(),
      code: code.value.trim(),
    })
    auth.setTokens(tokens.access_token, tokens.refresh_token)
    const { data: user } = await api.get<AuthUser>('/api/v1/users/me')
    if (!['OWNER', 'PLATFORM_ADMIN', 'SUPER_ADMIN'].includes(user.role)) {
      auth.clear()
      errorMessage.value = 'У пользователя нет роли владельца или администратора.'
      return
    }
    auth.setUser(user)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/owner'
    await router.replace(redirect)
  } catch (error) {
    if (codeRequested.value) auth.clear()
    errorMessage.value = describeError(error)
  } finally {
    isSubmitting.value = false
  }
}
</script>

<template>
  <main class="auth-shell">
    <section class="panel auth-card">
      <div class="auth-brand">
        <span class="auth-logo">AW</span>
        <div><p class="eyebrow">AllWashing</p><strong>Owner Console</strong></div>
      </div>
      <div>
        <h1>Вход владельца</h1>
        <p class="muted">Введите номер телефона и одноразовый код.</p>
      </div>
      <form class="auth-form" @submit.prevent="submit">
        <label>
          Номер телефона
          <input v-model="phone" type="tel" autocomplete="tel" placeholder="+375 29 000-00-00" required :disabled="codeRequested" />
        </label>
        <label v-if="codeRequested">
          Код из SMS
          <input v-model="code" inputmode="numeric" autocomplete="one-time-code" minlength="6" maxlength="6" required />
        </label>
        <button type="submit" :disabled="isSubmitting">
          {{ isSubmitting ? 'Подождите…' : (codeRequested ? 'Войти в кабинет' : 'Получить код') }}
        </button>
        <button v-if="codeRequested" class="button-secondary" type="button" @click="codeRequested = false; code = ''">
          Изменить номер
        </button>
      </form>
      <p v-if="notice" class="notice">{{ notice }}</p>
      <p v-if="errorMessage" class="notice notice-error">{{ errorMessage }}</p>
      <p class="auth-hint">В development используется код из <code>BACKEND_AUTH_DEV_CODE</code>.</p>
    </section>
  </main>
</template>
