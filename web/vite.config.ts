import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  build: { assetsInlineLimit: 0 },
  // The page only ever talks to its own address. In development that is passed on.
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8090' } },
})
