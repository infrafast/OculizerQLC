/* Dependency-free browser logic tests: node --test tests/test_audio_monitor.js */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const app = fs.readFileSync(path.join(__dirname, '../oculizer/web/app.js'), 'utf8');

function fixture() {
  const elements = new Map(), intervals = [], requests = [];
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      textContent: '', value: '', options: [], children: [], attrs: {}, hidden: true,
      classList: {toggle(name,on){this[name]=on}},
      replaceChildren(...options){this.options=options;this.value=options[0]?.value??''},
      add(option){this.options.push(option)},
      setAttribute(name,value){this.attrs[name]=value},
    });
    return elements.get(id);
  }
  element('#audio-meter').children = Array.from({length:30}, () => ({
    classList:{toggle(name,on){this[name]=on}},
  }));
  const sandbox = vm.createContext({
    document: {
      querySelector: element,
      getElementById: id=>element('#'+id),
      addEventListener(){},
    },
    Option: class {constructor(text,value){Object.assign(this,{text,value})}},
    setInterval(fn,ms){intervals.push(ms);return intervals.length},
    clearInterval(){},
    CSS:{escape: s=>s},
    fetch: async (url,options)=>{
      requests.push([url,options]);
      return {json:async()=>({ok:true,result:{
        devices: [{index:3,name:'USB Capture',selector:'USB Capture',channels:2}],
        revision:'def',values:{'audio.input_device':'USB Capture'},
        restart_required:['audio.input_device'],
      }})};
    },
    window:{runtimeStatus:null},devicePixelRatio:1,
  });
  vm.runInContext(app,sandbox);
  return {element,intervals,requests,run:expr=>vm.runInContext(expr,sandbox)};
}

test('monitor is opt-in and returns to normal polling when disabled', () => {
  const f=fixture();
  f.run('setStatusCadence();renderMeter(null);statusBusy=true');
  assert.equal(f.element('#audio-db').textContent,'Off');
  assert.deepEqual(f.intervals,[1000]);
  f.run('toggleMonitor();renderMeter(0.125)');
  assert.equal(f.element('#audio-monitor').attrs['aria-pressed'],'true');
  assert.equal(f.element('#audio-db').textContent,'-18.1 dBFS');
  assert.equal(f.element('#audio-meter').children.filter(s=>s.classList.lit).length,20);
  f.run('renderMeter(0)');
  assert.equal(f.element('#audio-db').textContent,'−∞ dBFS');
  f.run('renderMeter(null)');
  assert.equal(f.element('#audio-db').textContent,'—');
  f.run('toggleMonitor()');
  assert.equal(f.element('#audio-db').textContent,'Off');
  assert.equal(f.element('#audio-monitor').attrs['aria-pressed'],'false');
  assert.deepEqual(f.intervals,[1000,500,1000]);
  assert.equal(f.element('#audio-meter').children.some(s=>s.classList.lit),false);
  assert.equal(f.requests.length,0);
});

test('inventory refresh preserves a draft selector and always offers system default', async () => {
  const f=fixture();
  f.run(`schema=[{path:'audio.input_device',source:'application'}];
    savedAudio='default';populateAudioDevices([], 'USB Capture')`);
  await f.run('refreshAudioDevices()');
  const input=f.element('#f-audio.input_device');
  assert.deepEqual(Array.from(input.options,o=>o.value),['default','USB Capture']);
  assert.equal(input.value,'USB Capture');
  assert.equal(f.requests[0][0],'/api/audio-devices');
  assert.match(f.element('#audio-state').textContent,/restart required/);
  f.run(`populateAudioDevices([{index:3,name:'USB Capture',selector:'USB Capture',channels:2}],3)`);
  assert.equal(input.value,'3');
  assert.equal(input.options.find(o=>o.value==='3').text,'USB Capture · index 3 (configured)');
});

