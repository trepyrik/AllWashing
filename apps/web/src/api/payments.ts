import { api } from '@/api/client'
import type { PaymentStatus, RefundStatus } from '@/api/types'

export const paymentAdminApi = {
  async payment(paymentId: string): Promise<PaymentStatus> {
    return (await api.get<PaymentStatus>(`/api/v1/payments/${paymentId}`)).data
  },

  async refunds(paymentId: string): Promise<RefundStatus[]> {
    return (await api.get<RefundStatus[]>(`/api/v1/admin/payments/${paymentId}/refunds`)).data
  },
}
