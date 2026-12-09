import { AlertTriangle, ArrowRightLeft, Clock, MapPin, Pill, Sparkles, TrendingDown } from 'lucide-react'
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { inr, num, pct, useApi, withContext } from '../api'
import { axisTick, GRID_STROKE, TOOLTIP_STYLE, WIDE_MARGIN } from '../chartTheme'
import Briefing from '../components/Briefing'
import FacilityMap from '../components/FacilityMap'
import { Card, DataState, Kpi, Provenance, RiskPill, Table } from '../components/ui'
import type { OverviewData, PageProps, RecommendationType } from '../types'

const LINE_COLORS = ['#ff5470', '#38bdf8', '#c4b5fd']
const DASHES = [undefined, '6 3', '2 3'] // lines differ by pattern as well as colour

/** Where each kind of recommendation is acted on, and the button text that leads there. */
const NEXT_STEP: Record<RecommendationType, { page: string; verb: string }> = {
  TRANSFER: { page: 'redistribution', verb: 'View plan' },
  EMERGENCY_PROCURE: { page: 'procurement', verb: 'Review order' },
  EXPIRY_ACTION: { page: 'risk', verb: 'Inspect' },
}

export default function Overview({ go, refreshKey, facility }: PageProps) {
  const { loading, error, data, meta, reload } = useApi<OverviewData>(
    withContext('/api/overview', facility),
    refreshKey,
  )
  return (
    <>
      <div className="hero">
        <div>
          <h1>The Last-Mile Healthcare Crisis</h1>
          <p>Predicting essential-medicine stockouts before they happen, and recommending the cheapest safe fix.</p>
        </div>
        <Provenance meta={meta} />
      </div>
      <Briefing facility={facility} refreshKey={refreshKey} go={go} />
      <DataState loading={loading} error={error} reload={reload}>
        {data && <OverviewBody data={data} go={go} />}
      </DataState>
    </>
  )
}

