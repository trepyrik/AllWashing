<script setup lang="ts">
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import axios from 'axios'
import { computed, reactive, ref, watch } from 'vue'

import { ownerApi } from '@/api/owner'
import type { QrIssueResponse } from '@/api/types'

type ActiveForm = 'company' | 'wash' | 'station' | 'tariff' | null

const queryClient = useQueryClient()

const companiesQuery = useQuery({
  queryKey: ['owner-companies'],
  queryFn: ownerApi.companies,
})

const carWashesQuery = useQuery({
  queryKey: ['owner-car-washes'],
  queryFn: ownerApi.carWashes,
})

const companies = computed(() => companiesQuery.data.value ?? [])
const carWashes = computed(() => carWashesQuery.data.value ?? [])
const activeForm = ref<ActiveForm>(null)
const selectedWashId = ref('')
const isSaving = ref(false)
const qrLoadingStationId = ref('')
const successMessage = ref('')
const errorMessage = ref('')
const qrResults = ref<Record<string, QrIssueResponse>>({})

const companyForm = reactive({
  name: '',
  legal_name: '',
  tax_id: '',
})

const washForm = reactive({
  company_id: '',
  name: '',
  city: 'Минск',
  address: '',
  latitude: 53.9006,
  longitude: 27.559,
  is_open_24_7: true,
  minimum_price: 5,
  opening_hours: '',
})

const stationForm = reactive({
  number: 1,
  name: '',
  controller_station_id: '',
})

const tariffForm = reactive({
  name: 'Основной тариф',
  rates: [
    { code: 'WATER', name: 'Вода', price: 1.8 },
    { code: 'FOAM', name: 'Активная пена', price: 2.4 },
    { code: 'WAX', name: 'Воск', price: 2.1 },
    { code: 'OSMOSIS', name: 'Осмос', price: 1.9 },
  ],
})

watch(
  companies,
  (items) => {
    if (!items.some((company) => company.id === washForm.company_id)) {
      washForm.company_id = items[0]?.id ?? ''
    }
  },
  { immediate: true },
)

watch(
  carWashes,
  (items) => {
    if (!items.some((item) => item.car_wash.id === selectedWashId.value)) {
      selectedWashId.value = items[0]?.car_wash.id ?? ''
    }
  },
  { immediate: true },
)

const selectedWash = computed(() =>
  carWashes.value.find((item) => item.car_wash.id === selectedWashId.value),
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

function describeError(error: unknown): string {
  if (!axios.isAxiosError(error)) return 'Неизвестная ошибка. Повторите операцию.'
  const response = error.response?.data as { detail?: string } | undefined
  if (response?.detail) return response.detail
  if (!error.response) return 'Backend недоступен. Проверьте Docker-контейнеры.'
  return `Backend вернул ошибку ${error.response.status}.`
}

function clearMessages() {
  successMessage.value = ''
  errorMessage.value = ''
}

function nextStationNumber(carWashId: string): number {
  const wash = carWashes.value.find((item) => item.car_wash.id === carWashId)
  return Math.max(0, ...(wash?.stations.map((station) => station.number) ?? [])) + 1
}

function openForm(form: Exclude<ActiveForm, null>, carWashId?: string) {
  clearMessages()
  activeForm.value = form
  if (carWashId) selectedWashId.value = carWashId
  if (form === 'station') {
    stationForm.number = nextStationNumber(selectedWashId.value)
    stationForm.name = `Пост ${stationForm.number}`
  }
  window.setTimeout(() => {
    document.querySelector('.management-form-panel')?.scrollIntoView({ behavior: 'smooth' })
  })
}

async function refreshData() {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ['owner-dashboard'] }),
    queryClient.invalidateQueries({ queryKey: ['owner-companies'] }),
    queryClient.invalidateQueries({ queryKey: ['owner-car-washes'] }),
  ])
}

async function submitCompany() {
  clearMessages()
  isSaving.value = true
  try {
    const company = await ownerApi.createCompany({
      name: companyForm.name.trim(),
      legal_name: companyForm.legal_name.trim() || null,
      tax_id: companyForm.tax_id.trim() || null,
    })
    companyForm.name = ''
    companyForm.legal_name = ''
    companyForm.tax_id = ''
    washForm.company_id = company.id
    successMessage.value = `Компания «${company.name}» создана.`
    activeForm.value = null
    await refreshData()
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    isSaving.value = false
  }
}

