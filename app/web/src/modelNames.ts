import { useStore } from './store'

/** Use the model catalog's names when available. The fallback label uses the model ID
 * without the provider, endpoint location or date. The model picker also shows IDs to people
 * who configure models. */

export type Names = Record<string, string> | null | undefined

const said = () => useStore.getState().platformHealth?.agent?.models

/** The name for a current or recorded model. Connected metadata identifies the older route prefix. */
export function modelName(m?: string | null, names: Names = said()?.names): string {
  const prefix = useStore.getState().installation?.platform?.modelRecordPrefix
  const recorded = m ?? ''
  const route = prefix && recorded.startsWith(prefix) ? recorded.slice(prefix.length) : recorded
  if (route === 'default:default') return "the installation's default model"
  const at = route.indexOf(':')
  if (at < 0) return route
  return names?.[route] ?? route.slice(at + 1).replace(/::.*$/, '').replace(/@.*$/, '')
}

export function providerName(provider: string, providers: Names = said()?.providers): string {
  return providers?.[provider] ?? provider
}

/** The person's current model with its provider's name, when the backend reports it. */
export function inUse(agent?: { provider?: string | null; model?: string | null; name?: string | null } | null,
  models: { names?: Names; providers?: Names } | null | undefined = said()): string {
  if (!agent?.provider || !agent.model) return agent?.name ?? ''
  return `${agent.name || modelName(`${agent.provider}:${agent.model}`, models?.names)} (${providerName(agent.provider, models?.providers)})`
}

/** An entry of the organization's allowed list by its names: a model, or "any <provider> model" for provider:*. */
export function allowedModel(entry: string, names: Names = said()?.names, providers: Names = said()?.providers): string {
  const [provider, ...rest] = entry.split(':')
  const model = rest.join(':')
  if (!model || model === '*') return provider === '*' ? 'any model' : `any ${providerName(provider, providers)} model`
  return `${modelName(entry, names)} (${providerName(provider, providers)})`
}
