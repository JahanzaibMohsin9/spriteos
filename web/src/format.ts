import type { Fact } from './api'

/** A plain calendar date, so it never shifts with the reader's time zone. */
function day(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}

export function daysUntil(iso: string): number {
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  return Math.round((day(iso).getTime() - today.getTime()) / 86_400_000)
}

export const longDay = (date: Date) =>
  date.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })

export const shortDate = (iso: string) =>
  day(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

export const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })

export const dayAndClock = (iso: string) =>
  `${new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}, ${clock(iso)}`

/** A moment in seconds since 1970, as the control plane sends them. */
export const dayOf = (at: number) => shortDate(new Date(at * 1000).toLocaleDateString('en-CA'))
export const clockOf = (at: number) => clock(new Date(at * 1000).toISOString())

export const money = (value: number) =>
  `$${value.toLocaleString('en-US', { minimumFractionDigits: 2 })}`.replace(/\.00$/, '')

export const seconds = (ms: number) => `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)}\u00a0s`

export const plural = (count: number, one: string, many = `${one}s`) =>
  `${count} ${count === 1 ? one : many}`

export const title = (name: string) => name.replace(/\.(txt|md|csv)$/i, '')

export function sentence(fact: Fact): string {
  if (fact.kind === 'injection') {
    return fact.count === 1
      ? 'Contained a hidden instruction; ignored.'
      : `Contained ${fact.count} hidden instructions; ignored.`
  }
  if (fact.kind === 'date') return `${fact.label} ${shortDate(fact.due)}.`
  const change =
    fact.before && fact.after ? `, from ${money(fact.before)} to ${money(fact.after)}` : ''
  return `Up ${fact.percent}%${change}.`
}
