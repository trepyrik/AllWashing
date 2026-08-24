import { api } from '@/api/client'
import type {
  CarWash,
  CarWashCreatePayload,
  CarWashOverview,
  Company,
  CompanyCreatePayload,
  DashboardSummary,
  QrIssueResponse,
  Station,
  StationCreatePayload,
  Tariff,
  TariffCreatePayload,
} from '@/api/types'

export const ownerApi = {
  async dashboard(): Promise<DashboardSummary> {
    return (await api.get<DashboardSummary>('/api/v1/owner/dashboard')).data
  },

  async companies(): Promise<Company[]> {
    return (await api.get<Company[]>('/api/v1/owner/companies')).data
  },

  async carWashes(): Promise<CarWashOverview[]> {
    return (await api.get<CarWashOverview[]>('/api/v1/owner/car-washes')).data
  },

  async createCompany(payload: CompanyCreatePayload): Promise<Company> {
    return (await api.post<Company>('/api/v1/owner/companies', payload)).data
  },

  async createCarWash(payload: CarWashCreatePayload): Promise<CarWash> {
    return (await api.post<CarWash>('/api/v1/owner/car-washes', payload)).data
  },

  async createStation(carWashId: string, payload: StationCreatePayload): Promise<Station> {
    return (
      await api.post<Station>(`/api/v1/owner/car-washes/${carWashId}/stations`, payload)
    ).data
  },

  async createTariff(carWashId: string, payload: TariffCreatePayload): Promise<Tariff> {
    return (
      await api.post<Tariff>(`/api/v1/owner/car-washes/${carWashId}/tariffs`, payload)
    ).data
  },

  async issueQr(stationId: string): Promise<QrIssueResponse> {
    return (
      await api.post<QrIssueResponse>(`/api/v1/owner/stations/${stationId}/qr`)
    ).data
  },
}
