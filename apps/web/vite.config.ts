import { defineConfig } from 'vite'

export default defineConfig({
  server: { port: 5173, strictPort: true },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('/node_modules/three/')) return 'three-core'
          if (id.includes('/node_modules/@react-three/fiber/')) return 'three-fiber'
          if (id.includes('/node_modules/@react-three/drei/')) return 'three-drei'
        },
      },
    },
  },
})
