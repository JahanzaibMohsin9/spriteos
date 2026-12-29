import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'

/** Runs one request at a time and keeps its error next to the control that caused it. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = useCallback(async (work: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await work()
      return true
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : 'Something went wrong. Try again.')
      return false
    } finally {
      setBusy(false)
    }
  }, [])
  return { busy, error, run }
}

export function Problem({ children }: { children: ReactNode }) {
  return children ? (
    <p className="problem" role="alert">
      {children}
    </p>
  ) : null
}

/** A native dialog: focus, Escape and the backdrop all come from the browser. */
export function Dialog(props: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (!ref.current?.open) ref.current?.showModal()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={props.title}
      onClose={props.onClose}
      onClick={(e) => e.target === ref.current && ref.current?.close()}
    >
      <div className="dialog-body">
        <h2>{props.title}</h2>
        {props.children}
      </div>
    </dialog>
  )
}

export const Example = () => <span className="example">Example</span>
