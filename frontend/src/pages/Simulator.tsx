import type { ChangeEvent } from 'react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { FlaskConical, Play, Zap } from 'lucide-react'
import { api, useApi } from '../api'
import SimulationResults from '../components/SimulationResults'
import { Card, DataState } from '../components/ui'
import type { Envelope, MetaData, Preset, SimulationData, Transform } from '../types'

/** The custom-scenario form. Numbers come from sliders; codes from drop-downs ('' = not set). */
export interface Controls {
  demandMult: number
  demandFacility: string
  demandCategory: string
  delay: number
  lossFrac: number
  lossFacility: string
  closure: string
}
type NumberControl = 'demandMult' | 'delay' | 'lossFrac'
type TextControl = Exclude<keyof Controls, NumberControl>

interface RunState {
  loading: boolean
  error: string | null
  data: SimulationData | null
}

export const EMPTY: Controls = {
  demandMult: 1,
  demandFacility: '',
  demandCategory: '',
  delay: 0,
  lossFrac: 0,
  lossFacility: '',
  closure: '',
}

/** Turn the form controls into the scenario transforms the API expects. */
export function buildTransforms(controls: Controls): Transform[] {
  const transforms: Transform[] = []
  if (controls.demandMult !== 1)
    transforms.push({
      type: 'demand',
      multiplier: controls.demandMult,
      ...(controls.demandFacility ? { facility_codes: [controls.demandFacility] } : {}),
      ...(controls.demandCategory ? { categories: [controls.demandCategory] } : {}),
    })
  if (controls.delay > 0) transforms.push({ type: 'supplier_delay', days: controls.delay })
  if (controls.lossFrac > 0)
    transforms.push({
      type: 'stock_loss',
      fraction: controls.lossFrac,
      ...(controls.lossFacility ? { facility_codes: [controls.lossFacility] } : {}),
    })
  if (controls.closure) transforms.push({ type: 'closure', facility_code: controls.closure })
  return transforms
}

