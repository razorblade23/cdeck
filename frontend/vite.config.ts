import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backend = 'http://127.0.0.1:8420'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // The backend refuses an Origin for another host than the request's Host, so the proxy
      // must keep the browser's Host: no `changeOrigin`, which the string shorthand turns on.
      '/api': { target: backend },
      '/hooks': { target: backend },
      '/ws': { target: backend, ws: true },
    },
  },
})
