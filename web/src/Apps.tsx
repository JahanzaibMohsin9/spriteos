import { useEffect, useState, type FormEvent } from 'react'
import { api, isBroken, type Build, type Kind, type MiniApp, type State } from './api'
import { BuildDialog, Composer, CurrentBuild, isBusy } from './Builds'
import { Misfits } from './Misfits'
import { Dialog, Example, Problem, useAction } from './ui'

type Refresh = { refresh: () => Promise<void> }

function Source({ app, onClose }: { app: MiniApp; onClose: () => void }) {
  const [code, setCode] = useState<string | null>(null)
  const { error, run } = useAction()
  useEffect(() => {
    void run(async () => {
      setCode((await api<{ source: string }>('GET', `/apps/${app.slug}/source`)).source)
    })
  }, [app.slug, run])
  return (
    <Dialog title={app.name} onClose={onClose}>
      <p className="soft">The whole program, as it is on this computer.</p>
      <Problem>{error}</Problem>
      {!error && <pre tabIndex={0}>{code ?? 'Loading'}</pre>}
    </Dialog>
  )
}

function AppCard(
  props: { app: MiniApp; state: State; build?: Build } & Refresh,
) {
  const { app, state, build, refresh } = props
  const owner = state.role === 'owner'
  const local = state.computer?.mode === 'local'
  const [text, setText] = useState('')
  const [dialog, setDialog] = useState<'source' | 'delete' | 'build' | 'change' | null>(null)
  const { busy, error, run } = useAction()
  const act = (action: string, value: string) =>
    run(async () => {
      await api('POST', `/apps/${app.slug}`, { action, value })
      await refresh()
    })
  async function add(event: FormEvent) {
    event.preventDefault()
    if (await act('add', text)) setText('')
  }
  if (app.testing) {
    return (
      <article className="app">
        <p className="soft">A new program is being tested here.</p>
      </article>
    )
  }
  return (
    <article className="app" data-alert={app.alert || undefined}>
      <header>
        <h2>{app.name}</h2>
        {app.example && <Example />}
      </header>
      {!app.ok ? (
        <p className="problem">This app stopped working: {app.error}</p>
      ) : (
        <>
          <p className="headline">{app.headline}</p>
          {app.progress != null && (
            <div className="bar" aria-hidden="true">
              <i style={{ width: `${app.progress * 100}%` }} />
            </div>
          )}
          {app.note && <p className="soft">{app.note}</p>}
          <ul className="rows">
            {app.rows?.map((row, i) => (
              <li key={`${i}-${row.text}`} data-alert={row.alert || undefined}>
                {row.can_toggle ? (
                  <label>
                    <input
                      type="checkbox"
                      checked={row.done ?? false}
                      disabled={busy || !(owner || app.example)}
                      onChange={() => act('toggle', String(i))}
                    />
                    <span>{row.text}</span>
                  </label>
                ) : (
                  <span>{row.text}</span>
                )}
                <span className="value">{row.value}</span>
                {owner && (
                  <button
                    className="remove"
                    aria-label={`Remove ${row.text}`}
                    disabled={busy}
                    onClick={() => act('remove', String(i))}
                  >
                    ×
                  </button>
                )}
              </li>
            ))}
          </ul>
          {owner && (
            <form className="inline" onSubmit={add}>
              <input
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={app.add_hint}
                aria-label={`Add to ${app.name}`}
                maxLength={200}
                required
              />
              <button className="quiet" disabled={busy}>
                Add
              </button>
            </form>
          )}
        </>
      )}
      {dialog === null && <Problem>{error}</Problem>}
      <footer>
        <button className="link" onClick={() => setDialog('source')}>
          View code
        </button>
        {build && (
          <button className="link" onClick={() => setDialog('build')}>
            How it was built
          </button>
        )}
        {state.can_build && (
          <button className="link" onClick={() => setDialog('change')}>
            Change
          </button>
        )}
        {owner && (
          <button className="link" onClick={() => setDialog('delete')}>
            Delete
          </button>
        )}
      </footer>
      {dialog === 'source' && <Source app={app} onClose={() => setDialog(null)} />}
      {dialog === 'build' && build && (
        <BuildDialog build={build} local={local} onClose={() => setDialog(null)} />
      )}
      {dialog === 'change' && (
        <Dialog title={`Change ${app.name}`} onClose={() => setDialog(null)}>
          <Composer app={app} refresh={refresh} onDone={() => setDialog(null)} />
        </Dialog>
      )}
      {dialog === 'delete' && (
        <Dialog title={`Delete ${app.name}?`} onClose={() => setDialog(null)}>
          <p className="soft">A save point is made first, so you can rewind to get it back.
            {build?.learned && ' What Claude learned from building it is forgotten.'}
          </p>
          <Problem>{error}</Problem>
          <div className="actions">
            <button className="quiet" onClick={() => setDialog(null)}>
              Keep it
            </button>
            <button
              className="button danger"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await api('DELETE', `/apps/${app.slug}`)
                  await refresh()
                })
              }
            >
              Delete app
            </button>
          </div>
        </Dialog>
      )}
    </article>
  )
}

