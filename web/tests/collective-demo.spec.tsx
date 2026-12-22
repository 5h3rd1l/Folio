import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { CollectiveDemo } from '@/components/chat/CollectiveDemo'
it('repartitions local sums while preserving the reduction', () => {
  render(<CollectiveDemo />)
  fireEvent.click(screen.getByText(/Try it/))
  for (const [size, expected] of [
    [4, '30, 70, 110, 150'],
    [2, '100, 260'],
  ] as const) {
    fireEvent.change(screen.getByRole('combobox'), { target: { value: size } })
    for (let i = 0; i < 3; i++) fireEvent.click(screen.getByText('Next step'))
    expect(screen.getByText(/receives the list/).textContent).toContain(expected)
    expect(screen.getByText(/one total/).textContent).toContain('360')
  }
})
