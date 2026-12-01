const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const elements=new Map();
function element(id){
  if(!elements.has(id))elements.set(id,{hidden:false,value:undefined,textContent:'',disabled:false,
    classes:new Set(),classList:{toggle(name,on){const e=elements.get(id);on?e.classes.add(name):e.classes.delete(name);}},
    removeAttribute(name){if(name==='value')this.value=undefined;}});
  return elements.get(id);
}
const source=fs.readFileSync('app.js','utf8');
const context=vm.createContext({$:element,statusData:{schedule_enabled:true},date:v=>v,Date});
vm.runInContext(source.slice(source.indexOf('function duration('),source.indexOf('let refreshing=')),context);
const latest={label:'Retention cleanup',code:0,finished:'2026-11-24T09:00:00Z',started:'2026-11-24T08:59:00Z',log:'test.log'};
context.renderProgress({label:'Backup ssh',started:latest.started,log:'active.log',progress:{percent:null,elapsed_seconds:4}},latest,null);
assert.equal(element('operation-progress').value,undefined);
context.renderProgress(null,latest,null);
assert.equal(element('progress-panel').hidden,false);
assert.equal(element('operation-progress').value,100);
assert.equal(element('progress-percent').textContent,'Complete');
assert.equal(element('progress-eta').textContent,'Finished');
assert.ok(element('progress-panel').classes.has('finished'));
context.renderProgress(null,{...latest,code:1},'Storage unavailable');
assert.equal(element('operation-progress').value,0);
assert.equal(element('progress-percent').textContent,'Failed');
assert.ok(!element('progress-panel').classes.has('finished'));
context.renderProgress({label:'Check snapshots',started:latest.started,log:'active.log',progress:{percent:null,elapsed_seconds:30,historical_remaining_seconds:570,previous_duration_seconds:600}},latest,null);
assert.equal(element('operation-progress').value,undefined);
assert.equal(element('progress-percent').textContent,'Checking');
assert.match(element('progress-eta-label').textContent,/previous run/);
assert.equal(element('progress-eta').textContent,'About 9m 30s');
context.renderProgress(null,null,null);
assert.equal(element('progress-panel').hidden,true);
console.log('Progress UI tests passed: active, completed, failed, historical estimate, empty state.');
