import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { num, pct, useApi } from '../api'
import { axisTick, COMPACT_MARGIN, GRID_STROKE, SERIES_COLORS, TOOLTIP_STYLE } from '../chartTheme'
import type { RiskRow, SeriesData } from '../types'
import { Card, RiskPill } from './ui'

/** Why one facility x medicine is at risk: probabilities, computed drivers, demand history and projected stock. */
export default function SeriesDetail({ row = null }: { row?: RiskRow | null }) {
  const series = useApi<SeriesData>(row ? `/api/series/${row.facility_id}/${row.medicine_id}` : '/api/health')
  if (!row)
    return (
      <Card title="Details">
        <p className="state">Choose Details on a row to see why it is at risk.</p>
      </Card>
    )
  const history = (series.data?.history ?? [])
    .slice(-30)
    .map((day) => ({ day: day.date.slice(5), demand: day.stocked_out ? null : day.qty }))
  const forecast = (row.forecast ?? []).slice(0, 14).map((value, ahead) => ({ day: `+${ahead}`, forecast: value }))
  return (
    <Card title={`${row.medicine} · ${row.facility}`}>
      <div aria-live="polite">
        <dl className="probs">
          <div>
            <dt>Within 7 days</dt>
            <dd>
              <RiskPill probability={row.p_stockout_7} />
            </dd>
          </div>
          <div>
            <dt>Within 14 days</dt>
            <dd>
              <RiskPill probability={row.p_stockout_14} />
            </dd>
          </div>
          <div>
            <dt>Within 30 days</dt>
            <dd>
              <RiskPill probability={row.p_stockout_30 ?? 0} />
            </dd>
          </div>
        </dl>
        <p className="small">
          Expected stockout: <strong>{row.expected_stockout_date ?? 'none within 30 days'}</strong> · confidence{' '}
          <strong>{row.confidence}</strong>
          {row.backtest_wape != null && ` (backtest WAPE ${pct(row.backtest_wape)})`}
        </p>
        <h3 className="h5">Why (computed drivers)</h3>
        <ul className="drivers">
          {row.drivers?.length ? (
            row.drivers.map((driver) => <li key={driver.text}>{driver.text}</li>)
          ) : (
            <li>No risk drivers detected.</li>
          )}
        </ul>
      </div>
      <h3 className="h5">Last 30 days of demand and the 14-day forecast</h3>
      <div
        role="img"
        aria-label={`Demand history and forecast for ${row.medicine} at ${row.facility}: mean forecast ${num(row.mean_daily_demand, 1)} per day.`}
      >
        <ResponsiveContainer width="100%" height={150}>
          <ComposedChart data={[...history, ...forecast]} margin={COMPACT_MARGIN}>
            <CartesianGrid stroke={GRID_STROKE} vertical={false} />
            <XAxis dataKey="day" tick={axisTick()} interval={6} />
            <YAxis tick={axisTick()} />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
            <Area
              dataKey="demand"
              name="Demand"
              fill={`${SERIES_COLORS.demand}33`}
              stroke={SERIES_COLORS.demand}
              isAnimationActive={false}
            />
            <Line
              dataKey="forecast"
              name="Forecast"
              stroke={SERIES_COLORS.forecast}
              strokeDasharray="4 3"
              dot={false}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <h3 className="h5">Projected stock, next 30 days (median of 1,000 paths)</h3>
      <div
        role="img"
        aria-label={`Projected stock starts at ${num(row.stock_p50?.[0])} units and reaches ${num(row.stock_p50?.[29])} units by day 30.`}
      >
        <ResponsiveContainer width="100%" height={130}>
          <ComposedChart
            data={(row.stock_p50 ?? []).map((units, day) => ({ day, p50: units }))}
            margin={COMPACT_MARGIN}
          >
            <CartesianGrid stroke={GRID_STROKE} vertical={false} />
            <XAxis dataKey="day" tick={axisTick()} />
            <YAxis tick={axisTick()} />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
            <Line
              dataKey="p50"
              name="Median stock"
              stroke={SERIES_COLORS.stock}
              dot={false}
              strokeWidth={2}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </Card>
  )
}
