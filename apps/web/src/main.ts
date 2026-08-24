import { VueQueryPlugin } from '@tanstack/vue-query'
import { createPinia } from 'pinia'
import { createApp } from 'vue'

import App from './App.vue'
import { router } from './router'
import { useAuthStore } from './stores/auth'
import './style.css'

const pinia = createPinia()

window.addEventListener('allwashing:unauthorized', () => {
  useAuthStore(pinia).clear()
  void router.replace({ name: 'login', query: { expired: '1' } })
})

createApp(App).use(pinia).use(VueQueryPlugin).use(router).mount('#app')
