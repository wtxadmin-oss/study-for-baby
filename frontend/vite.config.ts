import {defineConfig, loadEnv} from 'vite';

export default defineConfig(({mode}) => {
  const {STUDY_API_TARGET} = loadEnv(mode, '.', 'STUDY_');
  const proxy = {'/api': {target:STUDY_API_TARGET || 'http://127.0.0.1:8000',ws:true}};
  return {server:{proxy},preview:{proxy}};
});
