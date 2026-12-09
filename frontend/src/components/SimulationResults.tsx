import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { inr, num } from '../api'
import { axisTick, GRID_STROKE, SERIES_COLORS, TOOLTIP_STYLE, WIDE_MARGIN } from '../chartTheme'
import type { SimulationData } from '../types'
import { Card, DataState, RiskPill, Table } from './ui'

const shortName = (medicine: string): string => medicine.split(' ').slice(0, 2).join(' ')

/** Side-by-side outcome of the four response policies, plus the most affected items and the transfers made. */
export default function SimulationResults({ result }: { result: SimulationData }) {
  const policies = result.policies
  const chart = policies.map((policy) => ({
    name: policy.policy.replace(' (recommended)', ''),
    'Stockout-days': policy.expected_stockout_days,
    'At-risk items': policy.series_at_risk,
  }))
  return (
    <>
      <Card title={`Policy comparison · ${result.scenario}`}>
        <ul className="policies" aria-live="polite">
          {policies.map((policy) => (
            <li
              key={policy.policy}
              className={`policy ${policy.policy.includes('recommended') ? 'best' : ''} ${policy.policy === 'Do nothing' ? 'bad' : ''}`}
            >
              <h3>{policy.policy}</h3>
              <p className="big">
                {num(policy.expected_stockout_days, 1)}
                <span> stockout-days</span>
              </p>
              <ul>
                <li>
                  Unmet demand <strong>{num(policy.expected_unmet_units)}</strong> units
                </li>
                <li>
                  Items at risk <strong>{policy.series_at_risk}</strong> at <strong>{policy.facilities_at_risk}</strong>{' '}
                  facilities
                </li>
                <li>
                  Projected waste <strong>{num(policy.projected_waste_units)}</strong> units ·{' '}
                  {inr(policy.projected_waste_value)}
                </li>
                <li>
                  Cost <strong>{inr(policy.cost)}</strong> ({policy.transfers} transfers, {policy.emergency_orders}{' '}
                  emergency orders)
                </li>
                {policy.policy !== 'Do nothing' && (
                  <li className="good">
                    Prevents <strong>{num(policy.stockout_days_prevented, 1)}</strong> stockout-days
                  </li>
                )}
              </ul>
            </li>
          ))}
        </ul>
        <div
          role="img"
          aria-label={`Bar chart of stockout-days per policy: ${policies.map((policy) => `${policy.policy} ${num(policy.expected_stockout_days, 1)}`).join('; ')}.`}
        >
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={chart} margin={WIDE_MARGIN}>
              <CartesianGrid stroke={GRID_STROKE} vertical={false} />
              <XAxis dataKey="name" tick={axisTick(12)} />
              <YAxis tick={axisTick(12)} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar
                dataKey="Stockout-days"
                fill={SERIES_COLORS.stockout}
                radius={[4, 4, 0, 0]}
                isAnimationActive={false}
              />
              <Bar
                dataKey="At-risk items"
                fill={SERIES_COLORS.demand}
                radius={[4, 4, 0, 0]}
                isAnimationActive={false}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <p className="muted small">{result.note}</p>
      </Card>
      <div className="grid-2">
        <Card title="Most affected items under this scenario">
          <Table caption="Most affected items" columns={['Facility', 'Medicine', 'Days', 'P(≤7d)', 'P(≤14d)']}>
            {result.top_risks.map((item) => (
              <tr key={`${item.facility}-${item.medicine}`}>
                <td>{item.facility}</td>
                <td>{shortName(item.medicine)}</td>
                <td>{num(item.days_of_stock, 1)}</td>
                <td>
                  <RiskPill probability={item.p_stockout_7} />
                </td>
                <td>
                  <RiskPill probability={item.p_stockout_14} />
                </td>
              </tr>
            ))}
          </Table>
        </Card>
        <Card title="Transfers the optimizer would make">
          <DataState
            empty={!result.transfers.length}
            emptyText="No safe transfer exists: every donor would break its reserve."
          >
            <Table caption="Transfers under this scenario" columns={['From → To', 'Medicine', 'Qty']}>
              {result.transfers.map((transfer) => (
                <tr key={`${transfer.from_name}-${transfer.to_name}-${transfer.medicine}`}>
                  <td>
                    {transfer.from_name} → {transfer.to_name}
                  </td>
                  <td>{shortName(transfer.medicine)}</td>
                  <td>{num(transfer.quantity)}</td>
                </tr>
              ))}
            </Table>
          </DataState>
        </Card>
      </div>
    </>
  )
}
