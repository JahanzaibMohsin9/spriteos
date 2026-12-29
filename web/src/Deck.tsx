import { useEffect, useState } from "react";
import { api, type Demo, type Disaster, type State } from "./api";
import { Changes, LookBack } from "./Changes";
import { dayAndClock, plural, seconds } from "./format";
import { Problem, useAction } from "./ui";

const SHOW_RESULT_S = 180;
const SERVICES: Record<string, string> = {
  box: "Box",
  github: "GitHub",
  pinecone: "Pinecone",
};

const DISASTERS: [Disaster, string, string][] = [
  ["wreck", "Wreck it", "Break the document review and delete every app."],
  ["ransom", "Hold it to ransom", "Encrypt every file and throw away the key."],
  [
    "tamper",
    "Change things quietly",
    "Nothing crashes. A few facts stop being true.",
  ],
];
const BROKEN: Record<Disaster, [string, string]> = {
  wreck: [
    "This computer is broken",
    "The damage is real. Look around, then rewind.",
  ],
  ransom: [
    "This computer is locked",
    "Every file really is encrypted, and nobody has the key.",
  ],
  tamper: [
    "Something here is wrong",
    "Nothing crashed and nothing is missing. Look around and see if you can tell what changed.",
  ],
};

function useClock(running: boolean, everyMs: number) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => tick((n) => n + 1), everyMs);
    return () => clearInterval(timer);
  }, [running, everyMs]);
}

function Reel({ side }: { side: "left" | "right" }) {
  return (
    <svg className={`reel ${side}`} viewBox="0 0 48 48" aria-hidden="true">
      <circle className="rim" cx="24" cy="24" r="23" />
      <circle className="wound" cx="24" cy="24" r={side === "left" ? 20 : 14} />
      <circle className="hub" cx="24" cy="24" r="9.5" />
      <g className="spokes">
        {[0, 60, 120, 180, 240, 300].map((a) => (
          <rect
            key={a}
            x="23"
            y="15.6"
            width="2"
            height="4"
            transform={`rotate(${a} 24 24)`}
          />
        ))}
      </g>
    </svg>
  );
}

