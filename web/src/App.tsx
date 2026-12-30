import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { api, isReading, STANDBY, type Demo, type State } from './api'
import { Apps } from './Apps'
import { isBusy } from './Builds'
import { Connections } from './Connections'
import { Deck } from './Deck'
import { Documents } from './Documents'
import { Home } from './Home'
import { StandbyNote } from './StandbyNote'
import { Dialog, Problem, useAction } from './ui'

const PAGES = [
  ['', 'Home'],
  ['documents', 'Documents'],
  ['apps', 'Apps'],
  ['connections', 'Connections'],
] as const

// A Sprite sleeps, and stops costing money, when nobody asks it anything. So the page checks
// quickly while something is happening, slowly otherwise, and not at all once you stop using it.
const BUSY_MS = 1_000
const CALM_MS = 15_000
const IDLE_AFTER_MS = 4 * 60_000

function useComputer() {
  const [state, setState] = useState<State | null>(null)
  const [skew, setSkew] = useState(0)
  const [offline, setOffline] = useState<string | null>(null)
  const lastUsed = useRef(Date.now())
  // Answers can come back in another order than they were asked for. An older one is dropped.
  const asked = useRef(0)
  const shown = useRef(0)
  const refresh = useCallback(async () => {
    const turn = ++asked.current
    try {
      const next = await api<State>('GET', '/state')
      if (turn < shown.current) return
      shown.current = turn
      setSkew(next.now - Date.now() / 1000)
      // Mid-rewind the computer cannot answer. Keep showing it as it last was.
      setState((old) => (next.computer ? next : { ...next, computer: old?.computer ?? null }))
      setOffline(null)
    } catch (exc) {
      if (turn < shown.current) return
      setOffline(exc instanceof Error ? exc.message : 'No connection.')
    }
  }, [])

  const phase = state?.demo.phase ?? 'idle'
  const busy =
    !state?.computer ||
    !!state.problem ||
    state.computer.documents_loading ||
    ['breaking', 'broken', 'rewinding'].includes(phase) ||
    state.builds.some(isBusy)
  useEffect(() => {
    void refresh()
    const timer = setInterval(
      () => {
        if (!document.hidden && Date.now() - lastUsed.current < IDLE_AFTER_MS) void refresh()
      },
      busy ? BUSY_MS : CALM_MS,
    )
    const used = () => {
      const away = Date.now() - lastUsed.current
      lastUsed.current = Date.now()
      if (away > IDLE_AFTER_MS) void refresh()
    }
    const events = ['pointerdown', 'keydown', 'scroll', 'visibilitychange'] as const
    events.forEach((e) => document.addEventListener(e, used, { passive: true }))
    return () => {
      clearInterval(timer)
      events.forEach((e) => document.removeEventListener(e, used))
    }
  }, [busy, refresh])
  // What a break or rewind just reported, on screen before the next full check comes back.
  const setDemo = useCallback((demo: Demo) => {
    shown.current = ++asked.current
    setState((old) => old && { ...old, demo, restoring: false, stale: true })
  }, [])
  return { state, skew, offline, refresh, setDemo }
}

function useRoute() {
  const read = () => location.hash.replace(/^#\/?/, '').split('/')
  const [route, setRoute] = useState(read)
  useEffect(() => {
    const change = () => {
      setRoute(read())
      scrollTo(0, 0)
    }
    addEventListener('hashchange', change)
    return () => removeEventListener('hashchange', change)
  }, [])
  return route
}

function SignIn({ onClose, refresh }: { onClose: () => void; refresh: () => Promise<void> }) {
  const [key, setKey] = useState('')
  const { busy, error, run } = useAction()
  async function submit(event: FormEvent) {
    event.preventDefault()
    const done = await run(async () => {
      await api('POST', '/session', { key })
      await refresh()
    })
    if (done) onClose()
  }
  return (
    <Dialog title="Owner sign-in" onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">
          Owner key
          <input
            type="password"
            autoComplete="current-password"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            required
          />
        </label>
        <Problem>{error}</Problem>
        <div className="actions">
          <button type="button" className="quiet" onClick={onClose}>
            Cancel
          </button>
          <button className="button" disabled={busy}>
            {busy ? 'Signing in' : 'Sign in'}
          </button>
        </div>
      </form>
    </Dialog>
  )
}

export default function App() {
  const { state, skew, offline, refresh, setDemo } = useComputer()
  const [page, id = ''] = useRoute()
  const [signingIn, setSigningIn] = useState(false)
  const { run } = useAction()

  const phase = state?.demo.phase
  // What is on the page is from before the rewind, so it is faded until the computer has answered.
  const outdated = state?.stale || state?.restoring || phase === 'rewinding'
  const [mood, words] = offline
    ? ['off', 'No connection']
    : state && isReading(state) && !state.restoring
      ? ['wait', 'Reading a letter']
    : phase === 'broken' || (phase === 'breaking' && !state?.restoring)
      ? ['bad', 'Broken']
      : phase === 'rewinding' || state?.restoring
        ? ['wait', 'Rewinding']
        : state?.problem || !state?.computer
          ? ['wait', 'Waking up']
          : ['good', state.computer.mode === 'local' ? 'Running locally' : 'Running']

  return (
    <>
      {STANDBY && <StandbyNote />}
      <header className="top" data-old={outdated || undefined}>
        <a className="brand" href="#/">
          <img src={`${import.meta.env.BASE_URL}icon.svg`} alt="" width="26" height="26" />
          SpriteOS
        </a>
        <nav aria-label="Pages">
          {PAGES.map(([path, name]) => (
            <a key={path} href={`#/${path}`} aria-current={page === path ? 'page' : undefined}>
              {name}
            </a>
          ))}
        </nav>
        <span className="mood" data-mood={mood}>
          {words}
        </span>
        {state?.sign_in &&
          (state.role === 'owner' ? (
            <button
              className="quiet"
              onClick={() =>
                run(async () => {
                  await api('DELETE', '/session')
                  await refresh()
                })
              }
            >
              Sign out
            </button>
          ) : (
            <button className="quiet" onClick={() => setSigningIn(true)}>
              Sign in
            </button>
          ))}
      </header>

      {!state?.computer ? (
        <main>
          <div className="empty">
            <p>{offline ?? 'Waking the computer up.'}</p>
            {state?.problem && <p className="soft">{state.problem} Trying again.</p>}
          </div>
        </main>
      ) : page === 'documents' ? (
        <Documents state={state} id={id} refresh={refresh} />
      ) : page === 'apps' ? (
        <Apps part={id} state={state} refresh={refresh} />
      ) : page === 'connections' ? (
        <Connections state={state} />
      ) : (
        <Home state={state} refresh={refresh} />
      )}

      {state && <Deck state={state} skew={skew} refresh={refresh} setDemo={setDemo} />}
      {signingIn && <SignIn onClose={() => setSigningIn(false)} refresh={refresh} />}
    </>
  )
}
