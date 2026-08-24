import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '@/api/client'
import { paymentAdminApi } from '@/api/payments'

describe('paymentAdminApi', () => {
  afterEach(() => vi.restoreAllMocks())

  it('uses the authorized payment status endpoint', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue({ data: { payment_id: 'payment', status: 'MANUAL_REVIEW' } })
    const result = await paymentAdminApi.payment('payment')
    expect(get).toHaveBeenCalledWith('/api/v1/payments/payment')
    expect(result.status).toBe('MANUAL_REVIEW')
  })

  it('uses the read-only admin refund endpoint', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue({ data: [] })
    await expect(paymentAdminApi.refunds('payment')).resolves.toEqual([])
    expect(get).toHaveBeenCalledWith('/api/v1/admin/payments/payment/refunds')
  })
})
