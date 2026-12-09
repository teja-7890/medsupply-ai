import { describe, expect, it } from 'vitest'
import { buildTransforms, EMPTY } from '../pages/Simulator'

describe('buildTransforms', () => {
  it('sends nothing for an untouched form', () => {
    expect(buildTransforms(EMPTY)).toEqual([])
  })

  it('turns each control into the transform the API validates, omitting blank filters', () => {
    expect(buildTransforms({ ...EMPTY, demandMult: 2, demandCategory: 'Antibiotic' })).toEqual([
      { type: 'demand', multiplier: 2, categories: ['Antibiotic'] },
    ])
    expect(buildTransforms({ ...EMPTY, delay: 10 })).toEqual([{ type: 'supplier_delay', days: 10 }])
    expect(buildTransforms({ ...EMPTY, lossFrac: 0.5, lossFacility: 'PHC-2' })).toEqual([
      { type: 'stock_loss', fraction: 0.5, facility_codes: ['PHC-2'] },
    ])
    expect(buildTransforms({ ...EMPTY, closure: 'PHC-1' })).toEqual([{ type: 'closure', facility_code: 'PHC-1' }])
  })

  it('combines several disruptions in a fixed order', () => {
    const all = buildTransforms({ ...EMPTY, demandMult: 1.5, demandFacility: 'PHC-3', delay: 5, closure: 'PHC-1' })
    expect(all.map((transform) => transform.type)).toEqual(['demand', 'supplier_delay', 'closure'])
  })
})
