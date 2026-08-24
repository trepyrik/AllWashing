import { beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '@/api/client'
import { subscriptionAdminApi } from '@/api/subscriptions'

describe('subscription admin API', () => {
  beforeEach(() => vi.restoreAllMocks())

  it('updates only server-owned plan configuration endpoint', async () => {
    const patch = vi.spyOn(api, 'patch').mockResolvedValue({ data: { id: 'plus' } })
    await subscriptionAdminApi.updatePlan('plus', {
      price_minor: 2990,
      is_active: true,
      provider_account_id: 'account',
    })
    expect(patch).toHaveBeenCalledWith('/api/v1/admin/subscriptions/plans/plus', {
      price_minor: 2990,
      is_active: true,
      provider_account_id: 'account',
    })
  })

  it('replaces configurable wash assignments explicitly', async () => {
    const put = vi.spyOn(api, 'put').mockResolvedValue({ data: undefined })
    await subscriptionAdminApi.replaceAssignments('free', ['wash-1', 'wash-2'])
    expect(put).toHaveBeenCalledWith('/api/v1/admin/subscriptions/plans/free/car-washes', {
      car_wash_ids: ['wash-1', 'wash-2'],
    })
  })
})
