import { useState } from 'react'
import { Activity, Clock, FlaskConical } from 'lucide-react'
import { inr, num, pct, useApi, withContext } from '../api'
import ForecastAccuracy from '../components/ForecastAccuracy'
import SeriesDetail from '../components/SeriesDetail'
import type { Tone } from '../components/ui'
import { Badge, Card, DataState, Provenance, RiskPill, Segmented, Table } from '../components/ui'
import type { EvaluationData, ExpiryData, PageProps, RiskData, RiskRow } from '../types'

type Horizon = RiskData['horizon']
const HORIZONS: readonly Horizon[] = [7, 14, 30]
const CONFIDENCE_TONE: Record<NonNullable<RiskRow['confidence']>, Tone> = { HIGH: 'ok', MEDIUM: 'info', LOW: 'muted' }

/** The stockout probability of a row at the chosen horizon. */
const probabilityAt = (row: RiskRow, horizon: Horizon): number =>
  horizon === 7 ? row.p_stockout_7 : horizon === 14 ? row.p_stockout_14 : (row.p_stockout_30 ?? 0)

export default function Risk({ refreshKey, facility }: PageProps) {
  const [horizon, setHorizon] = useState<Horizon>(7)
  const [query, setQuery] = useState('')
  const [chosen, setChosen] = useState<{ facilityId: number; medicineId: number } | null>(null)
  const risk = useApi<RiskData>(withContext(`/api/risk?horizon=${horizon}`, facility), refreshKey)
  const expiry = useApi<ExpiryData>(withContext('/api/expiry', facility), refreshKey)
  const backtest = useApi<EvaluationData>('/api/forecast-evaluation')
  const rows = (risk.data?.rows ?? []).filter((row) =>
    `${row.facility} ${row.medicine}`.toLowerCase().includes(query.toLowerCase()),
  )
  const selected =
    rows.find((row) => row.facility_id === chosen?.facilityId && row.medicine_id === chosen.medicineId) ?? rows[0]
  const evaluation = backtest.data
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Stockout risk & expiry</h1>
          <p className="muted">
            Monte Carlo over 1,000 demand paths per facility × medicine, first-expiry-first-out batch use, supplier
            delay noise.
          </p>
        </div>
        <Provenance meta={risk.meta} />
      </div>
      <div className="grid-2-1">
        <Card
          title="Stockout probability by facility and medicine"
          icon={Activity}
          action={
            <Segmented
              label="Prediction horizon"
              value={horizon}
              onChange={setHorizon}
              options={HORIZONS.map((days) => ({ value: days, label: `${days} days` }))}
            />
          }
        >
          <label htmlFor="risk-filter" className="field-label">
            Filter by facility or medicine
          </label>
          <input
            id="risk-filter"
            className="search"
            type="search"
            placeholder="e.g. Amoxicillin or Kalpi"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
            }}
          />
          <p className="sr-only" aria-live="polite">
            {rows.length} rows shown
          </p>
          <DataState
            loading={risk.loading}
            error={risk.error}
            reload={risk.reload}
            empty={!rows.length}
            emptyText="No rows match your filter."
          >
            <div className="scroll" tabIndex={0} role="region" aria-label="Stockout probability table, scrollable">
              <Table
                caption={`Stockout probability within ${horizon} days, highest first. Choose Details to see why.`}
                wrap={false}
                columns={[
                  'Facility',
                  'Medicine',
                  'Usable',
                  'Demand/day',
                  'Days',
                  `P(≤${horizon}d)`,
                  'Confidence',
                  'Flags',
                  'Details',
                ]}
              >
                {rows.slice(0, 60).map((row) => {
                  const isChosen = selected?.facility_id === row.facility_id && selected.medicine_id === row.medicine_id
                  return (
                    <tr key={`${row.facility_id}-${row.medicine_id}`} className={isChosen ? 'sel' : ''}>
                      <td>{row.facility}</td>
                      <td>{row.medicine}</td>
                      <td>{num(row.usable_stock)}</td>
                      <td>{num(row.mean_daily_demand, 1)}</td>
                      <td>{num(row.days_of_stock, 1)}</td>
                      <td>
                        <RiskPill probability={probabilityAt(row, horizon)} />
                      </td>
                      <td>
                        <Badge tone={CONFIDENCE_TONE[row.confidence ?? 'LOW']}>{row.confidence}</Badge>
                      </td>
                      <td>
                        {row.anomaly && <Badge tone="critical">Spike</Badge>}{' '}
                        {(row.projected_waste_units ?? 0) > 0 && <Badge tone="warning">Expiry</Badge>}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn small"
                          aria-pressed={isChosen}
                          aria-label={`Details for ${row.medicine} at ${row.facility}`}
                          onClick={() => {
                            setChosen({ facilityId: row.facility_id, medicineId: row.medicine_id })
                          }}
                        >
                          Details
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </Table>
            </div>
          </DataState>
        </Card>
        <SeriesDetail row={selected} />
      </div>
      <div className="grid-2-1">
        <Card
          title="Batches at risk of expiring unused (first-expiry-first-out projection)"
          icon={Clock}
          action={
            expiry.data && (
              <span className="muted small">
                Total projected waste {num(expiry.data.total_waste_units)} units · {inr(expiry.data.total_waste_value)}
              </span>
            )
          }
        >
          <DataState
            loading={expiry.loading}
            error={expiry.error}
            reload={expiry.reload}
            empty={!expiry.data?.rows.length}
            emptyText="No batches expire within 180 days for this view."
          >
            <div className="scroll short" tabIndex={0} role="region" aria-label="Expiring batches table, scrollable">
              <Table
                caption="Batches expiring within 180 days"
                wrap={false}
                columns={['Facility', 'Medicine', 'Batch', 'Qty', 'Expires', 'Will be used', 'Projected waste']}
              >
                {expiry.data?.rows.map((batch) => (
                  <tr key={batch.batch_id} className={batch.projected_waste > 0 ? 'warn-row' : ''}>
                    <td>{batch.facility}</td>
                    <td>{batch.medicine}</td>
                    <td>{batch.batch_no}</td>
                    <td>{num(batch.quantity)}</td>
                    <td>
                      {batch.expiry_date} ({batch.days_to_expiry} days)
                    </td>
                    <td>{num(batch.projected_use)}</td>
                    <td>
                      {batch.projected_waste > 0 ? (
                        <strong className="warn">
                          {num(batch.projected_waste)} · {inr(batch.waste_value)}
                        </strong>
                      ) : (
                        'None'
                      )}
                    </td>
                  </tr>
                ))}
              </Table>
            </div>
          </DataState>
        </Card>
        <Card title="Forecast method evaluation (backtest)" icon={FlaskConical}>
          <DataState loading={backtest.loading} error={backtest.error} reload={backtest.reload}>
            {evaluation && (
              <>
                <Table
                  caption="Backtest error by forecasting method; the starred method is used"
                  columns={['Method', 'MAE', 'WAPE', 'MASE']}
                >
                  {evaluation.methods.map((score) => (
                    <tr key={score.method} className={score.method === evaluation.champion ? 'sel' : ''}>
                      <th scope="row">
                        {score.method}
                        {score.method === evaluation.champion && <span aria-label=" (used by the pipeline)"> ★</span>}
                      </th>
                      <td>{score.mae}</td>
                      <td>{pct(score.wape)}</td>
                      <td>{score.mase}</td>
                    </tr>
                  ))}
                </Table>
                <ForecastAccuracy accuracy={evaluation.accuracy} />
                <p className="muted small">
                  Rolling origin: {evaluation.origins} weekly cut-offs × {evaluation.horizon_days}-day horizon over{' '}
                  {evaluation.series} series. {evaluation.note}
                </p>
              </>
            )}
          </DataState>
        </Card>
      </div>
    </>
  )
}
