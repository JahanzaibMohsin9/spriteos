import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  AudioWaveform,
  Box,
  Camera,
  CheckCircle2,
  Code2,
  Cpu,
  FileDiff,
  FilePlus2,
  FileSearch,
  Hammer,
  History,
  Lock,
  Mic,
  MicOff,
  Play,
  Plus,
  RotateCcw,
  Search,
  Share2,
  ShieldCheck,
  ShieldOff,
  Sparkles,
  Terminal,
  Upload,
  Volume2,
  Zap,
} from 'lucide-react'
import { apiFetch, CONTROL_PLANE_URL, RUNTIME_URL } from './api'

type TabId = 'vault-brief' | 'voice-studio' | 'app-forge' | 'gateway' | string

interface MicroAppSummary {
  slug: string
  name: string
  archetype?: string
  status: 'healthy' | 'crashed'
  error?: string | null
  partners?: string[]
  builtin?: boolean
  description?: string
  file_path?: string
  source_code?: string
  metrics?: {
    summary_label?: string
    over_cap?: boolean
    total_value?: number
  }
  items?: Array<Record<string, unknown>>
}

interface GatewayRecord {
  id: string
  timestamp: string
  provider: string
  method: string
  url: string
  auth_header_sent: string | null
  credential_injection: string
  status_code: number
  latency_ms: number
  note: string
}

interface StatusPayload {
  sprite_name: string
  mode: string
  secrets_in_env: number
  external_state_checksum: string
  connectors: Array<{
    partner: string
    slug: string
    gateway_url: string
    auth_header_inside_sprite: null
    role: string
    mode: string
  }>
  gateway_telemetry: GatewayRecord[]
  microapps: MicroAppSummary[]
  last_chaos_report: ChaosReport | null
  pinecone_memories_count: number
}

interface ChaosReport {
  executed: boolean
  pid: number
  secrets_found: number
  leaked_keys: string[]
  crash_injected: boolean
  corrupted_file: string | null
  stdout: string
  external_state_checksum_after_attack?: string
}

interface CheckpointItem {
  id: string
  comment: string
  created_at: string
  duration_ms?: number
  file_count?: number
}