async function submitWash() {
  clearMessages()
  isSaving.value = true
  try {
    const wash = await ownerApi.createCarWash({
      company_id: washForm.company_id,
      name: washForm.name.trim(),
      city: washForm.city.trim(),
      address: washForm.address.trim(),
      latitude: Number(washForm.latitude),
      longitude: Number(washForm.longitude),
      is_open_24_7: washForm.is_open_24_7,
      minimum_price_minor: Math.round(Number(washForm.minimum_price) * 100),
      opening_hours: washForm.is_open_24_7 ? '24/7' : washForm.opening_hours.trim() || null,
    })
    selectedWashId.value = wash.id
    washForm.name = ''
    washForm.address = ''
    successMessage.value = `Мойка «${wash.name}» создана.`
    activeForm.value = null
    await refreshData()
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    isSaving.value = false
  }
}

async function submitModeration(carWashId: string) {
  clearMessages()
  isSaving.value = true
  try {
    await ownerApi.submitCarWash(carWashId, 'Проверка данных объекта владельцем')
    successMessage.value = 'Мойка отправлена на проверку администратора.'
    await refreshData()
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    isSaving.value = false
  }
}

async function submitStation() {
  if (!selectedWashId.value) return
  clearMessages()
  isSaving.value = true
  try {
    const station = await ownerApi.createStation(selectedWashId.value, {
      number: Number(stationForm.number),
      name: stationForm.name.trim() || null,
      controller_station_id: stationForm.controller_station_id.trim() || null,
    })
    successMessage.value = `Пост №${station.number} создан.`
    activeForm.value = null
    await refreshData()
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    isSaving.value = false
  }
}

async function submitTariff() {
  if (!selectedWashId.value) return
  clearMessages()
  isSaving.value = true
  try {
    const tariff = await ownerApi.createTariff(selectedWashId.value, {
      name: tariffForm.name.trim(),
      rates: tariffForm.rates.map((rate) => ({
        code: rate.code,
        name: rate.name.trim(),
        price_minor_per_minute: Math.round(Number(rate.price) * 100),
        controller_program_id: null,
      })),
    })
    successMessage.value = `Тариф версии ${tariff.version} опубликован и назначен постам.`
    activeForm.value = null
    await refreshData()
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    isSaving.value = false
  }
}

async function issueQr(stationId: string) {
  clearMessages()
  qrLoadingStationId.value = stationId
  try {
    const result = await ownerApi.issueQr(stationId)
    const clientUrl = `${window.location.origin}/q/${result.token}`
    qrResults.value = {
      ...qrResults.value,
      [stationId]: { ...result, url: clientUrl },
    }
    successMessage.value = 'Новая QR-ссылка выпущена. Предыдущая ссылка для этого поста отключена.'
  } catch (error) {
    errorMessage.value = describeError(error)
  } finally {
    qrLoadingStationId.value = ''
  }
}

async function copyQr(url: string) {
  try {
    await navigator.clipboard.writeText(url)
    successMessage.value = 'QR-ссылка скопирована.'
  } catch {
    errorMessage.value = 'Не удалось скопировать ссылку. Выделите её вручную.'
  }
}
</script>

