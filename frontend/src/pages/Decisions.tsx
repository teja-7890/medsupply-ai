import { useState } from 'react'
import { History, RotateCcw } from 'lucide-react'
import { api, useApi, withContext } from '../api'
import RecommendationCard from '../components/RecommendationCard'
import type { Tone } from '../components/ui'
import { Badge, Card, DataState, Provenance, Segmented } from '../components/ui'
import type { AuditEntry, PageProps, Recommendation } from '../types'

const TONE: Record<string, Tone> = {
  DETECTED: 'muted',
  GENERATED: 'info',
  APPROVED: 'ok',
  REJECTED: 'critical',
  OUTCOME: 'ok',
}
const FILTERS = ['PENDING', 'APPROVED', 'REJECTED', 'ALL'] as const
type Filter = (typeof FILTERS)[number]

export default function Decisions({ refreshKey, onChange, facility }: PageProps) {
  const [filter, setFilter] = useState<Filter>('PENDING')
  const [resetMsg, setResetMsg] = useState('')
  const recs = useApi<{ rows: Recommendation[] }>(withContext('/api/recommendations', facility), refreshKey)
  const audit = useApi<{ rows: AuditEntry[] }>('/api/audit', refreshKey)
  const rows = (recs.data?.rows ?? []).filter((rec) => filter === 'ALL' || rec.status === filter)
  const reset = async () => {
    try {
      await api('/api/reset', { method: 'POST' })
      setResetMsg('')
      onChange('Demo data regenerated and all decisions cleared.')
    } catch (failure) {
      setResetMsg(`Reset failed: ${failure instanceof Error ? failure.message : String(failure)}`)
    }
  }
  return (
    <>
      <div className="page-head">
        <div>
          <h1>Decision intelligence & audit trail</h1>
          <p className="muted">
            Every recommendation answers what, why, who, what to do, what happens otherwise and the expected impact,
            using only computed values. Approving applies the action to the simulated stock and re-runs the pipeline.
          </p>
        </div>
        <Provenance meta={recs.meta} />
      </div>
      <div className="grid-2-1">
        <section aria-label="Recommendations">
          <h2 className="sr-only">Recommendations</h2>
          <Segmented
            label="Filter recommendations by status"
            value={filter}
            onChange={setFilter}
            options={FILTERS.map((status) => ({
              value: status,
              label: status.charAt(0) + status.slice(1).toLowerCase(),
            }))}
          />
          <DataState
            loading={recs.loading}
            error={recs.error}
            reload={recs.reload}
            empty={!rows.length}
            emptyText={`No ${filter.toLowerCase()} recommendations for this view.`}
          >
            {rows.map((rec) => (
              <RecommendationCard key={rec.id} rec={rec} onDecided={onChange} facility={facility} />
            ))}
          </DataState>
        </section>
        <Card
          title="Audit trail"
          icon={History}
          action={
            <button
              type="button"
              className="btn ghost"
              onClick={() => {
                void reset()
              }}
            >
              <RotateCcw size={14} aria-hidden="true" /> Reset demo
            </button>
          }
        >
          <p className="sr-only" role="status">
            {resetMsg}
          </p>
          <DataState loading={audit.loading} error={audit.error} reload={audit.reload} empty={!audit.data?.rows.length}>
            <div className="audit-wrap" tabIndex={0} role="region" aria-label="Audit events, newest first, scrollable">
              <ol className="audit">
                {audit.data?.rows.map((entry) => (
                  <li key={entry.id}>
                    <div>
                      <Badge tone={TONE[entry.event] ?? 'muted'}>{entry.event}</Badge>{' '}
                      <span className="muted small">
                        <time dateTime={entry.at}>{entry.at.replace('T', ' ')}</time> · {entry.actor}
                      </span>
                    </div>
                    <p className="small">
                      <strong>{entry.recommendation_id}</strong>: {entry.note}
                    </p>
                  </li>
                ))}
              </ol>
            </div>
          </DataState>
        </Card>
      </div>
    </>
  )
}
