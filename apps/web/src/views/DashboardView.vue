<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'

import { ownerApi } from '@/api/owner'

const dashboardQuery = useQuery({
  queryKey: ['owner-dashboard'],
  queryFn: ownerApi.dashboard,
  refetchInterval: 15_000,
})

const carWashesQuery = useQuery({
  queryKey: ['owner-car-washes'],
  queryFn: ownerApi.carWashes,
  refetchInterval: 15_000,
})

const dashboard = computed(() => dashboardQuery.data.value)
const carWashes = computed(() => carWashesQuery.data.value ?? [])
const hasDataError = computed(
  () => dashboardQuery.isError.value || carWashesQuery.isError.value,
)

const moneyFormatter = new Intl.NumberFormat('ru-BY', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

function formatMoney(minor: number): string {
  return `${moneyFormatter.format(minor / 100)} BYN`
}

function stationStatusLabel(status: string): string {
  return {
    AVAILABLE: 'Свободен',
    RESERVED: 'Забронирован',
    BUSY: 'Занят',
    OFFLINE: 'Не в сети',
    DISABLED: 'Отключён',
  }[status] ?? status
}

function stationStatusClass(status: string): string {
  return `station-${status.toLowerCase()}`
}
</script>

<template>
  <main class="dashboard">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Обзор сети</p>
        <h1>Панель AllWashing</h1>
        <p class="dashboard-subtitle">Рабочее состояние сети моек в реальном времени</p>
      </div>
      <RouterLink class="button-link" to="/owner/objects">Управлять объектами</RouterLink>
    </header>

    <section class="metrics" aria-label="Сводка">
      <article>
        <span>Мойки</span>
        <strong>{{ dashboard?.car_washes_count ?? '—' }}</strong>
        <small>Активные объекты сети</small>
      </article>
      <article>
        <span>Посты</span>
        <strong>{{ dashboard?.stations_count ?? '—' }}</strong>
        <small>{{ dashboard?.available_stations_count ?? 0 }} сейчас свободно</small>
      </article>
      <article>
        <span>GMV</span>
        <strong>{{ formatMoney(dashboard?.gmv_minor ?? 0) }}</strong>
        <small>Платежи появятся следующим срезом</small>
      </article>
      <article>
        <span>Ошибки</span>
        <strong>{{ dashboard?.errors_count ?? '—' }}</strong>
        <small>Критических событий нет</small>
      </article>
    </section>

    <section v-if="hasDataError" class="panel data-state error-state">
      <div>
        <strong>Не удалось загрузить данные панели</strong>
        <p>Проверьте, что backend запущен и отвечает на порту 8000.</p>
      </div>
      <button type="button" @click="dashboardQuery.refetch(); carWashesQuery.refetch()">
        Повторить
      </button>
    </section>

    <section class="wash-section">
      <div class="section-heading">
        <div>
          <p class="eyebrow">Объекты</p>
          <h2>Мои мойки</h2>
        </div>
        <span class="section-count">{{ carWashes.length }}</span>
      </div>

      <div v-if="carWashesQuery.isLoading.value" class="panel data-state">
        Загружаем мойки и тарифы…
      </div>

      <div v-else-if="carWashes.length === 0 && !hasDataError" class="panel data-state">
        <div>
          <strong>Моек пока нет</strong>
          <p>Добавьте первую компанию и мойку на странице управления.</p>
        </div>
        <RouterLink class="button-link" to="/owner/objects">Открыть управление</RouterLink>
      </div>

      <article
        v-for="item in carWashes"
        :key="item.car_wash.id"
        class="panel wash-card"
      >
        <header class="wash-card-header">
          <div>
            <div class="wash-title-line">
              <h3>{{ item.car_wash.name }}</h3>
              <span v-if="item.car_wash.is_open_24_7" class="open-badge">24/7</span>
            </div>
            <p>{{ item.car_wash.city }}, {{ item.car_wash.address }}</p>
          </div>
          <div class="minimum-price">
            <span>Стоимость от</span>
            <strong>{{ formatMoney(item.car_wash.minimum_price_minor) }}</strong>
          </div>
        </header>

        <div class="wash-details-grid">
          <section class="station-panel">
            <div class="subsection-heading">
              <h4>Посты</h4>
              <span>{{ item.stations.length }}</span>
            </div>
            <div class="station-list">
              <div
                v-for="station in item.stations"
                :key="station.id"
                class="station-row"
              >
                <div class="station-identity">
                  <span class="station-number">{{ station.number }}</span>
                  <div>
                    <strong>{{ station.name ?? `Пост ${station.number}` }}</strong>
                    <small>Тариф {{ station.active_tariff_version_id ? 'назначен' : 'не назначен' }}</small>
                  </div>
                </div>
                <span class="station-badge" :class="stationStatusClass(station.status)">
                  {{ stationStatusLabel(station.status) }}
                </span>
              </div>
            </div>
          </section>

          <section class="tariff-panel">
            <div class="subsection-heading">
              <div>
                <h4>Текущий тариф</h4>
                <small v-if="item.tariff">
                  Версия {{ item.tariff.version }} · {{ item.tariff.status }}
                </small>
              </div>
              <span v-if="item.tariff" class="published-badge">Опубликован</span>
            </div>

            <div v-if="item.tariff" class="tariff-list">
              <div v-for="rate in item.tariff.rates" :key="rate.program_id" class="tariff-row">
                <div>
                  <strong>{{ rate.program_name }}</strong>
                  <small>{{ rate.program_code }}</small>
                </div>
                <span>{{ formatMoney(rate.price_minor_per_minute) }} / мин</span>
              </div>
            </div>
            <p v-else class="muted">Для этой мойки ещё не опубликован тариф.</p>
          </section>
        </div>
      </article>
    </section>

    <section class="panel next-step">
      <div>
        <p class="eyebrow">Управление</p>
        <h2>Управление объектами</h2>
        <p>Создавайте мойки, посты, тарифы и выпускайте ссылки для QR-кодов.</p>
      </div>
      <RouterLink class="next-step-link" to="/owner/objects">Перейти →</RouterLink>
    </section>
  </main>
</template>
