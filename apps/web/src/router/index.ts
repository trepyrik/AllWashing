import { createRouter, createWebHistory } from 'vue-router'
import OwnerLayout from '@/layouts/OwnerLayout.vue'
import DashboardView from '@/views/DashboardView.vue'
import EquipmentView from '@/views/EquipmentView.vue'
import ClientQrView from '@/views/ClientQrView.vue'
import LoginView from '@/views/LoginView.vue'
import LocalAcceptanceView from '@/views/LocalAcceptanceView.vue'
import ObjectsView from '@/views/ObjectsView.vue'
import ModerationView from '@/views/ModerationView.vue'
import PaymentStatusView from '@/views/PaymentStatusView.vue'
import PaymentReturnView from '@/views/PaymentReturnView.vue'
import SubscriptionsView from '@/views/SubscriptionsView.vue'
import { useAuthStore } from '@/stores/auth'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/owner' },
    { path: '/login', name: 'login', component: LoginView },
    { path: '/local-acceptance', name: 'local-acceptance', component: LocalAcceptanceView },
    { path: '/q/:token', name: 'client-qr', component: ClientQrView },
    { path: '/payments/return', name: 'payment-return', component: PaymentReturnView },
    {
      path: '/owner',
      component: OwnerLayout,
      meta: { requiresAuth: true },
      children: [
        { path: '', name: 'owner', component: DashboardView },
        { path: 'objects', name: 'owner-objects', component: ObjectsView },
        { path: 'equipment', name: 'owner-equipment', component: EquipmentView },
        { path: 'moderation', name: 'owner-moderation', component: ModerationView },
        { path: 'payments', name: 'admin-payments', component: PaymentStatusView, meta: { adminOnly: true } },
        { path: 'subscriptions', name: 'admin-subscriptions', component: SubscriptionsView, meta: { adminOnly: true } },
      ],
    },
    { path: '/admin', redirect: '/owner' },
  ],
})

router.beforeEach((to) => {
  const auth = useAuthStore()
  if (to.meta.requiresAuth && !auth.isAuthenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.meta.adminOnly && !['PLATFORM_ADMIN', 'SUPER_ADMIN'].includes(auth.user?.role ?? '')) {
    return { name: 'owner' }
  }
  if (to.name === 'login' && auth.isAuthenticated) {
    return { name: 'owner' }
  }
  return true
})