export default function Simulator() {
  const presets = useApi<{ rows: Preset[] }>('/api/scenarios/presets')
  const meta = useApi<MetaData>('/api/meta')
  const [preset, setPreset] = useState('')
  const [controls, setControls] = useState<Controls>(EMPTY)
  const [outcome, setOutcome] = useState<RunState>({ loading: false, error: null, data: null })
  const setNumber = (control: NumberControl) => (event: ChangeEvent<HTMLInputElement>) => {
    setControls((previous) => ({ ...previous, [control]: Number(event.target.value) }))
  }
  const setText = (control: TextControl) => (event: ChangeEvent<HTMLSelectElement>) => {
    setControls((previous) => ({ ...previous, [control]: event.target.value }))
  }
  const custom = buildTransforms(controls)

  const run = useCallback(async (name: string, transforms: Transform[]) => {
    setOutcome({ loading: true, error: null, data: null })
    try {
      const response = await api<Envelope<SimulationData>>('/api/simulate', {
        method: 'POST',
        body: { name, transforms },
      })
      setOutcome({ loading: false, error: null, data: response.data })
    } catch (failure) {
      setOutcome({ loading: false, error: failure instanceof Error ? failure.message : String(failure), data: null })
    }
  }, [])

  // Show the first preset's results as soon as the presets arrive, once.
  const autoRan = useRef(false)
  useEffect(() => {
    const first = presets.data?.rows[0]
    if (!first || autoRan.current) return
    autoRan.current = true
    setPreset(first.id)
    void run(first.name, first.transforms)
  }, [presets.data, run])

  const facilities = (meta.data?.facilities ?? []).filter((facility) => facility.type !== 'WAREHOUSE')
  const categories = [...new Set((meta.data?.medicines ?? []).map((medicine) => medicine.category))]
  const facilityOptions = facilities.map((facility) => (
    <option key={facility.code} value={facility.code}>
      {facility.code} · {facility.name}
    </option>
  ))
  return (
    <>
      <div className="page-head">
        <div>
          <h1>What-if crisis simulator</h1>
          <p className="muted">
            Each run re-executes the full pipeline on a modified copy of the data, then scores four responses on the
            same 1,000 demand paths per item over a 14-day crisis window.
          </p>
        </div>
      </div>
      <div className="grid-1-2">
        <div>
          <Card title="Crisis presets" icon={Zap}>
            <DataState loading={presets.loading} error={presets.error} reload={presets.reload}>
              <div className="presets" role="group" aria-label="Crisis presets">
                {presets.data?.rows.map((option) => (
                  <button
                    key={option.id}
                    type="button"
                    className={`preset ${preset === option.id ? 'on' : ''}`}
                    aria-pressed={preset === option.id}
                    disabled={outcome.loading}
                    onClick={() => {
                      setPreset(option.id)
                      void run(option.name, option.transforms)
                    }}
                  >
                    {option.name}
                  </button>
                ))}
              </div>
            </DataState>
          </Card>
          <Card title="Build your own scenario" icon={FlaskConical}>
            <form
              className="form"
              onSubmit={(event) => {
                event.preventDefault()
                setPreset('')
                void run('Custom scenario', custom)
              }}
            >
              <fieldset>
                <legend>Demand change</legend>
                <label htmlFor="sim-demand">
                  Demand multiplier <output htmlFor="sim-demand">{controls.demandMult.toFixed(1)}×</output>
                </label>
                <input
                  id="sim-demand"
                  type="range"
                  min="0.5"
                  max="3"
                  step="0.1"
                  value={controls.demandMult}
                  onChange={setNumber('demandMult')}
                  aria-valuetext={`${controls.demandMult.toFixed(1)} times normal demand`}
                />
                <div className="row2">
                  <div>
                    <label htmlFor="sim-demand-fac">Facility</label>
                    <select id="sim-demand-fac" value={controls.demandFacility} onChange={setText('demandFacility')}>
                      <option value="">All facilities</option>
                      {facilityOptions}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="sim-demand-cat">Medicine category</label>
                    <select id="sim-demand-cat" value={controls.demandCategory} onChange={setText('demandCategory')}>
                      <option value="">All categories</option>
                      {categories.map((category) => (
                        <option key={category}>{category}</option>
                      ))}
                    </select>
                  </div>
                </div>
              </fieldset>
              <fieldset>
                <legend>Supply disruption</legend>
                <label htmlFor="sim-delay">
                  Supplier delay <output htmlFor="sim-delay">{controls.delay} days</output>
                </label>
                <input
                  id="sim-delay"
                  type="range"
                  min="0"
                  max="20"
                  value={controls.delay}
                  onChange={setNumber('delay')}
                  aria-valuetext={`${controls.delay} days`}
                />
                <label htmlFor="sim-loss">
                  Inventory loss <output htmlFor="sim-loss">{Math.round(controls.lossFrac * 100)}%</output>
                </label>
                <input
                  id="sim-loss"
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  value={controls.lossFrac}
                  onChange={setNumber('lossFrac')}
                  aria-valuetext={`${Math.round(controls.lossFrac * 100)} percent`}
                />
                <label htmlFor="sim-loss-fac">Where the loss happens</label>
                <select id="sim-loss-fac" value={controls.lossFacility} onChange={setText('lossFacility')}>
                  <option value="">All facilities</option>
                  {facilityOptions}
                </select>
                <label htmlFor="sim-closure">Temporary closure</label>
                <select id="sim-closure" value={controls.closure} onChange={setText('closure')}>
                  <option value="">No closure</option>
                  {facilityOptions}
                </select>
              </fieldset>
              <div className="row2">
                <button
                  type="button"
                  className="btn ghost"
                  onClick={() => {
                    setControls(EMPTY)
                  }}
                >
                  Reset controls
                </button>
                <button
                  type="submit"
                  className="btn primary"
                  disabled={outcome.loading || custom.length === 0}
                  aria-describedby="sim-hint"
                >
                  <Play size={14} aria-hidden="true" /> Run scenario
                </button>
              </div>
              <p id="sim-hint" className="muted small">
                {custom.length === 0
                  ? 'Change at least one control to run a custom scenario.'
                  : `${custom.length} change(s) ready to run.`}
              </p>
            </form>
          </Card>
        </div>
        <section aria-label="Simulation results" aria-busy={outcome.loading}>
          <h2 className="sr-only">Simulation results</h2>
          <DataState
            loading={outcome.loading}
            error={outcome.error}
            empty={!outcome.data}
            emptyText="Pick a preset or build a scenario."
          >
            {outcome.data && <SimulationResults result={outcome.data} />}
          </DataState>
        </section>
      </div>
    </>
  )
}