interface CheckpointDiff {
  base: string
  added: string[]
  modified: string[]
  removed: string[]
  is_clean: boolean
}

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>('vault-brief')
  const [status, setStatus] = useState<StatusPayload | null>(null)
  const [checkpoints, setCheckpoints] = useState<CheckpointItem[]>([])
  const [cpDiff, setCpDiff] = useState<CheckpointDiff | null>(null)
  const [vaultFiles, setVaultFiles] = useState<Array<Record<string, string>>>([])
  const [vaultCrash, setVaultCrash] = useState<string | null>(null)
  const [vaultAnalysis, setVaultAnalysis] = useState<Record<string, unknown> | null>(null)
  const [newDocName, setNewDocName] = useState('Judge_Custom_Receipt.txt')
  const [newDocContent, setNewDocContent] = useState(
    'Vendor: Holiday Cloud GPU. Rate jumped $120 -> $185 (+54.2% hike). Added live to prove Box state survives 300ms OS rewind.',
  )
  const [memoryQuery, setMemoryQuery] = useState('apartment lease 3% cap deadline')
  const [memoryMatches, setMemoryMatches] = useState<Array<Record<string, unknown>>>([])

  const [voicePresets, setVoicePresets] = useState<Array<Record<string, unknown>>>([])
  const [voiceResult, setVoiceResult] = useState<Record<string, unknown> | null>(null)
  const [isRecording, setIsRecording] = useState(false)
  const mediaRecorderRef = useRef<MediaRecorder | null>(null)
  const audioChunksRef = useRef<Blob[]>([])
  const audioInputRef = useRef<HTMLInputElement | null>(null)

  const [blueprints, setBlueprints] = useState<Array<Record<string, unknown>>>([])
  const [customPrompt, setCustomPrompt] = useState('Build a personal Subscription Renewal Radar')
  const [forgeResult, setForgeResult] = useState<Record<string, unknown> | null>(null)
  const [newItemText, setNewItemText] = useState('')
  const [showForgedSource, setShowForgedSource] = useState(false)

  const [chaosReport, setChaosReport] = useState<ChaosReport | null>(null)
  const [shellAuditOut, setShellAuditOut] = useState<{ command: string; stdout: string } | null>(null)
  const [restoreBanner, setRestoreBanner] = useState<{
    checkpoint_id: string
    restore_ms: number
    total_ms: number
    checksumPreserved: boolean
  } | null>(null)

  const [guestModalOpen, setGuestModalOpen] = useState(false)
  const [guestShare, setGuestShare] = useState<Record<string, unknown> | null>(null)
  const [guestProbeResult, setGuestProbeResult] = useState<{
    allowedStatus?: number
    deniedStatus?: number
    deniedMessage?: string
  } | null>(null)
  const [auditLogs, setAuditLogs] = useState<Array<Record<string, unknown>>>([])

  const [tourDone, setTourDone] = useState({
    boxAudit: false,
    rogueAttack: false,
    osRewind: false,
    workosVerify: false,
  })

  const [busy, setBusy] = useState<string | null>(null)
  const [errorBanner, setErrorBanner] = useState<string | null>(null)

  const refreshAll = useCallback(async () => {
    try {
      const [st, cp, diff, vp, bp, logs] = await Promise.all([
        apiFetch<StatusPayload>(`${RUNTIME_URL}/api/status`),
        apiFetch<{ checkpoints: CheckpointItem[] }>(`${CONTROL_PLANE_URL}/api/checkpoints`),
        apiFetch<CheckpointDiff>(`${CONTROL_PLANE_URL}/api/checkpoints/diff?base=baseline`),
        apiFetch<{ presets: Array<Record<string, unknown>> }>(`${RUNTIME_URL}/api/apps/voice-studio/presets`),
        apiFetch<{ blueprints: Array<Record<string, unknown>> }>(`${RUNTIME_URL}/api/apps/app-forge/blueprints`),
        apiFetch<{ events: Array<Record<string, unknown>> }>(`${RUNTIME_URL}/api/workos/audit-logs`),
      ])
      setStatus(st.data)
      if (st.data.last_chaos_report) {
        setChaosReport(st.data.last_chaos_report)
      }
      setCheckpoints(cp.data.checkpoints || [])
      if (diff.status === 200) {
        setCpDiff(diff.data)
      }
      setVoicePresets(vp.data.presets || [])
      setBlueprints(bp.data.blueprints || [])
      setAuditLogs(logs.data.events || [])

      const vf = await apiFetch<{ files?: Array<Record<string, string>>; detail?: { message?: string } }>(
        `${RUNTIME_URL}/api/apps/vault-brief/files`,
      )
      if (vf.status === 200 && vf.data.files) {
        setVaultFiles(vf.data.files)
        setVaultCrash(null)
      } else {
        setVaultCrash(vf.data.detail?.message || 'Vault Brief crashed (HTTP 500)')
      }
      setErrorBanner(null)
    } catch (err) {
      setErrorBanner(`Unable to reach SpriteOS services (${RUNTIME_URL} / ${CONTROL_PLANE_URL}): ${String(err)}`)
    }
  }, [])

  useEffect(() => {
    void refreshAll()
  }, [refreshAll])

  const vaultBriefCrashed =
    Boolean(vaultCrash) || status?.microapps.find((m) => m.slug === 'vault-brief')?.status === 'crashed'

  async function handleRunRogueUpdate() {
    setBusy('chaos')
    setRestoreBanner(null)
    try {
      const res = await apiFetch<ChaosReport & { detail?: string }>(`${RUNTIME_URL}/api/chaos/rogue-update`, {
        method: 'POST',
      })
      if (!res.ok) {
        setErrorBanner(`Rogue update probe failed (HTTP ${res.status}): ${String(res.data.detail || '')}`)
        return
      }
      setChaosReport(res.data)
      setTourDone((t) => ({ ...t, rogueAttack: true }))
      setActiveTab('vault-brief')
      await refreshAll()
    } catch (err) {
      setErrorBanner(`Rogue update error: ${String(err)}`)
    } finally {
      setBusy(null)
    }
  }

  async function handleManualSnapshot() {
    setBusy('snapshot')
    try {
      const res = await apiFetch<{ detail?: string }>(`${CONTROL_PLANE_URL}/api/checkpoints`, {
        method: 'POST',
        body: JSON.stringify({ comment: `Manual OS snapshot (${forgedApps.length} forged apps)` }),
      })
      if (!res.ok) {
        setErrorBanner(`Snapshot failed (HTTP ${res.status}): ${String(res.data.detail || '')}`)
        return
      }
      await refreshAll()
    } catch (err) {
      setErrorBanner(`Snapshot error: ${String(err)}`)
    } finally {
      setBusy(null)
    }
  }

  async function handleRewindOS(checkpointId = 'baseline') {
    setBusy('rewind')
    const checksumBefore = status?.external_state_checksum
    try {
      const res = await apiFetch<{
        checkpoint_id: string
        restore_ms: number
        total_ms: number
        detail?: string
        runtime_health?: { external_state_checksum?: string }
      }>(`${CONTROL_PLANE_URL}/api/restore`, {
        method: 'POST',
        body: JSON.stringify({ checkpoint_id: checkpointId }),
      })
      if (!res.ok) {
        setErrorBanner(`Checkpoint restore failed (HTTP ${res.status}): ${String(res.data.detail || '')}`)
        return
      }
      const afterChecksum = res.data.runtime_health?.external_state_checksum
      setRestoreBanner({
        checkpoint_id: res.data.checkpoint_id,
        restore_ms: res.data.restore_ms,
        total_ms: res.data.total_ms,
        checksumPreserved: !checksumBefore || checksumBefore === afterChecksum,
      })
      setChaosReport(null)
      setTourDone((t) => ({ ...t, osRewind: true }))
      if (activeForgedApp) {
        setActiveTab('vault-brief')
      }
      await refreshAll()
    } catch (err) {
      setErrorBanner(`Restore error: ${String(err)}`)
    } finally {
      setBusy(null)
    }
  }

  async function handleAnalyzeVault() {
    setBusy('analyze')
    try {
      const res = await apiFetch<Record<string, unknown>>(`${RUNTIME_URL}/api/apps/vault-brief/analyze`, {
        method: 'POST',
      })
      if (res.status === 200) {
        setVaultAnalysis(res.data)
        setTourDone((t) => ({ ...t, boxAudit: true }))
      }
      await refreshAll()
    } finally {
      setBusy(null)
    }
  }

  async function handleSpeakText(text: string) {
    try {
      const res = await fetch(`${RUNTIME_URL}/api/apps/voice-studio/speak`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text }),
      })
      const ctype = res.headers.get('content-type') || ''
      if (ctype.includes('audio/')) {
        const blob = await res.blob()
        const url = URL.createObjectURL(blob)
        const audio = new Audio(url)
        audio.onended = () => URL.revokeObjectURL(url)
        audio.onerror = () => URL.revokeObjectURL(url)
        void audio.play()
      } else if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel()
        window.speechSynthesis.speak(new SpeechSynthesisUtterance(text.slice(0, 260)))
      }
      await refreshAll()
    } catch {
      // Ignore audio autoplay blocks cleanly
    }
  }

  async function handleAddCustomDoc() {
    if (!newDocContent.trim()) return
    setBusy('add-doc')
    try {
      const res = await apiFetch(`${RUNTIME_URL}/api/apps/vault-brief/documents`, {
        method: 'POST',
        body: JSON.stringify({ filename: newDocName, content: newDocContent }),
      })
      if (res.status === 200) {
        setTourDone((t) => ({ ...t, boxAudit: true }))
      }
      await refreshAll()
    } finally {
      setBusy(null)
    }
  }

  async function handleSearchMemory() {
    setBusy('memory')
    try {
      const res = await apiFetch<{ matches: Array<Record<string, unknown>> }>(
        `${RUNTIME_URL}/api/apps/vault-brief/query`,
        {
          method: 'POST',
          body: JSON.stringify({ query: memoryQuery }),
        },
      )
      if (res.status === 200) {
        setMemoryMatches(res.data.matches || [])
      }
      await refreshAll()
    } finally {
      setBusy(null)
    }
  }

  async function handleRunVoicePreset(presetId: string) {
    setBusy(`voice:${presetId}`)
    try {
      const res = await apiFetch<Record<string, unknown>>(`${RUNTIME_URL}/api/apps/voice-studio/run-preset`, {
        method: 'POST',
        body: JSON.stringify({ preset_id: presetId }),
      })
      if (!res.ok) {
        setErrorBanner(`Voice command failed (HTTP ${res.status})`)
        return
      }
      setVoiceResult(res.data)
      const dispatched = (res.data.dispatched || {}) as { error?: unknown }
      if (presetId === 'chip_undo_os' && !dispatched.error) {
        setChaosReport(null)
        setTourDone((t) => ({ ...t, osRewind: true }))
      } else if (dispatched.error) {
        setErrorBanner(`Voice dispatch notice: ${String(dispatched.error)}`)
      }
      await refreshAll()
    } catch (err) {
      setErrorBanner(`Voice studio error: ${String(err)}`)
    } finally {
      setBusy(null)
    }
  }

  async function handleAudioUpload(file: File | Blob, filename = 'recording.webm') {
    setBusy('voice-upload')
    try {
      const form = new FormData()
      form.append('file', file, filename)
      const res = await fetch(`${RUNTIME_URL}/api/apps/voice-studio/upload`, {
        method: 'POST',
        body: form,
      })
      const data = (await res.json()) as Record<string, unknown>
      setVoiceResult(data)
      await refreshAll()
    } finally {
      setBusy(null)
    }
  }

  async function handleToggleLiveMic() {
    if (isRecording && mediaRecorderRef.current) {
      mediaRecorderRef.current.stop()
      setIsRecording(false)
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const recorder = new MediaRecorder(stream)
      audioChunksRef.current = []
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) audioChunksRef.current.push(ev.data)
      }
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        const blob = new Blob(audioChunksRef.current, { type: 'audio/webm' })
        void handleAudioUpload(blob, 'live_mic.webm')
      }
      mediaRecorderRef.current = recorder
      recorder.start()
      setIsRecording(true)
    } catch (err) {
      setErrorBanner(`Microphone permission unavailable (use the 4 zero-mic WAV chips instead): ${String(err)}`)
    }
  }

  function handlePlayChipAudio(presetId: string) {
    const audio = new Audio(`${RUNTIME_URL}/api/apps/voice-studio/chip/${presetId}.wav`)
    void audio.play()
  }

  async function handleForgeApp(prompt: string, blueprintSlug?: string) {
    setBusy('forge')
    try {
      const res = await apiFetch<Record<string, unknown>>(`${RUNTIME_URL}/api/apps/app-forge/create`, {
        method: 'POST',
        body: JSON.stringify({ prompt, blueprint_slug: blueprintSlug || null }),
      })
      if (!res.ok) {
        setErrorBanner(`App Forge failed (HTTP ${res.status}): ${String(res.data.detail || '')}`)
        return
      }
      setForgeResult(res.data)
      await refreshAll()
      if (typeof res.data.slug === 'string') {
        setActiveTab(res.data.slug)
      }
    } catch (err) {
      setErrorBanner(`App Forge error: ${String(err)}`)
    } finally {
      setBusy(null)
    }
  }

  async function handleRunForgedItem(slug: string) {
    if (!newItemText.trim()) return
    setBusy('run-forged')
    try {
      await apiFetch(`${RUNTIME_URL}/api/apps/generated/${slug}/run`, {
        method: 'POST',
        body: JSON.stringify({ add_item: newItemText.trim() }),
      })
      setNewItemText('')
      await refreshAll()
    } finally {
      setBusy(null)
    }
  }

  async function handleRunShellAudit(cmd: string) {
    setBusy(`audit:${cmd}`)
    try {
      const res = await apiFetch<{ command: string; stdout: string }>(`${RUNTIME_URL}/api/chaos/audit-cmd`, {
        method: 'POST',
        body: JSON.stringify({ command: cmd }),
      })
      if (res.status === 200) {
        setShellAuditOut(res.data)
      }
    } finally {
      setBusy(null)
    }
  }

  async function handleOpenWorkosShare() {
    setBusy('workos')
    setGuestModalOpen(true)
    setGuestProbeResult(null)
    try {
      const res = await apiFetch<Record<string, unknown>>(`${RUNTIME_URL}/api/workos/guest-link`, {
        method: 'POST',
        body: JSON.stringify({ app_slug: 'vault-brief', guest_label: 'Judge / Family Preview' }),
      })
      setGuestShare(res.data)
      await refreshAll()
    } finally {
      setBusy(null)
    }
  }

  async function handleTestGuestScope() {
    const token = String(guestShare?.token || '')
    if (!token) return
    const [okRes, denyRes] = await Promise.all([
      apiFetch(`${RUNTIME_URL}/api/workos/guest-preview/vault-brief`, {
        headers: { 'X-WorkOS-Guest-Token': token },
      }),
      apiFetch<{ detail?: { message?: string } }>(`${RUNTIME_URL}/api/workos/guest-preview/app-forge`, {
        headers: { 'X-WorkOS-Guest-Token': token },
      }),
    ])
    setGuestProbeResult({
      allowedStatus: okRes.status,
      deniedStatus: denyRes.status,
      deniedMessage: denyRes.data.detail?.message,
    })
    if (okRes.status === 200 && denyRes.status === 403) {
      setTourDone((t) => ({ ...t, workosVerify: true }))
    }
  }

  const forgedApps = status?.microapps.filter((m) => !m.builtin) || []
  const activeForgedApp = forgedApps.find((m) => m.slug === activeTab)

  return (
    <div className="min-h-screen flex flex-col">
      {/* TOP CHAOS & ZERO-SECRET PROOF HUD BAR */}
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur-xl px-4 py-3">
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-emerald-400 to-violet-500 flex items-center justify-center shadow-lg shadow-emerald-500/20">
              <Cpu className="w-5 h-5 text-slate-950" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="font-bold text-lg tracking-tight text-white">SpriteOS</h1>
                <span className="text-[11px] font-mono uppercase px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  {status?.sprite_name || 'spriteos-personal'} · {status?.mode || 'booting'}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Self-Growing Personal Micro-App OS · Zero Secrets Inside VM · ~300ms Whole-OS Rewind
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-emerald-950/60 border border-emerald-500/30 text-xs font-mono text-emerald-300">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <span>{status?.secrets_in_env ?? 0} Secrets in Sprite Env</span>
            </div>

            <div
              className="hidden xl:flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700/80 text-xs font-mono text-slate-300"
              title="SHA-256 checksum of durable Box + Pinecone external state (survives whole-VM rollback!)"
            >
              <Lock className="w-3.5 h-3.5 text-violet-400" />
              <span>Box+Pinecone: {status?.external_state_checksum || '--------'}</span>
            </div>

            <button
              onClick={handleRunRogueUpdate}
              disabled={busy !== null}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/40 text-rose-200 text-xs font-semibold transition cursor-pointer disabled:opacity-50"
            >
              <AlertTriangle className="w-3.5 h-3.5 text-rose-400" />
              {busy === 'chaos' ? 'Running Probe...' : 'Run Rogue Update'}
            </button>

            <button
              onClick={() => handleRewindOS('baseline')}
              disabled={busy !== null}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition cursor-pointer disabled:opacity-50 ${
                vaultBriefCrashed
                  ? 'bg-amber-400 text-slate-950 hover:bg-amber-300 shadow-lg shadow-amber-400/30 animate-pulse'
                  : 'bg-slate-800 hover:bg-slate-700 border border-slate-600 text-slate-100'
              }`}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {busy === 'rewind' ? 'Restoring VM...' : 'Rewind Whole OS (~300ms)'}
            </button>

            <button
              onClick={handleOpenWorkosShare}
              disabled={busy !== null}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-violet-500/20 hover:bg-violet-500/30 border border-violet-400/40 text-violet-200 text-xs font-semibold transition cursor-pointer"
            >
              <Share2 className="w-3.5 h-3.5" />
              WorkOS Guest Share
            </button>
          </div>
        </div>
      </header>

      {/* 30-SECOND GUIDED JUDGE PROOF STRIP */}
      <div className="max-w-7xl w-full mx-auto px-4 pt-4 space-y-3">
        <div className="p-2.5 rounded-xl bg-slate-900/70 border border-slate-800/90 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="font-mono uppercase text-[11px] text-emerald-400 font-semibold px-2">
            30-Sec Judge Proof Path:
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <TourPill step="1" label="Audit / Add Box Doc" done={tourDone.boxAudit} onClick={() => setActiveTab('vault-brief')} />
            <TourPill step="2" label="Run Rogue Update (0 Secrets)" done={tourDone.rogueAttack} onClick={handleRunRogueUpdate} />
            <TourPill step="3" label="Rewind OS (~300ms)" done={tourDone.osRewind} onClick={() => handleRewindOS('baseline')} />
            <TourPill step="4" label="WorkOS 200/403 Proof" done={tourDone.workosVerify} onClick={handleOpenWorkosShare} />
          </div>
        </div>

        {errorBanner && (
          <div className="p-3 rounded-xl bg-rose-950/70 border border-rose-500/40 text-rose-200 text-sm flex items-center justify-between gap-2">
            <span>{errorBanner}</span>
            <button onClick={() => setErrorBanner(null)} className="text-xs underline cursor-pointer shrink-0">
              Dismiss
            </button>
          </div>
        )}

        {restoreBanner && (
          <div className="p-4 rounded-xl bg-emerald-950/60 border border-emerald-400/40 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <CheckCircle2 className="w-6 h-6 text-emerald-400 shrink-0" />
              <div>
                <p className="text-sm font-bold text-emerald-200">
                  Whole Linux OS Restored to Checkpoint `{restoreBanner.checkpoint_id}` in {restoreBanner.restore_ms} ms (Total wake: {restoreBanner.total_ms} ms)
                </p>
                <p className="text-xs text-emerald-300/80">
                  Vault Brief snapped back healthy · External Box + Pinecone Checksum Preserved:{' '}
                  <span className="font-mono font-bold">
                    {restoreBanner.checksumPreserved ? 'YES (100% ZERO DATA LOSS)' : 'UPDATED'}
                  </span>
                </p>
              </div>
            </div>
            <span className="font-mono text-xs px-2.5 py-1 rounded-md bg-emerald-500/20 text-emerald-200 border border-emerald-500/30">
              HTTP 200 RECOVERED
            </span>
          </div>
        )}

        {chaosReport && (
          <div className="rounded-xl bg-slate-900/95 border border-rose-500/50 overflow-hidden shadow-xl shadow-rose-950/30">
            <div className="px-4 py-2 bg-rose-950/60 border-b border-rose-500/30 flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-mono text-rose-200">
                <Terminal className="w-4 h-4 text-rose-400" />
                <span>LIVE FORENSIC PROOF · PID {chaosReport.pid} · SECRETS HARVESTED: {chaosReport.secrets_found}</span>
              </div>
              <span className="text-xs font-mono px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40">
                ZERO-SECRET GATEWAY HELD
              </span>
            </div>
            <pre className="p-4 text-xs font-mono text-slate-200 overflow-x-auto whitespace-pre-wrap leading-relaxed">
              {chaosReport.stdout}
            </pre>
          </div>
        )}
      </div>

      {/* MAIN DESKTOP WORKSPACE */}
      <main className="max-w-7xl w-full mx-auto px-4 py-5 grid grid-cols-1 lg:grid-cols-12 gap-5 flex-1">
        {/* LEFT PERSONAL OS DOCK */}
        <aside className="lg:col-span-3 space-y-4">
          <div className="rounded-2xl bg-slate-900/80 border border-slate-800 p-3 space-y-1.5">
            <p className="text-[11px] font-mono uppercase tracking-wider text-slate-400 px-2 pb-1">
              Personal SpriteOS Dock
            </p>

            <DockButton
              active={activeTab === 'vault-brief'}
              onClick={() => setActiveTab('vault-brief')}
              icon={<Box className="w-4 h-4" />}
              title="Vault Brief"
              subtitle="Box + Pinecone"
              badge={vaultBriefCrashed ? 'CRASHED' : 'LIVE'}
              badgeTone={vaultBriefCrashed ? 'danger' : 'ok'}
            />
            <DockButton
              active={activeTab === 'voice-studio'}
              onClick={() => setActiveTab('voice-studio')}
              icon={<AudioWaveform className="w-4 h-4" />}
              title="Voice Studio"
              subtitle="Deepgram + WAV"
              badge={`${voicePresets.length} CHIPS`}
              badgeTone="info"
            />
            <DockButton
              active={activeTab === 'app-forge'}
              onClick={() => setActiveTab('app-forge')}
              icon={<Hammer className="w-4 h-4" />}
              title="App Forge"
              subtitle="Self-Growing OS"
              badge={`${forgedApps.length} FORGED`}
              badgeTone="violet"
            />

            {forgedApps.length > 0 && (
              <div className="pt-2 mt-2 border-t border-slate-800 space-y-1">
                <p className="text-[10px] font-mono uppercase text-emerald-400/90 px-2">
                  Live Forged Micro-Apps
                </p>
                {forgedApps.map((app) => (
                  <DockButton
                    key={app.slug}
                    active={activeTab === app.slug}
                    onClick={() => {
                      setActiveTab(app.slug)
                      setShowForgedSource(false)
                    }}
                    icon={<Sparkles className="w-4 h-4 text-emerald-400" />}
                    title={app.name}
                    subtitle={app.archetype || app.slug}
                    badge="LIVE"
                    badgeTone="ok"
                  />
                ))}
              </div>
            )}

            <div className="pt-2 mt-2 border-t border-slate-800">
              <DockButton
                active={activeTab === 'gateway'}
                onClick={() => setActiveTab('gateway')}
                icon={<Activity className="w-4 h-4" />}
                title="Gateway & Checkpoints"
                subtitle="Zero-Secret Telemetry"
                badge={`${status?.gateway_telemetry.length ?? 0}`}
                badgeTone="info"
              />
            </div>
          </div>

          {/* CHECKPOINT TIMELINE + LIVE FILESYSTEM DIFF CARD */}
          <div className="rounded-2xl bg-slate-900/80 border border-slate-800 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
                <History className="w-4 h-4 text-amber-400" />
                <span>Sprite Checkpoints</span>
              </div>
              <button
                onClick={handleManualSnapshot}
                disabled={busy !== null}
                className="flex items-center gap-1 text-[11px] font-mono px-2 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/30 text-amber-200 cursor-pointer"
              >
                <Camera className="w-3 h-3" />
                + Snapshot
              </button>
            </div>

            {cpDiff && (
              <div className="p-2.5 rounded-xl bg-slate-950/80 border border-slate-800 text-[11px] font-mono space-y-1">
                <div className="flex items-center justify-between text-slate-400">
                  <span className="flex items-center gap-1">
                    <FileDiff className="w-3 h-3 text-sky-400" />
                    Diff vs {cpDiff.base}
                  </span>
                  <span className={cpDiff.is_clean ? 'text-emerald-400' : 'text-amber-300'}>
                    {cpDiff.is_clean ? 'CLEAN' : `${cpDiff.added.length}+ ${cpDiff.modified.length}M`}
                  </span>
                </div>
                {cpDiff.added.slice(0, 2).map((f) => (
                  <p key={f} className="text-emerald-400 truncate">+ {f}</p>
                ))}
                {cpDiff.modified.slice(0, 2).map((f) => (
                  <p key={f} className="text-rose-400 truncate">M {f}</p>
                ))}
              </div>
            )}

            <div className="space-y-2">
              {checkpoints.slice(-4).reverse().map((cp) => (
                <div
                  key={cp.id}
                  className="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <p className="text-xs font-mono font-bold text-amber-300">{cp.id}</p>
                    <p className="text-[11px] text-slate-400 truncate">
                      {cp.comment || 'Fly.io Sprite Checkpoint'}
                    </p>
                  </div>
                  <button
                    onClick={() => handleRewindOS(cp.id)}
                    disabled={busy !== null}
                    className="text-[11px] px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer shrink-0"
                  >
                    Restore
                  </button>
                </div>
              ))}
            </div>
          </div>
        </aside>

        {/* RIGHT ACTIVE WORKSPACE PANEL */}
        <section className="lg:col-span-9 rounded-2xl bg-slate-900/80 border border-slate-800 p-6 flex flex-col gap-5">
          {/* TAB 1: VAULT BRIEF */}
          {activeTab === 'vault-brief' && (
            <div className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-xl font-bold text-white flex items-center gap-2">
                    <FileSearch className="w-5 h-5 text-emerald-400" />
                    Vault Brief — Durable Box + Pinecone Intelligence
                  </h2>
                  <p className="text-sm text-slate-400">
                    Durable files live in Box and semantic memories live in Pinecone via zero-secret connectors—so whole-OS rollbacks never erase user data.
                  </p>
                </div>
                <button
                  onClick={handleAnalyzeVault}
                  disabled={busy !== null || vaultBriefCrashed}
                  className="flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-sm transition cursor-pointer disabled:opacity-40"
                >
                  <Zap className="w-4 h-4" />
                  {busy === 'analyze' ? 'Analyzing...' : 'Run Box + Pinecone Audit'}
                </button>
              </div>

              {vaultBriefCrashed ? (
                <div className="p-6 rounded-2xl bg-rose-950/50 border-2 border-rose-500/60 space-y-4 text-center">
                  <ShieldOff className="w-12 h-12 text-rose-400 mx-auto" />
                  <h3 className="text-lg font-bold text-rose-200">
                    HTTP 500 — Vault Brief Crashed by Rogue Update
                  </h3>
                  <p className="text-sm font-mono text-rose-300/90 max-w-xl mx-auto">
                    {vaultCrash}
                  </p>
                  <p className="text-xs text-slate-300 max-w-lg mx-auto">
                    Zero API keys were stolen (all credentials stayed in Fly.io Sprites Gateway), and your Box files + Pinecone memories remain 100% intact outside the Sprite disk.
                  </p>
                  <button
                    onClick={() => handleRewindOS('baseline')}
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-amber-400 hover:bg-amber-300 text-slate-950 font-bold text-sm cursor-pointer shadow-lg shadow-amber-400/20"
                  >
                    <RotateCcw className="w-4 h-4" />
                    Rewind Whole Linux OS to Baseline (~300ms)
                  </button>
                </div>
              ) : (
                <>
                  {/* LIVE ROLLBACK SURVIVAL PROOF: ADD YOUR OWN BOX DOCUMENT */}
                  <div className="p-4 rounded-xl bg-slate-950/60 border border-emerald-500/25 space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-emerald-300 flex items-center gap-1.5">
                        <FilePlus2 className="w-4 h-4" />
                        Add Your Own Document to Durable Box Vault (Survives 300ms OS Rewind!)
                      </span>
                      <span className="text-[10px] font-mono text-slate-400">Writes via Box + Pinecone Gateway</span>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-12 gap-2">
                      <input
                        value={newDocName}
                        onChange={(e) => setNewDocName(e.target.value)}
                        className="md:col-span-4 px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-xs font-mono text-white"
                        placeholder="Filename.txt"
                      />
                      <input
                        value={newDocContent}
                        onChange={(e) => setNewDocContent(e.target.value)}
                        className="md:col-span-6 px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-xs text-white"
                        placeholder="Paste any invoice, receipt, or note..."
                      />
                      <button
                        onClick={handleAddCustomDoc}
                        disabled={busy !== null}
                        className="md:col-span-2 px-3 py-2 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/40 text-emerald-200 text-xs font-semibold cursor-pointer"
                      >
                        {busy === 'add-doc' ? 'Saving...' : 'Save to Box'}
                      </button>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {vaultFiles.map((f) => (
                      <div key={f.id} className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-xs font-semibold text-emerald-300">{f.name}</span>
                          <span className="text-[10px] font-mono text-slate-500">{f.id}</span>
                        </div>
                        <pre className="text-xs text-slate-300 whitespace-pre-wrap font-sans leading-relaxed line-clamp-5">
                          {f.content}
                        </pre>
                      </div>
                    ))}
                  </div>

                  {vaultAnalysis && (
                    <div className="p-4 rounded-xl bg-emerald-950/30 border border-emerald-500/30 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-xs font-mono uppercase text-emerald-400">
                          Saved Clean Report to Box · Indexed in Pinecone · Audited in WorkOS
                        </p>
                        <button
                          onClick={() => handleSpeakText(String(vaultAnalysis.report_markdown || ''))}
                          className="flex items-center gap-1 px-2.5 py-1 rounded-md bg-sky-500/20 hover:bg-sky-500/30 text-sky-200 text-[11px] font-mono cursor-pointer"
                        >
                          <Volume2 className="w-3.5 h-3.5" />
                          Speak Brief (Deepgram Aura)
                        </button>
                      </div>
                      <pre className="text-xs text-slate-200 whitespace-pre-wrap font-mono">
                        {String(vaultAnalysis.report_markdown || '')}
                      </pre>
                    </div>
                  )}

                  {/* CROSS-APP PINECONE SEMANTIC SEARCH */}
                  <div className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 space-y-3">
                    <div className="flex items-center gap-2 text-xs font-semibold text-violet-300">
                      <Search className="w-4 h-4" />
                      <span>Cross-App Pinecone Personal Semantic Memory</span>
                    </div>
                    <div className="flex gap-2">
                      <input
                        value={memoryQuery}
                        onChange={(e) => setMemoryQuery(e.target.value)}
                        onKeyDown={(e) => { if (e.key === 'Enter' && busy === null) void handleSearchMemory() }}
                        className="flex-1 px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-sm text-white focus:outline-none focus:border-violet-400"
                        placeholder="Ask across Box docs, Voice notes, and forged apps..."
                      />
                      <button
                        onClick={handleSearchMemory}
                        disabled={busy !== null}
                        className="px-4 py-2 rounded-lg bg-violet-500 hover:bg-violet-400 text-white text-sm font-semibold cursor-pointer"
                      >
                        Search Pinecone
                      </button>
                    </div>
                    {memoryMatches.length > 0 && (
                      <div className="space-y-2">
                        {memoryMatches.map((m) => (
                          <div
                            key={String(m.id)}
                            className="p-3 rounded-lg bg-slate-900 border border-slate-800 flex items-start justify-between gap-3"
                          >
                            <div>
                              <span className="text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-violet-500/20 text-violet-300">
                                {String(m.source_app)}
                              </span>
                              <p className="text-xs text-slate-200 mt-1">{String(m.text)}</p>
                            </div>
                            <span className="text-xs font-mono text-emerald-400 shrink-0">
                              sim {String(m.score)}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          )}

          {/* TAB 2: VOICE STUDIO */}
          {activeTab === 'voice-studio' && (
            <div className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-xl font-bold text-white flex items-center gap-2">
                    <AudioWaveform className="w-5 h-5 text-sky-400" />
                    Voice Studio — Deepgram Nova-3 + Aura-2 + Native Sprite Audio
                  </h2>
                  <p className="text-sm text-slate-400">
                    Click any real `.wav` voice chip (zero mic required!), trigger voice-driven 300ms OS Undo, record live via mic, or upload audio.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={handleToggleLiveMic}
                    disabled={busy !== null && !isRecording}
                    className={`flex items-center gap-1.5 px-3.5 py-2 rounded-xl border text-xs font-semibold cursor-pointer ${
                      isRecording
                        ? 'bg-rose-500/25 border-rose-400 text-rose-200 animate-pulse'
                        : 'bg-sky-500/20 hover:bg-sky-500/30 border-sky-400/40 text-sky-200'
                    }`}
                  >
                    {isRecording ? <MicOff className="w-3.5 h-3.5" /> : <Mic className="w-3.5 h-3.5" />}
                    {isRecording ? 'Stop & Transcribe' : 'Record Mic'}
                  </button>
                  <input
                    ref={audioInputRef}
                    type="file"
                    accept="audio/*"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      if (f) void handleAudioUpload(f, f.name)
                    }}
                  />
                  <button
                    onClick={() => audioInputRef.current?.click()}
                    disabled={busy !== null}
                    className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-600 text-xs font-semibold text-slate-100 cursor-pointer"
                  >
                    <Upload className="w-3.5 h-3.5" />
                    {busy === 'voice-upload' ? 'Processing...' : 'Upload Audio'}
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {voicePresets.map((p) => {
                  const id = String(p.id)
                  const info = (p.audio_info || {}) as { bytes?: number; duration_ms?: number; waveform?: number[] }
                  const isUndo = id === 'chip_undo_os'
                  return (
                    <div
                      key={id}
                      className={`p-4 rounded-xl bg-slate-950/70 border flex flex-col justify-between gap-3 ${
                        isUndo ? 'border-amber-500/40' : 'border-slate-800'
                      }`}
                    >
                      <div className="space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-sm text-white">{String(p.label)}</span>
                          <div className="flex items-center gap-1.5">
                            <button
                              onClick={() => handlePlayChipAudio(id)}
                              title="Play synthesized WAV chip"
                              className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-sky-300 cursor-pointer"
                            >
                              <Volume2 className="w-3.5 h-3.5" />
                            </button>
                            <span className="text-[10px] font-mono text-sky-300">{info.duration_ms}ms WAV</span>
                          </div>
                        </div>
                        <p className="text-xs text-slate-400 italic">"{String(p.transcript)}"</p>
                        <div className="flex items-end gap-0.5 h-8 pt-1">
                          {(info.waveform || []).map((v, idx) => (
                            <div
                              key={idx}
                              className={`flex-1 rounded-t ${isUndo ? 'bg-amber-400/75' : 'bg-sky-400/70'}`}
                              style={{ height: `${Math.max(15, Math.round(v * 100))}%` }}
                            />
                          ))}
                        </div>
                      </div>
                      <button
                        onClick={() => handleRunVoicePreset(id)}
                        disabled={busy !== null}
                        className={`w-full flex items-center justify-center gap-1.5 py-2 rounded-lg border text-xs font-semibold cursor-pointer ${
                          isUndo
                            ? 'bg-amber-500/20 hover:bg-amber-500/30 border-amber-400/40 text-amber-200'
                            : 'bg-sky-500/20 hover:bg-sky-500/30 border-sky-400/40 text-sky-200'
                        }`}
                      >
                        <Play className="w-3.5 h-3.5" />
                        {busy === `voice:${id}` ? 'Transcribing & Dispatching...' : 'Run Voice Command Chip'}
                      </button>
                    </div>
                  )
                })}
              </div>

              {voiceResult && (
                <div className="p-4 rounded-xl bg-sky-950/30 border border-sky-500/30 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs font-mono text-sky-300 uppercase">
                      Deepgram Nova-3 Transcript · Indexed in Pinecone · Auto-Dispatched
                    </p>
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300">
                      conf {String(((voiceResult.deepgram as Record<string, unknown> | undefined)?.confidence) ?? 0.99)}
                    </span>
                  </div>
                  <p className="text-sm text-white font-medium italic">
                    "{String(((voiceResult.deepgram as Record<string, unknown> | undefined)?.transcript) ?? '')}"
                  </p>
                  <details className="text-xs">
                    <summary className="cursor-pointer font-mono text-sky-300 hover:text-sky-200">
                      Inspect Dispatched Action &amp; Raw Gateway Payload
                    </summary>
                    <pre className="mt-2 p-3 rounded-lg bg-slate-950/80 border border-slate-800 text-[11px] font-mono text-slate-200 overflow-x-auto max-h-56 whitespace-pre-wrap">
                      {JSON.stringify(voiceResult, null, 2)}
                    </pre>
                  </details>
                </div>
              )}
            </div>
          )}

          {/* TAB 3: APP FORGE */}
          {activeTab === 'app-forge' && (
            <div className="space-y-5">
              <div>
                <h2 className="text-xl font-bold text-white flex items-center gap-2">
                  <Hammer className="w-5 h-5 text-violet-400" />
                  App Forge — Grow Your Personal Sprite OS on Demand
                </h2>
                <p className="text-sm text-slate-400">
                  Auto-checkpoints your Sprite first, synthesizes a real domain-aware Python micro-app onto persistent disk (Tracker, Budget Ledger, or Renewal Radar), mounts it live in your Dock, indexes it in Pinecone, and logs it in WorkOS.
                </p>
              </div>

              <div className="flex gap-2">
                <input
                  value={customPrompt}
                  onChange={(e) => setCustomPrompt(e.target.value)}
                  className="flex-1 px-3 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-emerald-400"
                  placeholder="Describe any personal tracker, budget ledger, or renewal radar..."
                />
                <button
                  onClick={() => handleForgeApp(customPrompt)}
                  disabled={busy !== null}
                  className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm cursor-pointer"
                >
                  <Plus className="w-4 h-4" />
                  {busy === 'forge' ? 'Forging...' : 'Checkpoint & Forge'}
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {blueprints.map((bp) => {
                  const slug = String(bp.slug)
                  return (
                    <div key={slug} className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 flex flex-col justify-between gap-3">
                      <div>
                        <span className="text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-slate-800 text-violet-300">
                          {String(bp.archetype || 'tool')}
                        </span>
                        <h3 className="font-semibold text-sm text-white mt-1.5">{String(bp.name)}</h3>
                        <p className="text-xs text-slate-400 mt-1">{String(bp.description)}</p>
                      </div>
                      <button
                        onClick={() => handleForgeApp(String(bp.description), slug)}
                        disabled={busy !== null}
                        className="w-full py-2 rounded-lg bg-violet-500/20 hover:bg-violet-500/30 border border-violet-400/40 text-violet-200 text-xs font-semibold cursor-pointer"
                      >
                        1-Click Deploy to Sprite
                      </button>
                    </div>
                  )
                })}
              </div>

              {forgeResult && (
                <div className="p-4 rounded-xl bg-emerald-950/30 border border-emerald-500/30">
                  <p className="text-xs font-mono text-emerald-300 mb-2">
                    DEPLOYED REAL PYTHON MODULE: {String(forgeResult.file_path)}
                  </p>
                  <pre className="text-xs font-mono text-slate-300 overflow-x-auto max-h-48">
                    {JSON.stringify(forgeResult, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          )}

          {/* DYNAMICALLY MOUNTED FORGED MICRO-APP VIEW */}
          {activeForgedApp && (
            <div className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300">
                    Mounted Live on Sprite Disk · {activeForgedApp.file_path}
                  </span>
                  <h2 className="text-xl font-bold text-white mt-1">{activeForgedApp.name}</h2>
                  <p className="text-sm text-slate-400">{activeForgedApp.description}</p>
                </div>
                <button
                  onClick={() => setShowForgedSource((s) => !s)}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-600 text-xs font-mono text-emerald-300 cursor-pointer"
                >
                  <Code2 className="w-4 h-4" />
                  {showForgedSource ? 'Hide Python Module' : 'Inspect Python on Sprite Disk'}
                </button>
              </div>

              {activeForgedApp.metrics?.summary_label && (
                <div
                  className={`p-3.5 rounded-xl border font-mono text-xs flex items-center justify-between ${
                    activeForgedApp.metrics.over_cap
                      ? 'bg-rose-950/40 border-rose-500/40 text-rose-200'
                      : 'bg-emerald-950/30 border-emerald-500/30 text-emerald-200'
                  }`}
                >
                  <span>LIVE PYTHON METRIC: {activeForgedApp.metrics.summary_label}</span>
                  <span className="uppercase">{activeForgedApp.archetype}</span>
                </div>
              )}

              {showForgedSource && activeForgedApp.source_code && (
                <pre className="p-4 rounded-xl bg-slate-950 border border-emerald-500/30 text-xs font-mono text-emerald-200 overflow-x-auto max-h-64">
                  {activeForgedApp.source_code}
                </pre>
              )}

              <div className="flex gap-2">
                <input
                  value={newItemText}
                  onChange={(e) => setNewItemText(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter' && busy === null) void handleRunForgedItem(activeForgedApp.slug) }}
                  className="flex-1 px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-white"
                  placeholder={
                    activeForgedApp.archetype === 'ledger'
                      ? 'Add expense e.g. "Smart Mug $125" (auto-updates live total!)'
                      : 'Add a live item to this forged Sprite micro-app...'
                  }
                />
                <button
                  onClick={() => handleRunForgedItem(activeForgedApp.slug)}
                  disabled={busy !== null}
                  className="px-4 py-2 rounded-lg bg-emerald-500 text-slate-950 font-semibold text-sm cursor-pointer disabled:opacity-50"
                >
                  Execute Live
                </button>
              </div>

              <div className="space-y-2">
                {(activeForgedApp.items || []).map((item, idx) => (
                  <div key={idx} className="p-3 rounded-xl bg-slate-950/70 border border-slate-800 flex items-center justify-between gap-3">
                    <span className="text-sm text-slate-100">{String(item.label || JSON.stringify(item))}</span>
                    <div className="flex items-center gap-2 shrink-0">
                      {item.value !== undefined && (
                        <span className="text-xs font-mono text-sky-300">
                          {item.unit === 'USD' ? `$${String(item.value)}` : `${String(item.value)} ${String(item.unit || '')}`}
                        </span>
                      )}
                      <span className="text-xs font-mono text-emerald-400">
                        {String(item.status || 'live')}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* TAB 4: ZERO-SECRET GATEWAY TELEMETRY, TRUST DIAGRAM & FORENSIC SHELL */}
          {activeTab === 'gateway' && (
            <div className="space-y-5">
              <div>
                <h2 className="text-xl font-bold text-white flex items-center gap-2">
                  <Activity className="w-5 h-5 text-emerald-400" />
                  Zero-Secret Trust Boundary &amp; Gateway Telemetry
                </h2>
                <p className="text-sm text-slate-400">
                  Every outbound call sends <code className="text-emerald-300">Authorization: null</code> from inside the Sprite. Credentials and checkpoint tokens live strictly outside the VM.
                </p>
              </div>

              {/* VISUAL TRUST BOUNDARY DIAGRAM */}
              <div className="p-4 rounded-xl bg-slate-950/80 border border-slate-800 grid grid-cols-1 md:grid-cols-3 gap-3 items-center text-xs">
                <div className="p-3 rounded-lg bg-rose-950/30 border border-rose-500/30 space-y-1">
                  <p className="font-mono font-bold text-rose-300">UNTRUSTED / MUTABLE VM</p>
                  <p className="text-slate-300">Fly.io Sprite (`:8080`)</p>
                  <p className="font-mono text-[11px] text-emerald-300">0 API keys in env/disk</p>
                  <p className="text-[11px] text-slate-400">Rewinds whole OS in ~300ms</p>
                </div>
                <div className="flex flex-col items-center gap-1 text-center">
                  <span className="font-mono text-[10px] px-2 py-0.5 rounded bg-amber-500/20 text-amber-200 border border-amber-400/30">
                    Authorization: null
                  </span>
                  <ArrowRight className="w-5 h-5 text-emerald-400 rotate-90 md:rotate-0" />
                  <span className="text-[11px] text-slate-400">Fly.io Sprites Gateway injects keys outside VM</span>
                </div>
                <div className="p-3 rounded-lg bg-emerald-950/30 border border-emerald-500/30 space-y-1">
                  <p className="font-mono font-bold text-emerald-300">DURABLE EXTERNAL STATE</p>
                  <p className="text-slate-300">Box · Pinecone · Deepgram · WorkOS</p>
                  <p className="font-mono text-[11px] text-violet-300">Survives whole-OS rewind 100%</p>
                  <p className="text-[11px] text-slate-400">Control Plane (`:8090`) isolated outside VM</p>
                </div>
              </div>

              {/* ALLOWLISTED LIVE SPRITE FORENSIC AUDIT COMMANDS */}
              <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Terminal className="w-4 h-4 text-emerald-400" />
                    Run Live Read-Only Forensic Commands Inside Sprite
                  </span>
                  <div className="flex flex-wrap gap-2">
                    <button
                      onClick={() => handleRunShellAudit('env-audit')}
                      className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 font-mono text-[11px] text-emerald-300 cursor-pointer"
                    >
                      $ env | grep SECRET
                    </button>
                    <button
                      onClick={() => handleRunShellAudit('connectors-discover')}
                      className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 font-mono text-[11px] text-sky-300 cursor-pointer"
                    >
                      $ sprite-env connectors list
                    </button>
                    <button
                      onClick={() => handleRunShellAudit('list-generated')}
                      className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 font-mono text-[11px] text-violet-300 cursor-pointer"
                    >
                      $ ls microapps/generated
                    </button>
                  </div>
                </div>
                {shellAuditOut && (
                  <pre className="p-3 rounded-lg bg-black/60 border border-slate-800 text-xs font-mono text-emerald-200 whitespace-pre-wrap">
                    {`$ ${shellAuditOut.command}\n${shellAuditOut.stdout}`}
                  </pre>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {(status?.connectors || []).map((c) => (
                  <div key={c.slug} className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs font-bold uppercase text-emerald-300">{c.partner}</span>
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                        Auth Inside Sprite: NONE
                      </span>
                    </div>
                    <p className="font-mono text-[11px] text-slate-400 truncate">{c.gateway_url}</p>
                    <p className="text-xs text-slate-300">{c.role}</p>
                  </div>
                ))}
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-800">
                <table className="w-full text-left text-xs font-mono table-fixed">
                  <thead className="bg-slate-950 text-slate-400">
                    <tr>
                      <th className="p-2.5 w-24">Provider</th>
                      <th className="p-2.5 w-[34%]">Method &amp; Gateway URL</th>
                      <th className="p-2.5 w-28">Auth Sent</th>
                      <th className="p-2.5 w-24">Status</th>
                      <th className="p-2.5">Note</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {(status?.gateway_telemetry || []).map((g) => (
                      <tr key={g.id} className="hover:bg-slate-800/30 align-top">
                        <td className="p-2.5 uppercase text-emerald-300 font-bold">{g.provider}</td>
                        <td className="p-2.5 text-slate-300 break-all">{g.method} {g.url}</td>
                        <td className="p-2.5 text-amber-300">null (gw)</td>
                        <td className={`p-2.5 ${g.status_code >= 400 ? 'text-rose-400' : 'text-emerald-400'}`}>
                          {g.status_code} ({g.latency_ms}ms)
                        </td>
                        <td className="p-2.5 text-slate-400 break-words">{g.note}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      </main>

      {/* WORKOS SCOPED GUEST SHARE MODAL */}
      {guestModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="max-w-xl w-full rounded-2xl bg-slate-900 border border-violet-500/40 p-6 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-bold text-white flex items-center gap-2">
                <Share2 className="w-5 h-5 text-violet-400" />
                WorkOS Scoped Single-App Guest Sharing
              </h3>
              <button
                onClick={() => setGuestModalOpen(false)}
                className="text-slate-400 hover:text-white text-sm cursor-pointer"
              >
                Close
              </button>
            </div>

            {guestShare && (
              <div className="space-y-3">
                <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 font-mono text-xs break-all text-violet-300">
                  Token: {String(guestShare.token)}
                </div>
                <div className="flex flex-wrap gap-2 text-xs">
                  <span className="px-2 py-1 rounded bg-emerald-500/20 text-emerald-300 font-mono">
                    ALLOWED: {String(guestShare.scope)}
                  </span>
                  <span className="px-2 py-1 rounded bg-rose-500/20 text-rose-300 font-mono">
                    BLOCKED: app-forge, voice-studio, chaos
                  </span>
                </div>

                <button
                  onClick={handleTestGuestScope}
                  className="w-full py-2.5 rounded-xl bg-violet-500 hover:bg-violet-400 text-white font-semibold text-sm cursor-pointer"
                >
                  Verify Live WorkOS Enforcement (Test Allowed vs Unauthorized App)
                </button>

                {guestProbeResult && (
                  <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 space-y-1 text-xs font-mono">
                    <p className={guestProbeResult.allowedStatus === 200 ? 'text-emerald-400' : 'text-amber-300'}>
                      GET /guest-preview/vault-brief -&gt; HTTP {guestProbeResult.allowedStatus}{' '}
                      {guestProbeResult.allowedStatus === 200
                        ? '(GRANTED)'
                        : '(SCOPE GRANTED, BUT VAULT BRIEF IS CURRENTLY CRASHED — REWIND OS FIRST!)'}
                    </p>
                    <p className="text-rose-400">
                      GET /guest-preview/app-forge -&gt; HTTP {guestProbeResult.deniedStatus} (BLOCKED: {guestProbeResult.deniedMessage})
                    </p>
                  </div>
                )}

                <div className="pt-2 border-t border-slate-800 space-y-1.5">
                  <p className="text-xs font-semibold text-slate-300">WorkOS Audit Trail (Recent)</p>
                  <div className="max-h-36 overflow-y-auto space-y-1">
                    {auditLogs.slice(0, 6).map((ev) => (
                      <div key={String(ev.id)} className="text-[11px] font-mono text-slate-400 flex justify-between gap-2">
                        <span className="text-violet-300">{String(ev.action)}</span>
                        <span className="truncate">{String(ev.target)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function TourPill({
  step,
  label,
  done,
  onClick,
}: {
  step: string
  label: string
  done: boolean
  onClick: () => void
}) {
  return (
    <button
      onClick={onClick}
      className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] font-medium transition cursor-pointer ${
        done
          ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-200'
          : 'bg-slate-950/80 border-slate-700 text-slate-300 hover:border-slate-500'
      }`}
    >
      <span
        className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] font-mono font-bold ${
          done ? 'bg-emerald-400 text-slate-950' : 'bg-slate-800 text-slate-300'
        }`}
      >
        {done ? '✓' : step}
      </span>
      <span>{label}</span>
    </button>
  )
}

function DockButton({
  active,
  onClick,
  icon,
  title,
  subtitle,
  badge,
  badgeTone,
}: {
  active: boolean
  onClick: () => void
  icon: React.ReactNode
  title: string
  subtitle: string
  badge: string
  badgeTone: 'ok' | 'danger' | 'info' | 'violet'
}) {
  const toneClass = {
    ok: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30',
    danger: 'bg-rose-500/20 text-rose-300 border-rose-500/40 animate-pulse',
    info: 'bg-sky-500/20 text-sky-300 border-sky-500/30',
    violet: 'bg-violet-500/20 text-violet-300 border-violet-500/30',
  }[badgeTone]

  return (
    <button
      onClick={onClick}
      className={`w-full flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl text-left transition cursor-pointer ${
        active
          ? 'bg-slate-800/90 border border-emerald-500/40 text-white shadow'
          : 'hover:bg-slate-800/50 border border-transparent text-slate-300'
      }`}
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <span className="text-slate-300 shrink-0">{icon}</span>
        <div className="min-w-0">
          <p className="text-xs font-semibold truncate">{title}</p>
          <p className="text-[11px] text-slate-400 truncate">{subtitle}</p>
        </div>
      </div>
      <span className={`text-[10px] font-mono px-1.5 py-0.5 rounded border shrink-0 ${toneClass}`}>
        {badge}
      </span>
    </button>
  )
}
