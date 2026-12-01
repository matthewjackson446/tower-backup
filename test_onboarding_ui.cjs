const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
class Element {
  constructor(){this.value='';this.children=[];this.hidden=false;this.disabled=false;this.textContent='';this.classList={toggle(){}};this.files=[];}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;}
  get options(){return this.children;}
  addEventListener(){} setAttribute(){} removeAttribute(){} showModal(){this.open=true;} close(){this.open=false;}
}
const elements=new Map();
const element=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
let status={config:{jobs:[],time:'02:00',timezone:'UTC',retention:['0:365','7:30','1:7'],cleanup_enabled:false},jobs:{},
  connections:[],providers:{one:{name:'OneDrive',token:'ONE_TOKEN',auth:'https://duplicacy.com/one_start',example:'one://backup'}},
  source_roots:['/sources'],history:[],schedule_enabled:false,can_enable_schedule:false,restore_verified:false,setup_complete:false};
const context=vm.createContext({document:{getElementById:element,createElement:()=>new Element()},Date,structuredClone,Uint8Array,
  AbortSignal,fetch:async()=>({ok:true,json:async()=>structuredClone(status)}),setInterval(){},setTimeout(){},console});
let source=fs.readFileSync('app.js','utf8').replace('refresh();setInterval(refresh,4000);','');
vm.runInContext(source,context);
(async()=>{
  await context.refresh();
  assert.equal(element('setup-panel').hidden,false);
  assert.match(element('notice').textContent,/Welcome to Tower Backup/);
  assert.equal(element('add-job').disabled,true);
  assert.equal(element('schedule').disabled,true);
  assert.equal(element('verify').disabled,true);
  status.connections=[{id:'dest123',name:'My storage',status:'ready',provider:'one'}];
  await context.refresh();
  assert.equal(element('add-job').disabled,false);
  context.openJob();
  assert.equal(element('job-storage').value,'dest123');
  assert.equal(element('job-storage').disabled,false);
  console.log('Onboarding UI checks passed: empty install, disabled unsafe actions, destination selection.');
})().catch(error=>{console.error(error);process.exitCode=1;});
