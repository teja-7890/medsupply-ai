import { Bar, CartesianGrid, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { pct } from '../api'
import { axisTick, COMPACT_MARGIN, GRID_STROKE, SERIES_COLORS, TOOLTIP_STYLE } from '../chartTheme'
import type { Accuracy } from '../types'
import { Table } from './ui'

/** Forecast accuracy audit: gap to the noise floor, interval coverage and stockout-probability calibration. */
export default function ForecastAccuracy({ accuracy }: { accuracy: Accuracy }) {
  const calibration = accuracy.stockout_calibration
  return (
    <div className="acc">
      <dl className="acc-stats">
        <div>
          <dt>Gap to noise floor</dt>
          <dd>
            <strong>{pct(accuracy.gap_to_floor)}</strong>
            <small>
              WAPE {pct(accuracy.champion_wape)} vs best possible {pct(accuracy.noise_floor_wape)}
            </small>
          </dd>
        </div>
        <div>
          <dt>80% interval coverage</dt>
          <dd>
            <strong>{pct(accuracy.interval_coverage)}</strong>
            <small>nominal 80%</small>
          </dd>
        </div>
        <div>
          <dt>Stockout probability skill</dt>
          <dd>
            <strong>{pct(calibration.brier_skill_score)}</strong>
            <small>
              Brier {calibration.brier} vs {calibration.no_skill_brier} no-skill
            </small>
          </dd>
        </div>
      </dl>
      <h3 className="h5">Are stockout probabilities calibrated? ({calibration.cases} held-out cases)</h3>
      <div
        role="img"
        aria-label="Bar chart comparing predicted and observed stockout rates per probability bin; values are in the table below."
      >
        <ResponsiveContainer width="100%" height={150}>
          <ComposedChart
            data={calibration.bins.map((bin) => ({
              range: bin.range,
              Predicted: Math.round(bin.predicted * 100),
              Observed: Math.round(bin.observed * 100),
            }))}
            margin={COMPACT_MARGIN}
          >
            <CartesianGrid stroke={GRID_STROKE} vertical={false} />
            <XAxis dataKey="range" tick={axisTick()} />
            <YAxis tick={axisTick()} unit="%" />
            <Tooltip contentStyle={TOOLTIP_STYLE} />
            <Bar dataKey="Predicted" fill={SERIES_COLORS.predicted} radius={[3, 3, 0, 0]} isAnimationActive={false} />
            <Bar dataKey="Observed" fill={SERIES_COLORS.observed} radius={[3, 3, 0, 0]} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <details className="data-table">
        <summary>Show calibration data as a table</summary>
        <Table
          caption="Predicted vs observed stockout rate by bin"
          captionHidden={false}
          columns={['Bin', 'Cases', 'Predicted', 'Observed']}
        >
          {calibration.bins.map((bin) => (
            <tr key={bin.range}>
              <th scope="row">{bin.range}</th>
              <td>{bin.cases}</td>
              <td>{pct(bin.predicted)}</td>
              <td>{pct(bin.observed)}</td>
            </tr>
          ))}
        </Table>
      </details>
      <p className="muted small">
        Noise floor = error of the generator&apos;s hidden true demand rate, the best any forecast could do on this
        data. Calibration: stock set to 2 to 10 days of cover; predicted P(7-day demand &gt; stock) vs what happened.
      </p>
    </div>
  )
}
