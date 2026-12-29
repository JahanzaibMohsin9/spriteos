import { useState, type FormEvent } from 'react'
import { api, type Build, type Check, type Doc, type MiniApp, type Rewind, type State } from './api'
import { dayOf, plural, seconds, title } from './format'
import { Dialog, Problem, useAction } from './ui'

type Refresh = { refresh: () => Promise<void> }

export const isBusy = (build?: Build) => !!build && !['done', 'failed'].includes(build.state)

const NOW: Record<Build['state'], string> = {
  planning: 'Claude is deciding how to test it',
  writing: 'Claude is writing the program',
  testing: 'The computer is saved. Now it runs the program for real',
  rewinding: 'That failed, so the computer is going back',
  reviewing: 'A second Claude is checking the test itself',
  done: '',
  failed: '',
}

const PLAIN = [
  'Keeps your data',
  'Survives odd input',
  'Never hides damaged data',
  'Touches only its own files',
]
const VERB = { add: 'Type', toggle: 'Tick row', remove: 'Remove row' }

function CheckLine({ check }: { check: Check }) {
  const typed = check.value.trim() ? `“${check.value}”` : 'nothing at all'
  const value = check.action === 'add' ? typed : Number(check.value) + 1
  return (
    <li>
      {VERB[check.action]} {value}
      {check.shows && <> and it shows “{check.shows}”</>}
    </li>
  )
}

/** The try that failed, run once more on the real computer. Only the writing is from back then. */
function Again({ build, attempt, local }: { build: Build; attempt: number; local: boolean }) {
  const [result, setResult] = useState<{ error: string | null; rewind: Rewind } | null>(null)
  const { busy, error, run } = useAction()
  const again = () =>
    run(async () => {
      setResult(null)
      setResult(await api('POST', `/builds/${build.id}/again`, { attempt }))
    })
  return (
    <div className="again">
      <button className="quiet" disabled={busy} onClick={again}>
        {busy ? 'Saving, testing, rewinding' : 'Run this program again, now'}
      </button>
      <div aria-live="polite">
        {!busy && !result && !error && (
          <span>It fails for real, and the {local ? 'home folder' : 'whole Sprite'} goes back.</span>
        )}
        {result && (
          <span>
            {result.error ? 'Just now it failed again and was caught: ' : 'This time it passed. '}
            {result.error && <code>{result.error}</code>}
            The {local ? 'home folder' : 'whole Sprite'} was back in{' '}
            <b>{seconds(result.rewind.total_ms)}</b>
            {result.rewind.verified && `, and all ${result.rewind.files} files match`}.
          </span>
        )}
      </div>
      <Problem>{error}</Problem>
    </div>
  )
}

/** Exactly what happened, as the control plane recorded it. */
export function BuildLog({ build, local }: { build: Build; local: boolean }) {
  const elsewhere = build.installed
  const computer = local || elsewhere ? 'home folder' : 'whole computer'
  return (
    <div className="log">
      <blockquote>
        {build.request}
        {build.document && <> (from the document “{title(build.document)}”)</>}
      </blockquote>
      <ol>
        {build.checks.length > 0 && (
          <li data-kind="plan">
            <b>Decided how to test it, before writing any code</b>
            <ul>
              {build.checks.map((check, i) => (
                <CheckLine key={i} check={check} />
              ))}
            </ul>
          </li>
        )}
        {build.lessons.length > 0 && (
          <li data-kind="memory">
            <b>Looked up what earlier builds taught it</b>
            <ul>
              {build.lessons.map((lesson) => (
                <li key={lesson}>{lesson}</li>
              ))}
            </ul>
          </li>
        )}
        {build.tries.map((t, i) => {
          const last = i === build.tries.length - 1
          const running = last && isBusy(build) && !t.error
          return (
            <li key={i} data-kind={t.error ? 'bad' : running ? 'now' : 'good'}>
              <b>
                {build.tries.length > 1 && `Try ${i + 1}: `}
                {t.same
                  ? 'the same program again'
                  : `${build.tries.length > 1 ? 'wrote' : 'Wrote'} ${plural(t.lines, 'line')} in ${Math.round(t.write_s)} s`}
                {t.error ? ', and it failed' : running ? '' : ', and it passed every test'}
              </b>
              {t.error && <code>{t.error}</code>}
              {t.rewind && (
                <span>
                  The {computer} went back in {seconds(t.rewind.total_ms)}. All{' '}
                  {t.rewind.files} files match the save point.
                </span>
              )}
              {t.corrected && (
                <span>
                  <b>The test was wrong, not the program.</b> {t.corrected.why} A second Claude,
                  which saw neither the program nor its page, worked out “{t.corrected.shows}”
                  instead of “{t.corrected.was}”. That is what the program had shown.
                </span>
              )}
              {t.error && !t.corrected && i < (build.replays ?? 0) && (
                <Again build={build} attempt={i} local={local} />
              )}
              {!t.error && !running && (
                <span>
                  {['The plan’s checks', ...t.passed.filter((p) => PLAIN.includes(p))].join('. ')}.
                </span>
              )}
            </li>
          )
        })}
        {isBusy(build) && (
          <li data-kind="now" aria-live="polite">
            <b className="working">{NOW[build.state]}</b>
          </li>
        )}
        {build.learned && (
          <li data-kind="memory">
            <b>Remembered for next time</b>
            <span>{build.learned}</span>
          </li>
        )}
        {elsewhere && (
          <li data-kind="good">
            <b>
              Then {local ? 'this computer' : 'this Sprite'} tried it for itself, and kept it
            </b>
            <span>
              Everything above ran on the owner’s own computer on {dayOf(build.started)}. On{' '}
              {dayOf(elsewhere.at)} this {local ? 'computer' : 'Sprite'} made a save point and ran
              the same {elsewhere.checks} checks again, ready to rewind. It took{' '}
              {seconds(elsewhere.seconds * 1000)}.
              {elsewhere.passed &&
                ` ${elsewhere.passed.filter((p) => PLAIN.includes(p)).join('. ')}.`}
            </span>
          </li>
        )}
        {build.state === 'failed' && (
          <li data-kind="bad">
            <b>Stopped</b>
            <span>{build.error}</span>
          </li>
        )}
      </ol>
    </div>
  )
}

