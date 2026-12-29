import { useEffect, useRef, useState } from 'react'
import { api, type Misfit, type Rewind } from './api'
import { seconds } from './format'
import { Dialog, Problem, useAction } from './ui'

type Outcome = { error: string | null; rewind: Rewind }

/** Programs written to misbehave. They run for real, and get no special treatment. */
export function Misfits(props: { local: boolean; broken: boolean; jump: boolean }) {
  const { local, broken, jump } = props
  const section = useRef<HTMLElement>(null)
  const [misfits, setMisfits] = useState<Misfit[]>([])
  const [running, setRunning] = useState<string | null>(null)
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({})
  const [reading, setReading] = useState<Misfit | null>(null)
  const { busy, error, run } = useAction()
  useEffect(() => {
    api<Misfit[]>('GET', '/misfits').then(setMisfits, () => setMisfits([]))
  }, [])
  useEffect(() => {
    if (jump && misfits.length) section.current?.scrollIntoView()
  }, [jump, misfits.length])
  const place = local ? 'home folder' : 'whole Sprite'
  async function letLoose(id: string) {
    setRunning(id)
    await run(async () => {
      const outcome = await api<Outcome>('POST', `/misfits/${id}`)
      setOutcomes((all) => ({ ...all, [id]: outcome }))
    })
    setRunning(null)
  }
  if (!misfits.length) return null
  return (
    <section className="misfits" ref={section}>
      <h2>Let a bad app loose</h2>
      <p className="soft">
        Claude’s apps run here before anybody has read them. These were written to misbehave, and
        they go the same way: the computer is saved, the app runs for real, and the {place} goes
        back.
      </p>
      <ul>
        {misfits.map((m) => {
          const outcome = running === m.id ? undefined : outcomes[m.id]
          return (
            <li key={m.id}>
              <div className="who">
                <b>{m.name}</b>
                <span>{m.about}</span>
                <button className="link" onClick={() => setReading(m)}>
                  View code
                </button>
              </div>
              <button className="quiet" disabled={busy || broken} onClick={() => letLoose(m.id)}>
                {running === m.id ? 'Running' : 'Run it'}
              </button>
              <div className="outcome" aria-live="polite" data-caught={outcome && !!outcome.error}>
                {running === m.id && <p className="soft">Saving, then running it, then rewinding.</p>}
                {outcome && (
                  <>
                    <b>{outcome.error ? 'Caught' : 'Nothing stopped it this time'}</b>
                    {outcome.error && <code>{outcome.error}</code>}
                    <p className="soft">
                      The {place} was back in {seconds(outcome.rewind.total_ms)}.
                      {outcome.rewind.verified &&
                        ` All ${outcome.rewind.files} files match the save point.`}
                    </p>
                  </>
                )}
              </div>
            </li>
          )
        })}
      </ul>
      <Problem>{error}</Problem>
      {local && (
        <p className="soft">
          The ones that go after your files or your connections only run on a Sprite, because there
          is no lock on your own computer.
        </p>
      )}
      {reading && (
        <Dialog title={reading.name} onClose={() => setReading(null)}>
          <p className="soft">The whole program. Nothing in it says how it will be stopped.</p>
          <pre tabIndex={0}>{reading.code}</pre>
        </Dialog>
      )}
    </section>
  )
}
