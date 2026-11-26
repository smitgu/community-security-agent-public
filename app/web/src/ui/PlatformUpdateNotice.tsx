import type { ComponentType } from 'react'

type Notice = ComponentType<{ app: string }>
const modules = import.meta.glob<{ UpdateNotice: Notice }>('../../../../integrations/*/web/UpdateNotice.tsx', { eager: true })
const update = Object.values(modules)[0]?.UpdateNotice

export function PlatformUpdateNotice({ app }: { app: string }) {
  const Notice = update
  return Notice ? <Notice app={app} /> : null
}