<template>
  <main class="dashboard management-page">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Управление объектами</p>
        <h1>Настройка сети</h1>
        <p class="dashboard-subtitle">Компании, мойки, посты, тарифы и QR-ссылки</p>
      </div>
      <div class="page-actions">
        <button class="button-secondary" type="button" @click="openForm('company')">
          + Компания
        </button>
        <button type="button" :disabled="companies.length === 0" @click="openForm('wash')">
          + Мойка
        </button>
      </div>
    </header>

    <div v-if="successMessage" class="notice notice-success">{{ successMessage }}</div>
    <div v-if="errorMessage" class="notice notice-error">{{ errorMessage }}</div>

    <section v-if="activeForm" class="panel management-form-panel">
      <div class="form-panel-heading">
        <div>
          <p class="eyebrow">Новая запись</p>
          <h2 v-if="activeForm === 'company'">Добавить компанию</h2>
          <h2 v-else-if="activeForm === 'wash'">Добавить мойку</h2>
          <h2 v-else-if="activeForm === 'station'">Добавить пост</h2>
          <h2 v-else>Опубликовать тариф</h2>
        </div>
        <button class="icon-button" type="button" aria-label="Закрыть форму" @click="activeForm = null">×</button>
      </div>

      <form v-if="activeForm === 'company'" class="management-form" @submit.prevent="submitCompany">
        <label>
          Название
          <input v-model="companyForm.name" minlength="2" maxlength="180" placeholder="Моя сеть моек" required />
        </label>
        <label>
          Юридическое название
          <input v-model="companyForm.legal_name" maxlength="255" placeholder="ООО «Моя мойка»" />
        </label>
        <label>
          УНП / налоговый номер
          <input v-model="companyForm.tax_id" maxlength="32" placeholder="Необязательно" />
        </label>
        <div class="form-actions">
          <button type="submit" :disabled="isSaving">{{ isSaving ? 'Создаём…' : 'Создать компанию' }}</button>
          <button class="button-secondary" type="button" @click="activeForm = null">Отмена</button>
        </div>
      </form>

      <form v-else-if="activeForm === 'wash'" class="management-form" @submit.prevent="submitWash">
        <label>
          Компания
          <select v-model="washForm.company_id" required>
            <option v-for="company in companies" :key="company.id" :value="company.id">{{ company.name }}</option>
          </select>
        </label>
        <label>
          Название мойки
          <input v-model="washForm.name" minlength="2" maxlength="160" placeholder="AllWashing Центр" required />
        </label>
        <label>
          Город
          <input v-model="washForm.city" minlength="2" maxlength="100" required />
        </label>
        <label class="form-span-2">
          Адрес
          <input v-model="washForm.address" minlength="3" maxlength="255" placeholder="проспект Независимости, 1" required />
        </label>
        <label>
          Широта
          <input v-model.number="washForm.latitude" type="number" min="-90" max="90" step="0.000001" required />
        </label>
        <label>
          Долгота
          <input v-model.number="washForm.longitude" type="number" min="-180" max="180" step="0.000001" required />
        </label>
        <label>
          Минимальная цена, BYN
          <input v-model.number="washForm.minimum_price" type="number" min="0.01" max="10000" step="0.01" required />
        </label>
        <label class="checkbox-field">
          <input v-model="washForm.is_open_24_7" type="checkbox" />
          Работает круглосуточно
        </label>
        <label class="form-span-2">
          Часы работы
          <input v-model="washForm.opening_hours" maxlength="255" placeholder="08:00–22:00 ежедневно" />
        </label>
        <div class="form-actions form-span-2">
          <button type="submit" :disabled="isSaving">{{ isSaving ? 'Создаём…' : 'Создать мойку' }}</button>
          <button class="button-secondary" type="button" @click="activeForm = null">Отмена</button>
        </div>
      </form>

      <form v-else-if="activeForm === 'station'" class="management-form" @submit.prevent="submitStation">
        <label>
          Мойка
          <select v-model="selectedWashId" required>
            <option v-for="item in carWashes" :key="item.car_wash.id" :value="item.car_wash.id">{{ item.car_wash.name }}</option>
          </select>
        </label>
        <label>
          Номер поста
          <input v-model.number="stationForm.number" type="number" min="1" max="999" required />
        </label>
        <label>
          Название
          <input v-model="stationForm.name" maxlength="120" placeholder="Пост 5" />
        </label>
        <label>
          ID контроллера
          <input v-model="stationForm.controller_station_id" maxlength="120" placeholder="Необязательно" />
        </label>
        <div class="form-actions form-span-2">
          <button type="submit" :disabled="isSaving">{{ isSaving ? 'Создаём…' : 'Создать пост' }}</button>
          <button class="button-secondary" type="button" @click="activeForm = null">Отмена</button>
        </div>
      </form>

      <form v-else class="management-form" @submit.prevent="submitTariff">
        <label>
          Мойка
          <select v-model="selectedWashId" required>
            <option v-for="item in carWashes" :key="item.car_wash.id" :value="item.car_wash.id">{{ item.car_wash.name }}</option>
          </select>
        </label>
        <label>
          Название тарифа
          <input v-model="tariffForm.name" minlength="2" maxlength="120" required />
        </label>
        <div class="tariff-editor form-span-2">
          <div class="tariff-editor-head">
            <span>Код</span>
            <span>Программа</span>
            <span>BYN / мин</span>
          </div>
          <div v-for="rate in tariffForm.rates" :key="rate.code" class="tariff-editor-row">
            <strong>{{ rate.code }}</strong>
            <input v-model="rate.name" minlength="2" maxlength="120" required />
            <input v-model.number="rate.price" type="number" min="0" max="10000" step="0.01" required />
          </div>
        </div>
        <p class="form-note form-span-2">Новая версия сразу публикуется и назначается всем постам выбранной мойки.</p>
        <div class="form-actions form-span-2">
          <button type="submit" :disabled="isSaving">{{ isSaving ? 'Публикуем…' : 'Опубликовать тариф' }}</button>
          <button class="button-secondary" type="button" @click="activeForm = null">Отмена</button>
        </div>
      </form>
    </section>

    <section class="company-strip" aria-label="Компании">
      <article v-for="company in companies" :key="company.id" class="company-chip">
        <span class="company-mark">{{ company.name.slice(0, 1).toUpperCase() }}</span>
        <span>
          <strong>{{ company.name }}</strong>
          <small>{{ company.legal_name || 'Компания владельца' }}</small>
        </span>
        <span class="published-badge">{{ company.status }}</span>
      </article>
      <button v-if="companies.length === 0 && !companiesQuery.isLoading.value" class="empty-company" type="button" @click="openForm('company')">
        Создайте компанию, чтобы добавить первую мойку
      </button>
    </section>

    <section class="wash-section">
      <div class="section-heading">
        <div>
          <p class="eyebrow">Объекты</p>
          <h2>Мойки и посты</h2>
        </div>
        <span class="section-count">{{ carWashes.length }}</span>
      </div>

      <div v-if="carWashesQuery.isLoading.value" class="panel data-state">Загружаем объекты…</div>
      <div v-else-if="carWashesQuery.isError.value" class="panel data-state error-state">
        <div>
          <strong>Не удалось загрузить объекты</strong>
          <p>Проверьте backend и повторите запрос.</p>
        </div>
        <button type="button" @click="carWashesQuery.refetch()">Повторить</button>
      </div>
      <div v-else-if="carWashes.length === 0" class="panel empty-management-state">
        <strong>Сеть пока пустая</strong>
        <p>Создайте компанию, затем добавьте первую мойку.</p>
        <button type="button" :disabled="companies.length === 0" @click="openForm('wash')">+ Добавить мойку</button>
      </div>

      <article v-for="item in carWashes" :key="item.car_wash.id" class="panel management-wash-card">
        <header class="management-wash-header">
          <div>
          <div class="wash-title-line">
            <h3>{{ item.car_wash.name }}</h3>
            <span v-if="item.car_wash.is_open_24_7" class="open-badge">24/7</span>
            <span class="published-badge">{{ item.car_wash.lifecycle_status || 'ACTIVE' }}</span>
            </div>
            <p>{{ item.car_wash.city }}, {{ item.car_wash.address }}</p>
          </div>
          <div class="card-actions">
            <button class="button-secondary" type="button" @click="openForm('station', item.car_wash.id)">+ Пост</button>
            <button type="button" @click="openForm('tariff', item.car_wash.id)">Новый тариф</button>
            <button
              v-if="item.car_wash.lifecycle_status !== 'ACTIVE' && item.car_wash.lifecycle_status !== 'PENDING_REVIEW'"
              class="button-secondary"
              type="button"
              :disabled="isSaving"
              @click="submitModeration(item.car_wash.id)"
            >
              Отправить на модерацию
            </button>
          </div>
        </header>

        <div class="management-card-grid">
          <section>
            <div class="subsection-heading">
              <h4>Посты</h4>
              <span>{{ item.stations.length }}</span>
            </div>
            <div v-if="item.stations.length" class="station-list">
              <div v-for="station in item.stations" :key="station.id" class="managed-station">
                <div class="station-identity">
                  <span class="station-number">{{ station.number }}</span>
                  <div>
                    <strong>{{ station.name || `Пост ${station.number}` }}</strong>
                    <small>{{ stationStatusLabel(station.status) }}</small>
                  </div>
                </div>
                <button class="small-button" type="button" :disabled="qrLoadingStationId === station.id" @click="issueQr(station.id)">
                  {{ qrLoadingStationId === station.id ? 'Выпуск…' : 'Выпустить QR' }}
                </button>
                <div v-if="qrResults[station.id]" class="qr-result">
                  <span>QR-ссылка v{{ qrResults[station.id].version }}</span>
                  <code>{{ qrResults[station.id].url }}</code>
                  <button class="button-secondary small-button" type="button" @click="copyQr(qrResults[station.id].url)">Копировать</button>
                </div>
              </div>
            </div>
            <p v-else class="muted">Постов ещё нет.</p>
          </section>

          <section>
            <div class="subsection-heading">
              <div>
                <h4>Текущий тариф</h4>
                <small v-if="item.tariff">Версия {{ item.tariff.version }}</small>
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
            <p v-else class="muted">Тариф ещё не опубликован.</p>
          </section>
        </div>
      </article>
    </section>

    <section class="panel draft-note">
      <strong>Границы текущего черновика</strong>
      <p>Создание и публикация работают через backend. Редактирование, удаление, платежи и генератор изображения QR добавим после соответствующих API-методов.</p>
    </section>
  </main>
</template>
