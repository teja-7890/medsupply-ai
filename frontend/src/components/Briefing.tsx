import { ClipboardList, Eye } from 'lucide-react'
import { inr, pct, useApi, withContext } from '../api'
import type { BriefingData, PageProps, RecommendationType } from '../types'
import { Card, DataState } from './ui'

/** The page where each kind of recommendation is acted on. */
const TARGET: Record<RecommendationType, string> = {
  TRANSFER: 'redistribution',
  EMERGENCY_PROCURE: 'procurement',
  EXPIRY_ACTION: 'risk',
}

/**
 * The assistant's daily briefing for the current role: one headline, the next actions in priority order,
 * and items to watch. Everything is computed by the backend from the latest pipeline run.
 */
export default function Briefing({ facility, refreshKey, go }: Pick<PageProps, 'facility' | 'refreshKey' | 'go'>) {
  const { loading, error, data, reload } = useApi<BriefingData>(withContext('/api/briefing', facility), refreshKey)
  return (
    <Card title="Today's briefing" icon={ClipboardList} className="briefing">
      <DataState loading={loading} error={error} reload={reload}>
        {data && (
          <div className="briefing-body">
            <p className="briefing-role">For: {data.role}</p>
            <p className="briefing-headline">{data.headline}</p>
            <div className="briefing-cols">
              <div>
                <h3 className="h5">Your next actions</h3>
                {data.actions.length ? (
                  <ol className="briefing-actions">
                    {data.actions.map((action) => (
                      <li key={action.rec_id}>
                        <span>{action.text}</span>{' '}
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => {
                            go(TARGET[action.type])
                          }}
                          aria-label={`Open: ${action.title}`}
                        >
                          Open
                        </button>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="muted">Nothing needs a decision right now.</p>
                )}
              </div>
              <div>
                <h3 className="h5">
                  <Eye size={13} aria-hidden="true" /> Watch list (medium risk within 14 days)
                </h3>
                {data.watch_list.length ? (
                  <ul className="briefing-watch">
                    {data.watch_list.map((item) => (
                      <li key={`${item.facility}-${item.medicine}`}>
                        {item.medicine} at {item.facility}: {pct(item.p_stockout_14)}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">No medium-risk items.</p>
                )}
                <p className="muted small">
                  {data.stats.pending_decisions} decision(s) pending · {data.stats.urgent_orders} urgent and{' '}
                  {data.stats.routine_orders} routine order(s) · {inr(data.stats.projected_waste_value)} projected waste
                </p>
              </div>
            </div>
          </div>
        )}
      </DataState>
    </Card>
  )
}
