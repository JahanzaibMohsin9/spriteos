/** Answers the page from a recording of the live site, for when the Sprites are off.
 * Nothing here is made up: `scripts/record_standby.py` did all of it on the real computer. What
 * was not recorded is refused, in plain words. */
import type { Answer, Demo, Letter, Misfit, State } from './api'
import raw from '../standby/recording.json'

interface Break {
  ms: number
  demo: Demo
  state: State
  back_ms: number
  done: Demo
}
interface Recorded {
  made_at: number
  state: State
  breaks: Record<string, Break>
  misfits: Misfit[]
  let_loose: Record<string, { ms: number; outcome: unknown }>
  answers: Record<string, Answer>
  sources: Record<string, unknown>
  changes: Record<string, unknown>
  again: Record<string, { ms: number; outcome: unknown }>
  orders: unknown
  letters: Record<string, { ms: number; frames: { at: number; told: Letter }[]; broken?: State; back_ms?: number; done?: Demo }>
}
const tape = raw as unknown as Recorded
const REWINDS_AFTER_S = 90

let demo: Demo = { phase: 'idle' }
let shown: State = tape.state
let broken: { back_ms: number; done: Demo } | null = null
let timer = 0
const following = new Map<string, { started: number; text: string }>()

const now = () => Date.now() / 1000
const wait = (ms: number) => new Promise<void>((done) => setTimeout(done, ms))
function refuse(what: string): never {
  throw new Error(`${what} This is a recording. Try it on the live one.`)
}

function breakNow(state: State, report: Demo, back: { back_ms: number; done: Demo }) {
  demo = { ...report, phase: 'broken', rewinds_at: now() + REWINDS_AFTER_S }
  shown = state
  broken = back
  clearTimeout(timer)
  timer = window.setTimeout(() => void rewind(), REWINDS_AFTER_S * 1000)
}

async function rewind(): Promise<Demo> {
  if (!broken || demo.phase !== 'broken') return demo
  clearTimeout(timer)
  const { back_ms, done } = broken
  demo = { ...demo, phase: 'rewinding' }
  await wait(back_ms)
  broken = null
  shown = tape.state
  return (demo = { ...done, finished_at: now() })
}

function follow(id: string): Letter {
  const letter = following.get(id)
  const recorded = letter && tape.letters[letter.text]
  if (!letter || !recorded) throw new Error('There is no such letter.')
  const past = Date.now() - letter.started
  const frames = recorded.frames.filter((f) => f.at <= past)
  return (frames.at(-1) ?? recorded.frames[0]).told
}

export async function answer(method: string, path: string, body?: unknown): Promise<unknown> {
  const said = (body ?? {}) as Record<string, string>
  const [, area, id, what] = path.split('/')
  if (path === '/state') {
    return { ...shown, demo, now: now(), sign_in: false, restoring: demo.phase === 'rewinding' }
  }
  if (path === '/demo/break') {
    const recorded = tape.breaks[said.kind]
    demo = { phase: 'breaking' }
    await wait(recorded.ms)
    breakNow(recorded.state, recorded.demo, recorded)
    return demo
  }
  if (path === '/demo/rewind') return rewind()
  if (path === '/misfits') return tape.misfits
  if (path === '/ask') {
    await wait(400)
    return tape.answers[said.text] ?? refuse('Only the example questions work here.')
  }
  if (area === 'misfits') {
    await wait(tape.let_loose[id].ms)
    return tape.let_loose[id].outcome
  }
  if (path === '/letters/orders') return tape.orders
  if (path === '/letters') {
    const recorded = tape.letters[said.text]
    if (!recorded) refuse('Only the two example letters work here.')
    following.set(said.id, { started: Date.now(), text: said.text })
    await wait(recorded.ms)
    if (recorded.broken && recorded.done) {
      breakNow(recorded.broken, recorded.broken.demo, { back_ms: recorded.back_ms ?? 0, done: recorded.done })
    }
    return follow(said.id)
  }
  if (area === 'letters') return follow(id)
  if (what === 'source' && tape.sources[id]) return tape.sources[id]
  if (what === 'changes' && tape.changes[id]) return tape.changes[id]
  if (what === 'again') {
    const recorded = tape.again[`${id}/${(body as { attempt: number }).attempt}`]
    if (recorded) {
      await wait(recorded.ms)
      return recorded.outcome
    }
  }
  return refuse(method === 'GET' ? 'That was not recorded.' : 'Nothing can be changed here.')
}