export function BuildDialog(props: { build: Build; local: boolean; onClose: () => void }) {
  const { build, local, onClose } = props
  return (
    <Dialog title={`How ${build.name ?? 'this app'} was built`} onClose={onClose}>
      <BuildLog build={build} local={local} />
    </Dialog>
  )
}

const IDEAS = [
  'Count the glasses of water I drink today, with a goal of 8',
  'Split a dinner bill. I type “Sam pasta 18.50” and it adds a 15% tip',
  'A packing list that groups things by bag and shows what is left',
]

const FROM_DOCUMENT = 'A checklist of what to do about this, with the deadline and the amounts in it'

/** The owner describes an app, or a change to one, in a sentence. */
export function Composer(props: { app?: MiniApp; doc?: Doc; onDone?: () => void } & Refresh) {
  const { app, doc, onDone, refresh } = props
  const [text, setText] = useState(doc ? FROM_DOCUMENT : '')
  const [shown, setShown] = useState(false)
  const { busy, error, run } = useAction()
  async function submit(event: FormEvent) {
    event.preventDefault()
    const begun = await run(async () => {
      await api('POST', '/builds', {
        request: text,
        slug: app?.slug,
        document_id: doc?.id,
        public: shown,
      })
      await refresh()
    })
    if (begun) {
      setText('')
      onDone?.()
    }
  }
  return (
    <form className="composer" onSubmit={submit}>
      <label className="field">
        {app ? 'What should change?' : doc ? 'What should it do?' : 'Describe an app'}
        <textarea
          rows={app || doc ? 3 : 2}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={app ? 'Show the total for this week too' : 'Say what you type into it and what it should show'}
          minLength={8}
          maxLength={600}
          required
        />
      </label>
      {!app && !doc && !text && (
        <p className="ideas">
          {IDEAS.map((idea) => (
            <button key={idea} type="button" className="link" onClick={() => setText(idea)}>
              {idea}
            </button>
          ))}
        </p>
      )}
      <Problem>{error}</Problem>
      <div className="composer-end">
        {app ? (
          <p className="soft">
            It is tested on your real entries. If anything fails, the computer goes back.
          </p>
        ) : doc && !doc.example ? (
          <p className="soft">Claude reads this document. Visitors never see the app.</p>
        ) : (
          <label>
            <input type="checkbox" checked={shown} onChange={(e) => setShown(e.target.checked)} />
            Show this app and how it was built to visitors
          </label>
        )}
        <button className="button" disabled={busy}>
          {busy ? 'Starting' : app ? 'Change it' : 'Build it'}
        </button>
      </div>
    </form>
  )
}

function howItWent({ tries }: Build) {
  const wrote = tries.filter((t) => !t.same).length
  const corrected = tries.some((t) => t.corrected) ? '. Its test was wrong, and was corrected' : ''
  if (wrote === 1) return `Worked the first time${corrected}`
  return `Worked on try ${wrote}. ${plural(wrote - 1, 'failure')} rewound${corrected}`
}

/** On the front page: programs Claude wrote here, and the record of how that went. */
export function WrittenHere({ state }: { state: State }) {
  const [open, setOpen] = useState<Build | null>(null)
  const apps = state.computer?.apps ?? []
  const builds = state.builds
    .filter((b) => b.state === 'done' && apps.some((a) => a.slug === b.slug))
    .slice(0, 3)
  if (!builds.length) return null
  return (
    <section className="written">
      <h2>Apps Claude wrote</h2>
      <ul>
        {builds.map((b) => (
          <li key={b.id}>
            <button className="link" onClick={() => setOpen(b)}>
              {b.name}
            </button>
            <span>
              {howItWent(b)}
            </span>
          </li>
        ))}
      </ul>
      {open && (
        <BuildDialog
          build={open}
          local={state.computer?.mode === 'local'}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  )
}

/** The build that is running, or the one that just ended. */
export function CurrentBuild({ state }: { state: State }) {
  const [closed, setClosed] = useState<string | null>(null)
  const build = state.builds[0]
  if (!build || closed === build.id) return null
  if (build.installed) return null
  if (!isBusy(build) && state.now - (build.finished ?? 0) > 300) return null
  const name = build.name ?? (build.change ? 'a change' : 'a new app')
  return (
    <section className="current" data-state={build.state}>
      <header>
        <h2>
          {isBusy(build)
            ? `${build.change ? 'Changing' : 'Building'} ${name}`
            : build.state === 'done'
              ? `${build.name} is ready`
              : `${build.name ?? 'That'} did not work out`}
        </h2>
        {!isBusy(build) && (
          <button className="quiet" onClick={() => setClosed(build.id)}>
            Close
          </button>
        )}
      </header>
      <BuildLog build={build} local={state.computer?.mode === 'local'} />
    </section>
  )
}