function OverviewBody({ data, go }: { data: OverviewData; go: PageProps['go'] }) {
  const kpis = data.kpis
  const days = Array.from({ length: 15 }, (_, day) => day)
  const chart = days.map((day) => {
    const row: Record<string, string | number | undefined> = { day: day === 0 ? 'Today' : `Day ${day}` }
    data.top_risks.forEach((item, index) => {
      row[`s${index}`] = item.stock_p50?.[day]
    })
    return row
  })
  const series = data.top_risks.map((item) => `${item.medicine.split(' ')[0]} at ${item.facility}`)
  return (
    <>
      <section aria-label="Key figures" className="kpis">
        <Kpi
          icon={Pill}
          label="Medicines tracked"
          value={kpis.medicines_tracked}
          sub={`${kpis.facilities} facilities`}
        />
        <Kpi
          icon={AlertTriangle}
          tone="critical"
          label="At risk of stockout (≤ 7 days)"
          value={kpis.at_risk_7d}
          sub={`${kpis.at_risk_14d} within 14 days`}
        />
        <Kpi
          icon={Clock}
          tone="warning"
          label="Batches expiring (≤ 30 days)"
          value={kpis.expiring_30d_batches}
          sub={`${num(kpis.expiring_30d_units)} units · ${inr(kpis.projected_waste_value)} projected waste`}
        />
        <Kpi
          icon={ArrowRightLeft}
          tone="ok"
          label="Suggested transfers"
          value={kpis.suggested_transfers}
          sub={`${kpis.urgent_orders} urgent order(s)`}
        />
      </section>
      <div className="grid-3">
        <Card title="Projected stock: top at-risk items (median of 1,000 paths)" icon={TrendingDown}>
          <DataState empty={!data.top_risks.length} emptyText="No medicine is at risk for this view.">
            <figure>
              <div
                role="img"
                aria-label={`Line chart of projected stock over 14 days for ${series.join('; ')}. The same values are in the table below.`}
              >
                <ResponsiveContainer width="100%" height={260}>
                  <LineChart data={chart} margin={WIDE_MARGIN}>
                    <CartesianGrid stroke={GRID_STROKE} vertical={false} />
                    <XAxis dataKey="day" tick={axisTick(12)} interval={2} />
                    <YAxis tick={axisTick(12)} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <ReferenceLine y={0} stroke="#ff5470" strokeDasharray="4 4" />
                    {data.top_risks.map((item, index) => (
                      <Line
                        key={item.facility_id * 100 + item.medicine_id}
                        type="monotone"
                        dataKey={`s${index}`}
                        name={series[index]}
                        stroke={LINE_COLORS[index]}
                        strokeWidth={2}
                        strokeDasharray={DASHES[index]}
                        dot={false}
                        isAnimationActive={false}
                      />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <figcaption className="chips">
                {data.top_risks.map((item, index) => (
                  <span key={series[index]} className="chip" style={{ borderColor: LINE_COLORS[index] }}>
                    {series[index]}:{' '}
                    {item.expected_stockout_date ? `stockout ~${item.expected_stockout_date}` : 'no stockout expected'}{' '}
                    · P(≤7d) {pct(item.p_stockout_7)}
                  </span>
                ))}
              </figcaption>
              <details className="data-table">
                <summary>Show chart data as a table</summary>
                <Table
                  caption="Projected median stock (units) by day"
                  captionHidden={false}
                  columns={['Day', ...series]}
                >
                  {days.map((day) => (
                    <tr key={day}>
                      <th scope="row">{day === 0 ? 'Today' : `Day ${day}`}</th>
                      {data.top_risks.map((item) => (
                        <td key={item.facility_id * 100 + item.medicine_id}>{num(item.stock_p50?.[day])}</td>
                      ))}
                    </tr>
                  ))}
                </Table>
              </details>
            </figure>
          </DataState>
        </Card>
        <Card
          title="Facility network"
          icon={MapPin}
          action={
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                go('redistribution')
              }}
            >
              View transfers
            </button>
          }
        >
          <FacilityMap facilities={data.facilities} routes={data.routes_proposed} />
          <p className="legend">
            <span className="dot critical" aria-hidden="true" /> High risk (≥ 50% within 7 days)
            <span className="dot warning" aria-hidden="true" /> Medium (≥ 20%)
            <span className="dot ok" aria-hidden="true" /> Low · dashed arrows = proposed transfers
          </p>
        </Card>
        <Card
          title="Recommendations"
          icon={Sparkles}
          action={
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                go('decisions')
              }}
            >
              View all
            </button>
          }
        >
          <DataState empty={!data.recommendations.length} emptyText="No pending recommendations for this view.">
            <ul className="mini-recs">
              {data.recommendations.map((item) => {
                const { page: target, verb } = NEXT_STEP[item.type]
                return (
                  <li key={item.id} className={`mini-rec mini-${item.type.toLowerCase()}`}>
                    <div>
                      <p className="mini-title">{item.title}</p>
                      <p>{item.your_action ?? item.what}</p>
                    </div>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        go(target)
                      }}
                      aria-label={`${verb}: ${item.title}`}
                    >
                      {verb}
                    </button>
                  </li>
                )
              })}
            </ul>
          </DataState>
        </Card>
      </div>
      <Card title="Highest stockout risks right now">
        <DataState empty={!data.top_risks.length} emptyText="No medicine is at risk for this view.">
          <Table
            caption="Highest stockout risks"
            columns={['Facility', 'Medicine', 'Days of stock', 'P(≤7d)', 'P(≤14d)', 'Expected stockout']}
          >
            {data.top_risks.map((item) => (
              <tr key={item.facility_id * 100 + item.medicine_id}>
                <td>{item.facility}</td>
                <td>{item.medicine}</td>
                <td>{num(item.days_of_stock, 1)}</td>
                <td>
                  <RiskPill probability={item.p_stockout_7} />
                </td>
                <td>
                  <RiskPill probability={item.p_stockout_14} />
                </td>
                <td>{item.expected_stockout_date ?? '> 30 days'}</td>
              </tr>
            ))}
          </Table>
        </DataState>
      </Card>
    </>
  )
}
