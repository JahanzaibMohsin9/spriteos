import { useState, type FormEvent } from 'react'
import { api, type Doc, type State } from './api'
import { Composer, isBusy } from './Builds'
import { dayAndClock, sentence, title } from './format'
import { Dialog, Example, Problem, useAction } from './ui'

function NewDocument(props: { onClose: () => void; refresh: () => Promise<void>; place: string }) {
  const [name, setName] = useState('')
  const [text, setText] = useState('')
  const { busy, error, run } = useAction()
  async function submit(event: FormEvent) {
    event.preventDefault()
    const saved = await run(async () => {
      await api('POST', '/documents', { name, text })
      await props.refresh()
    })
    if (saved) props.onClose()
  }
  async function read(file: File | undefined) {
    if (!file) return
    if (/\.pdf$/i.test(file.name)) {
      const read = await run(async () => {
        if (file.size > 5_000_000) throw new Error('That PDF is over 5 MB.')
        const data = await asBase64(file)
        setText((await api<{ text: string }>('POST', '/pdf', { data })).text)
      })
      if (!read) return
    } else {
      setText((await file.text()).slice(0, 20_000))
    }
    if (!name) setName(title(file.name).slice(0, 80))
  }
  return (
    <Dialog title="Add a document" onClose={props.onClose}>
      <form onSubmit={submit}>
        <label className="field">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required />
        </label>
        <label className="field">
          Text
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={8}
            maxLength={20_000}
            placeholder={'Vendor: Acme\nNew monthly rate: $40.00\nRenewal date: 2027-02-01'}
            required
          />
        </label>
        <label className="field">
          Or open a PDF or text file
          <input
            type="file"
            accept=".pdf,.txt,.md,.csv,text/plain,application/pdf"
            onChange={(e) => read(e.target.files?.[0])}
          />
        </label>
        <Problem>{error}</Problem>
        <div className="actions">
          <button type="button" className="quiet" onClick={props.onClose}>
            Cancel
          </button>
          <button className="button" disabled={busy}>
            {busy ? 'Saving' : `Save to ${props.place}`}
          </button>
        </div>
      </form>
    </Dialog>
  )
}

const REPLY = 'Reply to '

/** Claude drafts, the owner edits. Nothing is ever sent from here. */
function Reply(props: { doc: Doc; onClose: () => void; refresh: () => Promise<void>; place: string }) {
  const { doc, onClose, refresh, place } = props
  const [wish, setWish] = useState('')
  const [text, setText] = useState('')
  const { busy, error, run } = useAction()
  const draft = () =>
    run(async () => {
      setText((await api<{ text: string }>('POST', `/documents/${doc.id}/draft`, { wish })).text)
    })
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!text) return void draft()
    const name = `${REPLY}${title(doc.name)}`.slice(0, 80)
    const saved = await run(async () => {
      await api('POST', '/documents', { name, text, example: doc.example })
      await refresh()
    })
    if (saved) onClose()
  }
  return (
    <Dialog title={`Reply to ${title(doc.name)}`} onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">
          What do you want to say? You can leave this empty.
          <input
            value={wish}
            onChange={(e) => setWish(e.target.value)}
            maxLength={400}
            placeholder="Ask for a lower price"
          />
        </label>
        {text && (
          <label className="field">
            Claude’s draft
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={14}
              maxLength={20_000}
            />
          </label>
        )}
        <Problem>{error}</Problem>
        <div className="actions">
          <button type="button" className="quiet" onClick={onClose}>
            Cancel
          </button>
          {text && (
            <button type="button" className="quiet" disabled={busy} onClick={draft}>
              Draft again
            </button>
          )}
          <button className="button" disabled={busy}>
            {text ? (busy ? 'Working' : `Save to ${place}`) : busy ? 'Claude is writing' : 'Draft it'}
          </button>
        </div>
      </form>
    </Dialog>
  )
}

function asBase64(file: File): Promise<string> {
  return new Promise((done, failed) => {
    const reader = new FileReader()
    reader.onload = () => done(String(reader.result).split(',')[1] ?? '')
    reader.onerror = () => failed(new Error('That file could not be opened.'))
    reader.readAsDataURL(file)
  })
}

