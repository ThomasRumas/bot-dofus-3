import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import vueDevTools from 'vite-plugin-vue-devtools'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    vue(),
    vueDevTools(),
    tailwindcss()
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  // Dev-only bridge to the FastAPI studio (python -m bot_dofus_3.studio on 127.0.0.1:8000):
  // the SPA calls /api/* and /maps/* same-origin; Vite forwards both prefixes untouched.
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/maps': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
