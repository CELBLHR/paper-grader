import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 说明：base 用相对路径，构建产物可以直接由 FastAPI / nginx 挂在任意子路径下，
// 也方便把 dist/index.html 直接双击打开做设计评审（HashRouter + 单 bundle）。
export default defineConfig({
  plugins: [react()],
  base: './',
  server: {
    port: 5173,
    host: '127.0.0.1',
    proxy: {
      // 真实后端联调时用：把 /api 转发到 8765，免去 CORS
      '/api': { target: 'http://127.0.0.1:8765', changeOrigin: true },
      // 下载与预览是**不带 /api 前缀**的直链（report.pdf / export.zip / export.xlsx），
      // 不代理的话会被 Vite 当成自己的路径返回 index.html，下载就废了。
      // 前端用 HashRouter，`/batches/*`、`/teams/*` 不会和客户端路由冲突。
      '/batches': { target: 'http://127.0.0.1:8765', changeOrigin: true },
      '/teams': { target: 'http://127.0.0.1:8765', changeOrigin: true },
    },
  },
  preview: {
    port: 4173,
    host: '127.0.0.1',
    // preview 也走代理，方便用构建产物直接联调真实后端
    proxy: {
      '/api': { target: 'http://127.0.0.1:8765', changeOrigin: true },
      '/batches': { target: 'http://127.0.0.1:8765', changeOrigin: true },
      '/teams': { target: 'http://127.0.0.1:8765', changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    // 单文件产物，避免 file:// 下动态 import 被浏览器拦截
    rollupOptions: { output: { inlineDynamicImports: true } },
    chunkSizeWarningLimit: 4000,
  },
});
