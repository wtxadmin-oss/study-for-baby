import {createHash} from 'node:crypto';
import {copyFile, mkdir, readFile, rename, rm, writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {build} from 'vite';

const publicRoot = new URL('../public/vendor/', import.meta.url);
const modelFile = new URL('ball-detector.tflite', publicRoot);
const expected = '40338edf5ec70d43e318b0a716a84d4564cd1802759a7a07170c7e43796dbf58';
const upstream = 'https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float32/1/efficientdet_lite0.tflite';
const intact = bytes => createHash('sha256').update(bytes).digest('hex') === expected;

await mkdir(new URL('wasm/', publicRoot), {recursive:true});
const wasm = name => new URL(name, new URL('../node_modules/@mediapipe/tasks-vision/wasm/', import.meta.url));
for (const variant of ['internal', 'nosimd_internal']) {
  for (const ext of ['js', 'wasm']) {
    const file = `vision_wasm_${variant}.${ext}`;
    await copyFile(wasm(file), new URL(`wasm/${file}`, publicRoot));
  }
}
// A classic IIFE is required by the pinned WASM importScripts loader.
// Build once for both Vite dev and production; no ESM imports in the worker.
await build({
  configFile:false,publicDir:false,
  build:{outDir:fileURLToPath(publicRoot),emptyOutDir:false,
    lib:{entry:fileURLToPath(new URL('../src/vision-worker.ts',import.meta.url)),name:'LocalVisionWorker',formats:['iife'],fileName:()=> 'vision-worker.js'},
    minify:true,reportCompressedSize:false},
  logLevel:'warn',
});
const existing = await readFile(modelFile).catch(error => {
  if (error.code === 'ENOENT') return null;
  throw error;
});
if (existing && intact(existing)) process.exit(0);
try {
  let bytes;
  if (process.env.STUDY_DETECTOR_MODEL_FILE) bytes = await readFile(process.env.STUDY_DETECTOR_MODEL_FILE);
  else {
    const response = await fetch(upstream, {signal:AbortSignal.timeout(45000)});
    if (!response.ok) throw new Error(`model download HTTP ${response.status}`);
    bytes = Buffer.from(await response.arrayBuffer());
  }
  if (!intact(bytes)) throw new Error('model does not match the pinned SHA-256');
  const temp = fileURLToPath(modelFile) + `.${process.pid}.tmp`;
  try {
    await writeFile(temp, bytes, {flag:'wx'});
    await rename(temp, modelFile);
  } finally { await rm(temp, {force:true}); }
} catch (error) {
  if (process.env.STUDY_REQUIRE_VISION === '1') throw error;
  console.warn('Vision model unavailable; picture-only fallback remains usable.', error.message);
  if (existing) await rm(modelFile, {force:true});
}
