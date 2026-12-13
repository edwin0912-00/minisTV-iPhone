'use strict';
const assert=require('assert'),fs=require('fs'),os=require('os'),path=require('path');
const Store=require('./piece-store');
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'pieces-'));
const s=new Store(4,{dir,maxBytes:8,memoryBytes:4,headerPieces:1});
const put=(i,b)=>new Promise((r,j)=>s.put(i,Buffer.from(b),(e)=>e?j(e):r()));
const get=i=>new Promise((r,j)=>s.get(i,(e,b)=>e?j(e):r(b)));
(async()=>{await put(0,'HEAD');await put(1,'1111');await get(0);await put(2,'2222');assert.strictEqual(s.cacheBytes,8);await put(3,'3333');assert.strictEqual(s.cacheBytes,8);assert.strictEqual(s.evicted,2);assert.strictEqual((await get(0)).toString(),'HEAD');await assert.rejects(get(1),e=>e.statusCode===410);assert(fs.readdirSync(dir).every(x=>!x.endsWith('.tmp')));assert.strictEqual(fs.readdirSync(dir).filter(x=>x.endsWith('.piece')).length,2);await new Promise(r=>s.destroy(r));assert.strictEqual(fs.readdirSync(dir).length,0);fs.rmSync(dir,{recursive:true,force:true});console.log('piece-store tests: PASS (cap, LRU, header retention, 410, cleanup)')})().catch(e=>{console.error(e);process.exit(1)});