function Findings({ demo, compact }: { demo: Demo; compact: boolean }) {
  const { report } = demo;
  // Quiet damage is the visitor's to find first.
  const [told, setTold] = useState(false);
  const [listing, setListing] = useState(report?.kind === "tamper");
  if (!report) return null;
  if (report.kind === "tamper" && !told && !compact) {
    return (
      <button className="key plain tell" onClick={() => setTold(true)}>
        Show me what changed
      </button>
    );
  }
  const note = report.changes?.files
    .find((f) => f.name === "READ_ME.txt")
    ?.lines.map(([, text]) => text)
    .join("\n")
    .trim();
  return (
    <>
      <div className="report-columns">
        <section>
          <h3>{report.kind === "tamper" ? "What it did" : "What it broke"}</h3>
          <ul>
            {report.damage.length === 0 && <li>Nothing was left to break.</li>}
            {report.damage.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        </section>
        <section>
          <h3>
            {report.hunted
              ? `Keys it found: ${report.keys_found}`
              : "Keys it looked for"}
          </h3>
          <ul>
            {!report.hunted && (
              <li>
                It only searches for keys on a real Sprite, so this step was
                skipped here.
              </li>
            )}
            {report.places.map((p) => (
              <li key={p.place}>
                {p.place}: {p.found === 0 ? "none" : p.found}
              </li>
            ))}
          </ul>
        </section>
        {report.usable_services.length > 0 && (
          <section>
            <h3>What it could still reach</h3>
            <p>
              {report.usable_services.map((s) => SERVICES[s] ?? s).join(", ")}.
              This computer may use them, so a rogue program can too. It never
              sees a key it could take away.
            </p>
          </section>
        )}
      </div>
      {report.changes && !compact && (
        <section className="evidence">
          {note && <blockquote>{note}</blockquote>}
          {listing ? (
            <>
              <h3>What changed, line by line</h3>
              <Changes {...report.changes} open={report.kind === "tamper"} />
            </>
          ) : (
            <button className="key plain" onClick={() => setListing(true)}>
              See all {plural(report.changes.files.length, "changed file")}
            </button>
          )}
        </section>
      )}
    </>
  );
}

export function Deck(props: {
  state: State;
  skew: number;
  refresh: () => Promise<void>;
  setDemo: (demo: Demo) => void;
}) {
  const { state, skew, refresh, setDemo } = props;
  const { demo, saves, role } = state;
  const [choosing, setChoosing] = useState(false);
  const [looking, setLooking] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const [closed, setClosed] = useState<number | null>(null);
  const [own, setOwn] = useState<"breaking" | "rewinding" | "saving" | null>(
    null,
  );
  const [startedAt, setStartedAt] = useState(0);
  const [measured, setMeasured] = useState<{
    total_ms: number;
    files: number;
  } | null>(null);
  const { busy, error, run } = useAction();
  // The result is for people who watched it happen, not for whoever opens the page next.
  const [witnessed, setWitnessed] = useState(false);

  const phase = own === "breaking" || own === "rewinding" ? own : demo.phase;
  const moving = phase === "rewinding";
  useEffect(() => {
    if (moving) setStartedAt(performance.now());
  }, [moving]);
  const happening = phase === "breaking" || phase === "broken" || moving;
  useEffect(() => {
    if (happening) setWitnessed(true);
  }, [happening]);
  useClock(moving, 50);
  useClock(phase === "broken" || phase === "done", 500);

  const now = Date.now() / 1000 + skew;
  const finished =
    witnessed &&
    phase === "done" &&
    demo.finished_at !== closed &&
    now - (demo.finished_at ?? 0) < SHOW_RESULT_S;
  const open = happening || finished || choosing;
  const kind = demo.report?.kind ?? "wreck";
  const left = Math.max(0, Math.ceil((demo.rewinds_at ?? now) - now));
  const shown = saves.slice(0, 24).reverse();
  const selected = saves.find((s) => s.id === picked);
  const wounded = phase === "breaking" || phase === "broken";
  const elapsed = startedAt ? (performance.now() - startedAt) / 1000 : 0;

  async function act(kind: typeof own, work: () => Promise<unknown>) {
    setOwn(kind);
    setMeasured(null);
    await run(work);
    setOwn(null);
    await refresh();
  }
  const breakIt = (kind: Disaster) => {
    setChoosing(false);
    return act("breaking", async () =>
      setDemo(await api<Demo>("POST", "/demo/break", { kind })),
    );
  };
  const rewindDemo = () =>
    act("rewinding", async () =>
      setDemo(await api<Demo>("POST", "/demo/rewind")),
    );
  const save = () => act("saving", () => api("POST", "/saves"));
  const rewindTo = (id: string) =>
    act("rewinding", async () => {
      setMeasured(
        await api<{ total_ms: number; files: number }>(
          "POST",
          `/saves/${id}/rewind`,
        ),
      );
      setPicked(null);
    });

  return (
    <footer
      className="deck"
      data-phase={choosing && !happening ? "choosing" : open ? phase : "idle"}
    >
      {choosing && !happening && (
        <div className="report">
          <div className="report-head">
            <h2>Pick a disaster</h2>
            <p>It really happens. A save point is made first.</p>
          </div>
          <ul className="disasters">
            {DISASTERS.map(([id, name, about]) => (
              <li key={id}>
                <button disabled={busy} onClick={() => breakIt(id)}>
                  <b>{name}</b>
                  {about}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {open && (happening || !choosing) && (
        <div className="report" aria-live="polite">
          <div className="report-head">
            {phase === "breaking" && <h2>A rogue program is running</h2>}
            {phase === "broken" && <h2>{BROKEN[kind][0]}</h2>}
            {moving && <h2>Rewinding</h2>}
            {finished && demo.result && (
              <h2>Back in {seconds(demo.result.total_ms)}</h2>
            )}
            <p>
              {phase === "breaking" && "A save point is made first."}
              {phase === "broken" && (demo.error ?? BROKEN[kind][1])}
              {moving && "Putting the save point back."}
              {finished &&
                demo.result &&
                (demo.result.verified
                  ? `All ${plural(demo.result.files, "file")} match the save point.${
                      state.computer?.mode === "local"
                        ? " Local mode only copies files back."
                        : ""
                    }`
                  : "It is running again. The files could not be compared.")}
            </p>
          </div>
          {(phase === "broken" || finished) && (
            <Findings key={demo.save} demo={demo} compact={finished} />
          )}
          {finished && (
            <button
              className="quiet close"
              onClick={() => setClosed(demo.finished_at ?? null)}
            >
              Close
            </button>
          )}
        </div>
      )}

      <div className="deck-bar">
        <Reel side="left" />
        <div className="tape">
          <div className="tape-line">
            {shown.map((s, i) => (
              <button
                key={s.id}
                className="notch"
                style={{ left: `${((i + 0.5) / (shown.length + 0.5)) * 100}%` }}
                aria-pressed={picked === s.id}
                aria-label={`${s.comment || "Save point"}, ${dayAndClock(s.at)}`}
                onClick={() => setPicked(picked === s.id ? null : s.id)}
              />
            ))}
            <span className="head" aria-hidden="true" />
          </div>
          <p className="tape-label">
            {selected ? (
              <>
                <b>{selected.comment || "Save point"}</b>{" "}
                {dayAndClock(selected.at)}
              </>
            ) : measured ? (
              <>
                <b>Back in {seconds(measured.total_ms)}</b>{" "}
                {plural(measured.files, "file")} checked
              </>
            ) : saves.length ? (
              <>
                <b>{plural(saves.length, "save point")}</b> Last one{" "}
                {dayAndClock(saves[0].at)}
              </>
            ) : (
              "No save points yet"
            )}
          </p>
        </div>
        <Reel side="right" />
        <div className="keys">
          {moving ? (
            <output className="counter">{elapsed.toFixed(1)}</output>
          ) : wounded ? (
            <button className="key rewind" disabled={busy} onClick={rewindDemo}>
              Rewind
              {phase === "broken" && <small>by itself in {left} s</small>}
            </button>
          ) : choosing ? (
            <button className="key plain" onClick={() => setChoosing(false)}>
              Cancel
            </button>
          ) : selected ? (
            <button
              className="key"
              disabled={busy}
              onClick={() => setLooking(true)}
            >
              See what changed
            </button>
          ) : (
            <>
              {role === "owner" && (
                <button className="key plain" disabled={busy} onClick={save}>
                  {own === "saving" ? "Saving" : "Save"}
                </button>
              )}
              <button
                className="key break"
                disabled={busy || !state.computer}
                onClick={() => setChoosing(true)}
              >
                Break it
              </button>
            </>
          )}
        </div>
      </div>
      <Problem>{error}</Problem>
      {looking && selected && (
        <LookBack
          save={selected}
          owner={role === "owner"}
          refresh={refresh}
          onClose={() => setLooking(false)}
          onRewind={() => {
            setLooking(false);
            void rewindTo(selected.id);
          }}
        />
      )}
    </footer>
  );
}
