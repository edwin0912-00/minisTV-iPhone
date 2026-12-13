/* Real video Media Session only. No silent audio, no TV lock-screen bridge. */
(()=>{
 const local=()=>window.npLocal?.getAttribute('src')?window.npLocal:null;
 const enabled=()=>{try{return localStorage.getItem('npOff')!=='1'}catch(e){return true}};
 window.tinyNP={on:enabled,set:on=>{try{localStorage.setItem('npOff',on?'0':'1')}catch(e){} }};
 if(!('mediaSession' in navigator))return;
 const ms=navigator.mediaSession;
 const action=(name,callback)=>{try{ms.setActionHandler(name,callback)}catch(e){}};
 action('play',()=>{const v=local();if(v)v.play().catch(()=>{})});
 action('pause',()=>local()?.pause());
 const seek=seconds=>{const v=local();if(!v||!Number.isFinite(seconds))return;let low=0,high=v.duration;if(v.seekable.length){low=v.seekable.start(0);high=v.seekable.end(v.seekable.length-1)}if(Number.isFinite(high))v.currentTime=Math.max(low,Math.min(seconds,high))};
 action('seekbackward',d=>{const v=local();if(v)seek(v.currentTime-(d.seekOffset||10))});
 action('seekforward',d=>{const v=local();if(v)seek(v.currentTime+(d.seekOffset||30))});
 action('seekto',d=>seek(d.seekTime));
 const update=()=>{const v=local();if(!enabled()||!v)return;try{ms.playbackState=v.paused?'paused':'playing';ms.metadata=new MediaMetadata({title:document.getElementById('phT')?.textContent||'minisTV'});if(Number.isFinite(v.duration)&&v.duration>0)ms.setPositionState({duration:v.duration,playbackRate:v.playbackRate,position:Math.max(0,Math.min(v.currentTime,v.duration))})}catch(e){}};
 document.addEventListener('play',update,true);document.addEventListener('pause',update,true);document.addEventListener('timeupdate',update,true);
})();
