'use client'

import { useState } from 'react'

const input = [10, 20, 30, 40, 50, 60, 70, 80]
const sum = (values: number[]) => values.reduce((a, b) => a + b, 0)

export function CollectiveDemo() {
  const [size, setSize] = useState(4)
  const [step, go] = useState(0)
  const ranks = Array.from({ length: size }, (_, i) =>
    input.slice((i * input.length) / size, ((i + 1) * input.length) / size)
  )
  const results = ranks.map(sum)
  return (
    <details className="my-4 rounded-xl border border-[var(--border)] p-4 text-sm">
      <summary className="cursor-pointer font-medium">
        Try it · MPI Scatter, Gather and Reduce
      </summary>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <label>
          Processes{' '}
          <select
            className="rounded border px-2 py-1"
            value={size}
            onChange={e => {
              setSize(Number(e.target.value))
              go(0)
            }}
          >
            {[2, 4, 8].map(n => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <button onClick={() => go(0)}>Reset</button>
      </div>
      <div aria-live="polite" className="my-3 space-y-3">
        <p>
          {
            [
              'Rank 0 starts with eight numbers.',
              'Scatter gives each rank an equal share.',
              'Each rank adds its own numbers.',
              'Compare two alternatives using the same local sums.',
            ][step]
          }
        </p>
        <div className="flex flex-wrap justify-center gap-2">
          {(step ? ranks : [input]).map((part, i) => (
            <div className="rounded-lg bg-[var(--muted)] px-3 py-2 text-center" key={i}>
              <div className="text-xs">Rank {i}</div>
              <code>
                {part.join(step >= 2 ? ' + ' : ', ')}
                {step >= 2 ? ' = ' + sum(part) : ''}
              </code>
            </div>
          ))}
        </div>
        {step === 3 && (
          <div className="grid gap-3 sm:grid-cols-2">
            <p>
              <strong>MPI_Gather</strong>
              <br />
              Rank 0 receives the list [{results.join(', ')}]. It still needs to add the entries.
            </p>
            <p>
              <strong>MPI_Reduce · MPI_SUM</strong>
              <br />
              Rank 0 receives one total, {sum(results)}. No separate gather is needed.
            </p>
          </div>
        )}
      </div>
      <div className="flex justify-between">
        <button disabled={!step} className="disabled:opacity-40" onClick={() => go(step - 1)}>
          Previous
        </button>
        <span>{step + 1} / 4</span>
        <button className="disabled:opacity-40" disabled={step === 3} onClick={() => go(step + 1)}>
          Next step
        </button>
      </div>
    </details>
  )
}
