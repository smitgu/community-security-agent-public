import { defineConfig, mergeConfig } from 'vitest/config'
import viteConfig from './vite.config.ts'

// the screens rendered in jsdom against a scripted server (test/server.ts): what a member sees and what each click asks
// of the server
export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: 'jsdom',
      include: ['test/**/*.test.tsx', '../../integrations/*/web/*.test.tsx'],
      setupFiles: ['test/setup.ts'],
      // each test renders the whole app in jsdom; with the files run side by side that takes seconds on a laptop
      testTimeout: 20000,
    },
  }),
)
