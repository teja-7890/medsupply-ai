import { ArrowRightLeft, Download, Info, Route } from 'lucide-react'
import { inr, num, useApi, withContext } from '../api'
import FacilityMap from '../components/FacilityMap'
import RecommendationCard from '../components/RecommendationCard'
import { Card, DataState, Provenance, Table } from '../components/ui'
import type { OverviewData, PageProps, Recommendation, RedistributionData } from '../types'

export default function Redistribution({ refreshKey, onChange, facility }: PageProps) {
  const recs = useApi<{ rows: Recommendation[] }>(withContext('/api/recommendations', facility), refreshKey)
  const plan = useApi<RedistributionData>('/api/redistribution', refreshKey)
  const overview = useApi<OverviewData>('/api/overview', refreshKey)
  const transfers = (recs.data?.rows ?? []).filter((rec) => rec.type === 'TRANSFER')
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Smart redistribution</h1>
          <p className="muted">
            A mixed-integer program per medicine (SciPy HiGHS) that respects every donor&apos;s 14-day reserve, batch
            expiry, cold chain and transport cost, and prefers stock that would otherwise expire.
          </p>
        </div>
        <Provenance meta={recs.meta} />
      </div>
      <div className="grid-2-1">
        <section aria-label="Transfer recommendations">
          <h2 className="sr-only">Transfer recommendations</h2>
          <DataState
            loading={recs.loading}
            error={recs.error}
            reload={recs.reload}
            empty={!transfers.length}
            emptyText="No transfer is needed for this view: every at-risk facility is covered, or no donor can release stock safely."
          >
            {transfers.map((rec) => (
              <RecommendationCard key={rec.id} rec={rec} onDecided={onChange} facility={facility} />
            ))}
          </DataState>
        </section>
        <div>
          <Card title="Proposed transfers on the network" icon={ArrowRightLeft}>
            <DataState loading={overview.loading} error={overview.error} reload={overview.reload}>
              {overview.data && (
                <FacilityMap
                  facilities={overview.data.facilities}
                  routes={overview.data.routes_proposed}
                  height={280}
                />
              )}
            </DataState>
          </Card>
          <Card
            title="Transfer plan details"
            icon={Route}
            action={
              <a className="btn ghost" href="/api/export/transfers.csv" download>
                <Download size={14} aria-hidden="true" /> Download CSV
              </a>
            }
          >
            <DataState
              loading={plan.loading}
              error={plan.error}
              reload={plan.reload}
              empty={!plan.data?.transfers.length}
              emptyText="The optimizer proposes no transfers right now."
            >
              <Table
                caption="Transfer plan with stock before and after"
                columns={['From → To', 'Medicine', 'Qty', 'Donor after', 'Recipient after', 'Cost']}
              >
                {plan.data?.transfers.map((transfer) => (
                  <tr key={transfer.id}>
                    <td>
                      {transfer.from_name} → {transfer.to_name}
                    </td>
                    <td>{transfer.medicine.split(' ').slice(0, 2).join(' ')}</td>
                    <td>{num(transfer.quantity)}</td>
                    <td>
                      {num(transfer.donor_stock_after)}{' '}
                      <span className="muted small">(reserve {num(transfer.donor_reserve)})</span>
                    </td>
                    <td>
                      {num(transfer.recipient_stock_before)} → {num(transfer.recipient_stock_after)}
                    </td>
                    <td>{inr(transfer.cost)}</td>
                  </tr>
                ))}
              </Table>
              <p className="muted small">
                <Info size={12} aria-hidden="true" /> {plan.data?.solver}. Unmet need goes to procurement:{' '}
                {plan.data?.unmet.length
                  ? plan.data.unmet
                      .map(
                        (need) =>
                          `${need.medicine.split(' ')[0]} at ${need.facility} (${need.units} units, ${need.reason.replace('_', ' ')})`,
                      )
                      .join('; ')
                  : 'none'}
                .
              </p>
            </DataState>
          </Card>
        </div>
      </div>
    </>
  )
}
