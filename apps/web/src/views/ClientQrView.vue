<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import axios from 'axios'
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'

import { publicApi } from '@/api/public'
import type { QrResolveResponse } from '@/api/types'

type SubscriptionPlan = {
  id: string
  name: string
  priceMinor: number
  washes: string
  description: string
  accent?: boolean
}

const route = useRoute()
const token = computed(() => String(route.params.token ?? ''))
const isDemo = computed(() => token.value === 'demo')
const selectedPlanId = ref('plus')
const showPrototypeNotice = ref(false)

const plans: SubscriptionPlan[] = [
  {
    id: 'start',
    name: 'Start',
    priceMinor: 1990,
    washes: '2 мойки в месяц',
    description: 'Для тех, кто моет машину время от времени',
  },
  {
    id: 'plus',
    name: 'Plus',
    priceMinor: 3990,
    washes: '6 моек в месяц',
    description: 'Оптимальный план для регулярного ухода',
    accent: true,
  },
  {
    id: 'max',
    name: 'Max',
    priceMinor: 5990,
    washes: '12 моек в месяц',
    description: 'Максимум свободы в течение месяца',
  },
]

const demoData: QrResolveResponse = {
  qr_version: 1,
  car_wash: {
    id: 'demo-wash',
    name: 'AllWashing Demo Minsk',
    city: 'Минск',
    address: 'проспект Независимости, 1',
    latitude: 53.9006,
    longitude: 27.559,
    is_open_24_7: true,
    minimum_price_minor: 500,
    distance_meters: null,
  },
  station: {
    id: 'demo-station',
    number: 1,
    name: 'Пост 1',
    status: 'AVAILABLE',
    active_tariff_version_id: 'demo-tariff',
  },
  tariff: {
    id: 'demo-tariff',
    version: 1,
    status: 'PUBLISHED',
    effective_from: null,
    rates: [
      { program_id: 'water', program_code: 'WATER', program_name: 'Вода', price_minor_per_minute: 180, billing_interval_ms: 1000 },
      { program_id: 'foam', program_code: 'FOAM', program_name: 'Активная пена', price_minor_per_minute: 240, billing_interval_ms: 1000 },
      { program_id: 'wax', program_code: 'WAX', program_name: 'Воск', price_minor_per_minute: 210, billing_interval_ms: 1000 },
      { program_id: 'osmosis', program_code: 'OSMOSIS', program_name: 'Осмос', price_minor_per_minute: 190, billing_interval_ms: 1000 },
    ],
  },
  allowed_top_up_amounts_minor: [500, 1000, 1500, 2000],
}

const qrQuery = useQuery({
  queryKey: computed(() => ['client-qr', token.value]),
  queryFn: () => publicApi.resolveQr(token.value),
  enabled: computed(() => Boolean(token.value) && !isDemo.value),
  retry: false,
})

const washData = computed(() => (isDemo.value ? demoData : qrQuery.data.value))
const selectedPlan = computed(
  () => plans.find((plan) => plan.id === selectedPlanId.value) ?? plans[1],
)
const isAvailable = computed(() => washData.value?.station.status === 'AVAILABLE')
const minimumPrice = computed(() => washData.value?.car_wash.minimum_price_minor ?? 0)

const errorKind = computed<'missing' | 'offline' | null>(() => {
  if (!qrQuery.isError.value) return null
  const error = qrQuery.error.value
  if (axios.isAxiosError(error) && error.response?.status === 404) return 'missing'
  return 'offline'
})

