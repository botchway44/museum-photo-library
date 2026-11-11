/// <reference types="vitest/config" />
import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';

// The app is served by the FastAPI server under /app/ (build output: webapp/dist). `npm run dev` proxies the API, photos and the old page
// addresses (the server redirects them to /app/...) to a local server (default http://127.0.0.1:8000; override with REVIEW_DEV_SERVER).
const server = process.env.REVIEW_DEV_SERVER || 'http://127.0.0.1:8000';
export default defineConfig({
  base: '/app/',
  plugins: [react()],
  build: {outDir: 'dist', sourcemap: false, cssCodeSplit: false, assetsInlineLimit: 0},
  server: {
    port: 5173,
    proxy: {'/api': server, '/media': server, '/healthz': server, '^/[a-z]+\\.html$': server},
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
});
