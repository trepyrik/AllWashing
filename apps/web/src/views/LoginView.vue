<script setup lang="ts">
import axios from 'axios'
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '@/api/client'
import { type AuthUser, useAuthStore } from '@/stores/auth'

type TokenPair = {
  access_token: string
  refresh_token: string
  token_type: string
}

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const username = ref('admin')
const password = ref('AllWashing123!')
const showPassword = ref(false)
const isSubmitting = ref(false)
const errorMessage = ref('')
const notice = computed(() =>
  route.query.expired === '1' ? 'Сессия истекла. Войдите ещё раз.' : '',
)

function describeError(error: unknown): string {
  if (!axios.isAxiosError(error)) return 'Произошла неизвестная ошибка.'
  if (error.response?.data?.detail === 'Invalid username or password') {
    return 'Неверное имя пользователя или пароль.'
  }
  if (error.response?.status === 403) {
    return 'У этого пользователя нет роли владельца.'
  }
  return 'Не удалось связаться с backend. Попробуйте ещё раз.'
}

async function submit() {
  errorMessage.value = ''
  isSubmitting.value = true
  try {
    const { data: tokens } = await api.post<TokenPair>('/api/v1/auth/login', {
      username: username.value.trim(),
      password: password.value,
    })
    auth.setTokens(tokens.access_token, tokens.refresh_token)
    const { data: user } = await api.get<AuthUser>('/api/v1/users/me')
    if (!['OWNER', 'PLATFORM_ADMIN', 'SUPER_ADMIN'].includes(user.role)) {
      auth.clear()
      errorMessage.value = 'У этого пользователя нет роли владельца.'
      return
    }
    auth.setUser(user)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/owner'
    await router.replace(redirect)
  } catch (error) {
    auth.clear()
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
        <div>
          <p class="eyebrow">AllWashing</p>
          <strong>Owner Console</strong>
        </div>
      </div>

      <div>
        <h1>Вход владельца</h1>
        <p class="muted">Введите имя пользователя и пароль.</p>
      </div>

      <form class="auth-form" @submit.prevent="submit">
        <label>
          Имя пользователя
          <input
            v-model="username"
            type="text"
            autocomplete="username"
            placeholder="admin"
            minlength="3"
            required
          />
        </label>

        <label>
          Пароль
          <input
            v-model="password"
            :type="showPassword ? 'text' : 'password'"
            autocomplete="current-password"
            placeholder="Введите пароль"
            minlength="8"
            required
          />
        </label>

        <label class="show-password">
          <input v-model="showPassword" type="checkbox" />
          Показать пароль
        </label>

        <button type="submit" :disabled="isSubmitting">
          {{ isSubmitting ? 'Входим…' : 'Войти в кабинет' }}
        </button>
      </form>

      <p v-if="notice" class="notice">{{ notice }}</p>
      <p v-if="errorMessage" class="notice notice-error">{{ errorMessage }}</p>

      <p class="auth-hint">
        Demo: <strong>admin</strong> · пароль <strong>AllWashing123!</strong>
      </p>
    </section>
  </main>
</template>
