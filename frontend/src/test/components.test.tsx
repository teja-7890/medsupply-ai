import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Activity } from 'lucide-react'
import { describe, expect, it, vi } from 'vitest'
import FacilityMap from '../components/FacilityMap'
import RecommendationCard from '../components/RecommendationCard'
import { BeforeAfter, Card, DataState, RiskPill, Segmented, Table } from '../components/ui'
import { axeViolations } from './axe'
import { facilities, mockFetch, transferRec } from './fixtures'

describe('RiskPill', () => {
  it('never relies on colour alone', () => {
    render(<RiskPill probability={0.82} />)
    expect(screen.getByText('82%')).toBeInTheDocument()
    expect(screen.getByText(', high risk')).toHaveClass('sr-only')
  })
})

describe('DataState', () => {
  it('announces loading politely and errors assertively, with a retry', async () => {
    const reload = vi.fn()
    const { rerender } = render(<DataState loading />)
    expect(screen.getByRole('status')).toHaveTextContent(/Running the pipeline/)
    rerender(<DataState error="500: boom" reload={reload} />)
    expect(screen.getByRole('alert')).toHaveTextContent('500: boom')
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(reload).toHaveBeenCalledOnce()
  })

  it('shows an empty state, or the content when there is data', () => {
    const { rerender } = render(<DataState empty emptyText="Nothing here" />)
    expect(screen.getByRole('status')).toHaveTextContent('Nothing here')
    rerender(<DataState>content</DataState>)
    expect(screen.getByText('content')).toBeInTheDocument()
  })
})

describe('Segmented', () => {
  it('is a labelled group of toggle buttons that reports the pressed state', async () => {
    const onChange = vi.fn()
    render(
      <Segmented
        label="Horizon"
        value={7}
        onChange={onChange}
        options={[
          { value: 7, label: '7 days' },
          { value: 14, label: '14 days' },
        ]}
      />,
    )
    const group = screen.getByRole('group', { name: 'Horizon' })
    expect(within(group).getByRole('button', { name: '7 days' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(group).getByRole('button', { name: '14 days' })).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(screen.getByRole('button', { name: '14 days' }))
    expect(onChange).toHaveBeenCalledWith(14)
  })
})

describe('Card, Table and BeforeAfter', () => {
  it('label regions by their heading and expose table structure', async () => {
    const { container } = render(
      <Card title="Risks" icon={Activity}>
        <Table caption="Risk table" columns={['Facility', 'P']}>
          <tr>
            <td>PHC</td>
            <td>
              <RiskPill probability={0.5} />
            </td>
          </tr>
        </Table>
        <BeforeAfter label="Risk" before={1} after={0} />
      </Card>,
    )
    expect(screen.getByRole('region', { name: 'Risks' })).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Risk table' })).toBeInTheDocument()
    expect(screen.getAllByRole('columnheader')).toHaveLength(2)
    expect(screen.getByRole('group', { name: 'Risk: before 100%, after 0%' })).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('FacilityMap', () => {
  it('describes the picture and lists every facility and transfer for screen readers', async () => {
    const { container } = render(
      <FacilityMap facilities={facilities} routes={[{ from_id: 4, to_id: 7, quantity: 274, medicine_id: 1 }]} />,
    )
    expect(screen.getByRole('img', { name: /Facility network map/ })).toBeInTheDocument()
    expect(
      screen.getByText(/PHC Moti Nagar \(PHC-3\): highest 7-day stockout probability 100%, high risk/),
    ).toBeInTheDocument()
    expect(screen.getByText(/Proposed transfer of 274 units from CHC Kheda to PHC Moti Nagar/)).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('RecommendationCard', () => {
  it('answers the six questions and shows before/after impact', async () => {
    const { container } = render(<RecommendationCard rec={transferRec} />)
    for (const question of [
      'What is happening',
      'Why',
      'Affected',
      'Recommended action',
      'If no action',
      'Constraints',
    ]) {
      expect(screen.getByText(question)).toBeInTheDocument()
    }
    expect(screen.getByText(/Your next step:/)).toBeInTheDocument()
    expect(
      screen.getByRole('group', { name: /Recipient P\(stockout ≤ 7 days\): before 100%, after 0%/ }),
    ).toBeInTheDocument()
    expect(screen.getByRole('article', { name: transferRec.title })).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })

  it('approves with the user context and announces the simulated outcome', async () => {
    const calls = mockFetch({
      '/api/recommendations/': () => ({
        data: { status: 'APPROVED', outcome: { summary: 'PHC Moti Nagar: P(stockout 7d) now 0%' } },
      }),
    })
    const onDecided = vi.fn()
    render(<RecommendationCard rec={transferRec} onDecided={onDecided} facility="CHC-2" />)
    await userEvent.click(screen.getByRole('button', { name: `Approve: ${transferRec.title}` }))
    expect(await screen.findByText(/now 0%/)).toBeInTheDocument()
    const [call] = calls
    expect(call?.url).toBe(`/api/recommendations/${transferRec.id}/decision`)
    expect(JSON.parse(call?.options.body as string)).toEqual({ decision: 'approve', facility: 'CHC-2' })
    expect(onDecided).toHaveBeenCalledWith(expect.stringMatching(/^Approved: Transfer 274 units.*now 0%/))
    expect(screen.queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument()
  })

  it('shows a server refusal as an alert', async () => {
    mockFetch({
      '/api/recommendations/': () => ({ __status: 403, detail: 'This recommendation does not involve your facility' }),
    })
    render(<RecommendationCard rec={transferRec} facility="PHC-1" />)
    await userEvent.click(screen.getByRole('button', { name: `Reject: ${transferRec.title}` }))
    expect(await screen.findByRole('alert')).toHaveTextContent('does not involve your facility')
  })
})
