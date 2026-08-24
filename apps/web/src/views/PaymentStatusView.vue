<script setup lang="ts">
import { computed, ref } from 'vue'

import { paymentAdminApi } from '@/api/payments'
import type { PaymentStatus, RefundStatus } from '@/api/types'

const paymentId = ref('')
const payment = ref<PaymentStatus | null>(null)
const refunds = ref<RefundStatus[]>([])
const loading = ref(false)
const error = ref('')

const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const canSearch = computed(() => uuidPattern.test(paymentId.value.trim()) && !loading.value)

function money(amountMinor: number, currency: string) {
  return `${(amountMinor / 100).toFixed(2)} ${currency}`
}

async function search() {
  if (!canSearch.value) return
  loading.value = true
  error.value = ''
  payment.value = null
  refunds.value = []
  try {
    const id = paymentId.value.trim()
    const [paymentResult, refundResult] = await Promise.all([
      paymentAdminApi.payment(id),
      paymentAdminApi.refunds(id),
    ])
    payment.value = paymentResult
    refunds.value = refundResult
  } catch {
    error.value = 'Платёж не найден или недоступен для вашей роли.'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="owner-page">
    <section class="page-heading">
      <div>
        <p class="eyebrow">Финансовая поддержка</p>
        <h1>Статус платежа</h1>
        <p>Безопасный просмотр по известному идентификатору. Платёжные реквизиты здесь не отображаются.</p>
      </div>
    </section>

    <section class="panel payment-search">
      <form @submit.prevent="search">
        <label>
          Payment ID
          <input v-model="paymentId" autocomplete="off" placeholder="00000000-0000-0000-0000-000000000000" />
        </label>
        <button type="submit" :disabled="!canSearch">{{ loading ? 'Проверяем…' : 'Найти' }}</button>
      </form>
      <p v-if="paymentId && !uuidPattern.test(paymentId.trim())" class="form-error">Введите корректный UUID платежа.</p>
      <p v-if="error" class="form-error">{{ error }}</p>
    </section>

    <section v-if="payment" class="panel payment-result">
      <div>
        <span>Статус</span>
        <strong>{{ payment.status }}</strong>
      </div>
      <div>
        <span>Сумма</span>
        <strong>{{ money(payment.amount_minor, payment.currency) }}</strong>
      </div>
      <div>
        <span>Списано с карты</span>
        <strong>{{ money(payment.card_amount_minor, payment.currency) }}</strong>
      </div>
      <div v-if="payment.support_reference_id">
        <span>Номер обращения</span>
        <strong>{{ payment.support_reference_id }}</strong>
      </div>
      <p v-if="payment.failure_reason" class="review-note">{{ payment.failure_reason }}</p>
    </section>

    <section v-if="payment" class="panel refund-result">
      <div class="section-heading"><h2>Возвраты</h2><span class="section-count">{{ refunds.length }}</span></div>
      <p v-if="refunds.length === 0">Для этого платежа возвратов нет.</p>
      <article v-for="refund in refunds" :key="refund.id" class="refund-row">
        <div><strong>{{ refund.status }}</strong><small>{{ refund.reason_code }}</small></div>
        <strong>{{ money(refund.amount_minor, refund.currency) }}</strong>
      </article>
    </section>
  </main>
</template>

<style scoped>
.payment-search form { display: flex; align-items: end; gap: 12px; }
.payment-search label { display: grid; flex: 1; gap: 7px; font-weight: 700; }
.form-error { margin: 12px 0 0; color: #b42318; }
.payment-result { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; }
.payment-result > div { display: grid; gap: 5px; }
.payment-result span, .refund-row small { color: #667085; }
.review-note { grid-column: 1 / -1; margin: 0; padding: 12px; border-radius: 10px; background: #fff4e5; }
.refund-row { display: flex; justify-content: space-between; padding: 14px 0; border-top: 1px solid #e7ebf2; }
.refund-row > div { display: grid; gap: 3px; }
@media (max-width: 700px) { .payment-search form { align-items: stretch; flex-direction: column; } .payment-result { grid-template-columns: 1fr; } }
</style>
