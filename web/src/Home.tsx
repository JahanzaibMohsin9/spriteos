import { useRef, useState, type FormEvent } from 'react'
import { api, isBroken, type Answer, type Finding, type State } from './api'
import { WrittenHere } from './Builds'
import { clockOf, dayOf, daysUntil, longDay, plural, seconds, sentence, shortDate, title } from './format'
import { Example, Problem, useAction } from './ui'

function Due({ due }: { due: string | null }) {
  if (!due) return <span className="due" />
  const days = daysUntil(due)
  const [big, small] =
    days < 0
      ? [String(-days), days === -1 ? 'day late' : 'days late']
      : days === 0
        ? ['0', 'days, due today']
        : [String(days), days === 1 ? 'day left' : 'days left']
  return (
    <span className="due" data-soon={days <= 14 || undefined}>
      <b>{big}</b>
      {small}
    </span>
  )
}

function Item({ finding }: { finding: Finding }) {
  return (
    <li>
      <a href={`#/documents/${finding.document_id}`}>
        <Due due={finding.due} />
        <span className="what">
          <b>{finding.who}</b>
          <span>{finding.facts.map(sentence).join(' ')}</span>
        </span>
        {finding.example && <Example />}
      </a>
    </li>
  )
}

const RETURNS = 'How long do I have to return the gifts?'
const TRY = {
  local: [RETURNS, 'When is the lease notice deadline?'],
  // Shares no word with the invoice it finds, which only a search by meaning can do.
  sprite: [RETURNS, 'Why did my online backup get more expensive?'],
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((done, failed) => {
    const reader = new FileReader()
    reader.onload = () => done(String(reader.result).split(',')[1] ?? '')
    reader.onerror = () => failed(new Error('Could not read the recording.'))
    reader.readAsDataURL(blob)
  })
}

function Ask({ state, deepgram }: { state: State; deepgram: boolean }) {
  const [text, setText] = useState('')
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [recording, setRecording] = useState(false)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const { busy, error, run } = useAction()
  const ask = (question: string) =>
    run(async () => {
      setText(question)
      setAnswer(await api<Answer>('POST', '/ask', { text: question }))
    })
  function submit(event: FormEvent) {
    event.preventDefault()
    void ask(text)
  }
  async function toggleMic() {
    if (recording && recorderRef.current) {
      recorderRef.current.stop()
      setRecording(false)
      return
    }
    await run(async () => {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const rec = new MediaRecorder(stream)
      chunksRef.current = []
      rec.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data)
      }
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        const blob = new Blob(chunksRef.current, { type: rec.mimeType || 'audio/webm' })
        void run(async () => {
          const data = await blobToBase64(blob)
          const heard = await api<{ transcript: string }>('POST', '/listen', {
            data,
            content_type: blob.type || 'audio/webm',
          })
          if (!heard.transcript) throw new Error('No speech was heard. Try again.')
          setText(heard.transcript)
          setAnswer(await api<Answer>('POST', '/ask', { text: heard.transcript }))
        })
      }
      recorderRef.current = rec
      rec.start()
      setRecording(true)
    })
  }
  const known = (id: string) =>
    state.computer?.findings
      .find((f) => f.document_id === id)
      ?.facts.map(sentence)
      .join(' ')
  const examples = state.computer?.documents.some((d) => d.example)
  return (
    <section className="ask">
      <h2>Search your documents</h2>
      <form className="inline" onSubmit={submit}>
        <input
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          aria-label="What are you looking for?"
          placeholder="What are you looking for?"
          minLength={2}
          maxLength={200}
          required
        />
        {deepgram && (
          <button type="button" className="quiet" disabled={busy && !recording} onClick={() => void toggleMic()}>
            {recording ? 'Stop' : 'Speak'}
          </button>
        )}
        <button className="button" disabled={busy}>
          {busy ? 'Searching' : 'Search'}
        </button>
      </form>
      <Problem>{error}</Problem>
      {!answer && examples && (
        <p className="tries">
          {TRY[state.computer?.mode ?? 'local'].map((t) => (
            <button key={t} className="link" disabled={busy} onClick={() => ask(t)}>
              {t}
            </button>
          ))}
        </p>
      )}
      {answer && (
        <div className="answer" aria-live="polite">
          {answer.matches.length === 0 && <p>Nothing in your documents matches that.</p>}
          {answer.matches.slice(0, 3).map((m) => (
            <a key={m.document_id} href={`#/documents/${m.document_id}`}>
              <span>{m.line || known(m.document_id) || title(m.document)}</span>
              {(m.line || known(m.document_id)) && <small>{title(m.document)}</small>}
            </a>
          ))}
          {answer.matches.length > 0 && (
            <p className="soft">
              {answer.searched_with === 'pinecone'
                ? 'Closest in meaning first, found with Pinecone.'
                : 'Matched by word, because this is local mode.'}
            </p>
          )}
        </div>
      )}
    </section>
  )
}

function Start({ refresh }: { refresh: () => Promise<void> }) {
  const { busy, error, run } = useAction()
  return (
    <div className="empty">
      <p>There is nothing on this computer yet.</p>
      <p className="soft">
        Add some example documents and apps. Visitors only ever see the examples.
      </p>
      <button
        className="button"
        disabled={busy}
        onClick={() =>
          run(async () => {
            await api('POST', '/examples')
            await refresh()
          })
        }
      >
        {busy ? 'Adding' : 'Add the examples'}
      </button>
      <Problem>{error}</Problem>
    </div>
  )
}