const moneyFormatter = new Intl.NumberFormat('ru-BY', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

function formatMoney(minor: number): string {
  return moneyFormatter.format(minor / 100)
}

function programIcon(code: string): string {
  return {
    WATER: '≈',
    FOAM: '✦',
    WAX: '◆',
    OSMOSIS: '○',
  }[code] ?? '●'
}

function selectPlan(planId: string) {
  selectedPlanId.value = planId
}

function openPrototypeNotice() {
  showPrototypeNotice.value = true
}
</script>

<template>
  <main class="client-app">
    <div class="client-glow client-glow-one" />
    <div class="client-glow client-glow-two" />

    <header class="client-topbar">
      <RouterLink class="client-brand" to="/q/demo" aria-label="AllWashing">
        <span>AW</span>
        <strong>AllWashing</strong>
      </RouterLink>
      <span class="prototype-pill">Прототип</span>
    </header>

    <section v-if="qrQuery.isLoading.value && !isDemo" class="client-state-card" aria-live="polite">
      <span class="client-loader" />
      <h1>Открываем пост</h1>
      <p>Проверяем QR-код и загружаем актуальный тариф…</p>
    </section>

    <section v-else-if="errorKind" class="client-state-card client-error-card">
      <span class="client-state-icon">!</span>
      <p class="client-kicker">QR-код</p>
      <h1>{{ errorKind === 'missing' ? 'Ссылка больше не действует' : 'Не удалось открыть пост' }}</h1>
      <p v-if="errorKind === 'missing'">Попросите сотрудника мойки выпустить новый QR-код.</p>
      <p v-else>Проверьте подключение и повторите попытку через несколько секунд.</p>
      <button type="button" @click="qrQuery.refetch()">Попробовать снова</button>
      <RouterLink class="client-demo-link" to="/q/demo">Посмотреть демо-экран</RouterLink>
    </section>

    <template v-else-if="washData">
      <section class="client-hero">
        <div class="client-hero-copy">
          <p class="client-kicker">Вы на месте</p>
          <h1>{{ washData.car_wash.name }}</h1>
          <p class="client-address">{{ washData.car_wash.city }}, {{ washData.car_wash.address }}</p>
          <div class="client-hero-meta">
            <span v-if="washData.car_wash.is_open_24_7">24/7</span>
            <span>от {{ formatMoney(minimumPrice) }} BYN</span>
          </div>
        </div>

        <div class="station-orb" :class="{ unavailable: !isAvailable }">
          <span>Пост</span>
          <strong>{{ washData.station.number }}</strong>
          <small>{{ isAvailable ? 'Свободен' : 'Недоступен' }}</small>
        </div>
      </section>

      <section class="client-content">
        <div class="client-section-heading">
          <div>
            <p class="client-kicker">Текущий тариф</p>
            <h2>Программы мойки</h2>
          </div>
          <span v-if="washData.tariff">v{{ washData.tariff.version }}</span>
        </div>

        <div v-if="washData.tariff?.rates.length" class="program-grid">
          <article v-for="rate in washData.tariff.rates" :key="rate.program_id" class="program-card">
            <span class="program-icon" aria-hidden="true">{{ programIcon(rate.program_code) }}</span>
            <div>
              <strong>{{ rate.program_name }}</strong>
              <small>{{ rate.program_code }}</small>
            </div>
            <span class="program-price">
              <strong>{{ formatMoney(rate.price_minor_per_minute) }}</strong>
              <small>BYN / мин</small>
            </span>
          </article>
        </div>
        <div v-else class="client-empty-tariff">
          <strong>Тариф пока не опубликован</strong>
          <p>Для этого поста ещё нельзя начать мойку.</p>
        </div>

        <section class="subscription-section">
          <div class="client-section-heading">
            <div>
              <p class="client-kicker">Мойка по подписке</p>
              <h2>Выберите свой ритм</h2>
            </div>
          </div>
          <p class="section-lead">Планы пока демонстрационные — на следующем этапе подключим личный кабинет и активацию.</p>

          <div class="plan-list" role="radiogroup" aria-label="Планы подписки">
            <button
              v-for="plan in plans"
              :key="plan.id"
              class="plan-card"
              :class="{ selected: selectedPlanId === plan.id, accent: plan.accent }"
              type="button"
              role="radio"
              :aria-checked="selectedPlanId === plan.id"
              @click="selectPlan(plan.id)"
            >
              <span class="plan-radio"><span /></span>
              <span class="plan-copy">
                <span class="plan-name-line">
                  <strong>{{ plan.name }}</strong>
                  <small v-if="plan.accent">Популярный</small>
                </span>
                <span>{{ plan.washes }}</span>
                <small>{{ plan.description }}</small>
              </span>
              <span class="plan-price">
                <strong>{{ formatMoney(plan.priceMinor) }}</strong>
                <small>BYN / мес</small>
              </span>
            </button>
          </div>
        </section>

        <section class="client-how-it-works">
          <p class="client-kicker">Как это будет работать</p>
          <div class="client-steps">
            <div><span>1</span><p><strong>Выберите план</strong><small>Под ваш привычный ритм</small></p></div>
            <div><span>2</span><p><strong>Активируйте</strong><small>Оплата появится позже</small></p></div>
            <div><span>3</span><p><strong>Запустите мойку</strong><small>С этого поста по QR</small></p></div>
          </div>
        </section>
      </section>

      <div class="client-bottom-space" />
      <footer class="client-sticky-action">
        <div>
          <small>Выбран план</small>
          <strong>{{ selectedPlan.name }} · {{ formatMoney(selectedPlan.priceMinor) }} BYN</strong>
        </div>
        <button type="button" :disabled="!washData.tariff || !isAvailable" @click="openPrototypeNotice">
          Продолжить
        </button>
      </footer>
    </template>

    <div v-if="showPrototypeNotice" class="client-modal-backdrop" @click.self="showPrototypeNotice = false">
      <section class="client-modal" role="dialog" aria-modal="true" aria-labelledby="prototype-title">
        <button class="client-modal-close" type="button" aria-label="Закрыть" @click="showPrototypeNotice = false">×</button>
        <span class="client-modal-icon">✓</span>
        <p class="client-kicker">Фронтенд готов</p>
        <h2 id="prototype-title">План {{ selectedPlan.name }} выбран</h2>
        <p>На следующем этапе здесь подключим регистрацию клиента, активацию подписки и запуск мойки через backend.</p>
        <div class="client-summary-row">
          <span>{{ selectedPlan.washes }}</span>
          <strong>{{ formatMoney(selectedPlan.priceMinor) }} BYN / мес</strong>
        </div>
        <button type="button" @click="showPrototypeNotice = false">Вернуться к экрану</button>
      </section>
    </div>
  </main>
</template>

<style scoped>
.client-app {
  --client-ink: #0c1b33;
  --client-blue: #1769e8;
  --client-blue-dark: #0c3c83;
  position: relative;
  min-height: 100vh;
  overflow: hidden;
  color: var(--client-ink);
  background: #f4f8fd;
}

.client-glow { position: absolute; border-radius: 50%; pointer-events: none; filter: blur(2px); }
.client-glow-one { top: -190px; right: -160px; width: 460px; height: 460px; background: rgb(68 145 255 / 12%); }
.client-glow-two { top: 560px; left: -240px; width: 480px; height: 480px; background: rgb(37 197 174 / 8%); }

.client-topbar { position: relative; z-index: 3; max-width: 980px; margin: 0 auto; padding: 22px 24px; display: flex; align-items: center; justify-content: space-between; }
.client-brand { display: flex; align-items: center; gap: 10px; text-decoration: none; }
.client-brand > span { width: 38px; height: 38px; display: grid; place-items: center; border-radius: 12px; color: white; background: linear-gradient(145deg, #2279f0, #0d458e); font-weight: 850; box-shadow: 0 9px 22px rgb(23 105 232 / 24%); }
.client-brand strong { font-size: 17px; letter-spacing: -.03em; }
.prototype-pill { border: 1px solid #d8e5f5; border-radius: 999px; padding: 7px 10px; color: #56708f; background: rgb(255 255 255 / 70%); font-size: 11px; font-weight: 750; text-transform: uppercase; letter-spacing: .06em; }

.client-hero { position: relative; z-index: 2; max-width: 980px; min-height: 320px; margin: 0 auto; padding: 58px 24px 72px; display: flex; align-items: center; justify-content: space-between; gap: 40px; }
.client-hero-copy { max-width: 650px; }
.client-kicker { margin: 0 0 9px; color: var(--client-blue); font-size: 12px; font-weight: 800; text-transform: uppercase; letter-spacing: .11em; }
.client-hero h1 { margin-bottom: 14px; font-size: clamp(42px, 7vw, 72px); line-height: .98; letter-spacing: -.06em; }
.client-address { margin-bottom: 18px; color: #63748c; font-size: 17px; }
.client-hero-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.client-hero-meta span { border-radius: 999px; padding: 7px 10px; color: #244b78; background: white; box-shadow: 0 8px 22px rgb(26 55 92 / 7%); font-size: 12px; font-weight: 700; }
.station-orb { flex: 0 0 auto; width: 166px; height: 166px; display: grid; place-items: center; align-content: center; border-radius: 48px; color: white; background: linear-gradient(150deg, #247af0, #0c3e84); box-shadow: 0 28px 70px rgb(23 105 232 / 28%); transform: rotate(3deg); }
.station-orb > * { transform: rotate(-3deg); }
.station-orb span { font-size: 13px; text-transform: uppercase; letter-spacing: .1em; opacity: .75; }
.station-orb strong { margin: 3px 0; font-size: 58px; line-height: 1; }
.station-orb small { color: #b9ffd9; font-weight: 750; }
.station-orb.unavailable { background: linear-gradient(150deg, #69778a, #303b4d); box-shadow: 0 28px 70px rgb(30 41 57 / 20%); }

.client-content { position: relative; z-index: 2; max-width: 980px; margin: 0 auto; padding: 0 24px 50px; }
.client-section-heading { display: flex; align-items: end; justify-content: space-between; gap: 20px; margin-bottom: 18px; }
.client-section-heading h2 { margin: 0; font-size: 28px; letter-spacing: -.04em; }
.client-section-heading > span { border-radius: 9px; padding: 7px 9px; color: #58708e; background: #e7eef7; font-size: 12px; font-weight: 700; }

.program-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
.program-card { min-width: 0; display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 14px; padding: 17px; border: 1px solid #dce6f2; border-radius: 18px; background: rgb(255 255 255 / 88%); box-shadow: 0 12px 34px rgb(29 56 92 / 5%); }
.program-icon { width: 44px; height: 44px; display: grid; place-items: center; border-radius: 14px; color: var(--client-blue); background: #eaf2ff; font-size: 24px; font-weight: 750; }
.program-card > div { min-width: 0; display: grid; gap: 4px; }
.program-card > div strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.program-card small { color: #7a8aa0; font-size: 10px; text-transform: uppercase; letter-spacing: .06em; }
.program-price { display: grid; gap: 3px; text-align: right; white-space: nowrap; }
.program-price strong { font-size: 16px; }
.client-empty-tariff { padding: 22px; border: 1px dashed #ccd9e9; border-radius: 18px; background: rgb(255 255 255 / 68%); }
.client-empty-tariff p { margin: 6px 0 0; color: #6f7f94; }

.subscription-section { margin-top: 62px; }
.section-lead { max-width: 650px; margin: -7px 0 22px; color: #65768c; line-height: 1.55; }
.plan-list { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.plan-card { position: relative; min-width: 0; min-height: 235px; padding: 18px; display: flex; flex-direction: column; align-items: stretch; gap: 15px; border: 1px solid #dce5f1; border-radius: 20px; color: var(--client-ink); background: white; text-align: left; box-shadow: 0 12px 34px rgb(29 56 92 / 5%); transition: transform .18s ease, border-color .18s ease, box-shadow .18s ease; }
.plan-card:hover { transform: translateY(-2px); }
.plan-card.selected { border-color: var(--client-blue); box-shadow: 0 0 0 3px rgb(23 105 232 / 10%), 0 16px 40px rgb(29 76 141 / 10%); }
.plan-card.accent::before { content: ""; position: absolute; inset: 0 0 auto; height: 4px; border-radius: 20px 20px 0 0; background: linear-gradient(90deg, #1769e8, #1eb9a3); }
.plan-radio { width: 22px; height: 22px; display: grid; place-items: center; border: 2px solid #b8c5d6; border-radius: 50%; }
.plan-radio span { width: 10px; height: 10px; border-radius: 50%; background: transparent; }
.plan-card.selected .plan-radio { border-color: var(--client-blue); }
.plan-card.selected .plan-radio span { background: var(--client-blue); }
.plan-copy { flex: 1; display: grid; align-content: start; gap: 8px; }
.plan-name-line { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.plan-name-line strong { font-size: 21px; letter-spacing: -.03em; }
.plan-name-line small { border-radius: 999px; padding: 4px 7px; color: #0e6f61; background: #e2f8f3; font-size: 9px; font-weight: 800; }
.plan-copy > span:nth-child(2) { font-weight: 700; }
.plan-copy > small { color: #718197; line-height: 1.45; text-transform: none; letter-spacing: 0; }
.plan-price { display: grid; gap: 2px; }
.plan-price strong { font-size: 25px; letter-spacing: -.04em; }
.plan-price small { color: #78889d; text-transform: none; letter-spacing: 0; }

.client-how-it-works { margin-top: 58px; padding: 26px; border-radius: 24px; color: white; background: linear-gradient(135deg, #0c274d, #0d468f); box-shadow: 0 20px 52px rgb(15 58 113 / 18%); }
.client-how-it-works .client-kicker { color: #8ec2ff; }
.client-steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }
.client-steps > div { display: flex; align-items: flex-start; gap: 11px; }
.client-steps > div > span { flex: 0 0 auto; width: 32px; height: 32px; display: grid; place-items: center; border-radius: 10px; background: rgb(255 255 255 / 12%); font-weight: 800; }
.client-steps p { display: grid; gap: 4px; margin: 1px 0 0; }
.client-steps small { color: #b9cbe3; }

.client-bottom-space { height: 96px; }
.client-sticky-action { position: fixed; z-index: 12; right: 0; bottom: 0; left: 0; min-height: 82px; padding: 13px max(24px, calc((100vw - 932px) / 2)); display: flex; align-items: center; justify-content: space-between; gap: 20px; border-top: 1px solid rgb(203 216 233 / 85%); background: rgb(255 255 255 / 92%); box-shadow: 0 -12px 34px rgb(25 55 91 / 9%); backdrop-filter: blur(15px); }
.client-sticky-action > div { display: grid; gap: 3px; }
.client-sticky-action small { color: #738399; font-size: 11px; }
.client-sticky-action strong { font-size: 15px; }
.client-sticky-action button { min-width: 150px; border-radius: 13px; padding: 14px 22px; font-weight: 750; }

.client-state-card { width: min(520px, calc(100% - 32px)); min-height: 360px; margin: 80px auto; padding: 42px; display: grid; justify-items: center; align-content: center; gap: 12px; border: 1px solid #dbe5f1; border-radius: 28px; background: white; text-align: center; box-shadow: 0 24px 70px rgb(27 55 91 / 10%); }
.client-state-card h1 { margin: 5px 0 0; font-size: 30px; letter-spacing: -.04em; }
.client-state-card p { max-width: 360px; margin: 0 0 10px; color: #697a91; line-height: 1.55; }
.client-loader { width: 42px; height: 42px; border: 4px solid #dbe9fb; border-top-color: var(--client-blue); border-radius: 50%; animation: client-spin .9s linear infinite; }
.client-state-icon { width: 54px; height: 54px; display: grid; place-items: center; border-radius: 17px; color: #b42318; background: #feecea; font-size: 27px; font-weight: 850; }
.client-demo-link { color: var(--client-blue); font-size: 13px; font-weight: 700; }
@keyframes client-spin { to { transform: rotate(360deg); } }

.client-modal-backdrop { position: fixed; z-index: 40; inset: 0; display: grid; place-items: center; padding: 20px; background: rgb(7 19 36 / 56%); backdrop-filter: blur(5px); }
.client-modal { position: relative; width: min(440px, 100%); padding: 32px; border-radius: 26px; background: white; box-shadow: 0 32px 100px rgb(5 20 43 / 35%); }
.client-modal h2 { margin-bottom: 10px; font-size: 28px; letter-spacing: -.04em; }
.client-modal > p:not(.client-kicker) { color: #687990; line-height: 1.55; }
.client-modal-icon { width: 52px; height: 52px; display: grid; place-items: center; margin-bottom: 20px; border-radius: 16px; color: #0c7a5f; background: #e1f8f1; font-size: 24px; font-weight: 850; }
.client-modal-close { position: absolute; top: 16px; right: 16px; width: 36px; height: 36px; display: grid; place-items: center; padding: 0; border-radius: 50%; color: #65758a; background: #eef2f7; font-size: 23px; }
.client-summary-row { margin: 22px 0; padding: 15px; display: flex; justify-content: space-between; gap: 12px; border-radius: 14px; background: #f1f6fc; }
.client-summary-row span { color: #60728a; }
.client-modal > button:last-child { width: 100%; }

@media (max-width: 700px) {
  .client-topbar { padding: 16px; }
  .client-hero { min-height: auto; padding: 34px 16px 48px; align-items: flex-start; }
  .client-hero h1 { font-size: clamp(38px, 12vw, 54px); }
  .client-address { font-size: 15px; }
  .station-orb { width: 112px; height: 112px; border-radius: 34px; }
  .station-orb strong { font-size: 40px; }
  .client-content { padding: 0 16px 38px; }
  .program-grid { grid-template-columns: 1fr; }
  .plan-list { display: flex; margin: 0 -16px; padding: 4px 16px 16px; gap: 10px; overflow-x: auto; scroll-snap-type: x mandatory; }
  .plan-card { flex: 0 0 82%; min-height: 220px; scroll-snap-align: center; }
  .client-steps { grid-template-columns: 1fr; gap: 15px; }
  .client-sticky-action { padding: 11px 16px; }
  .client-sticky-action button { min-width: 122px; padding: 13px 16px; }
}

@media (max-width: 480px) {
  .client-hero { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 16px; }
  .client-hero h1 { font-size: 38px; }
  .client-address { font-size: 14px; }
  .station-orb { width: 92px; height: 92px; border-radius: 28px; }
  .station-orb span { font-size: 9px; }
  .station-orb strong { font-size: 34px; }
  .station-orb small { font-size: 9px; }
  .client-section-heading h2 { font-size: 25px; }
  .program-card { padding: 14px; }
  .program-icon { width: 40px; height: 40px; }
  .plan-card { flex-basis: 88%; }
  .client-how-it-works { margin-top: 42px; padding: 20px; }
  .client-sticky-action > div strong { font-size: 13px; }
  .client-sticky-action button { min-width: 112px; }
  .client-modal { padding: 27px 22px 22px; }
}
</style>
