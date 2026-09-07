<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'

import { api } from '@/api/client'

type LocalAcceptanceStatus = {
  environment: string
  services: Record<string, string>
  providers: Record<string, string>
  demo: { washes: number; by_plan: Record<string, number>; plans: string[] }
  urls: Record<string, string>
  acceptance: Record<string, string>
}

const statusQuery = useQuery({
  queryKey: ['local-acceptance-status'],
  queryFn: async () =>
    (await api.get<LocalAcceptanceStatus>('/api/v1/dev/local-acceptance/status')).data,
  refetchInterval: 10_000,
})
</script>

<template>
  <main class="dashboard local-acceptance">
    <header class="page-heading">
      <div>
        <p class="eyebrow">Development only</p>
        <h1>ALLWASHING LOCAL ACCEPTANCE</h1>
        <p class="dashboard-subtitle">Live, non-sensitive readiness for the local product stack.</p>
      </div>
      <button type="button" :disabled="statusQuery.isFetching.value" @click="statusQuery.refetch()">
        Refresh
      </button>
    </header>

    <section v-if="statusQuery.isError.value" class="panel data-state error-state">
      Backend readiness is unavailable. The dashboard never exposes credentials or diagnostics codes.
    </section>

    <template v-if="statusQuery.data.value">
      <section class="acceptance-grid" aria-label="Service readiness">
        <article v-for="(value, name) in statusQuery.data.value.services" :key="name" class="panel">
          <span>{{ name }}</span><strong class="acceptance-pass">{{ value }}</strong>
        </article>
      </section>

      <section class="panel acceptance-section">
        <p class="eyebrow">Providers</p>
        <div class="acceptance-list">
          <div v-for="(value, name) in statusQuery.data.value.providers" :key="name">
            <span>{{ name }}</span><strong>{{ value }}</strong>
          </div>
        </div>
      </section>

      <section class="panel acceptance-section">
        <p class="eyebrow">Deterministic demo catalog</p>
        <div class="acceptance-list">
          <div><span>Washes</span><strong>{{ statusQuery.data.value.demo.washes }}</strong></div>
          <div v-for="plan in statusQuery.data.value.demo.plans" :key="plan">
            <span>{{ plan }} access</span>
            <strong>{{ statusQuery.data.value.demo.by_plan[plan] ?? 0 }}</strong>
          </div>
        </div>
      </section>

      <section class="panel acceptance-section">
        <p class="eyebrow">Local URLs</p>
        <div class="acceptance-links">
          <a v-for="(url, name) in statusQuery.data.value.urls" :key="name" :href="url">{{ name }} — {{ url }}</a>
        </div>
      </section>

      <section class="panel acceptance-section">
        <p class="eyebrow">Last automated acceptance</p>
        <div class="acceptance-list">
          <div v-for="(value, name) in statusQuery.data.value.acceptance" :key="name">
            <span>{{ name }}</span><strong class="acceptance-pass">{{ value }}</strong>
          </div>
        </div>
      </section>

      <p class="muted">Environment: {{ statusQuery.data.value.environment }}. No secrets, OTPs, JWTs, or card tokens are shown.</p>
    </template>
  </main>
</template>
