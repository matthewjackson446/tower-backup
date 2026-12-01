let statusData, selectedLog, pendingLabel;
const $ = id => document.getElementById(id);
const date = value => value ? new Date(value).toLocaleString('en-GB', {timeZone:statusData?.config?.timezone||'UTC', day:'numeric', month:'short', hour:'2-digit', minute:'2-digit'}) : 'Never';
function node(tag, text, className) { const el=document.createElement(tag); if(text!==undefined)el.textContent=text; if(className)el.className=className; return el; }
async function request(path, data) {
  const response=await fetch(path, data===undefined ? {signal:AbortSignal.timeout(15000)} : {method:'POST',signal:AbortSignal.timeout(15000),headers:{'Content-Type':'application/json','X-CSRF-Token':statusData.csrf},body:JSON.stringify(data)});
  const result=await response.json(); if(!response.ok)throw new Error(result.error||'Request failed'); return result;
}
function showError(error){$('notice').className='notice bad';$('notice').textContent=error.message;}
async function run(action,job,extra={}) {
  try {await request('/api/run',{action,job,...extra});pendingLabel=true;await refresh();}catch(error){showError(error);}
}
function button(label,action,disabled=false){const b=node('button',label);b.type='button';b.addEventListener('click',action);b.disabled=disabled;return b;}
async function showLog(name,label='Operation log') {
  selectedLog=name;$('log-panel').hidden=false;$('log-title').textContent=label;
  try{$('log').textContent=(await request('/api/log?name='+encodeURIComponent(name))).text;}catch(error){$('log').textContent=error.message;}
}
function openRestore(job){$('restore-job').value=job;$('restore-revision').value=statusData.jobs[job].revision||'';$('restore-path').value='';$('restore-error').textContent='';$('restore-dialog').showModal();}
function duration(seconds) {
  if(seconds===null||seconds===undefined)return 'Calculating…';
  const value=Math.max(0,Math.floor(seconds)),hours=Math.floor(value/3600),minutes=Math.floor(value%3600/60);
  if(hours)return hours+'h '+minutes+'m';
  if(minutes)return minutes+'m '+(value%60)+'s';
  return value+'s';
}
function renderProgress(active, latest, lastError) {
  const panel=$('progress-panel'),bar=$('operation-progress');
  panel.hidden=!active&&!latest;
  if(panel.hidden)return;
  panel.classList.toggle('finished',!active&&!lastError);
  panel.classList.toggle('failed',!active&&!!lastError);
  $('live-log').disabled=!(active?.log||latest?.log);
  $('live-log').textContent=active?'View live log':'View final log';
  $('progress-eta-label').textContent='Estimated remaining';
  if(!active){
    const failed=!!lastError||latest?.code!==0;
    $('progress-title').textContent=failed?'Operation failed':'Completed';
    $('progress-phase').textContent=failed?lastError:(latest.label+' finished at '+date(latest.finished)+'. No operation is running.');
    // A determinate value stops the indeterminate animation in both success and failure states.
    bar.value=failed?0:100;
    $('progress-percent').textContent=failed?'Failed':'Complete';
    $('progress-eta').textContent=failed?'Stopped':'Finished';
    $('progress-rate').textContent='—';
    $('progress-elapsed').textContent=latest.started?duration((new Date(latest.finished)-new Date(latest.started))/1000):'—';
    $('progress-note').textContent=failed?'Open the final log for details.':statusData?.schedule_enabled?'The next backup will run on schedule.':'The nightly schedule is paused.';
    return;
  }
  const p=active.progress||{},percent=typeof p.percent==='number'?p.percent:null;
  const check=active.label==='Check snapshots',prune=active.label==='Retention cleanup',batch=active.action==='nightly';
  $('progress-title').textContent=check&&batch?'Backups complete · Checking snapshots':prune&&batch?'Backups checked · Cleaning old snapshots':active.label;
  $('progress-phase').textContent=check&&batch?'Stage 2 of 3 · Verifying the stored backups':prune&&batch?'Stage 3 of 3 · Applying your retention policy':p.phase||'Preparing';
  if(percent===null)bar.removeAttribute('value');else bar.value=percent;
  $('progress-percent').textContent=percent===null?(check?'Checking':prune?'Cleaning':'In progress'):percent.toFixed(1)+'%';
  let estimate='Not provided';
  if(percent===100)estimate='Finalising…';
  else if(p.remaining_seconds!=null)estimate='About '+duration(p.remaining_seconds);
  else if(p.historical_remaining_seconds!=null){
    $('progress-eta-label').textContent='Approx. remaining · previous run';
    estimate=p.historical_remaining_seconds>0?'About '+duration(p.historical_remaining_seconds):'Longer than previous run';
  }else if(p.stale)estimate='Waiting for update';
  $('progress-eta').textContent=estimate;
  $('progress-rate').textContent=p.rate||'—';
  $('progress-elapsed').textContent=duration(p.elapsed_seconds??Math.floor((Date.now()-new Date(active.started))/1000));
  $('progress-note').textContent=p.historical_remaining_seconds!=null?'Timing is based on the previous successful '+(check?'check':prune?'cleanup':'operation')+' ('+duration(p.previous_duration_seconds)+'), not measured completion. It can vary.':percent===null?(check||prune?(batch?'Backup uploads are finished. This follow-up operation is still running; Duplicacy does not report a percentage.':'This operation is still running. Duplicacy does not report a percentage for it.'):'Preparing or scanning files. Backups with no changed data may finish without upload progress.'):'Estimate for this folder only. Processing rate includes reused data, so it can exceed upload speed.';
}
let refreshing=false;
async function refresh(){
  if(refreshing)return;
  refreshing=true;
  try{
    statusData=await request('/api/status');const s=statusData, busy=!!s.active;
    renderProgress(s.active,s.history[0],s.last_error);
    renderConnections();
    $('setup-panel').hidden=s.setup_complete;
    $('setup-add-job').disabled=busy||!(s.connections||[]).some(c=>c.status==='ready');
    $('recovery-directory').textContent=s.recovery_directory||'/restores';
    const enabledJobs=s.config.jobs.filter(j=>j.enabled!==false);
    const protectedCount=enabledJobs.filter(j=>!s.jobs[j.id]?.overdue).length;
    $('schedule-description').textContent=s.config.timezone+' · daily at '+s.config.time;
    $('stop-operation').hidden=!busy; $('stop-operation').disabled=s.stop_requested; $('stop-operation').textContent=s.stop_requested?'Stopping after this step…':'Stop after this step';
    $('add-job').disabled=busy||!(s.connections||[]).some(c=>c.status==='ready'); $('save-settings').disabled=busy;
    const retention=s.config.retention.map(r=>r.split(':')[1]);
    $('retention-description').textContent=s.config.cleanup_enabled===false?'Automatic cleanup is paused.':`Every copy for ${retention[2]} days, daily copies until ${retention[1]} days, weekly copies until ${retention[0]} days.`;
    $('protected').textContent=protectedCount+' / '+enabledJobs.length;
    $('next').textContent=s.next_run?date(s.next_run):'Paused';
    $('verified').textContent=s.restore_verified?'Sample verified':'Not yet verified';
    $('verify-date').textContent=s.restore_verified?'Every enabled destination has a verified sample restore':'Run a backup, then test a sample restore for each destination';
    const notice=$('notice');
    if(busy){notice.className='notice';notice.textContent=s.active.label==='Check snapshots'&&s.active.action==='nightly'?'All enabled backups are complete. Checking the stored snapshots now.':s.active.label==='Retention cleanup'&&s.active.action==='nightly'?'Backups and snapshot checks are complete. Retention cleanup is still running.':s.active.label+' — in progress.';if(s.active.log&&pendingLabel){showLog(s.active.log,s.active.label);pendingLabel=false;}}
    else if(s.last_error){notice.className='notice bad';notice.textContent=s.last_error;}
    else if(protectedCount<enabledJobs.length){notice.className='notice warn';notice.textContent='Backups need attention: '+(enabledJobs.length-protectedCount)+' folders have no successful backup within 36 hours.';}
    else if(!s.config.jobs.length){notice.className='notice';notice.textContent='Welcome to Tower Backup. Connect storage, then add your first backup folder.';}
    else if(!enabledJobs.length){notice.className='notice warn';notice.textContent='All jobs are paused. Enable a job to resume scheduled backups.';}
    else {notice.className='notice good';notice.textContent=s.schedule_enabled?'All folders have recent backups. Your nightly schedule is enabled.':'All folders have recent backups. The nightly schedule is paused.';}
    if(s.config.demo){notice.className='notice';notice.textContent='LOCAL PREVIEW · Example data only. This dashboard is not connected to your server.';}
    $('jobs').replaceChildren();
    for(const job of s.config.jobs){const info=s.jobs[job.id];const tr=node('tr');let td=node('td');td.append(node('strong',job.name||(job.id==='ssh'?'SSH':job.id.charAt(0).toUpperCase()+job.id.slice(1))),node('small',job.source),node('small',(s.connections||[]).find(c=>c.id===(job.storage||'onedrive'))?.name||'OneDrive'));tr.append(td);td=node('td');const state=info.status==='running'?'running':job.enabled===false?'paused':info.status==='failed'?'failed':info.overdue?'overdue':info.status;td.append(node('span',state.charAt(0).toUpperCase()+state.slice(1),'badge '+state));if(info.status==='success'&&info.new_files===0)td.append(node('small','No changed files'));tr.append(td,node('td',date(info.last_success)),node('td',info.revision?'#'+info.revision:'—'));td=node('td');const actions=node('div',undefined,'row-actions');actions.append(button('Back up',()=>run('backup',job.id),busy),button('Snapshots',()=>run('snapshots',job.id),busy),button('Restore',()=>openRestore(job.id),busy||!info.revision),button('Edit',()=>openJob(job.id),busy),button('Test restore',()=>run('verify',job.id),busy||!info.revision));td.append(actions);tr.append(td);$('jobs').append(tr);}
    const oldJob=$('restore-job').value;$('restore-job').replaceChildren(...s.config.jobs.map(j=>{const o=node('option',j.id);o.value=j.id;return o;}));if(oldJob)$('restore-job').value=oldJob;
    $('schedule').textContent=s.schedule_enabled?'Pause nightly schedule':'Enable nightly schedule';$('schedule').disabled=!s.schedule_enabled&&(!s.can_enable_schedule||!enabledJobs.length);
    for(const id of ['run-all','check','verify'])$(id).disabled=busy;
    $('verify').disabled=busy||!Object.values(s.jobs).some(j=>j.revision);
    $('run-all').disabled=busy||!enabledJobs.length;
    $('history').replaceChildren();$('activity-count').textContent=s.history.length+' operations';
    for(const item of s.history.slice(0,12)){const row=node('div',undefined,'event'),text=node('div');text.append(node('strong',item.label+' · '+(item.code===0?'Completed':'Failed')),node('small',date(item.finished)));row.append(text,button('View log',()=>showLog(item.log,item.label)));$('history').append(row);}
    if(!s.history.length)$('history').append(node('p','No operations have run yet.','muted'));
    if(selectedLog)await showLog(selectedLog,$('log-title').textContent);
    $('updated').textContent='Updated '+new Date().toLocaleTimeString('en-GB');
  }catch(error){$('progress-panel').hidden=true;showError(new Error('Cannot reach the backup service. Live progress is unavailable. '+error.message));}finally{refreshing=false;}
}
$('live-log').onclick=async()=>{const item=statusData.active||statusData.history[0];if(item?.log){await showLog(item.log,item.label);$('log-panel').scrollIntoView({behavior:'smooth',block:'start'});}};
$('run-all').onclick=()=>run('nightly');$('check').onclick=()=>run('check');$('verify').onclick=()=>run('verify');
$('schedule').onclick=async()=>{try{await request('/api/schedule',{enabled:!statusData.schedule_enabled});await refresh();}catch(error){showError(error);}};
$('close-log').onclick=()=>{selectedLog=null;$('log-panel').hidden=true;};
$('cancel-restore').onclick=()=>$('restore-dialog').close();
$('list-files').onclick=()=>{const revision=Number($('restore-revision').value);if(revision<1){$('restore-error').textContent='Enter a positive revision number.';return;}$('restore-dialog').close();run('snapshots',$('restore-job').value,{revision});};
$('restore-form').onsubmit=event=>{event.preventDefault();const job=$('restore-job').value,revision=Number($('restore-revision').value),path=$('restore-path').value.trim();$('restore-dialog').close();run('restore',job,{revision,path});};


