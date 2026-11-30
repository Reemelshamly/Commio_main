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

  const bodyLanguageUrl =
    env.VITE_PRESENTATION_BODY_LANGUAGE_URL ||
    process.env.VITE_PRESENTATION_BODY_LANGUAGE_URL ||
    'http://localhost:8501'

  const contentUrl =
    env.VITE_PRESENTATION_CONTENT_URL ||
    process.env.VITE_PRESENTATION_CONTENT_URL ||
    'http://localhost:8502'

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
        '/presentation/body-language': {
          target: bodyLanguageUrl,
          changeOrigin: true,
          ws: true,
          configure: (proxy) => {
            proxy.on('error', (_err, _req, res) => {
              if ('writeHead' in res && !res.headersSent) {
                res.writeHead(502, { 'Content-Type': 'application/json' })
                res.end(
                  JSON.stringify({
                    error: 'Body language analysis unavailable',
                    message: `The Streamlit body language app is not running at ${bodyLanguageUrl}.`,
                  })
                )
              }
            })
          },
        },
        '/presentation/content': {
          target: contentUrl,
          changeOrigin: true,
          ws: true,
          configure: (proxy) => {
            proxy.on('error', (_err, _req, res) => {
              if ('writeHead' in res && !res.headersSent) {
                res.writeHead(502, { 'Content-Type': 'application/json' })
                res.end(
                  JSON.stringify({
                    error: 'Content analysis unavailable',
                    message: `The Streamlit content app is not running at ${contentUrl}.`,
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
