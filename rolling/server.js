'use strict';
const http=require('http'), fs=require('fs'), path=require('path');
const torrentStream=require('torrent-stream');
const Store=require('./piece-store');
const argv=process.argv.slice(2);const source=argv[0];
if(!source){console.error('Usage: node server.js <torrent-file|magnet-uri> [--cache-mb N] [--port N]');process.exit(2)}
function val(flag,def){const i=argv.indexOf(flag);return i<0?def:Number(argv[i+1])}
const port=val('--port',18894), cap=val('--cache-mb',256)*1024*1024;
const pieceDir=path.join(__dirname,'pieces');
const peers=new Set();let engine,active=0,pieceStore;
function storeFactory(pieceLength){return (pieceStore=new Store(pieceLength,{dir:pieceDir,maxBytes:cap,memoryBytes:64*1024*1024,headerPieces:2}))}
const identifier=fs.existsSync(source)?fs.readFileSync(source):source;
const trackers=typeof identifier==='string'?new URLSearchParams(identifier.split('?')[1]||'').getAll('tr'):undefined;
engine=torrentStream(identifier,{path:path.join(__dirname,'unused'),storage:storeFactory,verify:false,uploads:false,maxConns:25,trackers});
engine.on('peer',p=>peers.add(String(p)));engine.on('wire',w=>{w.on('close',()=>{});});
engine.on('ready',()=>{
 const files=engine.files; files.forEach(f=>f.deselect());
 const file=files.filter(f=>/\.(mkv|mp4|webm|mov)$/i.test(f.name)).sort((a,b)=>b.length-a.length)[0]||files.slice().sort((a,b)=>b.length-a.length)[0];
 if(!file){console.error('Torrent has no usable file');process.exit(1)}
 const server=http.createServer((req,res)=>{
  if(req.url==='/status'){const s=pieceStore.status();return json(res,200,{...s,file:file.name,fileLength:file.length,pieceLength:engine.torrent.pieceLength,peers:engine.swarm.wires.length,active,port})}
  if(req.url!=='/source.mkv'){res.writeHead(404);return res.end('not found')}
  if(active>=3){res.writeHead(503,{'Retry-After':'2'});return res.end('client limit')}
  let start=0,end=file.length-1,range=req.headers.range;
  if(range){const m=/^bytes=(\d*)-(\d*)$/.exec(range);if(!m||(!m[1]&&!m[2]))return rangeError(res,file.length);
   if(!m[1]){const suffix=Number(m[2]);if(!Number.isSafeInteger(suffix)||suffix<=0)return rangeError(res,file.length);start=Math.max(0,file.length-suffix);end=file.length-1}else start=Number(m[1]);
   if(m[1]&&m[2])end=Number(m[2]);if(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<0||start>=file.length||end<start)return rangeError(res,file.length);end=Math.min(end,file.length-1);
  }
  const length=end-start+1;res.writeHead(range?206:200,{'Content-Type':'application/octet-stream','Accept-Ranges':'bytes','Content-Length':length,...(range?{'Content-Range':`bytes ${start}-${end}/${file.length}`}:{})});
  active++;let stopped=false,stream=null,pos=start;
  const release=()=>{if(stopped)return;stopped=true;active--;if(stream)stream.destroy()};
  const pump=()=>{
   if(stopped)return;
   if(pos>end){res.end();return}
   const chunkEnd=Math.min(end,pos+4*1024*1024-1);
   stream=file.createReadStream({start:pos,end:chunkEnd});
   stream.on('data',chunk=>{stream.pause();if(!res.write(chunk)){res.once('drain',()=>{if(!stopped)stream.resume()})}else stream.resume()});
   stream.on('error',e=>{console.error('range read:',e.message);res.destroy(e);release()});
   stream.on('end',()=>{pos=chunkEnd+1;setImmediate(pump)});
  };
  res.on('close',release);res.on('finish',release);if(req.method==='HEAD'){res.end();return}pump();
 });
 server.listen(port,'0.0.0.0',()=>console.log(JSON.stringify({listening:port,file:file.name,length:file.length,pieceLength:engine.torrent.pieceLength,cacheCap:cap})));
});
engine.on('error',e=>console.error('torrent error:',e.message));
function json(res,code,obj){res.writeHead(code,{'Content-Type':'application/json'});res.end(JSON.stringify(obj))}
function rangeError(res,total){res.writeHead(416,{'Content-Range':`bytes */${total}`,'Accept-Ranges':'bytes'});res.end()}
