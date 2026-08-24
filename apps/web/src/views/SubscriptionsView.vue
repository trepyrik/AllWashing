<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { computed, reactive, ref, watchEffect } from 'vue'

import { subscriptionAdminApi, type SubscriptionPlan } from '@/api/subscriptions'

const queryClient = useQueryClient()
const plansQuery = useQuery({ queryKey: ['admin-subscription-plans'], queryFn: subscriptionAdminApi.plans })
const accountsQuery = useQuery({ queryKey: ['payment-accounts'], queryFn: subscriptionAdminApi.accounts })
const washesQuery = useQuery({ queryKey: ['owner-car-washes'], queryFn: subscriptionAdminApi.washes })
const forms = reactive<Record<string, { price: number; active: boolean; provider: string }>>({})
const assignments = reactive<Record<string, Set<string>>>({})
const message = ref('')
const error = ref('')

const plans = computed(() => plansQuery.data.value ?? [])
const activeAccounts = computed(() => (accountsQuery.data.value ?? []).filter((item) => item.status === 'ACTIVE'))
const washes = computed(() => washesQuery.data.value ?? [])

watchEffect(async () => {
  for (const plan of plans.value) {
    forms[plan.id] ??= { price: plan.price_minor / 100, active: plan.is_active, provider: plan.provider_account_id ?? '' }
    if (!assignments[plan.id] && plan.code !== 'MAX') {
      assignments[plan.id] = new Set(await subscriptionAdminApi.assignments(plan.id))
    }
  }
})

const saveMutation = useMutation({
  mutationFn: async (plan: SubscriptionPlan) => {
    const form = forms[plan.id]
    await subscriptionAdminApi.updatePlan(plan.id, {
      price_minor: plan.code === 'FREE' ? 0 : Math.round(form.price * 100),
      is_active: form.active,
      provider_account_id: form.provider || null,
    })
    if (plan.code !== 'MAX') {
      await subscriptionAdminApi.replaceAssignments(plan.id, [...assignments[plan.id]])
    }
  },
  onSuccess: async () => {
    message.value = 'Настройки подписки сохранены.'
    error.value = ''
    await queryClient.invalidateQueries({ queryKey: ['admin-subscription-plans'] })
  },
  onError: () => {
    error.value = 'Не удалось сохранить настройки. Проверьте права и данные.'
    message.value = ''
  },
})

function toggle(planId: string, washId: string, checked: boolean) {
  if (checked) assignments[planId].add(washId)
  else assignments[planId].delete(washId)
}

function toggleEvent(planId: string, washId: string, event: Event) {
  toggle(planId, washId, (event.target as HTMLInputElement).checked)
}
</script>

<template>
  <main class="dashboard management-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Платформенная настройка</p>
        <h1>Подписки и доступ к мойкам</h1>
        <p class="dashboard-subtitle">Цены, доступность и включение объектов управляются сервером.</p>
      </div>
    </header>
    <p v-if="message" class="notice">{{ message }}</p>
    <p v-if="error" class="notice notice-error">{{ error }}</p>
    <section v-if="plansQuery.isLoading.value" class="panel data-state">Загружаем планы…</section>
    <section v-else class="wash-section">
      <article v-for="plan in plans" :key="plan.id" class="panel wash-card">
        <header class="wash-card-header">
          <div><p class="eyebrow">{{ plan.code }}</p><h2>{{ plan.name }}</h2><p>{{ plan.description }}</p></div>
          <strong>{{ plan.included_wash_count }} моек</strong>
        </header>
        <form v-if="forms[plan.id]" class="management-form" @submit.prevent="saveMutation.mutate(plan)">
          <label>
            Цена, BYN
            <input v-model.number="forms[plan.id].price" type="number" min="0" step="0.01" :disabled="plan.code === 'FREE'" required />
          </label>
          <label>
            Платёжный аккаунт
            <select v-model="forms[plan.id].provider" :disabled="plan.code === 'FREE'">
              <option value="">Не настроен</option>
              <option v-for="account in activeAccounts" :key="account.id" :value="account.id">
                {{ account.provider }} · {{ account.provider_mode }} · {{ account.external_merchant_id }}
              </option>
            </select>
          </label>
          <label><input v-model="forms[plan.id].active" type="checkbox" /> План активен</label>
          <fieldset v-if="plan.code !== 'MAX'">
            <legend>Прямо назначенные мойки</legend>
            <label v-for="item in washes" :key="item.car_wash.id">
              <input
                type="checkbox"
                :checked="assignments[plan.id]?.has(item.car_wash.id)"
                @change="toggleEvent(plan.id, item.car_wash.id, $event)"
              />
              {{ item.car_wash.name }} — {{ item.car_wash.address }}
            </label>
          </fieldset>
          <p v-else class="notice">MAX всегда включает все активные публичные мойки.</p>
          <button type="submit" :disabled="saveMutation.isPending.value">
            {{ saveMutation.isPending.value ? 'Сохраняем…' : 'Сохранить' }}
          </button>
        </form>
      </article>
    </section>
  </main>
</template>
