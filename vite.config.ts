import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const apiGatewayUrl =
    env.VITE_API_GATEWAY_URL ||
    env.VITE_BACKEND_URL ||
    process.env.VITE_API_GATEWAY_URL ||
    process.env.VITE_BACKEND_URL ||
    'http://localhost:3000'

  return {
    envPrefix: ['VITE_', 'NEXT_PUBLIC_'],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: apiGatewayUrl,
          changeOrigin: true,
          configure: (proxy) => {
            proxy.on('error', (_err, _req, res) => {
              if ('writeHead' in res && !res.headersSent) {
                res.writeHead(503, { 'Content-Type': 'application/json' })
                res.end(
                  JSON.stringify({
                    error: 'Commio API gateway unavailable',
                    message: `The API gateway is not responding at ${apiGatewayUrl}`,
                  })
                )
              }
            })
          },
        },
      },
    },
  }
})
