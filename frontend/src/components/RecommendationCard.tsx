import { useId, useState } from 'react'
import type { LucideIcon } from 'lucide-react'
import { ArrowRightLeft, Check, Clock, PackagePlus, ShieldAlert, UserRound, X } from 'lucide-react'
import { api, inr } from '../api'
import type { Envelope, Recommendation, RecommendationType } from '../types'
import type { Tone } from './ui'
import { Badge, BeforeAfter } from './ui'

interface DecisionResult {
  status: 'APPROVED' | 'REJECTED'
  outcome?: { summary: string }
}

const TYPE: Record<RecommendationType, { icon: LucideIcon; label: string; tone: Tone }> = {
  TRANSFER: { icon: ArrowRightLeft, label: 'Redistribution', tone: 'info' },
  EMERGENCY_PROCURE: { icon: PackagePlus, label: 'Emergency procurement', tone: 'warning' },
  EXPIRY_ACTION: { icon: Clock, label: 'Expiry action', tone: 'muted' },
}

/** One recommendation with its six-question explanation and approve / reject actions. */
interface RecommendationCardProps {
  rec: Recommendation
  onDecided?: (message: string) => void
  facility?: string
  compact?: boolean
}

export default function RecommendationCard({
  rec,
  onDecided,
  facility = '',
  compact = false,
}: RecommendationCardProps) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<DecisionResult | null>(null)
  const titleId = useId()
  const kind = TYPE[rec.type]
  const decide = async (decision: 'approve' | 'reject') => {
    setBusy(true)
    setError(null)
    try {
      const response = await api<Envelope<DecisionResult>>(
        `/api/recommendations/${encodeURIComponent(rec.id)}/decision`,
        {
          method: 'POST',
          body: facility ? { decision, facility } : { decision },
        },
      )
      setResult(response.data)
      const message =
        decision === 'approve'
          ? `Approved: ${rec.title}. ${response.data.outcome?.summary ?? ''}`
          : `Rejected: ${rec.title}. Logged in the audit trail.`
      onDecided?.(message.trim())
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure))
    } finally {
      setBusy(false)
    }
  }
  const impact = rec.impact
  const [p7Before, p7After] = impact.recipient_p7 ?? [0, 0]
  const [p30Before, p30After] = impact.recipient_p30 ?? [0, 0]
  const [donorBefore, donorAfter] = impact.donor_p14 ?? [0, 0]
  return (
    <article className={`rec rec-${rec.type.toLowerCase()}`} aria-labelledby={titleId}>
      <div className="rec-head">
        <Badge tone={kind.tone}>
          <kind.icon size={12} aria-hidden="true" /> {kind.label}
        </Badge>
        <Badge tone={rec.priority === 1 ? 'critical' : 'muted'}>Priority {rec.priority}</Badge>
        {rec.status !== 'PENDING' && <Badge tone={rec.status === 'APPROVED' ? 'ok' : 'muted'}>{rec.status}</Badge>}
      </div>
      <h3 id={titleId}>{rec.title}</h3>
      {rec.your_action && (
        <p className="your-action">
          <UserRound size={14} aria-hidden="true" /> <strong>Your next step:</strong> {rec.your_action}
        </p>
      )}
      {!compact && (
        <dl className="six">
          <dt>What is happening</dt>
          <dd>{rec.what}</dd>
          <dt>Why</dt>
          <dd>
            <ul>
              {rec.why.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          </dd>
          <dt>Affected</dt>
          <dd>{(rec.affected ?? []).join(' · ')}</dd>
          <dt>Recommended action</dt>
          <dd>{rec.action}</dd>
          <dt>If no action</dt>
          <dd>{rec.if_no_action}</dd>
          <dt>Constraints</dt>
          <dd className="constraint">
            <ShieldAlert size={13} aria-hidden="true" /> {rec.constraints}
          </dd>
        </dl>
      )}
      {compact && <p className="muted small">{rec.what}</p>}
      {rec.type === 'TRANSFER' && !compact && (
        <div className="impact">
          <BeforeAfter label="Recipient P(stockout ≤ 7 days)" before={p7Before} after={p7After} />
          <BeforeAfter label="Recipient P(stockout ≤ 30 days)" before={p30Before} after={p30After} />
          <BeforeAfter label="Donor P(stockout ≤ 14 days, reserve window)" before={donorBefore} after={donorAfter} />
          <dl className="impact-stats">
            <div>
              <dt>Waste avoided</dt>
              <dd>
                {impact.waste_avoided_units} units · {inr(impact.waste_avoided_value)}
              </dd>
            </div>
            <div>
              <dt>Transfer cost</dt>
              <dd>{inr(impact.transfer_cost)}</dd>
            </div>
          </dl>
        </div>
      )}
      {rec.type === 'EMERGENCY_PROCURE' && !compact && (
        <dl className="impact-stats">
          <div>
            <dt>Order cost</dt>
            <dd>{inr(impact.order_cost)}</dd>
          </div>
          <div>
            <dt>Emergency premium</dt>
            <dd>{inr(impact.premium)}</dd>
          </div>
        </dl>
      )}
      <div className="rec-foot">
        <span className="engine">{rec.engine}</span>
        {rec.status === 'PENDING' && !result && (
          <div className="actions">
            <button
              type="button"
              className="btn ghost"
              disabled={busy}
              onClick={() => void decide('reject')}
              aria-label={`Reject: ${rec.title}`}
            >
              <X size={14} aria-hidden="true" /> Reject
            </button>
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              aria-busy={busy}
              onClick={() => void decide('approve')}
              aria-label={`Approve: ${rec.title}`}
            >
              <Check size={14} aria-hidden="true" /> {busy ? 'Applying…' : 'Approve'}
            </button>
          </div>
        )}
      </div>
      <div aria-live="polite">
        {result?.outcome && (
          <p className="outcome">
            <Check size={14} aria-hidden="true" /> {result.outcome.summary}
          </p>
        )}
        {result && !result.outcome && <p className="outcome muted">Rejected and logged in the audit trail.</p>}
      </div>
      {error && (
        <p className="state error small" role="alert">
          {error}
        </p>
      )}
    </article>
  )
}
