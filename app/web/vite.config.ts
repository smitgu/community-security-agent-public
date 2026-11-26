import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig, searchForWorkspaceRoot } from 'vite'

const api = process.env.ORRERY_API ?? 'http://127.0.0.1:8787'
const integrations = fileURLToPath(new URL('../../integrations/', import.meta.url))

export default defineConfig({
  plugins: [react()],
  resolve: { dedupe: ['react', 'react-dom', 'vitest', '@testing-library/react'] },
  server: {
    fs: { allow: [searchForWorkspaceRoot(process.cwd()), integrations] },
    port: 5173,
    proxy: {
      '/api': {
        target: api,
        changeOrigin: true,
        // keep the event stream unbuffered
        configure: (proxy) => {
          proxy.on('proxyRes', (res) => {
            if (res.headers['content-type']?.includes('text/event-stream')) res.headers['cache-control'] = 'no-cache'
          })
        },
      },
    },
  },
  preview: { port: 4173, proxy: { '/api': { target: api, changeOrigin: true } } },
  build: { chunkSizeWarningLimit: 1600 },
})
