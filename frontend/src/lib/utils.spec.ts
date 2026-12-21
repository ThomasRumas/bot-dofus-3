import { describe, expect, it } from 'vitest'
import { cn } from './utils'

describe('cn', () => {
  it('merges conflicting tailwind classes, keeping the last one', () => {
    expect(cn('p-2', 'p-4')).toBe('p-4')
  })

  it('joins conditional classes', () => {
    expect(cn('text-sm', { hidden: false, 'font-medium': true })).toBe('text-sm font-medium')
  })
})
