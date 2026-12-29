import { useEffect, useState } from 'react'
import { api, type Changed, type Save } from './api'
import { dayAndClock, plural } from './format'
import { Dialog, Problem, useAction } from './ui'

const HOW: Record<Changed['how'], string> = {
  added: 'New',
  changed: 'Changed',
  deleted: 'Deleted',
  locked: 'Encrypted',
}

function count(file: Changed): string {
  if (file.how === 'deleted') return plural(file.removed, 'line') + ' gone'
  if (file.how === 'locked') return 'unreadable'
  return [file.removed && `${file.removed} out`, file.added && `${file.added} in`]
    .filter(Boolean)
    .join(', ')
}

/** Files that differ from a save point, each opening to the lines themselves. */
export function Changes(props: {
  files: Changed[]
  hidden: number
  open?: boolean
  bringBack?: (name: string) => void
  busy?: boolean
}) {
  const { files, hidden, open, bringBack, busy } = props
  return (
    <div className="changes">
      {files.map((file, i) => (
        <details key={file.name} open={open && i < 3 && file.how === 'changed'}>
          <summary>
            <b>{file.what}</b>
            <span data-how={file.how}>{HOW[file.how]}</span>
            <small>{count(file)}</small>
          </summary>
          <div className="diff" tabIndex={0} aria-label={`Lines changed in ${file.what}`}>
            {file.lines.map(([mark, text], n) => (
              <code key={n} data-mark={mark}>
                {mark === '@' ? '⋯' : `${mark} ${text}`}
              </code>
            ))}
            {file.more > 0 && <code data-mark="@">and {plural(file.more, 'more line')}</code>}
          </div>
          {bringBack && (
            <button className="quiet" disabled={busy} onClick={() => bringBack(file.name)}>
              {file.how === 'added' ? 'Remove only this file' : 'Bring back only this file'}
            </button>
          )}
        </details>
      ))}
      {hidden > 0 && (
        <p>
          {files.length ? 'Also' : 'Only'} {plural(hidden, 'private file')} of the owner’s.
        </p>
      )}
    </div>
  )
}

/** Look at a save point before deciding to go back to it. */
export function LookBack(props: {
  save: Save
  owner: boolean
  onClose: () => void
  onRewind: () => void
  refresh: () => Promise<void>
}) {
  const { save, owner, onClose, onRewind, refresh } = props
  const [found, setFound] = useState<{ files: Changed[]; hidden: number } | null>(null)
  const { busy, error, run } = useAction()
  useEffect(() => {
    void run(async () => setFound(await api('GET', `/saves/${save.id}/changes`)))
  }, [save.id, run])
  const bringBack = (name: string) =>
    void run(async () => {
      await api('POST', `/saves/${save.id}/bring-back`, { name })
      setFound(await api('GET', `/saves/${save.id}/changes`))
      await refresh()
    })
  const nothing = found && !found.files.length && !found.hidden
  return (
    <Dialog title={`Changed since ${dayAndClock(save.at)}`} onClose={onClose}>
      <p className="soft">
        {nothing
          ? 'Nothing. The computer is exactly as it was at this save point.'
          : `${save.comment || 'Save point'}. Rewinding to it would undo everything below.`}
      </p>
      <Problem>{error}</Problem>
      {!found && !error && <p className="soft">Comparing every file</p>}
      {found && (
        <Changes {...found} open busy={busy} bringBack={owner ? bringBack : undefined} />
      )}
      <div className="actions">
        <button className="quiet" onClick={onClose}>
          Close
        </button>
        {owner && !nothing && (
          <button className="button" disabled={busy} onClick={onRewind}>
            Rewind to here
          </button>
        )}
      </div>
    </Dialog>
  )
}
