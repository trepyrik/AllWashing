import { api } from '@/api/client'
import type { QrResolveResponse } from '@/api/types'

export const publicApi = {
  async resolveQr(token: string): Promise<QrResolveResponse> {
    return (await api.get<QrResolveResponse>(`/api/v1/qr/${token}`)).data
  },
}
