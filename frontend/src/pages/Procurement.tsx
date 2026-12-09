import { AlertTriangle, Download, IndianRupee, Package, ShoppingCart } from 'lucide-react'
import { inr, num, pct, useApi, withContext } from '../api'
import RecommendationCard from '../components/RecommendationCard'
import { Badge, Card, DataState, Kpi, Provenance, Table } from '../components/ui'
import type { PageProps, ProcurementData, Recommendation } from '../types'

export default function Procurement({ refreshKey, onChange, facility }: PageProps) {
  const plan = useApi<ProcurementData>(withContext('/api/procurement', facility), refreshKey)
  const recs = useApi<{ rows: Recommendation[] }>(withContext('/api/recommendations', facility), refreshKey)
  const urgent = (recs.data?.rows ?? []).filter((rec) => rec.type === 'EMERGENCY_PROCURE')
  const rows = plan.data?.rows ?? []
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Procurement planning</h1>
          <p className="muted">
            Runs after redistribution, on the remaining need. Reorder point = μ·L + z·√(L·σ² + μ²·σ_L²); service level
            by VEN class (vital 99%, essential 95%, non-essential 90%); quantities rounded to pack size and capped by
            shelf life.
          </p>
        </div>
        <Provenance meta={plan.meta} />
      </div>
      <DataState loading={plan.loading} error={plan.error} reload={plan.reload}>
        <section aria-label="Procurement summary" className="kpis three">
          <Kpi icon={Package} label="Orders recommended" value={rows.length} />
          <Kpi
            icon={AlertTriangle}
            tone="critical"
            label="Urgent (emergency supplier)"
            value={plan.data?.urgent ?? 0}
          />
          <Kpi icon={IndianRupee} tone="ok" label="Total planned spend" value={inr(plan.data?.total_cost)} />
        </section>
        {urgent.length > 0 && (
          <section aria-label="Urgent orders">
            <h2 className="sr-only">Urgent orders</h2>
            {urgent.map((rec) => (
              <RecommendationCard key={rec.id} rec={rec} onDecided={onChange} facility={facility} />
            ))}
          </section>
        )}
        <Card
          title="Purchase recommendations"
          icon={ShoppingCart}
          action={
            <a className="btn ghost" href={withContext('/api/export/procurement.csv', facility)} download>
              <Download size={14} aria-hidden="true" /> Download CSV
            </a>
          }
        >
          <DataState empty={!rows.length} emptyText="Every item is above its reorder point for this view.">
            <div className="scroll" tabIndex={0} role="region" aria-label="Purchase recommendations table, scrollable">
              <Table
                caption="Recommended purchase orders, most urgent first"
                wrap={false}
                columns={[
                  'Urgency',
                  'Facility',
                  'Medicine',
                  'Position',
                  'Reorder point',
                  'Order qty',
                  'Supplier',
                  'Arrives',
                  'P(stockout before)',
                  'Cost',
                ]}
              >
                {rows.map((order) => (
                  <tr key={`${order.facility_id}-${order.medicine_id}`}>
                    <td>
                      <Badge tone={order.urgency === 'URGENT' ? 'critical' : 'muted'}>{order.urgency}</Badge>
                    </td>
                    <td>{order.facility}</td>
                    <td>{order.medicine}</td>
                    <td>
                      {num(order.position)}
                      <span className="sr-only">
                        {' '}
                        (usable {order.usable_stock}, on order {order.on_order}, inbound {order.inbound_transfers},
                        outbound {order.outbound_transfers})
                      </span>
                    </td>
                    <td>{num(order.reorder_point)}</td>
                    <td>
                      <strong>{num(order.quantity)}</strong>
                    </td>
                    <td>{order.supplier}</td>
                    <td>{order.expected_arrival}</td>
                    <td>{pct(order.p_stockout_before_delivery)}</td>
                    <td>{inr(order.cost)}</td>
                  </tr>
                ))}
              </Table>
            </div>
          </DataState>
        </Card>
      </DataState>
    </>
  )
}
