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
      '/api': {
        target: backend,
        // The proxy leaves the browser's side open when the backend's drops midway, as when it is
        // killed. The browser's event stream would then never reconnect.
        configure: (proxy) => {
          proxy.on('proxyRes', (proxyRes, _request, response) => {
            proxyRes.on('close', () => {
              if (!proxyRes.complete) response.destroy()
            })
          })
        },
      },
      '/ws': { target: backend, ws: true },
    },
  },
})
