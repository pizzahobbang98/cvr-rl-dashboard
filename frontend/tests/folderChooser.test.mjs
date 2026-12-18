import assert from 'node:assert/strict'
import {test} from 'node:test'
import {fileURLToPath} from 'node:url'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {createServer} from 'vite'

// Exercise the actual TSX before any effects run. No ports, file selection or imports.
test('model connection opens the right chooser on the first render',async t=>{
 const renderer=await createServer({
  root:fileURLToPath(new URL('../',import.meta.url)),configFile:false,
  server:{middlewareMode:true,hmr:false,watch:null},esbuild:{jsx:'automatic'},
  optimizeDeps:{noDiscovery:true},logLevel:'silent',
 })
 t.after(()=>renderer.close())
 const previous=Object.getOwnPropertyDescriptor(globalThis,'location')
 t.after(()=>{if(previous)Object.defineProperty(globalThis,'location',previous);else delete globalThis.location})
 const {default:Bundle}=await renderer.ssrLoadModule('/src/components/BundlePicker.tsx')
 function render(url){
  globalThis.location=new URL(url)
  return renderToStaticMarkup(createElement(Bundle,{path:'',disabled:false,picking:false}))
 }
 for(const url of ['http://127.0.0.1/?view=model&connect=local','http://localhost/?view=model&connect=1&project=alpha',
   'http://[::1]/?view=model','http://localhost/?project=alpha&connect=1&source=incomplete']){
  const view=render(url)
  assert.match(view,/로컬 폴더 선택/)
  assert.match(view,/로컬 폴더 경로/)
  assert.doesNotMatch(view,/서버 폴더 경로/)
 }
 const linked=render('http://localhost/?connect=1&project=alpha&source=registered&version=1')
 assert.doesNotMatch(linked,/로컬 폴더 선택|서버 폴더 경로/)
 const remote=render('https://example.invalid/?view=model&connect=local')
 assert.match(remote,/서버 폴더 경로/)
 assert.doesNotMatch(remote,/로컬 폴더 선택|Ubuntu 창으로 선택/)
})

import {chooseModel} from '../src/modelSelection.ts'
test('an explicit import stays visible outside a project until linked',()=>{
 const models=[{id:'previous',featured:true}]
 assert.equal(chooseModel(models,'new','new','new','previous',true),'new')
 assert.equal(chooseModel(models,'new','','','previous',true),'')
 assert.equal(chooseModel(models,null,'','','new',true),'previous')
 assert.equal(chooseModel([...models,{id:'new'}],'new','','','previous',true),'new')
 assert.equal(chooseModel(models,'previous','new','new','new',true),'previous')
 assert.equal(chooseModel([],'new','new','new',null,true),'new')
})
