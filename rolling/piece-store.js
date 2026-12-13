'use strict';
const fs = require('fs');
const path = require('path');

class BoundedPieceStore {
  constructor(pieceLength, {dir, maxBytes=256*1024*1024, memoryBytes=64*1024*1024, headerPieces=2}={}) {
    this.pieceLength=pieceLength; this.dir=dir; this.maxBytes=maxBytes; this.memoryBytes=memoryBytes; this.headerPieces=headerPieces;
    this.entries=new Map(); this.cacheBytes=0; this.pendingBytes=0; this.memoryUsed=0; this.totalDownloaded=0; this.evicted=0; this.clock=0;
    fs.mkdirSync(dir,{recursive:true});
    for(const n of fs.readdirSync(dir)) { try { const p=path.join(dir,n); const st=fs.lstatSync(p); if(st.isFile() && /^\d+\.piece$/.test(n)) { fs.unlinkSync(p); } } catch {} }
  }
  _file(i){return path.join(this.dir,`${i}.piece`)}
  put(i, buf, cb=()=>{}) {
    buf=Buffer.from(buf);
    if(buf.length>this.maxBytes){const e=Error('piece exceeds cache cap');e.code='ENOSPC';return process.nextTick(()=>cb(e))}
    this._evictUntil(buf.length);
    if(this.cacheBytes+this.pendingBytes+buf.length>this.maxBytes){const e=Error('cache full: all pieces protected');e.code='ENOSPC';return process.nextTick(()=>cb(e))}
    this.pendingBytes+=buf.length;
    const file=this._file(i), tmp=file+'.tmp';
    fs.writeFile(tmp,buf,err=>{this.pendingBytes-=buf.length;if(err)return cb(err);fs.rename(tmp,file,err=>{if(err)return cb(err); const old=this.entries.get(i);if(old){this.cacheBytes-=old.size;if(old.mem)this.memoryUsed-=old.size;}
      const e={size:buf.length,path:file,at:++this.clock,mem:buf.length<=this.memoryBytes?buf:null};
      if(e.mem){while(this.memoryUsed+buf.length>this.memoryBytes){let candidate=[...this.entries.entries()].filter(([,x])=>x.mem).sort((a,b)=>a[1].at-b[1].at)[0];if(!candidate)break;candidate[1].mem=null;this.memoryUsed-=candidate[1].size} if(this.memoryUsed+buf.length<=this.memoryBytes)this.memoryUsed+=buf.length;else e.mem=null}
      this.entries.set(i,e);this.cacheBytes+=buf.length;this.totalDownloaded+=buf.length;cb();
    })});
  }
  _evictUntil(size){while(this.cacheBytes+this.pendingBytes+size>this.maxBytes){let victim=[...this.entries.entries()].filter(([i])=>i>=this.headerPieces).sort((a,b)=>a[1].at-b[1].at)[0];if(!victim)break;const [i,e]=victim;try{fs.unlinkSync(e.path)}catch{}this.entries.delete(i);this.cacheBytes-=e.size;if(e.mem)this.memoryUsed-=e.size;this.evicted++}}
  get(i, opts, cb) {
    if(typeof opts==='function'){cb=opts;opts={}} opts=opts||{};
    const e=this.entries.get(i);if(!e){const x=Error('piece evicted or not present');x.statusCode=410;return process.nextTick(()=>cb(x))}
    e.at=++this.clock;
    const done=(err,b)=>{if(err)return cb(err);const off=opts.offset||0;cb(null,opts.length==null?b.slice(off):b.slice(off,off+opts.length))};
    if(e.mem)return process.nextTick(()=>done(null,e.mem));fs.readFile(e.path,done);
  }
  close(cb=()=>{}){process.nextTick(cb)}
  destroy(cb=()=>{}){for(const e of this.entries.values())try{fs.unlinkSync(e.path)}catch{}this.entries.clear();this.cacheBytes=0;this.memoryUsed=0;process.nextTick(cb)}
  status(){return {cacheBytes:this.cacheBytes,totalDownloaded:this.totalDownloaded,evicted:this.evicted,pieces:this.entries.size,capBytes:this.maxBytes}}
}
module.exports=BoundedPieceStore;
