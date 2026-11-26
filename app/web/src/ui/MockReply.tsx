export function isMockReply(model?: string | null) {
  return model === 'mock' || model === 'default:mock'
}

export function MockReply({ model }: { model?: string | null }) {
  return isMockReply(model) ? <span className="mock-reply">MOCK · fixed text, not an analysis</span> : null
}
