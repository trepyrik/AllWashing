import { api } from '@/api/client'
import type {
  CarWash,
  CarWashCreatePayload,
  CarWashOverview,
  Company,
  CompanyCreatePayload,
  DashboardSummary,
  EquipmentOperational,
  ModerationRequest,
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

  async equipment(): Promise<EquipmentOperational[]> {
    return (await api.get<EquipmentOperational[]>('/api/v1/owner/equipment')).data
  },

  async adminEquipment(): Promise<EquipmentOperational[]> {
    return (await api.get<EquipmentOperational[]>('/api/v1/admin/owner/equipment')).data
  },

  async catalog(): Promise<CarWash[]> {
    return (await api.get<CarWash[]>('/api/v1/owner/catalog')).data
  },

  async claimCatalog(carWashId: string, companyId: string | null, note: string): Promise<ModerationRequest> {
    return (await api.post<ModerationRequest>(`/api/v1/owner/catalog/${carWashId}/claim`, {
      company_id: companyId,
      note: note || null,
    })).data
  },

  async moderation(): Promise<ModerationRequest[]> {
    return (await api.get<ModerationRequest[]>('/api/v1/owner/moderation')).data
  },

  async submitCarWash(carWashId: string, note: string): Promise<ModerationRequest> {
    return (await api.post<ModerationRequest>(`/api/v1/owner/car-washes/${carWashId}/submit`, {
      note: note || null,
    })).data
  },

  async adminModeration(): Promise<ModerationRequest[]> {
    return (await api.get<ModerationRequest[]>('/api/v1/admin/owner/moderation')).data
  },

  async reviewModeration(requestId: string, decision: 'approve' | 'reject', note: string): Promise<ModerationRequest> {
    return (await api.post<ModerationRequest>(`/api/v1/admin/owner/moderation/${requestId}/${decision}`, {
      note: note || null,
    })).data
  },
}
