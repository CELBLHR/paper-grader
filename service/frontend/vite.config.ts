import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 真实后端联调：/api 与下载/预览直链都转给 8765。
// 细则 PDF 导入是同步解析（10–30 秒，扫描件更久），代理超时放宽到 5 分钟，
// 避免本地联调时被 Vite 代理提前掐断（线上 nginx 已配 3600s）。
const backend = {
  target: 'http://127.0.0.1:8765',
  changeOrigin: true,
  timeout: 300_000,
  proxyTimeout: 300_000,
};

// 说明：base 用相对路径，构建产物可以直接由 FastAPI / nginx 挂在任意子路径下，
// 也方便把 dist/index.html 直接双击打开做设计评审（HashRouter + 单 bundle）。
export default defineConfig({
  plugins: [react()],
  base: './',
  server: {
    port: 5173,
    host: '127.0.0.1',
    proxy: {
      // API（含 /api/rubrics/import 的同步解析）
      '/api': backend,
      // 不带 /api 前缀的直链：/batches/{id}/export.*、/teams/{id}/{code}/report.pdf
      // 以及 /rubrics/{rid}/source.pdf；不代理会被 Vite 当成自己的路径返回 index.html。
      // 前端用 HashRouter，这些路径不会和客户端路由冲突。
      '/batches': backend,
      '/teams': backend,
      '/rubrics': backend,
    },
  },
  preview: {
    port: 4173,
    host: '127.0.0.1',
    // preview 也走代理，方便用构建产物直接联调真实后端
    proxy: {
      '/api': backend,
      '/batches': backend,
      '/teams': backend,
      '/rubrics': backend,
    },
  },
  build: {
    outDir: 'dist',
    // 单文件产物，避免 file:// 下动态 import 被浏览器拦截
    rollupOptions: { output: { inlineDynamicImports: true } },
    chunkSizeWarningLimit: 4000,
  },
});
