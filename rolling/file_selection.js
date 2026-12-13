'use strict';
// Episode-aware, ambiguity-safe file choice inside a torrent: never silently plays the largest file of a pack.
const VIDEO = /\.(mkv|mp4|webm|mov|avi|m4v|ts|m2ts|wmv)$/i;
function video(name){return VIDEO.test(String(name||''))}
function norm(name){return String(name||'').replace(/\\/g,'/')}
function base(name){return norm(name).split('/').pop()}
// Returns {season, episode} or null. Reads both the file name and parent folders (Season 2/03.mkv, Сезон 1/Серія 05).
function parseSeasonEpisode(full){
  const p=norm(full), b=base(p), dirs=p.split('/').slice(0,-1).join('/');
  let m=/(?:^|[^a-z0-9])s(\d{1,2})[ ._-]*e(\d{1,3})(?![0-9])/i.exec(b)||/(?:^|[^0-9])(\d{1,2})x(\d{1,3})(?![0-9])/i.exec(b);
  if(m)return{season:+m[1],episode:+m[2]};
  const ds=/(?:season|сезон|series|s)[ ._-]*(\d{1,2})(?![0-9])/i.exec(dirs)||/(\d{1,2})[ ._-]*(?:season|сезон)/i.exec(dirs);
  const fs=/(?:season|сезон)[ ._-]*(\d{1,2})/i.exec(b);
  const e=/(?:episode|ep|e|серія|серия|эпизод|епізод)[ ._-]*(\d{1,3})(?![0-9])/i.exec(b)||/^(\d{1,3})(?:[ ._-]|\.[a-z0-9]+$)/i.exec(b);
  const season=ds?+ds[1]:fs?+fs[1]:null;
  if(e&&season!=null)return{season,episode:+e[1]};
  if(e&&/(?:episode|ep|e|серія|серия|эпизод|епізод)/i.test(e[0]))return{season:1,episode:+e[1]};
  return null;
}
function episodeMatch(name,season,episode){const x=parseSeasonEpisode(name);return !!x&&x.season===Number(season)&&x.episode===Number(episode)}
function listEpisodes(files){return files.map((f,index)=>({index,name:base(f.path||f.name),length:Number(f.length)||0,...(parseSeasonEpisode(f.path||f.name)||{})}))
  .filter(x=>video(x.name)&&x.season!=null).sort((a,b)=>a.season-b.season||a.episode-b.episode)}
function choose(files,{fileIndex,season,episode}={}){
  const candidates=files.map((f,index)=>({f,index})).filter(x=>video(x.f.name));
  if(fileIndex!==undefined&&fileIndex!==null&&fileIndex!==''){const n=Number(fileIndex);return Number.isInteger(n)&&n>=0&&n<files.length&&video(files[n].name)?{index:n,file:files[n]}:{error:'invalid_file_index'}}
  if(season!=null&&episode!=null&&season!==''&&episode!==''){const hits=candidates.filter(x=>episodeMatch(x.f.path||x.f.name,season,episode));return hits.length===1?{index:hits[0].index,file:hits[0].f}:hits.length?{error:'ambiguous_episode'}:{error:'episode_not_found'}}
  if(candidates.length===1)return{index:candidates[0].index,file:candidates[0].f};
  // One clearly dominant video (a film with samples/extras): pick it; real multi-episode packs stay ambiguous.
  const sorted=candidates.slice().sort((a,b)=>(b.f.length||0)-(a.f.length||0));
  if(sorted.length>1&&listEpisodes(files).length<2&&(sorted[0].f.length||0)>=4*(sorted[1].f.length||0))return{index:sorted[0].index,file:sorted[0].f};
  return{error:'selection_required'};
}
function publicFiles(files){return files.slice(0,1000).map((f,index)=>({index,name:base(f.path||f.name).slice(0,240),path:norm(f.path||f.name).slice(0,400),length:Number(f.length)||0,...(parseSeasonEpisode(f.path||f.name)||{})})).filter(x=>video(x.name))}
module.exports={video,parseSeasonEpisode,episodeMatch,listEpisodes,choose,publicFiles};
