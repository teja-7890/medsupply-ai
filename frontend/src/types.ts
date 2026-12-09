/**
 * Types of the API payloads the app renders. They mirror the FastAPI responses in `backend/app/api`,
 * so a change on either side shows up as a type error instead of a blank screen.
 */

/** A probability between 0 and 1. */
export type Probability = number

/** An ISO date (YYYY-MM-DD) or date-time string. */
export type IsoDate = string

export type Urgency = 'URGENT' | 'ROUTINE'
export type RecommendationType = 'TRANSFER' | 'EMERGENCY_PROCURE' | 'EXPIRY_ACTION'
export type RecommendationStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXECUTED'
export type Ven = 'V' | 'E' | 'N'

/** Who the data was computed for: the district officer, or one facility's in-charge. */
export interface UserContext {
  role: 'district' | 'facility'
  label: string
  facility_id?: number | null
  facility_code?: string
  facility_name?: string
}

/** Provenance that wraps every response. */
export interface Meta {
  run_id: number
  scenario: string
  generated_at: string
  as_of: IsoDate
  context?: UserContext
}

export interface Envelope<T> extends Meta {
  data: T
}

export interface Facility {
  id: number
  code: string
  name: string
  type: 'WAREHOUSE' | 'DISTRICT_HOSPITAL' | 'CHC' | 'PHC'
  lat: number
  lon: number
}

export interface Medicine {
  id: number
  code: string
  name: string
  category: string
  unit_cost: number
  ven: Ven
  pack_size: number
  cold_chain: number
}

export interface MetaData {
  facilities: (Facility & { demand_mult: number; has_cold_chain: number })[]
  medicines: Medicine[]
  champion: string
  seed: number
  disclaimer: string
}

export interface Driver {
  factor: string
  weight: number
  text: string
}

/** One facility x medicine row of the risk table. */
export interface RiskRow {
  facility_id: number
  medicine_id: number
  facility: string
  medicine: string
  facility_code?: string
  ven?: Ven
  category?: string
  stock_on_hand?: number
  usable_stock?: number
  mean_daily_demand?: number
  days_of_stock: number | null
  p_stockout_7: Probability
  p_stockout_14: Probability
  p_stockout_30?: Probability
  expected_stockout_date?: IsoDate | null
  projected_waste_units?: number
  projected_waste_value?: number
  confidence?: 'HIGH' | 'MEDIUM' | 'LOW'
  anomaly?: boolean
  backtest_wape?: number | null
  drivers?: Driver[]
  forecast?: number[]
  stock_p10?: number[]
  stock_p50?: number[]
  stock_p90?: number[]
}

export interface RiskData {
  rows: RiskRow[]
  horizon: 7 | 14 | 30
  method: { champion: string; paths: number; horizon_days: number }
}

export interface SeriesData {
  history: { date: IsoDate; qty: number; stocked_out: number }[]
  risk: RiskRow
}

export interface MapFacility extends Facility {
  max_p7: Probability
  at_risk: number
  donor_units?: number
  waste_value?: number
}

export interface Route {
  from_id: number
  to_id: number
  quantity: number
  medicine_id?: number
}

export interface Impact {
  recipient_p7?: [Probability, Probability]
  recipient_p30?: [Probability, Probability]
  donor_p14?: [Probability, Probability]
  donor_p30?: [Probability, Probability]
  waste_avoided_units?: number
  waste_avoided_value?: number
  transfer_cost?: number
  order_cost?: number
  premium?: number
  quantity?: number
  waste_units?: number
  waste_value?: number
}

/** An explained recommendation: what, why, the action, the risk of doing nothing, and its impact. */
export interface Recommendation {
  id: string
  type: RecommendationType
  status: RecommendationStatus
  priority: number
  title: string
  medicine_id?: number
  facility_ids?: number[]
  what: string
  why: string[]
  affected?: string[]
  action: string
  your_action?: string
  if_no_action: string
  impact: Impact
  constraints?: string
  engine: string
}

export interface Kpis {
  medicines_tracked: number
  facilities: number
  at_risk_7d: number
  at_risk_14d: number
  expiring_30d_batches: number
  expiring_30d_units: number
  projected_waste_value: number
  suggested_transfers: number
  urgent_orders: number
  pending_recommendations: number
}

export interface OverviewData {
  kpis: Kpis
  top_risks: RiskRow[]
  facilities: MapFacility[]
  routes_proposed: Route[]
  recommendations: Recommendation[]
}

export interface BriefingAction {
  rec_id: string
  type: RecommendationType
  priority: number
  text: string
  title: string
}

