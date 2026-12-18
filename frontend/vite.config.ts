import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({plugins:[react()],define:{__RERUN_VERSION__:JSON.stringify('0.39.0')},server:{proxy:{'/api':{target:'http://127.0.0.1:8765',ws:true}}},build:{chunkSizeWarningLimit:1600}});
