import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import App from '../App'
import { axeViolations } from './axe'
import { mockFetch } from './fixtures'

describe('App shell', () => {
  it('has a skip link, landmarks and a labelled navigation with the current page marked', async () => {
    mockFetch()
    render(<App />)
    expect(screen.getByRole('link', { name: 'Skip to main content' })).toHaveAttribute('href', '#main')
    expect(screen.getByRole('main')).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Main' })
    expect(nav).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Overview' })).toHaveAttribute('aria-current', 'page')
    expect(await screen.findByText(/likely to run out within 7 days/)).toBeInTheDocument()
  })

  it('moves between pages, updating the heading and document title', async () => {
    mockFetch()
    render(<App />)
    await userEvent.click(screen.getByRole('link', { name: 'Decisions & Audit' }))
    expect(screen.getByRole('heading', { level: 1, name: /Decision intelligence/ })).toBeInTheDocument()
    expect(document.title).toBe('Decisions & Audit · MedSupply')
    expect(screen.getByRole('link', { name: 'Decisions & Audit' })).toHaveAttribute('aria-current', 'page')
    expect(window.location.hash).toBe('#/decisions')
  })

  it('re-asks the API in the chosen role when the user switches context', async () => {
    const calls = mockFetch()
    render(<App />)
    const select = await screen.findByLabelText(/Viewing as/)
    await screen.findByRole('option', { name: 'In-charge, CHC Kheda' })
    await userEvent.selectOptions(select, 'CHC-2')
    await waitFor(() => {
      expect(calls.some((call) => call.url === '/api/briefing?facility=CHC-2')).toBe(true)
    })
    expect(calls.some((call) => call.url === '/api/overview?facility=CHC-2')).toBe(true)
  })

  it('renders the overview without accessibility violations', async () => {
    mockFetch()
    const { container } = render(<App />)
    await screen.findByText(/likely to run out within 7 days/)
    await screen.findByRole('heading', { name: /Highest stockout risks/ })
    expect(await axeViolations(container)).toEqual([])
  })
})

describe('Decisions', () => {
  it('keeps a confirmation visible after approving, even when the card leaves the list', async () => {
    mockFetch({
      '/api/recommendations/': () => ({
        data: { status: 'APPROVED', outcome: { summary: 'PHC Moti Nagar: P(stockout 7d) now 0%' } },
      }),
    })
    render(<App />)
    await userEvent.click(screen.getByRole('link', { name: 'Decisions & Audit' }))
    await userEvent.click(await screen.findByRole('button', { name: /^Approve: Transfer 274 units/ }))
    const banner = await screen.findByText(/^Approved: Transfer 274 units/)
    expect(banner.closest('[role="status"]')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss message' }))
    expect(screen.queryByText(/^Approved: Transfer 274 units/)).not.toBeInTheDocument()
  })
})
