import { useEffect, useState, type FormEvent } from 'react'
import { api, type Kind, type MiniApp, type State } from './api'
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

function AppCard({ app, owner, refresh }: { app: MiniApp; owner: boolean } & Refresh) {
  const [text, setText] = useState('')
  const [dialog, setDialog] = useState<'source' | 'delete' | null>(null)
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
                      disabled={!owner || busy}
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
        {owner && (
          <button className="link" onClick={() => setDialog('delete')}>
            Delete
          </button>
        )}
      </footer>
      {dialog === 'source' && <Source app={app} onClose={() => setDialog(null)} />}
      {dialog === 'delete' && (
        <Dialog title={`Delete ${app.name}?`} onClose={() => setDialog(null)}>
          <p className="soft">A save point is made first, so you can rewind to get it back.</p>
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

export function Apps({ state, refresh }: { state: State } & Refresh) {
  const [adding, setAdding] = useState(false)
  const owner = state.role === 'owner'
  const apps = state.computer?.apps ?? []
  return (
    <main>
      <div className="page-head">
        <h1>Apps</h1>
        {owner && (
          <button className="button" onClick={() => setAdding(true)}>
            New app
          </button>
        )}
        <p>
          Each app is one small Python program with its own data file, stored on this computer.
          {!owner && ' Only the owner can change them.'}
        </p>
      </div>
      {apps.length === 0 ? (
        <p className="empty">
          {state.demo.phase === 'broken' ? 'The rogue program deleted them all.' : 'No apps yet.'}
        </p>
      ) : (
        <div className="apps">
          {apps.map((app) => (
            <AppCard key={app.slug} app={app} owner={owner} refresh={refresh} />
          ))}
        </div>
      )}
      {adding && <NewApp onClose={() => setAdding(false)} refresh={refresh} />}
    </main>
  )
}
