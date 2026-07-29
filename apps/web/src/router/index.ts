import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from '@/views/DashboardView.vue'
import LoginView from '@/views/LoginView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/owner' },
    { path: '/login', component: LoginView },
    { path: '/owner', component: DashboardView },
    { path: '/admin', component: DashboardView },
  ],
})
