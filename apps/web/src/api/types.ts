export type DashboardSummary = {
  car_washes_count: number
  stations_count: number
  available_stations_count: number
  gmv_minor: number
  errors_count: number
}

export type Company = {
  id: string
  name: string
  legal_name: string | null
  tax_id: string | null
  status: string
}

export type Station = {
  id: string
  number: number
  name: string | null
  status: string
  active_tariff_version_id: string | null
  supports_add_credit?: boolean
  equipment_status?: string
  equipment_config?: Record<string, string | number | boolean | null>
  last_seen_at?: string | null
}

export type TariffRate = {
  program_id: string
  program_code: string
  program_name: string
  price_minor_per_minute: number
  billing_interval_ms: number
}

export type Tariff = {
  id: string
  version: number
  status: string
  effective_from: string | null
  rates: TariffRate[]
}

export type CarWash = {
  id: string
  name: string
  city: string
  address: string
  latitude: number
  longitude: number
  is_open_24_7: boolean
  minimum_price_minor: number
  distance_meters: number | null
  company_id?: string | null
  lifecycle_status?: string
  is_integrated?: boolean
  opening_hours?: string | null
  phone?: string | null
  website?: string | null
}

export type CarWashOverview = {
  car_wash: CarWash
  stations: Station[]
  tariff: Tariff | null
}

export type CompanyCreatePayload = {
  name: string
  legal_name: string | null
  tax_id: string | null
}

export type CarWashCreatePayload = {
  company_id: string
  name: string
  city: string
  address: string
  latitude: number
  longitude: number
  is_open_24_7: boolean
  minimum_price_minor: number
  opening_hours?: string | null
  phone?: string | null
  website?: string | null
}

export type StationCreatePayload = {
  number: number
  name: string | null
  controller_station_id: string | null
}

export type ProgramRateInput = {
  code: string
  name: string
  price_minor_per_minute: number
  controller_program_id: string | null
}

export type TariffCreatePayload = {
  name: string
  rates: ProgramRateInput[]
}

export type QrIssueResponse = {
  token: string
  version: number
  url: string
}

export type QrResolveResponse = {
  qr_version: number
  car_wash: CarWash
  station: Station
  tariff: Tariff | null
  allowed_top_up_amounts_minor: number[]
}

export type EquipmentOperational = {
  station_id: string
  car_wash_id: string
  station_number: number
  station_name: string | null
  controller_station_id: string | null
  gateway_id: string | null
  gateway_status: string
  controller_status: string
  station_status: string
  last_heartbeat_at: string | null
  last_command: {
    command_id: string
    operation: string
    status: string
    outcome: string | null
    wash_session_id: string
    created_at: string
    executed_at: string | null
    last_error: string | null
  } | null
}

export type ModerationRequest = {
  id: string
  car_wash_id: string
  company_id: string
  request_type: string
  status: string
  note: string | null
  review_note: string | null
  created_at: string
  reviewed_at: string | null
}

export type PaymentStatus = {
  payment_id: string
  status: string
  amount_minor: number
  bonus_amount_minor: number
  card_amount_minor: number
  currency: string
  checkout_url: string | null
  expires_at: string | null
  failure_reason: string | null
  support_reference_id: string | null
}

export type RefundStatus = {
  id: string
  payment_id: string
  amount_minor: number
  currency: string
  reason_code: string
  reason_text: string | null
  status: string
  approved_at: string | null
  cancelled_at: string | null
  created_at: string
  updated_at: string
}
