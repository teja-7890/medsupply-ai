import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import ForecastAccuracy from '../components/ForecastAccuracy'
import SeriesDetail from '../components/SeriesDetail'
import SimulationResults from '../components/SimulationResults'
import { axeViolations } from './axe'
import { accuracy, mockFetch, riskRow, simulation } from './fixtures'

describe('ForecastAccuracy', () => {
  it('reports the gap to the noise floor, interval coverage and calibration with a table alternative', async () => {
    const { container } = render(<ForecastAccuracy accuracy={accuracy} />)
    expect(screen.getByText('Gap to noise floor')).toBeInTheDocument()
    expect(screen.getByText('82%')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /predicted and observed stockout rates/ })).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Predicted vs observed stockout rate by bin' })
    expect(within(table).getAllByRole('row')).toHaveLength(3)
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('SeriesDetail', () => {
  it('asks the user to pick a row when nothing is selected', () => {
    mockFetch()
    render(<SeriesDetail />)
    expect(screen.getByText(/Choose Details on a row/)).toBeInTheDocument()
  })

  it('explains one series: probabilities, computed drivers and described charts', async () => {
    mockFetch({ '/api/series/': () => ({ data: { history: [{ date: '2026-12-07', qty: 60, stocked_out: 0 }] } }) })
    const { container } = render(<SeriesDetail row={riskRow} />)
    expect(screen.getByRole('heading', { name: 'Amoxicillin 500 mg capsule · PHC Moti Nagar' })).toBeInTheDocument()
    expect(screen.getByText('Usable stock covers 4.0 days at current demand')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /mean forecast 35(\.0)? per day/ })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /starts at 140 units/ })).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('SimulationResults', () => {
  it('compares the four policies, marks the recommended one and states what each prevents', async () => {
    const { container } = render(<SimulationResults result={simulation} />)
    const policies = screen.getAllByRole('heading', { level: 3 })
    expect(policies.map((heading) => heading.textContent)).toEqual([
      'Do nothing',
      'Redistribute',
      'Emergency procurement',
      'Combined (recommended)',
    ])
    expect(policies.at(-1)?.closest('li')).toHaveClass('best')
    expect(screen.getAllByText(/^Prevents/)).toHaveLength(3)
    expect(screen.getByText(/No safe transfer exists/)).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /Do nothing 38(\.0)?; Redistribute 5\.5/ })).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })
})
