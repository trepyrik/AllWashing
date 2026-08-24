<script setup lang="ts">
function closeWindow() {
  window.close()
}
</script>

<template>
  <main class="payment-return">
    <section class="panel return-card">
      <span class="return-icon">AW</span>
      <h1>Вернитесь в AllWashing</h1>
      <p>Возврат со страницы оплаты не подтверждает результат. Приложение безопасно проверит статус платежа на сервере.</p>
      <button type="button" @click="closeWindow">Закрыть страницу</button>
    </section>
  </main>
</template>

<style scoped>
.payment-return { min-height: 100vh; display: grid; place-items: center; padding: 20px; background: #f3f6fb; }
.return-card { width: min(480px, 100%); text-align: center; }
.return-icon { display: grid; width: 58px; height: 58px; margin: 0 auto 18px; place-items: center; border-radius: 18px; color: white; background: #1769e8; font-weight: 800; }
.return-card h1 { margin: 0 0 10px; }
.return-card p { margin: 0 0 20px; color: #667085; line-height: 1.55; }
</style>
