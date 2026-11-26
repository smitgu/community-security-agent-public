import { utc } from './decided'
import type { PlatformHealth } from './store'

/** What the last platform health check found. */
export const PLATFORM_STATE: Record<string, string> = {
  slow: 'slow to answer',
  starting: 'starting',
  offline: 'offline',
  unanswered: 'not answering',
  failing: 'not healthy',
}

/** The reported platform status. Use offline until the server answers. */
export function platformDown(sys: PlatformHealth | null | undefined): string {
  return PLATFORM_STATE[sys?.state ?? ''] ?? 'offline'
}

/** End a model problem or its suggested fix with one full stop. */
export function endSentence(problem: string): string {
  return `${problem.replace(/\.+$/, '')}.`
}

/** Describe the time and phases the platform reports during startup. */
export function startingWords(sys: PlatformHealth, platformName: string): string {
  const doing = (sys.phases ?? []).join(', ')
  const since = sys.started ? `since ${utc(new Date(sys.started * 1000).toISOString())}` : ''
  const said = [since, doing].filter(Boolean).join(': ')
  return `${platformName} is starting${said ? ` (${said})` : ''}`
}

/** Display the server's reported location. A hosted service can also use a loopback address. */
export function platformPlace(sys: PlatformHealth | null | undefined): string {
  return sys?.local === true ? 'on this PC' : sys?.local === false ? 'hosted' : ''
}
