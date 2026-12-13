import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

// The root .env is shared with the backend. Only VITE_-prefixed variables are
// exposed to client code; everything else (API keys, passwords) stays server-side.
const envDir = '..'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, envDir, '')
  const backendPort = env.BACKEND_PORT || '8000'

  return {
    envDir,
    plugins: [react(), tailwindcss()],
    server: {
      proxy: {
        // Browser calls /api/health -> backend GET /health (no CORS needed in dev).
        '/api': {
          target: `http://127.0.0.1:${backendPort}`,
          rewrite: (path) => path.replace(/^\/api/, ''),
        },
      },
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./src/test/setup.ts'],
      // Tests must not depend on a developer's local .env.
      env: { VITE_API_BASE_URL: '/api' },
    },
  }
})