test('audio apply sends only its field and shows the actual device until restart', async () => {
  const f=fixture();
  f.run(`schema=[{path:'audio.input_device',kind:'text',source:'deployment'},
    {path:'control.other',kind:'number'}];revision='abc';savedAudio='default';
    populateAudioDevices([], 'USB Capture');
    window.runtimeStatus={audio_worker_healthy:true,audio_input_selector:'default',
     audio_device_name:'Built-in Mic',audio_rms:0.1,launch:{restart_capability:'service'}}`);
  await f.run("applyConfig({preventDefault(){},submitter:{id:'apply-audio'}})");
  const [url,options]=f.requests[0];
  assert.equal(url,'/api/config/apply');
  assert.deepEqual(JSON.parse(options.body),{
    expected_revision:'abc',changes:{'audio.input_device':'USB Capture'},
  });
  assert.equal(f.element('#active-audio-device').textContent,'Built-in Mic');
  assert.equal(f.element('#audio-restart').hidden,false);
  assert.match(f.element('#audio-state').textContent,/Saved · restart required/);
  f.run(`renderAudioStatus({audio_worker_healthy:true,audio_input_selector:'USB Capture',
    audio_device_name:'USB Capture',launch:{restart_capability:'service'}})`);
  assert.equal(f.element('#active-audio-device').textContent,'USB Capture');
  assert.equal(f.element('#audio-restart').hidden,true);
});

test('audio is collapsed by default and closing it stops monitoring', () => {
  const html=fs.readFileSync(path.join(__dirname,'../oculizer/web/index.html'),'utf8');
  assert.match(html,/<details id="audio-section" class="config-section">\s*<summary>Audio<\/summary>/);
  assert.match(html,/<details id="audio-section"[^>]*>[\s\S]*?id="audio-monitor"[\s\S]*?<\/details>/);
  const f=fixture();
  f.run('setStatusCadence();statusBusy=true');
  f.element('#audio-section').open=true;
  f.run('onAudioSectionToggle();toggleMonitor()');
  assert.equal(f.element('#audio-monitor').attrs['aria-pressed'],'true');
  f.element('#audio-section').open=false;
  f.run('onAudioSectionToggle()');
  assert.equal(f.element('#audio-monitor').attrs['aria-pressed'],'false');
  assert.equal(f.element('#audio-db').textContent,'Off');
  assert.deepEqual(f.intervals,[1000,500,1000]);
  f.element('#audio-section').open=true;
  f.run('onAudioSectionToggle()');
  assert.deepEqual(f.intervals,[1000,500,1000]);
});

test('graph and Monitor share a bounded dBFS display scale', () => {
  const f=fixture();
  const fraction=rms=>f.run(`audioLevelFraction(rmsToDbfs(${rms}))`);
  assert.equal(fraction(0),0);
  assert.equal(fraction(0.0001),0);
  assert.equal(fraction(0.001),0);
  assert.ok(Math.abs(fraction(0.01)-1/3)<1e-10);
  assert.ok(Math.abs(fraction(0.14465)-0.7198)<0.001);
  assert.equal(fraction(1),1);
  assert.equal(fraction(2),1);
  for(const rms of ['null','NaN','Infinity','-1'])assert.equal(f.run(`rmsToDbfs(${rms})`),null);

  f.run('monitor=true;renderMeter(0.14465)');
  assert.equal(f.element('#audio-db').textContent,'-16.8 dBFS');
  assert.equal(f.element('#audio-meter').children.filter(s=>s.classList.lit).length,
    Math.floor(fraction(0.14465)*30));
});

test('graph renders a labeled dBFS axis while Monitor is off and keeps scene colors', () => {
  const f=fixture(),lines=[],labels=[];
  const ctx={
    scale(){},clearRect(){},beginPath(){},moveTo(){},
    lineTo(x,y){lines.push({x,y,color:this.strokeStyle})},stroke(){},
    fillText(text,x,y){labels.push({text,x,y})},measureText(text){return {width:text.length*6}},
  };
  Object.assign(f.element('#graph'),{clientWidth:400,getContext:()=>ctx});
  f.run(`const now=Date.now();samples=[
    {t:now-5000,v:0,scene:'silent',route:'priority_silence'},
    {t:now-4000,v:0.14465,scene:'announcement',route:'priority_speech',changed:true},
    {t:now-3000,v:1,scene:'party',route:'normal',changed:true}
  ];draw()`);
  assert.deepEqual(labels.slice(0,5).map(p=>p.text),['0 dBFS','-15','-30','-45','-60']);
  assert.ok(Math.abs(lines[5].y-(171-f.run('audioLevelFraction(rmsToDbfs(0.14465))')*162))<1e-10);
  assert.equal(lines[5].color,'#ffb84d');
  assert.equal(lines[6].y,9);
  assert.equal(lines[6].color,'#49b6ff');
  assert.equal(labels[5].text,'announcement');
  assert.equal(f.run('monitor'),false);
});
