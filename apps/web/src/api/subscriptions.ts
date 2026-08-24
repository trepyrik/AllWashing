import { api } from '@/api/client'
import type { CarWashOverview } from '@/api/types'

export type SubscriptionPlan = {
  id: string
  code: 'FREE' | 'PLUS' | 'MAX'
  name: string
  description: string
  price_minor: number
  currency: string
  duration_days: number
  is_active: boolean
  includes_all_washes: boolean
  sort_order: number
  included_wash_count: number
  provider_account_id: string | null
}

export type PaymentAccount = {
  id: string
  provider: string
  provider_mode: string
  external_merchant_id: string
  status: string
  company_id: string
  car_wash_id: string | null
}

export const subscriptionAdminApi = {
  async plans(): Promise<SubscriptionPlan[]> {
    return (await api.get<SubscriptionPlan[]>('/api/v1/admin/subscriptions/plans')).data
  },
  async accounts(): Promise<PaymentAccount[]> {
    return (await api.get<PaymentAccount[]>('/api/v1/admin/payment-provider-accounts')).data
  },
  async washes(): Promise<CarWashOverview[]> {
    return (await api.get<CarWashOverview[]>('/api/v1/owner/car-washes')).data
  },
  async assignments(planId: string): Promise<string[]> {
    return (await api.get<string[]>(`/api/v1/admin/subscriptions/plans/${planId}/car-washes`)).data
  },
  async updatePlan(planId: string, payload: Record<string, unknown>): Promise<SubscriptionPlan> {
    return (await api.patch<SubscriptionPlan>(`/api/v1/admin/subscriptions/plans/${planId}`, payload)).data
  },
  async replaceAssignments(planId: string, carWashIds: string[]): Promise<void> {
    await api.put(`/api/v1/admin/subscriptions/plans/${planId}/car-washes`, { car_wash_ids: carWashIds })
  },
}
