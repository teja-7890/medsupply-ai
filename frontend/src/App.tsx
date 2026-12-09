import type { ComponentType } from 'react'
import { useEffect, useRef, useState } from 'react'
import type { LucideIcon } from 'lucide-react'
import {
  Activity,
  ArrowRightLeft,
  Brain,
  CheckCircle2,
  FlaskConical,
  LayoutDashboard,
  ShoppingCart,
  UserRound,
  X,
} from 'lucide-react'
import { useApi } from './api'
import Overview from './pages/Overview'
import Risk from './pages/Risk'
import Redistribution from './pages/Redistribution'
import Procurement from './pages/Procurement'
import Simulator from './pages/Simulator'
import Decisions from './pages/Decisions'
import type { MetaData, PageProps } from './types'

interface PageDef {
  id: string
  label: string
  icon: LucideIcon
  el: ComponentType<PageProps>
}

const PAGES: readonly [PageDef, ...PageDef[]] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard, el: Overview },
  { id: 'risk', label: 'Risk & Expiry', icon: Activity, el: Risk },
  { id: 'redistribution', label: 'Redistribution', icon: ArrowRightLeft, el: Redistribution },
  { id: 'procurement', label: 'Procurement', icon: ShoppingCart, el: Procurement },
  { id: 'simulator', label: 'Crisis Simulator', icon: FlaskConical, el: Simulator },
  { id: 'decisions', label: 'Decisions & Audit', icon: Brain, el: Decisions },
]

/** Read the current page from the URL hash so pages are linkable and the back button works. */
const pageFromHash = (): string => {
  const id = window.location.hash.replace('#/', '')
  return PAGES.some((candidate) => candidate.id === id) ? id : 'overview'
}

export default function App() {
  const [page, setPage] = useState(pageFromHash)
  const [refreshKey, setRefreshKey] = useState(0)
  const [facility, setFacility] = useState('')
  const [notice, setNotice] = useState('')
  const mainRef = useRef<HTMLElement>(null)
  const firstRender = useRef(true)
  const meta = useApi<MetaData>('/api/meta')
  const current = PAGES.find((candidate) => candidate.id === page) ?? PAGES[0]
  const Page = current.el

  useEffect(() => {
    const onHash = () => {
      setPage(pageFromHash())
    }
    window.addEventListener('hashchange', onHash)
    return () => {
      window.removeEventListener('hashchange', onHash)
    }
  }, [])

  // Announce the new page: update the document title and move focus to the main region.
  useEffect(() => {
    document.title = `${current.label} · MedSupply`
    if (firstRender.current) {
      firstRender.current = false
      return
    }
    mainRef.current?.focus()
  }, [current])

  /** Called after any change (approve, reject, reset): refresh every page and keep a visible confirmation. */
  const onChange = (message?: string) => {
    setRefreshKey((key) => key + 1)
    if (message) setNotice(message)
  }

  const go = (id: string) => {
    window.location.hash = `#/${id}`
    setPage(id)
  }
  const facilities = (meta.data?.facilities ?? []).filter((option) => option.type !== 'WAREHOUSE')

  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <header className="side">
        <div className="brand">
          <div className="logo" aria-hidden="true">
            ✚
          </div>
          <div>
            <p className="name">MedSupply</p>
            <p className="tag">Predict · Plan · Prevent</p>
          </div>
        </div>
        <nav aria-label="Main">
          <ul>
            {PAGES.map((item) => (
              <li key={item.id}>
                <a
                  href={`#/${item.id}`}
                  className={page === item.id ? 'on' : ''}
                  aria-current={page === item.id ? 'page' : undefined}
                  onClick={(event) => {
                    event.preventDefault()
                    go(item.id)
                  }}
                >
                  <item.icon size={17} aria-hidden="true" /> {item.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="context">
          <label htmlFor="context-select">
            <UserRound size={14} aria-hidden="true" /> Viewing as
          </label>
          <select
            id="context-select"
            value={facility}
            onChange={(event) => {
              setFacility(event.target.value)
            }}
            aria-describedby="context-help"
          >
            <option value="">District supply officer (all facilities)</option>
            {facilities.map((option) => (
              <option key={option.code} value={option.code}>
                In-charge, {option.name}
              </option>
            ))}
          </select>
          <p id="context-help" className="side-note">
            Risks, orders and recommendations adapt to the role you choose.
          </p>
        </div>
        <p className="side-note">Navgarh district (fictional) · 9 facilities · 12 essential medicines</p>
      </header>
      <main id="main" ref={mainRef} tabIndex={-1} aria-label={current.label}>
        <div className="notice-slot" role="status" aria-live="polite">
          {notice && (
            <p className="notice">
              <CheckCircle2 size={16} aria-hidden="true" /> <span>{notice}</span>
              <button
                type="button"
                className="icon-btn"
                onClick={() => {
                  setNotice('')
                }}
                aria-label="Dismiss message"
              >
                <X size={14} aria-hidden="true" />
              </button>
            </p>
          )}
        </div>
        <Page go={go} refreshKey={refreshKey} facility={facility} onChange={onChange} />
        <footer className="disclaimer">
          Decision-support prototype on simulated data. Not clinically validated. All impact figures are simulated
          estimates.
        </footer>
      </main>
    </div>
  )
}