let settingsDraft, settingsVersion, jobDraft, jobVersion, editingJob, browserPath;
function setView(view){
  if(!statusData)return;
  if(view==='settings'&&!$('settings-view').hidden)return;
  const settings=view==='settings';
  for(const key of ['overview','settings','storage'])$(key+'-view').hidden=key!==view;
  for(const key of ['overview','settings','storage']){$('nav-'+key).classList.toggle('selected',key===view);$('nav-'+key).setAttribute('aria-pressed',String(key===view));}
  if(settings){
    settingsDraft=structuredClone(statusData.config);settingsVersion=statusData.config_version;
    $('setting-time').value=settingsDraft.time;$('setting-zone').value=settingsDraft.timezone;
    $('setting-threads').value=settingsDraft.threads||4;$('setting-cleanup').checked=settingsDraft.cleanup_enabled!==false;
    const days=settingsDraft.retention.map(r=>r.split(':')[1]);
    $('setting-max-days').value=days[0];$('setting-daily-days').value=days[1];$('setting-all-days').value=days[2];
    $('settings-message').textContent='Changes take effect on future runs. No backup starts when you save.';
    $('source-roots').replaceChildren(...(statusData.source_roots||[]).map(p=>node('code',p)));
  }
}
$('nav-storage').onclick=()=>setView('storage');
$('nav-overview').onclick=()=>setView('overview');$('nav-settings').onclick=()=>setView('settings');
$('settings-form').onsubmit=async event=>{
  event.preventDefault();const button=$('save-settings');button.disabled=true;
  try{
    const config=structuredClone(settingsDraft);
    Object.assign(config,{time:$('setting-time').value,timezone:$('setting-zone').value.trim(),threads:Number($('setting-threads').value),cleanup_enabled:$('setting-cleanup').checked,
      retention:['0:'+$('setting-max-days').value,'7:'+$('setting-daily-days').value,'1:'+$('setting-all-days').value]});
    await request('/api/config',{config,version:settingsVersion});
    // Fetch the saved version directly; a polling request may already be in flight.
    statusData=await request('/api/status');settingsDraft=structuredClone(statusData.config);settingsVersion=statusData.config_version;
    $('settings-message').textContent='Saved. Your new settings will be used for future runs.';
  }catch(error){$('settings-message').textContent=error.message;}finally{button.disabled=!!statusData?.active;}
};
async function browseFolders(path){
  try{const data=await request('/api/folders'+(path?'?path='+encodeURIComponent(path):''));browserPath=data.path;
    $('folder-location').textContent=data.path||'Available read-only sources';$('folder-use').disabled=!data.path;
    $('folder-list').replaceChildren(...data.folders.map(p=>button(p.replaceAll('\\','/').split('/').pop(),()=>browseFolders(p))));
    if(!data.folders.length)$('folder-list').append(node('p','No subfolders. You can use the current folder.','muted'));
    if(data.limited)$('folder-list').append(node('p','Showing the first 500 folders.','muted'));
  }catch(error){$('job-error').textContent=error.message;}
}
function openJob(id){
  jobDraft=structuredClone(statusData.config);jobVersion=statusData.config_version;editingJob=id;
  const job=id?jobDraft.jobs.find(j=>j.id===id):{name:'',source:'',enabled:true,excludes:[]};
  $('job-storage').replaceChildren(...(statusData.connections||[]).filter(c=>c.status==='ready'||c.id===job.storage).map(c=>{const o=node('option',c.name);o.value=c.id;return o;}));
  $('job-storage').value=job.storage||$('job-storage').options[0]?.value||'';$('job-storage').disabled=!!id;
  $('job-dialog-title').textContent=id?'Edit backup job':'Add backup job';$('job-name').value=job.name||job.id||'';
  $('job-source').value=job.source;$('job-enabled').checked=job.enabled!==false;$('job-excludes').value=(job.excludes||[]).join('\n');
  $('job-error').textContent='';$('folder-browser').hidden=!!id;$('source-immutable').hidden=!id;
  $('job-dialog').showModal();if(!id)browseFolders();
}
$('setup-connect').onclick=()=>{setView('storage');openConnection();};
$('setup-add-job').onclick=()=>openJob();
$('add-job').onclick=()=>openJob();$('cancel-job').onclick=()=>$('job-dialog').close();
$('folder-roots').onclick=()=>browseFolders();$('folder-use').onclick=()=>{$('job-source').value=browserPath||'';};
$('job-form').onsubmit=async event=>{
  event.preventDefault();$('save-job').disabled=true;
  try{
    const job=editingJob?jobDraft.jobs.find(j=>j.id===editingJob):{id:'personal-'+Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')};
    Object.assign(job,{storage:$('job-storage').value,name:$('job-name').value.trim(),source:$('job-source').value,enabled:$('job-enabled').checked,excludes:$('job-excludes').value.split('\n').map(s=>s.trim()).filter(Boolean)});
    if(!editingJob)jobDraft.jobs.push(job);
    await request('/api/config',{config:jobDraft,version:jobVersion});$('job-dialog').close();await refresh();
  }catch(error){$('job-error').textContent=error.message;if(!editingJob)jobDraft.jobs=jobDraft.jobs.filter(j=>statusData.config.jobs.some(old=>old.id===j.id));}
  finally{$('save-job').disabled=false;}
};
$('stop-operation').onclick=async()=>{try{await request('/api/stop',{});await refresh();}catch(error){showError(error);}};
$('export-config').onclick=()=>{
  const blob=new Blob([JSON.stringify(statusData.config,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=url;link.download='tower-backup-config.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
};


let editingConnection;
function renderConnections(){
  const s=statusData;const busy=!!s.active;$('add-connection').disabled=busy;
  $('connections-list').replaceChildren();
  for(const connection of s.connections||[]){
    const card=node('section',undefined,'panel settings-card'),head=node('div',undefined,'connection-heading');
    head.append(node('h2',connection.name),node('span',connection.status==='ready'?'Connected':connection.status==='testing'?'Testing':'Needs attention','badge '+(connection.status==='ready'?'success':'overdue')));
    card.append(head,node('p',s.providers[connection.provider]?.name||connection.provider,'muted'));
    if(connection.url)card.append(node('code',connection.url,'connection-url'));
    card.append(node('p',connection.tested_at?'Last connection test: '+date(connection.tested_at):'Using your existing connection. Test access at any time.','muted'));
    const verified=connection.restore_verified_at||(connection.legacy&&s.restore_verified);
    card.append(node('p',verified?'Sample restore verified · eligible for retention cleanup':'Cleanup held until a sample restore passes on this destination.','muted'));
    if(connection.error)card.append(node('p',connection.error,'connection-error'));
    const actions=node('div',undefined,'button-row');actions.append(button(connection.mode==='initialize'&&!connection.initialized?'Retry setup':'Test connection',()=>testConnection(connection.id),busy),button('Update credentials',()=>openConnection(connection.id),busy));card.append(actions);$('connections-list').append(card);
  }
}
function connectionFields(){
  const provider=statusData.providers[$('connection-provider').value];if(!provider)return;
  $('token-fields').hidden=!provider.token;$('key-fields').hidden=!!provider.token;
  $('provider-auth').href=provider.auth||'#';$('connection-example').textContent='Example: '+provider.example;
  $('connection-url').placeholder=provider.example;$('initialize-label').hidden=$('connection-mode').value!=='initialize';
}
function openConnection(id){
  editingConnection=id;$('connection-form').reset();$('connection-error').textContent='';
  $('connection-provider').replaceChildren(...Object.entries(statusData.providers).map(([key,p])=>{const o=node('option',p.name);o.value=key;return o;}));
  const connection=(statusData.connections||[]).find(c=>c.id===id);
  if(connection)$('connection-provider').value=connection.provider;
  $('connection-location').hidden=!!id;$('connection-title').textContent=id?'Update access credentials':'Add connection';
  $('connection-password').disabled=!!id;
  $('connection-password-label').hidden=!!id;
  $('connection-help').textContent=id?'Leave fields blank to keep working credentials. Updated credentials are activated only after a successful connection test. To rotate the storage encryption password, use a separate migration.':'Enter the existing storage encryption password, or choose a strong password for new storage and save a recovery copy. Credentials stay on your server and are excluded from dashboard responses and configuration exports.';
  connectionFields();$('connection-dialog').showModal();
}
async function testConnection(id){try{await request('/api/connection',{action:'test',id});await refresh();}catch(error){showError(error);}}
$('add-connection').onclick=()=>openConnection();$('cancel-connection').onclick=()=>$('connection-dialog').close();
$('connection-dialog').addEventListener('close',()=>{$('connection-form').reset();});
$('connection-provider').onchange=connectionFields;$('connection-mode').onchange=connectionFields;
$('connection-form').onsubmit=async event=>{
  event.preventDefault();$('save-connection').disabled=true;
  try{
    const provider=$('connection-provider').value,fields=statusData.providers[provider].fields||[];
    const payload={action:editingConnection?'update':'add',id:editingConnection,provider,name:$('connection-name').value.trim(),url:$('connection-url').value.trim(),mode:$('connection-mode').value,confirm_initialize:$('confirm-initialize').checked};
    if(!editingConnection)payload.password=$('connection-password').value;
    const file=$('connection-token').files[0];if(file){if(file.size>65536)throw new Error('Token files must be smaller than 64 KB.');payload.token=await file.text();}
    if(fields.length){payload[fields[0]]=$('connection-key-id').value;payload[fields[1]]=$('connection-secret').value;}
    await request('/api/connection',payload);$('connection-dialog').close();await refresh();
  }catch(error){$('connection-error').textContent=error.message;}finally{$('save-connection').disabled=false;}
};
refresh();setInterval(refresh,4000);