export interface BriefingData {
  role: string
  headline: string
  actions: BriefingAction[]
  stats: {
    critical: number
    watch: number
    pending_decisions: number
    urgent_orders: number
    routine_orders: number
    projected_waste_value: number
  }
  watch_list: { facility: string; medicine: string; p_stockout_14: Probability }[]
}

export interface TransferBatch {
  batch_id: number
  batch_no: string
  quantity: number
  expiry_day: number
  expiry_date: IsoDate
}

export interface Transfer {
  id: string
  medicine_id: number
  from_id: number
  to_id: number
  from_name: string
  to_name: string
  medicine: string
  quantity: number
  batches: TransferBatch[]
  distance_km: number
  eta_hours: number
  cost: number
  rescued_units: number
  rescued_value: number
  donor_stock_before: number
  donor_stock_after: number
  donor_reserve: number
  recipient_stock_before: number
  recipient_stock_after: number
  recipient_p7_before: Probability
  recipient_p7_after: Probability
  recipient_p14_before: Probability
  recipient_p14_after: Probability
  donor_p14_before: Probability
  donor_p14_after: Probability
  binding: { kind: string; facility_id: number; detail: string }[]
}

export interface RedistributionData {
  transfers: Transfer[]
  unmet: { facility: string; medicine: string; units: number; reason: string }[]
  solver: string
}

export interface PurchaseOrder {
  facility_id: number
  medicine_id: number
  facility: string
  medicine: string
  usable_stock: number
  on_order: number
  inbound_transfers: number
  outbound_transfers: number
  transfer_block: string | null
  mean_daily_demand: number
  p_stockout_before_delivery: Probability
  expected_arrival: IsoDate
  reorder_point: number
  order_up_to: number
  position: number
  quantity: number
  supplier: string
  lead_days: number
  unit_price: number
  cost: number
  urgency: Urgency
  service_level: number
  premium: number
}

export interface ProcurementData {
  rows: PurchaseOrder[]
  total_cost: number
  urgent: number
}

export interface ExpiryRow {
  batch_id: number
  facility: string
  medicine: string
  batch_no: string
  quantity: number
  expiry_date: IsoDate
  days_to_expiry: number
  projected_use: number
  projected_waste: number
  waste_value: number
}

export interface ExpiryData {
  rows: ExpiryRow[]
  total_waste_units: number
  total_waste_value: number
  method: string
}

export interface AuditEntry {
  id: number
  recommendation_id: string
  event: string
  actor: string
  note: string
  at: string
}

export interface ForecastMethod {
  method: string
  mae: number
  wape: number | null
  mase: number | null
}

export interface CalibrationBin {
  range: string
  cases: number
  predicted: Probability
  observed: Probability
}

export interface Accuracy {
  champion: string
  champion_wape: number
  noise_floor_wape: number
  gap_to_floor: number
  interval_coverage: Probability
  interval_nominal: Probability
  stockout_calibration: {
    cases: number
    brier: number
    no_skill_brier: number
    brier_skill_score: number
    bins: CalibrationBin[]
  }
}

export interface EvaluationData {
  methods: ForecastMethod[]
  champion: string
  origins: number
  horizon_days: number
  series: number
  accuracy: Accuracy
  note: string
}

/** A what-if transform, exactly as the backend schema accepts it. */
export type Transform =
  | { type: 'demand'; multiplier: number; facility_codes?: string[]; medicine_codes?: string[]; categories?: string[] }
  | { type: 'supplier_delay'; days: number; supplier_ids?: number[] }
  | { type: 'stock_loss'; fraction: number; facility_codes?: string[] }
  | { type: 'closure'; facility_code: string }

export interface Preset {
  id: string
  name: string
  transforms: Transform[]
}

export interface PolicyResult {
  policy: string
  expected_stockout_days: number
  expected_unmet_units: number
  series_at_risk: number
  facilities_at_risk: number
  projected_waste_units: number
  projected_waste_value: number
  cost: number
  transfers: number
  emergency_orders: number
  stockout_days_prevented: number
}

export interface SimulationData {
  scenario: string
  note: string
  policies: PolicyResult[]
  /** The simulation returns only the columns needed for its "most affected items" table. */
  top_risks: Pick<
    RiskRow,
    'facility' | 'medicine' | 'p_stockout_7' | 'p_stockout_14' | 'days_of_stock' | 'mean_daily_demand'
  >[]
  transfers: Pick<Transfer, 'from_name' | 'to_name' | 'medicine' | 'quantity'>[]
}

/** Props every page receives from the app shell. `facility` is '' for the district view. */
export interface PageProps {
  refreshKey: number
  facility: string
  onChange: (message?: string) => void
  go: (page: string) => void
}
