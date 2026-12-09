import type { ComponentPropsWithoutRef, ElementType, ReactNode } from 'react'
import { useId } from 'react'
import type { LucideIcon } from 'lucide-react'
import { AlertTriangle, Inbox, Loader2, RefreshCw } from 'lucide-react'
import { pct, riskLevel, riskWord } from '../api'
import type { Meta } from '../types'

export type Tone = 'info' | 'critical' | 'warning' | 'ok' | 'muted'

/** Text only screen-reader users hear. */
export function SrOnly({
  children,
  as: Tag = 'span',
  ...rest
}: { children: ReactNode; as?: ElementType } & ComponentPropsWithoutRef<'span'>) {
  return (
    <Tag className="sr-only" {...rest}>
      {children}
    </Tag>
  )
}

/** A titled region. The title is a level-2 heading and labels the region for assistive technology. */
interface CardProps {
  title: ReactNode
  icon?: LucideIcon
  action?: ReactNode
  children?: ReactNode
  className?: string
}

export function Card({ title, icon: Icon, action, children, className = '' }: CardProps) {
  const id = useId()
  return (
    <section className={`card ${className}`} aria-labelledby={id}>
      <div className="card-head">
        <h2 id={id}>
          {Icon && <Icon size={16} aria-hidden="true" />} {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  )
}

/** Loading, error and empty states, announced politely (errors assertively) to screen readers. */
interface DataStateProps {
  loading?: boolean
  error?: string | null
  empty?: boolean
  reload?: () => void
  children?: ReactNode
  emptyText?: string
}

export function DataState({
  loading = false,
  error = null,
  empty = false,
  reload,
  children,
  emptyText = 'Nothing to show.',
}: DataStateProps) {
  if (loading)
    return (
      <div className="state" role="status" aria-live="polite">
        <Loader2 className="spin" size={18} aria-hidden="true" /> Running the pipeline… the first load can take up to a
        minute.
      </div>
    )
  if (error)
    return (
      <div className="state error" role="alert">
        <AlertTriangle size={18} aria-hidden="true" /> Could not load data ({error}).
        {reload && (
          <button type="button" className="btn ghost" onClick={reload}>
            <RefreshCw size={14} aria-hidden="true" /> Retry
          </button>
        )}
      </div>
    )
  if (empty)
    return (
      <div className="state" role="status">
        <Inbox size={18} aria-hidden="true" /> {emptyText}
      </div>
    )
  return <>{children}</>
}

interface KpiProps {
  icon: LucideIcon
  label: string
  value: ReactNode
  sub?: ReactNode
  tone?: Tone
}

/** A key figure as a description list, so its label and value are announced together. */
export function Kpi({ icon: Icon, label, value, sub, tone = 'info' }: KpiProps) {
  return (
    <div className={`kpi tone-${tone}`}>
      <div className="kpi-icon" aria-hidden="true">
        <Icon size={22} />
      </div>
      <dl>
        <dt className="kpi-label">{label}</dt>
        <dd className="kpi-value">{value}</dd>
        {sub && <dd className="kpi-sub">{sub}</dd>}
      </dl>
    </div>
  )
}

export function Badge({ children, tone = 'info' }: { children: ReactNode; tone?: Tone }) {
  return <span className={`badge tone-${tone}`}>{children}</span>
}

/** A probability shown as text plus colour, never colour alone. */
export function RiskPill({ probability }: { probability: number }) {
  return (
    <span className={`pill ${riskLevel(probability)}`}>
      {pct(probability)}
      <SrOnly>, {riskWord(probability)}</SrOnly>
    </span>
  )
}

/** Before/after bars. The bars are decorative; the numbers are read out as text. */
export function BeforeAfter({ label, before, after }: { label: string; before: number; after: number }) {
  return (
    <div className="ba" role="group" aria-label={`${label}: before ${pct(before)}, after ${pct(after)}`}>
      <div className="ba-label" aria-hidden="true">
        {label}
      </div>
      {(
        [
          ['Before', before],
          ['After', after],
        ] as const
      ).map(([tag, probability]) => (
        <div className="ba-row" key={tag} aria-hidden="true">
          <span className="ba-tag">{tag}</span>
          <div className="ba-track">
            <div
              className={`ba-fill ${riskLevel(probability)}`}
              style={{ width: `${Math.max(probability * 100, 0.5)}%` }}
            />
          </div>
          <span className="ba-val">{pct(probability)}</span>
        </div>
      ))}
    </div>
  )
}

/** Which pipeline run, scenario and role the figures on a page come from. */
export function Provenance({ meta }: { meta: Meta | null }) {
  if (!meta) return null
  return (
    <p className="prov">
      Run #{meta.run_id} · {meta.scenario} · data as of {meta.as_of}
      {meta.context?.label ? ` · ${meta.context.label}` : ''}
    </p>
  )
}

/** Accessible segmented control (a group of toggle buttons). */
interface SegmentedProps<V extends string | number> {
  label: string
  options: readonly { value: V; label: string }[]
  value: V
  onChange: (value: V) => void
}

export function Segmented<V extends string | number>({ label, options, value, onChange }: SegmentedProps<V>) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          className={option.value === value ? 'on' : ''}
          onClick={() => {
            onChange(option.value)
          }}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}

/**
 * A data table with a caption (visible or screen-reader only) and column headers.
 * By default it sits in its own keyboard-focusable scroll area so it never breaks the layout on small screens;
 * pass `wrap={false}` when the table is already inside a scrollable region.
 */
interface TableProps {
  caption: string
  captionHidden?: boolean
  columns: readonly string[]
  children?: ReactNode
  className?: string
  wrap?: boolean
}

export function Table({ caption, captionHidden = true, columns, children, className = '', wrap = true }: TableProps) {
  const table = (
    <table className={`tbl ${className}`}>
      <caption className={captionHidden ? 'sr-only' : 'tbl-caption'}>{caption}</caption>
      <thead>
        <tr>
          {columns.map((column) => (
            <th key={column} scope="col">
              {column}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  )
  if (!wrap) return table
  return (
    <div className="tbl-wrap" role="region" aria-label={`${caption} (scrollable)`} tabIndex={0}>
      {table}
    </div>
  )
}