/** Counted by the control plane, which is not part of what breaks. */
function Record({ state }: { state: State }) {
  const { broken, back, ms } = state.record
  if (!broken) return null
  const middle = [...ms].sort((a, b) => a - b)[Math.floor(ms.length / 2)]
  return (
    <dl className="record">
      <div>
        <dt>{broken === 1 ? 'time' : 'times'} broken</dt>
        <dd>{broken}</dd>
      </div>
      <div>
        <dt>{back === 1 ? 'time' : 'times'} back</dt>
        <dd>{back}</dd>
      </div>
      {middle != null && (
        <div>
          <dt>usual rewind</dt>
          <dd>{seconds(middle)}</dd>
        </div>
      )}
    </dl>
  )
}

export function Home({ state, refresh }: { state: State; refresh: () => Promise<void> }) {
  const { role, computer } = state
  const findings = computer?.findings ?? []
  const apps = computer?.apps ?? []
  const deepgram = Boolean(computer?.services.some((s) => s.id === 'deepgram' && s.state === 'connected'))
  const [speaking, setSpeaking] = useState(false)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const voice = useAction()

  async function toggleListen() {
    if (speaking && audioRef.current) {
      audioRef.current.pause()
      audioRef.current = null
      setSpeaking(false)
      return
    }
    await voice.run(async () => {
      const reply = await fetch('/api/speak', { method: 'POST', credentials: 'same-origin' })
      if (!reply.ok) {
        const body = await reply.json().catch(() => ({}))
        throw new Error(typeof body.detail === 'string' ? body.detail : `Voice answered ${reply.status}.`)
      }
      const url = URL.createObjectURL(await reply.blob())
      const audio = new Audio(url)
      audioRef.current = audio
      audio.onended = () => {
        URL.revokeObjectURL(url)
        audioRef.current = null
        setSpeaking(false)
      }
      audio.onerror = () => {
        URL.revokeObjectURL(url)
        audioRef.current = null
        setSpeaking(false)
      }
      setSpeaking(true)
      await audio.play()
    })
  }
  const nothing =
    !apps.length && !computer?.documents.length && !computer?.documents_loading
  const broken = isBroken(state)
  return (
    <main className="home">
      {role === 'visitor' ? (
        <div className="lead">
          <h1>A personal computer you’re allowed to break</h1>
          <p>
            It reads paperwork, spots deadlines and price rises, and runs small apps
            {state.builds.length > 0 && ' written by Claude'}, all on one Fly.io Sprite. Press Break
            it and choose a disaster, or <a href="#/apps/bad">let a bad app loose</a>. The damage is
            real, and the whole computer comes back in seconds.
          </p>
          <Record state={state} />
        </div>
      ) : (
        <div className="lead">
          <h1>{longDay(new Date())}</h1>
          <p>
            {computer?.review_error
              ? 'The program that checks your documents is broken.'
              : findings.length
                ? `${plural(findings.length, 'document needs', 'documents need')} a decision${
                    findings[0].due ? `, the first by ${shortDate(findings[0].due)}` : ''
                  }.`
                : computer?.documents_loading
                  ? 'Checking your documents.'
                  : 'Nothing needs a decision.'}
          </p>
        </div>
      )}
      {nothing && !broken && !computer?.documents_error ? (
        role === 'owner' ? (
          <Start refresh={refresh} />
        ) : (
          <p className="empty">The owner has not added anything to show yet.</p>
        )
      ) : (
        <div className="desk">
          <section className="needs">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.75rem' }}>
              <h2>Deadlines and price rises</h2>
              {deepgram && !broken && findings.length > 0 && (
                <button
                  type="button"
                  className="quiet"
                  disabled={voice.busy && !speaking}
                  onClick={() => void toggleListen()}
                >
                  {speaking ? 'Stop' : voice.busy ? 'Reading' : 'Listen'}
                </button>
              )}
            </div>
            <Problem>{voice.error}</Problem>
            <Problem>{computer?.documents_error}</Problem>
            {computer?.review_error ? (
              <div className="broken-part">
                <b>The document review stopped working</b>
                <code>{computer.review_error}</code>
              </div>
            ) : (
              <ul>
                {findings.map((f) => (
                  <Item key={f.document_id} finding={f} />
                ))}
              </ul>
            )}
            {computer?.documents_loading && <p className="soft">Getting the documents from Box.</p>}
            {!findings.length &&
              !computer?.review_error &&
              !computer?.documents_error &&
              !computer?.documents_loading && (
              <p className="soft">No price rises or deadlines in your documents.</p>
            )}
            {state.daily && state.daily.documents > 0 && !broken && (
              <p className="daily">
                It also does this by itself, once a day. On {dayOf(state.daily.at)} at{' '}
                {clockOf(state.daily.at)} it woke up and read all{' '}
                {plural(state.daily.documents, 'document')} again.
              </p>
            )}
            <WrittenHere state={state} />
          </section>
          <div className="side">
            <Ask state={state} deepgram={deepgram} />
            <section className="tiles">
              <h2>Apps</h2>
              {apps.length === 0 &&
                (broken ? (
                  <div className="broken-part">
                    <b>{state.demo.report?.kind === 'ransom' ? 'The apps are locked' : 'The apps are gone'}</b>
                  </div>
                ) : (
                  <p className="soft">No apps yet.</p>
                ))}
              <ul>
                {apps.map((app) => (
                  <li key={app.slug}>
                    <a href="#/apps">
                      <span>{app.name}</span>
                      <b data-alert={!app.ok || undefined}>
                        {app.ok ? app.headline : 'Stopped working'}
                      </b>
                      {app.progress != null && (
                        <span className="bar" aria-hidden="true">
                          <i style={{ width: `${app.progress * 100}%` }} />
                        </span>
                      )}
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </div>
      )}
    </main>
  )
}
