import {defineConfig} from 'vite';
import {createRequire} from 'module';

const require = createRequire(import.meta.url);
const motionCanvas = require('@motion-canvas/vite-plugin');
const plugin = motionCanvas.default ?? motionCanvas;

export default defineConfig({
  plugins: [
    plugin({
      project: './src/project.ts',
    }),
  ],
});