const KINDS: [Kind, string, string][] = [
  ['habits', 'Habits', 'Tick things off daily and keep a streak'],
  ['budget', 'Budget', 'Track spending against a limit'],
  ['countdown', 'Countdown', 'See how long until each date'],
]

function NewApp({ onClose, refresh }: { onClose: () => void } & Refresh) {
  const [name, setName] = useState('')
  const [kind, setKind] = useState<Kind>('habits')
  const { busy, error, run } = useAction()
  async function submit(event: FormEvent) {
    event.preventDefault()
    const made = await run(async () => {
      await api('POST', '/apps', { name, kind })
      await refresh()
    })
    if (made) onClose()
  }
  return (
    <Dialog title="New app" onClose={onClose}>
      <form onSubmit={submit}>
        <fieldset>
          <legend>Type</legend>
          {KINDS.map(([id, label, about]) => (
            <label key={id} className="choice">
              <input type="radio" name="kind" checked={kind === id} onChange={() => setKind(id)} />
              <span>
                <b>{label}</b>
                {about}
              </span>
            </label>
          ))}
        </fieldset>
        <label className="field">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} required />
        </label>
        <Problem>{error}</Problem>
        <div className="actions">
          <button type="button" className="quiet" onClick={onClose}>
            Cancel
          </button>
          <button className="button" disabled={busy}>
            {busy ? 'Adding' : 'Add app'}
          </button>
        </div>
      </form>
    </Dialog>
  )
}

export function Apps(props: { state: State; part: string } & Refresh) {
  const { state, part, refresh } = props
  const [adding, setAdding] = useState(false)
  const owner = state.role === 'owner'
  const written = (slug: string) => state.builds.some((b) => b.slug === slug && b.state === 'done')
  // The ones Claude wrote come first. Otherwise the order stays as it is.
  const apps = [...(state.computer?.apps ?? [])].sort(
    (a, b) => Number(written(b.slug)) - Number(written(a.slug)),
  )
  const byClaude = apps.filter((a) => written(a.slug)).length
  return (
    <main>
      <div className="page-head">
        <h1>Apps</h1>
        {owner && (
          <button className="quiet" onClick={() => setAdding(true)}>
            Use a template
          </button>
        )}
        <p>
          Each app is one small Python program with its own data file, stored on this computer.
          {!owner &&
            ' Tick something off. Then break the computer, rewind it, and see if your tick survived.'}
          {owner && ' The examples start over each day, unless you change their code.'}
        </p>
        {!owner && byClaude > 0 && (
          <p>
            Claude wrote the first {byClaude}. Asking it for a new app uses the owner’s plan, so
            only the owner can. Open “How it was built” to see every step
            {state.builds.some((b) => b.replays) && ', and to run a try that failed once more'}.
          </p>
        )}
      </div>
      {state.can_build && !state.builds.some(isBusy) && <Composer refresh={refresh} />}
      {owner && !state.can_build && (
        <p className="hint">
          Claude can build apps here from a sentence, once it is signed in on the control Sprite.
          The README has the command.
        </p>
      )}
      <CurrentBuild state={state} />
      {apps.length === 0 ? (
        <p className="empty">
          {!isBroken(state)
            ? 'No apps yet.'
            : state.demo.phase === 'done'
              ? 'They are back. One moment.'
              : state.demo.report?.kind === 'ransom'
                ? 'The rogue program encrypted them all.'
                : 'The rogue program deleted them all.'}
        </p>
      ) : (
        <div className="apps">
          {apps.map((app) => (
            <AppCard
              key={app.slug}
              app={app}
              state={state}
              build={state.builds.find((b) => b.slug === app.slug && b.state === 'done')}
              refresh={refresh}
            />
          ))}
        </div>
      )}
      {state.computer && (
        <Misfits
          local={state.computer.mode === 'local'}
          broken={isBroken(state)}
          jump={part === 'bad'}
        />
      )}
      {adding && <NewApp onClose={() => setAdding(false)} refresh={refresh} />}
    </main>
  )
}
