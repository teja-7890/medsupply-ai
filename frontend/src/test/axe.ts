import axe from 'axe-core'

/**
 * Run axe-core against a rendered container (WCAG 2.x A/AA rules).
 * Colour contrast needs real layout, so it is checked in the browser audit instead (see README).
 */
export async function axeViolations(container: Element): Promise<string[]> {
  const result = await axe.run(container, {
    runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'],
    rules: { 'color-contrast': { enabled: false } },
  })
  return result.violations.map(
    (violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(' ')).join(', ')}`,
  )
}
