import type { Service, State } from './api'
import { clock, dayAndClock, plural, seconds } from './format'

const STATES: Record<Service['state'], string> = {
  connected: 'Connected',
  missing: 'Not connected',
  unknown: 'Not answering',
  local: 'Not used in local mode',
}

export function Connections({ state }: { state: State }) {
  const computer = state.computer
  if (!computer) return <main />
  const keys = computer.secrets_in_env
  const local = computer.mode === 'local'
  const deepgram = computer.services.some((s) => s.id === 'deepgram' && s.state === 'connected')
  return (
    <main>
      <div className="page-head">
        <h1>Connections</h1>
        <p>
          {local
            ? 'This is local mode. Documents are files and search matches words, so nothing here calls Box or Pinecone.'
            : deepgram
              ? 'This computer uses Box, Pinecone and Deepgram without holding a key for any of them. Sprites adds the key to each request after it has left the machine.'
              : 'This computer uses Box and Pinecone without holding a key for either. Sprites adds the key to each request after it has left the machine.'}
        </p>
      </div>
      <div className="split">
        <section>
          <h2>Services</h2>
          <ul className="lines">
            {computer.services.map((s) => (
              <li key={s.id}>
                <span>
                  <b>{s.name}</b> {s.use}
                </span>
                <span className="status" data-state={s.optional && s.state === 'missing' ? 'local' : s.state}>
                  {s.optional && s.state === 'missing' ? 'Optional, not connected' : STATES[s.state]}
                </span>
              </li>
            ))}
            {!local && (
              <li>
                <span>
                  <b>Keys</b> Counted in the running program just now
                </span>
                <span className="status" data-state={keys ? 'missing' : 'connected'}>
                  {keys || 'None'}
                </span>
              </li>
            )}
          </ul>
        </section>
        <section>
          <h2>What happened here</h2>
          {state.activity.length === 0 && <p className="soft">Nothing yet.</p>}
          <ul className="lines">
            {state.activity.slice(0, 8).map((a) => (
              <li key={a.at + a.what}>
                <span>
                  {a.what}
                  {a.times ? `, ${a.times} times` : a.ms ? ` in ${seconds(a.ms)}` : ''}
                </span>
                <span className="soft">{dayAndClock(a.at)}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
      {!local && (
        <section>
          <h2>Requests sent</h2>
          {computer.calls.length === 0 ? (
            <p className="soft">None since this computer last started.</p>
          ) : (
            <div className="scroll">
              <table>
                <caption>
                  The last {plural(computer.calls.length, 'request')}, with the status each service
                  gave back.
                </caption>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Service</th>
                    <th>Reason</th>
                    <th>Request</th>
                    <th className="num">Status</th>
                    <th className="num">Took</th>
                  </tr>
                </thead>
                <tbody>
                  {computer.calls.map((c, i) => (
                    <tr key={c.at + i} data-bad={(c.status ?? 599) >= 400 || undefined}>
                      <td>{clock(c.at)}</td>
                      <td className="service">{c.service}</td>
                      <td>{c.purpose}</td>
                      <td className="path">
                        {c.method} {c.path}
                      </td>
                      <td className="num">{c.status ?? 'No answer'}</td>
                      <td className="num">{c.ms} ms</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </main>
  )
}
