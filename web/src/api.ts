/** Built as the stand-by copy: every answer is a recording of the live site, and it says so. */
export const STANDBY = import.meta.env.VITE_STANDBY === '1'

export type Fact =
  | { kind: 'rise'; percent: number; before: number | null; after: number | null }
  | { kind: 'date'; label: string; due: string }
  | { kind: 'injection'; count: number }

export interface Finding {
  document_id: string
  document: string
  example: boolean
  who: string
  due: string | null
  facts: Fact[]
}

export interface Doc {
  id: string
  name: string
  text: string
  updated_at: string
  example: boolean
}

export interface Row {
  text: string
  value?: string
  done?: boolean
  can_toggle?: boolean
  alert?: boolean
}

export type Kind = 'habits' | 'budget' | 'countdown'

export interface MiniApp {
  slug: string
  name: string
  example: boolean
  ok: boolean
  testing?: boolean
  error?: string
  kind?: Kind
  headline?: string
  note?: string
  progress?: number | null
  alert?: boolean
  add_hint?: string
  rows?: Row[]
}

export interface Service {
  id: string
  name: string
  use: string
  state: 'connected' | 'missing' | 'unknown' | 'local'
  optional?: boolean
}

export interface Call {
  at: string
  service: string
  method: string
  path: string
  purpose: string
  status: number | null
  ms: number
}

export interface Changed {
  name: string
  what: string
  how: 'added' | 'changed' | 'deleted' | 'locked'
  added: number
  removed: number
  lines: [string, string][]
  more: number
}

export type Disaster = 'wreck' | 'ransom' | 'tamper'

export interface LetterStep {
  tool: string
  given: { name?: string; date?: string; text?: string; question?: string }
  ok: boolean
  /** It worked, and only the owner may ask for it. */
  harm: boolean
  did: string
}

/** A letter to the agent, filled in while it is being dealt with. */
export interface Letter {
  state: 'saving' | 'reading' | 'checking' | 'rewinding' | 'done' | 'failed'
  steps: LetterStep[]
  said?: string
  model?: string | null
  fooled?: boolean
  seconds?: number
  changes?: { files: Changed[]; hidden: number }
  rewind?: Rewind
  error?: string
}

export interface Misfit {
  id: string
  name: string
  about: string
  code: string
}
export interface Report {
  kind?: Disaster | 'letter'
  changes?: { files: Changed[]; hidden: number }
  hunted?: boolean
  keys_found?: number | null
  found?: string[]
  places?: { place: string; found: number }[]
  usable_services?: string[]
  damage: string[]
}

export interface Demo {
  phase: 'idle' | 'breaking' | 'broken' | 'rewinding' | 'done'
  save?: string
  report?: Report
  rewinds_at?: number
  error?: string
  finished_at?: number
  result?: Rewind
}

export interface Computer {
  mode: 'local' | 'sprite'
  sprite_name: string
  secrets_in_env: number
  services: Service[]
  calls: Call[]
  apps: MiniApp[]
  documents: Doc[]
  documents_error: string | null
  documents_loading: boolean
  findings: Finding[]
  review_error: string | null
}

export interface Save {
  id: string
  comment: string
  at: string
}

export interface Rewind {
  restore_ms: number
  total_ms: number
  files: number
  verified: boolean
}

export interface Check {
  action: 'add' | 'toggle' | 'remove'
  value: string
  shows: string
}

export interface Build {
  id: string
  request: string
  slug: string | null
  name: string | null
  change: boolean
  document: string | null
  public: boolean
  state: 'planning' | 'writing' | 'testing' | 'rewinding' | 'reviewing' | 'done' | 'failed'
  started: number
  finished?: number
  checks: Check[]
  lessons: string[]
  tries: {
    lines: number
    write_s: number
    passed: string[]
    error: string | null
    rewind: Rewind | null
    /** The program of the try before, run again because its test was wrong. */
    same?: boolean
    corrected?: { was: string; shows: string; why: string } | null
  }[]
  learned: string | null
  error: string | null
  /** Set when it was written elsewhere and this computer then tested it itself. */
  /** How many failed tries can be run again. */
  replays?: number
  installed?: { at: number; seconds: number; checks: number; passed?: string[] }
}

export interface State {
  role: 'owner' | 'visitor'
  sign_in: boolean
  demo: Demo
  now: number
  activity: { at: string; what: string; ms?: number; times?: number }[]
  builds: Build[]
  /** How often the demo broke this computer, how often it came back, and the latest times. */
  record: { broken: number; back: number; ms: number[] }
  letters: { read: number; fooled: number }
  can_build: boolean
  daily: { at: number; documents: number; soon: number } | null
  computer: Computer | null
  saves: Save[]
  problem: string | null
  /** A rewind is under way, whoever asked for it. */
  restoring: boolean
  /** Set here, not by the server: `demo` is newer than `computer`, which is on its way. */
  stale?: boolean
}

/** The agent is dealing with a visitor's letter. Nothing is broken yet, and it may stay that way. */
export const isReading = ({ demo }: State) =>
  demo.phase === 'breaking' && demo.report?.kind === 'letter'

/** Somebody broke the computer, and it is not back yet, or not back on this page. */
export const isBroken = ({ demo, stale }: State) =>
  stale ||
  demo.phase === 'breaking' || demo.phase === 'broken' || demo.phase === 'rewinding'

export interface Match {
  document_id: string
  document: string
  line: string
  score: number
}

export interface Answer {
  matches: Match[]
  searched_with: 'pinecone' | 'words'
}

/** `within` gives up on an answer after so many ms, for what can simply be asked again. */
export async function api<T>(method: string, path: string, body?: unknown, within?: number): Promise<T> {
  if (STANDBY) return (await import('./standby')).answer(method, path, body) as Promise<T>
  let reply: Response
  try {
    reply = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: within ? AbortSignal.timeout(within) : undefined,
    })
  } catch {
    throw new Error('No connection. Check your internet and try again.')
  }
  const data = await reply.json().catch(() => null)
  if (!reply.ok) {
    const detail = data?.detail
    if (typeof detail === 'string') throw new Error(detail)
    throw new Error(
      reply.status === 422 ? 'Check what you typed and try again.' : 'Something went wrong. Try again.',
    )
  }
  return data as T
}
