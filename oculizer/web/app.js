const $=s=>document.querySelector(s);let revision=null,schema=[],samples=[],savedAudio=null,monitor=false,statusTimer=null,statusBusy=false,lastGraphSample=0,applying=false;const api=(path,options={})=>fetch(path,{...options,headers:{'Content-Type':'application/json',...(options.headers||{})}}).then(async r=>{const b=await r.json();if(!b.ok)throw Error(b.error||`HTTP ${r.status}`);return b.result});
function setConnection(ok,text){const e=$('#connection');e.textContent=text;e.className=`pill ${ok?'good':'bad'}`}
function renderMode(mode){const modes={auto:$('#mode-auto'),pause:$('#mode-pause'),scene:$('#apply-scene')};Object.entries(modes).forEach(([name,button])=>{const active=mode===name;button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active))})}
async function status(){if(statusBusy)return;statusBusy=true;try{const s=await api('/api/status');window.runtimeStatus=s;setConnection(true,s.mode);renderMode(s.mode);renderAudioStatus(s);$('#scene').textContent=s.resolved_scene||s.active_scene||'—';$('#prediction').textContent=s.predicted_scene||s.latest_prediction||'—';$('#route').textContent=s.route_reason||s.transition_block_reason||'—';$('#lighting').textContent=s.lighting_state||'—';$('#rms').textContent=s.audio_rms==null?'—':Number(s.audio_rms).toFixed(5);$('#queue').textContent=s.prediction_queue_depth==null?'—':`${s.prediction_queue_depth} (max ${s.prediction_queue_max_seen??'—'})`;if($('#graph-enabled').checked&&rmsToDbfs(s.audio_rms)!=null&&Date.now()-lastGraphSample>=950){lastGraphSample=Date.now();const scene=s.resolved_scene||'',previous=samples.at(-1)?.scene;samples.push({t:Date.now(),v:Math.max(0,Number(s.audio_rms)),scene,route:s.route_reason||'',changed:previous!=null&&scene!==previous});samples=samples.filter(x=>x.t>Date.now()-60000);draw()}}catch(e){setConnection(false,'Disconnected');window.runtimeStatus=null;renderAudioStatus(null)}finally{statusBusy=false}}
function graphColor(p){if(p.route==='priority_speech'||p.scene==='announcement')return'#ffb84d';if(p.route==='priority_silence'||p.scene==='silent')return'#b58cff';return'#49b6ff'}
// The graph and Monitor use the same fixed RMS-to-dBFS display scale.
const AUDIO_DB_MIN=-60,AUDIO_DB_MAX=0;
function rmsToDbfs(rms){
  if(rms==null||!Number.isFinite(Number(rms))||Number(rms)<0)return null;
  return Number(rms)>0?20*Math.log10(Number(rms)):-Infinity;
}
function clampAudioDbfs(db){return db==null?AUDIO_DB_MIN:Math.max(AUDIO_DB_MIN,Math.min(AUDIO_DB_MAX,db))}
function audioLevelFraction(db){return (clampAudioDbfs(db)-AUDIO_DB_MIN)/(AUDIO_DB_MAX-AUDIO_DB_MIN)}
function draw(){
  const c=$('#graph'),d=devicePixelRatio||1,w=c.clientWidth,h=180;
  if(!w)return;
  c.width=w*d;c.height=h*d;
  const x=c.getContext('2d');x.scale(d,d);x.clearRect(0,0,w,h);
  const left=Math.min(48,w/3),right=w-2,top=9,bottom=h-9,plotHeight=bottom-top;
  const y=db=>bottom-audioLevelFraction(db)*plotHeight;
  x.font='11px system-ui';x.textAlign='right';x.fillStyle='#98a7b4';x.strokeStyle='#2d3841';
  for(let db=AUDIO_DB_MAX;db>=AUDIO_DB_MIN;db-=15){
    const py=y(db);x.beginPath();x.moveTo(left,py);x.lineTo(right,py);x.stroke();
    x.fillText(db===0?'0 dBFS':String(db),left-5,py+4);
  }
  if(samples.length<2)return;
  const start=Date.now()-60000,point=p=>({x:left+(p.t-start)/60000*(right-left),y:y(rmsToDbfs(p.v))});
  x.lineWidth=2;
  for(let i=1;i<samples.length;i++){
    const a=point(samples[i-1]),b=point(samples[i]);
    x.strokeStyle=graphColor(samples[i]);x.beginPath();x.moveTo(a.x,a.y);x.lineTo(b.x,b.y);x.stroke();
  }
  x.textAlign='left';
  const laneEnds=[-Infinity,-Infinity,-Infinity];
  samples.filter(p=>p.changed).forEach(p=>{
    const textWidth=x.measureText(p.scene).width,px=Math.max(left,Math.min(point(p).x+3,right-textWidth));
    let lane=laneEnds.findIndex(end=>px>end+6);
    if(lane<0)lane=laneEnds.indexOf(Math.min(...laneEnds));
    x.fillStyle=graphColor(p);x.fillText(p.scene,px,top+12+lane*13);laneEnds[lane]=px+textWidth;
  });
}
function help(f){let limits=[];if(f.minimum!=null)limits.push(`min ${f.minimum}`);if(f.maximum!=null)limits.push(`max ${f.maximum}`);if(f.recommended_minimum!=null||f.recommended_maximum!=null)limits.push(`recommended ${f.recommended_minimum??'—'}–${f.recommended_maximum??'—'}`);return `${f.help}${limits.length?` (${limits.join(', ')}${f.unit?' '+f.unit:''})`:''}`}
function renderFields(values){const root=$('#fields');root.className='';root.innerHTML='';const groups=new Map();schema.filter(f=>f.path!=='audio.input_device').forEach(f=>{if(!groups.has(f.section))groups.set(f.section,[]);groups.get(f.section).push(f)});groups.forEach((fields,name)=>{const details=document.createElement('details');details.className='config-section';const summary=document.createElement('summary');summary.textContent=`${name} (${fields.length})`;const grid=document.createElement('div');grid.className='field-grid';fields.forEach(f=>{const row=document.createElement('div');row.className='field';row.title=help(f);const label=document.createElement('label');label.htmlFor=`f-${f.path}`;label.textContent=f.label;const small=document.createElement('small');const source=f.source==='deployment'?'service deployment':'application config';small.textContent=help(f)+(f.apply_mode==='restart'?' · Restart required':' · Live')+` · Source: ${source}`;small.className=f.apply_mode==='restart'?'restart':'';label.appendChild(small);let input;if(f.kind==='choice'){input=document.createElement('select');f.choices.forEach(v=>input.add(new Option(v,v)))}else{input=document.createElement('input');input.type=f.kind==='boolean'?'checkbox':f.kind==='number'?'number':'text';if(f.minimum!=null)input.min=f.minimum;if(f.maximum!=null)input.max=f.maximum;if(f.kind==='number')input.step='any'}input.id=`f-${f.path}`;input.dataset.path=f.path;if(f.kind==='boolean')input.checked=Boolean(values[f.path]);else input.value=values[f.path]??'';row.append(label,input);grid.append(row)});details.append(summary,grid);root.append(details)})}
const audioInput=()=>document.getElementById('f-audio.input_device');
const audioField=()=>schema.find(f=>f.path==='audio.input_device');
function populateAudioDevices(devices,selected){
  const input=audioInput(),value=String(selected??'default');
  input.replaceChildren(new Option('Default system input','default'));
  devices.forEach(d=>{
    const selector=String(d.selector??d.index);
    input.add(new Option(`${d.name} · ${d.channels} ch${d.default?' · system default':''}${selector===String(d.index)?` · index ${d.index}`:''}`,selector));
    // Preserve an existing numeric configuration without silently converting it.
    if(d.index!=null&&value===String(d.index)&&selector!==value)input.add(new Option(`${d.name} · index ${d.index} (configured)`,value));
  });
  if(![...input.options].some(o=>o.value===value))input.add(new Option(`${value} (configured selector)`,value));
  input.value=value;
}
async function refreshAudioDevices(){
  const button=$('#refresh-audio-devices'),input=audioInput(),message=$('#audio-inventory-message');
  button.disabled=true;message.textContent='Refreshing inputs…';
  try{
    const {devices}=await api('/api/audio-devices');
    populateAudioDevices(devices,input.value||savedAudio);
    message.textContent=devices.length?'':'No input devices reported by the runtime.';
  }catch(e){message.textContent=`Could not refresh inputs: ${e.message}`}
  finally{button.disabled=!audioField();renderAudioStatus(window.runtimeStatus)}
}
function renderMeter(rms){
  const meter=$('#audio-meter'),output=$('#audio-db');
  const db=rmsToDbfs(rms),valid=monitor&&db!=null;
  const level=clampAudioDbfs(valid?db:null);
  const count=Math.floor(audioLevelFraction(level)*30);
  [...meter.children].forEach((segment,i)=>segment.classList.toggle('lit',valid&&i<count));
  const label=!monitor?'Off':!valid?'—':db===-Infinity?'−∞ dBFS':`${db.toFixed(1)} dBFS`;
  output.textContent=label;
  meter.setAttribute('aria-valuenow',String(level));
  meter.setAttribute('aria-valuetext',monitor?label:'Monitor off');
}
function renderAudioStatus(s){
  const running=$('#audio-running'),active=$('#active-audio-device'),note=$('#audio-state');
  const healthy=Boolean(s?.audio_worker_healthy);
  const name=s?.audio_file?`WAV: ${s.audio_file} (looped)`:s?.audio_device_name;
  active.textContent=name||(s?'Opening / unavailable':'—');
  const connected=healthy&&Boolean(name);
  running.textContent=!s?'Disconnected':connected?'Running':'Unavailable';
  running.className=`pill ${connected?'good':s?'pending':'bad'}`;
  const field=audioField(),selected=audioInput().value;
  const dirty=field&&selected!==String(savedAudio);
  const pending=field&&s?.audio_input_selector!=null&&String(savedAudio)!==String(s.audio_input_selector);
  const source=field?.source==='deployment'?'service deployment':'application config';
  let message=!field?'Loading configuration…':dirty?'Apply configuration to save this input · restart required.':pending?'Saved · restart required.':selected==='default'?'Default system input.':'Saved input.';
  if(field)message+=` Source: ${source}.`;
  if(s?.audio_file)message+=' WAV playback overrides device input.';
  if(pending&&s?.launch?.restart_capability!=='service')message+=' Relaunch without --input-device or --audio-file to use the saved input.';
  if(note.textContent!==message)note.textContent=message;
  $('#audio-restart').hidden=!(pending&&!dirty&&s?.launch?.restart_capability==='service');
  if(monitor)renderMeter(connected?s.audio_rms:null);
}
function setStatusCadence(){
  clearInterval(statusTimer);
  statusTimer=setInterval(status,monitor?500:1000);
}
function onAudioSectionToggle(){if(!$('#audio-section').open&&monitor)toggleMonitor()}
function toggleMonitor(){
  monitor=!monitor;
  $('#audio-monitor').setAttribute('aria-pressed',String(monitor));
  if(monitor)renderAudioStatus(window.runtimeStatus);else renderMeter(null);
  setStatusCadence();
  if(monitor)status();
}
async function loadConfig(){
  const root=$('#fields');root.innerHTML='<span>Loading selected runtime…</span>';
  try{
    const [s,c,d]=await Promise.all([api('/api/config/schema'),api('/api/config'),api('/api/dynamic-controls')]);
    schema=s.fields;revision=c.revision;savedAudio=c.values['audio.input_device']??'default';
    $('#config-path').textContent=Object.entries(c.sources||{application:c.path}).map(([name,path])=>`${name}: ${path}`).join(' · ');
    renderFields(c.values);populateAudioDevices([],savedAudio);
    audioInput().disabled=!audioField();if(audioField())audioInput().title=help(audioField());$('#apply-audio').disabled=!audioField();$('#apply-config').disabled=false;
    $('#graph-enabled').checked=c.values['web.graph_enabled']!==false;
    const sel=$('#dynamic');sel.innerHTML='';Object.keys(d.dynamic_controls).forEach(v=>sel.add(new Option(v,v)));sel.value=d.active;
    if(audioField())await refreshAudioDevices();
    renderAudioStatus(window.runtimeStatus);
  }catch(e){root.innerHTML='';$('#apply-result').textContent=e.message;$('#apply-result').className='error';$('#audio-apply-result').textContent=e.message;$('#audio-apply-result').className='error'}
}
function showApplyResult(message,success){
  for(const id of ['#apply-result','#audio-apply-result']){
    $(id).textContent=message;$(id).className=success?'success':'error';
  }
}
async function applyConfig(ev){
  ev.preventDefault();if(applying||revision==null)return;
  applying=true;$('#apply-audio').disabled=true;$('#apply-config').disabled=true;
  const changes={};
  const fields=ev.submitter?.id==='apply-audio'?[audioField()]:schema;
  fields.filter(Boolean).forEach(f=>{
    const i=$(`#f-${CSS.escape(f.path)}`);
    // Preserve legacy numeric selectors when they have not been edited.
    changes[f.path]=f.path==='audio.input_device'&&i.value===String(savedAudio)?savedAudio:f.kind==='boolean'?i.checked:f.kind==='number'?Number(i.value):i.value;
  });
  try{
    const r=await api('/api/config/apply',{method:'POST',body:JSON.stringify({expected_revision:revision,changes})});
    revision=r.revision;savedAudio=r.values?.['audio.input_device']??changes['audio.input_device']??savedAudio;
    const needs=r.restart_required.length>0,launch=window.runtimeStatus?.launch||{};
    let suffix=needs?` Restart required: ${r.restart_required.join(', ')}`:' Applied live.';
    if(needs&&launch.restart_capability!=='service'&&launch.restart_command){
      suffix+=` Relaunch with: ${launch.restart_command}`;
      if(r.restart_required.includes('audio.input_device'))suffix+=' (omit any --input-device / --audio-file override).';
    }
    showApplyResult(`Saved.${suffix}`,true);
    if(needs&&launch.restart_capability==='service')$('#restart').hidden=false;
    renderAudioStatus(window.runtimeStatus);
  }catch(e){showApplyResult(e.message,false)}
  finally{applying=false;$('#apply-audio').disabled=!audioField();$('#apply-config').disabled=false}
}
async function restart(){if(!confirm('Restart Oculizer now? Lighting control will reconnect automatically.'))return;try{await api('/api/restart',{method:'POST',body:'{}'});showApplyResult('Restarting…',true);$('#restart').hidden=true;$('#audio-restart').hidden=true;setConnection(false,'Restarting')}catch(e){showApplyResult(e.message,false)}}
async function control(body){try{await api('/api/control',{method:'POST',body:JSON.stringify(body)});await status()}catch(e){setConnection(false,e.message)}}
async function logs(){try{const r=await api('/api/logs');$('#logs').textContent=r.records.join('\n');$('#logs').scrollTop=$('#logs').scrollHeight}catch(e){}}
document.addEventListener('DOMContentLoaded',()=>{$('#config-form').addEventListener('submit',applyConfig);$('#restart').addEventListener('click',restart);$('#audio-restart').addEventListener('click',restart);$('#refresh-audio-devices').addEventListener('click',refreshAudioDevices);audioInput().addEventListener('change',()=>renderAudioStatus(window.runtimeStatus));$('#audio-monitor').addEventListener('click',toggleMonitor);$('#audio-section').addEventListener('toggle',onAudioSectionToggle);for(let i=0;i<30;i++){$('#audio-meter').append(document.createElement('span'))}renderMeter(null);document.querySelectorAll('[data-command]').forEach(b=>b.addEventListener('click',()=>control({command:b.dataset.command})));$('#apply-scene').addEventListener('click',()=>control({command:'scene',scene:$('#manual-scene').value}));$('#apply-dynamic').addEventListener('click',()=>control({command:'dynamic-control',name:$('#dynamic').value}));$('#graph-enabled').addEventListener('change',e=>{if(!e.target.checked){samples=[];draw()}});loadConfig();status();logs();setStatusCadence();setInterval(logs,3000)});
