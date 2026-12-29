import { useState, type FormEvent } from 'react'
import { api, type State } from './api'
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
    setText((await file.text()).slice(0, 20_000))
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
          Or open a text file
          <input
            type="file"
            accept=".txt,.md,.csv,text/plain"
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

export function Documents(props: { state: State; id: string; refresh: () => Promise<void> }) {
  const { state, id, refresh } = props
  const [adding, setAdding] = useState(false)
  const [making, setMaking] = useState(false)
  const computer = state.computer
  const documents = computer?.documents ?? []
  const open = documents.find((d) => d.id === id)
  const reading = open ?? documents[0]
  const finding = computer?.findings.find((f) => f.document_id === reading?.id)
  const local = computer?.mode === 'local'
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
            {finding && <p className="noted">{finding.facts.map(sentence).join(' ')}</p>}
            <div className="text">{reading.text}</div>
            {state.can_build && (
              <button
                className="quiet make"
                disabled={state.builds.some(isBusy)}
                onClick={() => setMaking(true)}
              >
                Make an app from this
              </button>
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
      {adding && (
        <NewDocument
          onClose={() => setAdding(false)}
          refresh={refresh}
          place={local ? 'this computer' : 'Box'}
        />
      )}
    </main>
  )
}