export function Documents(props: { state: State; id: string; refresh: () => Promise<void> }) {
  const { state, id, refresh } = props
  const [adding, setAdding] = useState(false)
  const [making, setMaking] = useState(false)
  const [replying, setReplying] = useState(false)
  const computer = state.computer
  const found = computer?.documents ?? []
  // Each reply goes right below the document it answers.
  const replyTo = (d: Doc) => found.find((r) => title(r.name) === `${REPLY}${title(d.name)}`)
  const replies = new Set(found.map(replyTo))
  const documents = found
    .filter((d) => !replies.has(d))
    .flatMap((d) => [d, replyTo(d)].filter((x) => x !== undefined))
  const open = documents.find((d) => d.id === id)
  const reading = open ?? documents[0]
  const finding = computer?.findings.find((f) => f.document_id === reading?.id)
  const local = computer?.mode === 'local'
  const place = local ? 'this computer' : 'Box'
  const same = (name: string) => documents.find((d) => title(d.name) === name)
  const answers = reading?.name.startsWith(REPLY)
    ? same(title(reading.name).slice(REPLY.length))
    : undefined
  const reply = reading && same(`${REPLY}${title(reading.name)}`)
  return (
    <main>
      <div className="page-head">
        <h1>Documents</h1>
        {state.role === 'owner' && (
          <button className="button" onClick={() => setAdding(true)}>
            Add document
          </button>
        )}
        <p>
          {local
            ? 'Kept in a folder outside the part that rewinds.'
            : 'Kept in a SpriteOS folder in Box, so they survive anything that happens here.'}
        </p>
      </div>
      <Problem>{computer?.documents_error}</Problem>
      {computer?.documents_loading && <p className="empty">Getting the documents from Box.</p>}
      {documents.length === 0 && !computer?.documents_error && !computer?.documents_loading && (
        <p className="empty">No documents yet.</p>
      )}
      {reading && (
        <div className="library" data-open={open ? '' : undefined}>
          <ul className="shelf">
            {documents.map((d) => (
              <li key={d.id}>
                <a
                  href={`#/documents/${d.id}`}
                  aria-current={d.id === reading.id ? 'true' : undefined}
                >
                  <b>{title(d.name)}</b>
                  <span>{dayAndClock(d.updated_at)}</span>
                </a>
              </li>
            ))}
          </ul>
          <article className="paper">
            <a className="back" href="#/documents">
              All documents
            </a>
            <header>
              <h2>{title(reading.name)}</h2>
              {reading.example && <Example />}
            </header>
            {answers && (
              <p className="linked">
                Drafted by Claude from{' '}
                <a href={`#/documents/${answers.id}`}>{title(answers.name)}</a>
              </p>
            )}
            {reply && (
              <p className="linked">
                <a href={`#/documents/${reply.id}`}>Read the reply Claude drafted</a>
              </p>
            )}
            {finding && <p className="noted">{finding.facts.map(sentence).join(' ')}</p>}
            <div className="text">{reading.text}</div>
            {state.can_build && (
              <div className="make">
                {!answers && (
                  <button className="quiet" onClick={() => setReplying(true)}>
                    Draft a reply
                  </button>
                )}
                <button
                  className="quiet"
                  disabled={state.builds.some(isBusy)}
                  onClick={() => setMaking(true)}
                >
                  Make an app from this
                </button>
              </div>
            )}
          </article>
        </div>
      )}
      {making && reading && (
        <Dialog title={`An app from ${title(reading.name)}`} onClose={() => setMaking(false)}>
          <Composer
            doc={reading}
            refresh={refresh}
            onDone={() => {
              setMaking(false)
              location.hash = '/apps'
            }}
          />
        </Dialog>
      )}
      {replying && reading && (
        <Reply
          doc={reading}
          refresh={refresh}
          place={place}
          onClose={() => setReplying(false)}
        />
      )}
      {adding && (
        <NewDocument
          onClose={() => setAdding(false)}
          refresh={refresh}
          place={place}
        />
      )}
    </main>
  )
}
