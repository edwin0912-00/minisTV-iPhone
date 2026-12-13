'use strict';
// Per-session torrent source: discrete piece files (no sparse files on iOS), one selected file served over loopback HTTP Range.
const http=require('http'),fs=require('fs'),path=require('path');
const Selection=require('./file_selection');

// RFC 7233 single range -> {start,end} | null (unsatisfiable). Exported for tests.
function parseRange(header,length){
  const m=/^bytes=(\d*)-(\d*)$/.exec(String(header||'').trim());
  if(!m||(!m[1]&&!m[2])||!(length>0))return null;
  let start,end;
  if(!m[1]){const n=+m[2];if(!n)return null;start=Math.max(0,length-n);end=length-1}
  else{start=+m[1];end=m[2]?Math.min(+m[2],length-1):length-1}
  if(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<0||start>=length||end<start)return null;
  return{start,end};
}

function main(){
  const torrentStream=require('torrent-stream'),Store=require('./piece-store');
  const a=process.argv.slice(2),source=a[0];if(!source)throw Error('source required');
  const arg=(k,d)=>{const i=a.indexOf(k);return i<0?d:a[i+1]};
  const port=+arg('--port',0),cap=Math.max(16,+arg('--cache-mb',256))*1048576,dir=arg('--piece-dir',path.join(__dirname,'pieces')),owner=arg('--owner','');
  const keep=arg('--keep','0')==='1';
  fs.mkdirSync(dir,{recursive:true,mode:0o700});
  let ps,server,selected=null;
  const id=source.startsWith('file://')?fs.readFileSync(new URL(source)):fs.existsSync(source)?fs.readFileSync(source):source;
  const trackers=typeof id==='string'?new URLSearchParams(id.split('?')[1]||'').getAll('tr'):undefined;
  // keep mode: the Python side copies bytes sequentially into retained.media, so the piece ring stays bounded (no 2x disk).
  const engine=torrentStream(id,{path:dir,storage:n=>(ps=new Store(n,{dir,maxBytes:cap,memoryBytes:64*1048576,headerPieces:keep?4:2})),verify:false,uploads:false,maxConns:+arg('--max-conns',30),trackers});
  engine.on('error',e=>console.error('engine:',e.message));
  const json=(r,s,o)=>{r.writeHead(s,{'Content-Type':'application/json'});r.end(JSON.stringify(o))};
  engine.on('ready',()=>{
    const files=engine.files;files.forEach(f=>f.deselect());
    const choice=Selection.choose(files,{fileIndex:arg('--file-index',undefined),season:arg('--season',undefined),episode:arg('--episode',undefined)});
    if(choice.file){selected=choice.file;selected.select()}
    server=http.createServer((req,res)=>{
      if(req.url==='/status'){
        const common={ready:true,owner,peers:engine.swarm.wires.length,download_rate:Math.round(engine.swarm.downloadSpeed()),cache:ps?ps.status():{},episodes:Selection.listEpisodes(files)};
        return json(res,200,selected?{...common,file:selected.name,length:selected.length,file_index:files.indexOf(selected)}:{...common,selection_required:true,files:Selection.publicFiles(files)});
      }
      if(req.url==='/select'&&req.method==='POST'){
        if(req.headers['x-owner']!==owner)return json(res,403,{error:'owner_mismatch'});
        let body='';req.on('data',b=>{body+=b;if(body.length>1024)req.destroy()});
        req.on('end',()=>{try{const x=JSON.parse(body),pick=Selection.choose(files,{fileIndex:x.file_index,season:x.season,episode:x.episode});if(!pick.file)return json(res,400,{error:pick.error});if(selected)selected.deselect();selected=pick.file;selected.select();json(res,200,{ready:true,file_index:pick.index,file:selected.name,length:selected.length})}catch(_){json(res,400,{error:'invalid_selection'})}});
        return;
      }
      if(req.url!=='/source')return json(res,404,{});
      if(!selected)return json(res,409,{selection_required:true,files:Selection.publicFiles(files)});
      const file=selected,r=req.headers.range;let start=0,end=file.length-1;
      if(r){const x=parseRange(r,file.length);if(!x){res.writeHead(416,{'Content-Range':`bytes */${file.length}`});return res.end()}({start,end}=x)}
      res.writeHead(r?206:200,{'Accept-Ranges':'bytes','Content-Length':end-start+1,'Content-Type':'application/octet-stream',...(r?{'Content-Range':`bytes ${start}-${end}/${file.length}`}:{})});
      if(req.method==='HEAD')return res.end();
      let pos=start,read,closed=false;
      res.once('close',()=>{closed=true;if(read)read.destroy()});
      (function pump(){if(closed)return;if(pos>end)return res.end();const e=Math.min(end,pos+4*1048576-1);read=file.createReadStream({start:pos,end:e});
        read.on('data',b=>{if(!res.write(b)){read.pause();res.once('drain',()=>read&&!read.destroyed&&read.resume())}});
        read.once('error',x=>res.destroy(x));read.once('end',()=>{pos=e+1;setImmediate(pump)})})();
    });
    server.listen(port,'127.0.0.1',()=>console.log(JSON.stringify({ready:true,port:server.address().port,selection_required:!selected})));
  });
  process.on('SIGTERM',()=>{if(server)server.close();engine.destroy(()=>process.exit(0))});
}

module.exports={parseRange};
if(require.main===module)main();
