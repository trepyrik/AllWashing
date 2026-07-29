<script setup lang="ts">
import { ref } from 'vue'

const email = ref('')
const password = ref('')
const message = ref('')

function submit() {
  message.value = 'Owner authentication will be implemented in Sprint 1.'
}
</script>

<template>
  <main class="auth-shell">
    <section class="panel">
      <p class="eyebrow">AllWashing</p>
      <h1>Кабинет владельца</h1>
      <p class="muted">Bootstrap интерфейса. Production-аутентификация будет подключена к FastAPI RBAC.</p>
      <label>
        Email
        <input v-model="email" type="email" autocomplete="email" />
      </label>
      <label>
        Пароль
        <input v-model="password" type="password" autocomplete="current-password" />
      </label>
      <button type="button" @click="submit">Войти</button>
      <p v-if="message" class="notice">{{ message }}</p>
    </section>
  </main>
</template>
