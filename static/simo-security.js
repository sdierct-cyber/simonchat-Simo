/* Local-only advisory checks: never fetch, navigate to, or store submitted content. */
'use strict';
function inspectLink(raw) {
  if (typeof raw !== 'string' || raw.length > 2048 || /[\s\\\u0000-\u001f\u007f]/u.test(raw) || !/^https?:\/\//i.test(raw)) return ['Invalid or unsupported link. Enter a complete HTTP or HTTPS URL.'];
  let u;
  try { u = new URL(raw); } catch { return ['Invalid link.']; }
  const flags = [];
  if (u.protocol !== 'https:') flags.push('Unencrypted HTTP connection.');
  if (u.username || u.password) flags.push('Link contains embedded credentials or a misleading address.');
  if (/xn--/i.test(u.hostname)) flags.push('Internationalized domain: verify the spelling independently.');
  if (/^\d+\.\d+\.\d+\.\d+$|^\[/u.test(u.hostname)) flags.push('Numeric network address: verify the destination.');
  if (u.port) flags.push('Nonstandard network port.');
  if (u.hostname.split('.').length > 4) flags.push('Many domain levels: verify the actual domain.');
  return flags.length ? flags : ['No listed warning signs found. This does not establish that the link is safe.'];
}
function inspectMessage(raw) {
  if (typeof raw !== 'string' || !raw.trim() || raw.length > 5000) return ['Enter a message of 1–5,000 characters.'];
  const rules = [[/gift cards?|wire transfer|crypto(?:currency)?|bitcoin/i,'Unusual payment method mentioned.'],[/urgent|immediately|act now|within 24 hours|final warning/i,'Urgency or pressure language.'],[/password|verification code|one.time code|social security/i,'Sensitive information mentioned.'],[/account.{0,25}(suspend|lock|close)|verify your account/i,'Account-threat or verification language.']];
  const flags = rules.filter(([re]) => re.test(raw)).map(([,label]) => label);
  return flags.length ? flags : ['No listed warning signs found. This does not establish that the message is safe.'];
}
function paintStatus(element, state, message) {
  element.dataset.state = state;
  element.textContent = message;
}
function paintLocal(id, flags) {
  const output = document.getElementById(id+'-result');
  const clean = flags[0].startsWith('No listed warning signs found.');
  const invalid = /^(Invalid|Enter a message)/.test(flags[0]);
  const threat = id === 'link' && document.getElementById('security-summary').dataset.state === 'danger';
  if (threat) { paintStatus(output, 'danger', 'REPUTATION WARNING TAKES PRIORITY — See threat result below.\n' + flags.join('\n')); return; }
  paintStatus(output, clean ? 'idle' : 'caution',
    (invalid ? 'CHECK INCOMPLETE' : clean ? (threat ? 'CAUTION — Reputation warning takes priority' : 'LOCAL CHECK COMPLETE') : 'CAUTION — WARNING SIGNS DETECTED') + '\n' + flags.join('\n'));
}

let savedActivity = null;
let activityQueue = Promise.resolve();
function paintActivity() {
  const period = document.getElementById('activity-period').value;
  for (const key of ['links','threats','scams','qr','cached']) {
    document.getElementById('activity-' + key).textContent = savedActivity ? String(savedActivity[period][key]) : '—';
  }
}
function activityRequest(kind, priorFailure = false) {
  activityQueue = activityQueue.then(async () => {
    const status = document.getElementById('activity-status');
    try {
      const headers = {'X-Simo-Security-CSRF':document.getElementById('reputation-mode').dataset.token};
      const options = {credentials:'same-origin',cache:'no-store',headers};
      if (kind) { options.method='POST'; headers['Content-Type']='application/json'; options.body=JSON.stringify({kind}); }
      const response = await fetch('/api/simo-security-preview/activity',options);
      const data = await response.json();
      if (!response.ok || !data.activity) throw Error('activity');
      for (const period of ['today','month','all']) for (const key of ['links','threats','scams','qr','cached']) {
        if (!Number.isSafeInteger(data.activity[period]?.[key]) || data.activity[period][key]<0) throw Error('activity');
      }
      savedActivity = data.activity;
      paintActivity();
      status.textContent = priorFailure ? 'Totals loaded; the last reputation result could not be saved.' : 'Saved activity loaded. Counts use UTC dates.';
    } catch {
      savedActivity = null; paintActivity();
      status.textContent = kind ? 'Activity save could not be confirmed. No automatic retry; refresh to check totals.' : 'Saved activity unavailable. Refresh to try again.';
    }
  });
}
function countActivity(key) { activityRequest(key); }
if (typeof document !== 'undefined') {
  document.getElementById('activity-period').addEventListener('change',paintActivity);
  activityRequest();
}

if (typeof module !== 'undefined') module.exports = {inspectLink, inspectMessage};
if (typeof document !== 'undefined') {
  for (const [id,check] of [['link',inspectLink],['message',inspectMessage]]) {
    const input = document.getElementById(id), output = document.getElementById(id+'-result');
    document.getElementById(id+'-check').addEventListener('click', () => { const flags = check(input.value); paintLocal(id, flags); if (id === 'message' && input.value.trim() && input.value.length <= 5000 && flags[0] !== 'No listed warning signs found. This does not establish that the message is safe.') countActivity('scams'); });
    document.getElementById(id+'-clear').addEventListener('click', () => { input.value=''; output.textContent=''; delete output.dataset.state; });
    if (id === 'message') input.addEventListener('input', () => { output.textContent=''; delete output.dataset.state; });
  }
}
if (typeof document !== 'undefined') {
  const mode = document.getElementById('reputation-mode');
  const button = document.getElementById('reputation-check');
  const result = document.getElementById('reputation-result');
  const link = document.getElementById('link');
  const consent = document.getElementById('reputation-consent');
  const summary = document.getElementById('security-summary');
  const health = document.getElementById('provider-health');
  const last = document.getElementById('provider-last');
  function recordHealth(message) {
    health.textContent = message;
    last.textContent = 'Last completed attempt in this page: ' + new Date().toLocaleTimeString();
  }
  let revision = 0;
  function show(state, message) {
    summary.dataset.state = state;
    summary.textContent = message;
  }
  function reset() {
    revision++;
    result.textContent = '';
    const local = document.getElementById('link-result');
    local.textContent = ''; delete local.dataset.state;
    show('idle', 'Not checked. No safety determination.');
    health.textContent = mode.dataset.mode === 'live' ? 'Live reputation configured — current link not checked.' : 'Demo mode — live reputation unavailable.';
  }
  button.addEventListener('click', async () => {
    const submitted = link.value;
    const attempt = ++revision;
    if (mode.dataset.mode === 'live' && !consent.checked) {
      show('caution', 'Consent required. No provider request made.');
      return;
    }
    button.disabled = true;
    result.textContent = '';
    show('checking', 'CHECKING — Website reputation…');
    health.textContent = 'Reputation check in progress…';
    try {
      const response = await fetch('/api/simo-security-preview/reputation', {method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Simo-Security-CSRF':mode.dataset.token},body:JSON.stringify({url:submitted,consent:consent.checked})});
      const data = await response.json();
      if (response.ok && mode.dataset.mode === 'live' && ['match','no_match'].includes(data.status)) activityRequest(undefined,data.activity_unavailable === true);
      if (attempt !== revision || link.value !== submitted) return;
      result.textContent = typeof data.message === 'string' ? data.message : 'Lookup unavailable; no safety determination.';
      if (response.ok && ['match','no_match'].includes(data.status) && mode.dataset.mode === 'live') recordHealth(data.cached === true ? 'Manual reputation: recent confirmed result reused — provider not contacted for this check.' : 'Manual reputation: live provider returned a result for this check.');
      else if (mode.dataset.mode === 'demo') recordHealth('Demo mode — no live protection verified.');
      else recordHealth('Manual reputation: check incomplete — live provider not verified.');
      if (response.ok && data.status === 'match') { show('danger', 'THREAT DETECTED — Known threat reported. Do not visit or enter personal information.'); paintLocal('link', inspectLink(submitted)); }
      else if (response.ok && data.status === 'no_match') {
        const clean = inspectLink(submitted)[0].startsWith('No listed warning signs found.');
        show(clean ? 'success' : 'caution', (clean ? 'CHECK COMPLETE — No listed reputation match.' : 'CAUTION — No listed reputation match, but local warning signs remain.') + ' This does not establish safety.');
      }
      else if (response.ok && data.status === 'demo_match') { show('danger', 'SIMULATION ONLY — Example threat warning.'); paintLocal('link', inspectLink(submitted)); }
      else if (response.ok && data.status === 'demo_no_match') show('caution', 'SIMULATION ONLY — Example no-match result.');
      else show('caution', 'Check incomplete. No safety determination.');
    } catch {
      if (attempt === revision) { show('caution', 'Lookup unavailable. No safety determination.'); recordHealth('Manual reputation: unavailable.'); }
    } finally { button.disabled = false; }
  });
  link.addEventListener('input', reset);
  document.getElementById('link-clear').addEventListener('click', reset);
  consent.addEventListener('change', reset);
  const qr = document.getElementById('qr-check'), out = document.getElementById('qr-result');
  const fileInput = document.getElementById('qr-file'), drop = document.getElementById('qr-drop');
  const preview = document.getElementById('qr-preview'), selection = document.getElementById('qr-selection');
  let selected = null, imageRevision = 0, previewUrl = null, scanning = false, decodedLink = null;
  const validImage = f => f && f.size > 0 && f.size <= 5*1024*1024 && ['image/png','image/jpeg','image/webp'].includes(f.type);
  const qrStatus = (state, message) => paintStatus(out,state,message);
  function discardImage() {
    imageRevision++;
    selected = null;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null; preview.removeAttribute('src'); preview.hidden = true;
    qr.disabled = true;
    if (decodedLink !== null && link.value === decodedLink) { link.value=''; reset(); }
    decodedLink = null;
    selection.textContent = 'No image selected.';
    out.textContent = ''; delete out.dataset.state;
  }
  async function selectImage(files, source) {
    discardImage();
    const version = imageRevision;
    if (source !== 'file') fileInput.value = '';
    if (files.length !== 1 || !validImage(files[0])) {
      fileInput.value = '';
      qrStatus('caution','IMAGE NOT ACCEPTED — Choose one PNG, JPEG or WebP image up to 5 MB.'); return;
    }
    const file = files[0]; let bitmap;
    qrStatus('checking','CHECKING IMAGE — Preparing local preview…');
    try {
      bitmap = await createImageBitmap(file);
      if (version !== imageRevision) return;
      if (!bitmap.width || !bitmap.height || bitmap.width*bitmap.height > 16000000) throw Error('size');
      previewUrl = URL.createObjectURL(file); preview.src = previewUrl; preview.hidden = false;
      selected = file; selection.textContent = 'Image ready ('+source+').';
      qrStatus('idle','READY TO SCAN — Select Read QR image.');
    } catch {
      if (version === imageRevision) { fileInput.value=''; qrStatus('caution','IMAGE UNAVAILABLE — Use a readable image up to 16 megapixels.'); }
    } finally { if (bitmap) bitmap.close(); if (version === imageRevision) qr.disabled = scanning || !selected; }
  }
  fileInput.addEventListener('change',()=>selectImage(Array.from(fileInput.files),'file'));
  drop.addEventListener('paste',event=>{
    const files=Array.from(event.clipboardData?.files || []);
    if (!files.length) { qrStatus('caution','No clipboard image found. Copy the image itself, not its address.'); return; }
    event.preventDefault(); selectImage(files,'clipboard');
  });
  drop.addEventListener('dragover',event=>{event.preventDefault();drop.classList.add('dragging');});
  drop.addEventListener('dragleave',()=>drop.classList.remove('dragging'));
  drop.addEventListener('drop',event=>{event.preventDefault();drop.classList.remove('dragging');selectImage(Array.from(event.dataTransfer?.files || []),'drop');});
  document.getElementById('qr-clear').addEventListener('click',()=>{fileInput.value='';discardImage();});
  document.getElementById('qr-paste').addEventListener('click',async()=>{
    const version=imageRevision;
    try {
      if (!navigator.clipboard?.read) throw Error('clipboard');
      const items=await navigator.clipboard.read();
      const files=[];
      for (const item of items) {
        const type=['image/png','image/jpeg','image/webp'].find(t=>item.types.includes(t));
        if (type) files.push(await item.getType(type));
      }
      if (version!==imageRevision) return;
      await selectImage(files,'clipboard');
    } catch { if(version===imageRevision) {drop.focus();qrStatus('caution','PASTE MANUALLY — Press Ctrl+V or Command+V in the paste area, or choose a file.');} }
  });
  window.addEventListener('pagehide',event=>{if (!event.persisted) discardImage();});
  qr.addEventListener('click', async()=>{
    const file=selected, version=imageRevision;
    if (scanning || !validImage(file)) return;
    const current = ()=>version===imageRevision && selected===file;
    const report = (state,message)=>{if(current()) qrStatus(state,message);};
    scanning=true; qr.disabled=true; let bitmap;
    report('checking','SCANNING — Reading QR image locally…');
    try {
      bitmap=await createImageBitmap(file);
      if(bitmap.width*bitmap.height>16000000) throw Error('size');
      let value;
      let nativeCodes;
      if (typeof window.BarcodeDetector === 'function') {
        try { nativeCodes = await new window.BarcodeDetector({formats:['qr_code']}).detect(bitmap); } catch { /* use bundled fallback */ }
      }
      if (nativeCodes && nativeCodes.length > 1) {report('caution','MULTIPLE CODES — Crop to one code and retry.');return;}
      if (nativeCodes && nativeCodes.length === 1) value = nativeCodes[0].rawValue;
      else {
        if (typeof window.jsQR !== 'function') {report('caution','DECODER UNAVAILABLE — Refresh the dashboard and check the vendor file.');return;}
        const canvas=document.createElement('canvas');
        canvas.width=bitmap.width; canvas.height=bitmap.height;
        try {
          const ctx=canvas.getContext('2d',{willReadFrequently:true});
          if (!ctx) throw Error('canvas');
          ctx.drawImage(bitmap,0,0);
          const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
          const code=window.jsQR(pixels.data,pixels.width,pixels.height,{inversionAttempts:'attemptBoth'});
          if (!code) {report('caution','NO QR CODE FOUND — Try a clear image cropped to one code.');return;}
          value=code.data;
        } finally {canvas.width=0;canvas.height=0;}
      }
      if (!current()) return;
      if(typeof value!=='string'||value.length>2048||!/^https?:\/\//i.test(value)||/[\s\\\u0000-\u001f\u007f]/u.test(value)) {report('caution','UNSUPPORTED QR — No supported web URL found.');return;}
      document.getElementById('link').value=value; decodedLink=value; reset();
      paintLocal('link',inspectLink(value));
      countActivity('qr');
      report('idle','QR DECODED — Review the link above. It has not been opened or sent to a provider. No safety determination.');
    } catch {report('caution','SCAN INCOMPLETE — Could not decode QR image in this browser.');}
    finally {if(bitmap) bitmap.close();scanning=false;qr.disabled=!selected;}
  });
}

if (typeof document !== 'undefined') {
  let controlBusy = false, alertBusy = false;
  const controlText = (id, value) => { document.getElementById('control-'+id).textContent = value; };
  const ownerState = (id,state) => { document.getElementById(id).dataset.state = state; };
  async function refreshControl() {
    if (controlBusy) return;
    controlBusy = true;
    try {
      const response = await fetch('/api/simo-security-preview/control',{credentials:'same-origin',cache:'no-store',headers:{'X-Simo-Security-CSRF':document.getElementById('reputation-mode').dataset.token}});
      const data = await response.json(), c = data.control;
      if (!response.ok || !c || !['daily','monthly','daily_limit','monthly_limit'].every(k=>Number.isSafeInteger(c[k]) && c[k]>=0) || !c.daily_limit || !c.monthly_limit) throw Error('monitor');
      controlText('day',c.daily+' / '+c.daily_limit);
      controlText('month',c.monthly+' / '+c.monthly_limit);
      controlText('day-left',Math.max(0,c.daily_limit-c.daily)+' daily remaining');
      controlText('month-left',Math.max(0,c.monthly_limit-c.monthly)+' monthly remaining');
      const usage = Math.max(c.daily/c.daily_limit,c.monthly/c.monthly_limit);
      ownerState('control-budget',usage>=1?'danger':usage>=0.8?'caution':'success');
      ownerState('control-health',data.mode!=='live'||(!c.success&&!c.failure)?'idle':c.failure&&(!c.success||c.failure>c.success)?'caution':'success');
      ownerState('control-status','success');
      controlText('budget',usage>=1?'Allowance reached — new provider attempts blocked.':usage>=0.8?'Warning — approaching an allowance limit.':'Usage below warning threshold (80%).');
      controlText('health',data.mode!=='live'?'Live provider not configured.':!c.success&&!c.failure?'No recorded provider outcome since RC7.':c.failure&&(!c.success||c.failure>c.success)?'Last recorded provider outcome: failure.':'Last recorded provider outcome: success.');
      controlText('success','Last successful lookup (UTC): '+(c.success||'Not recorded'));
      controlText('failure','Last failed lookup (UTC): '+(c.failure||'Not recorded'));
      controlText('status','Owner status loaded at '+new Date().toLocaleTimeString());
      for (const [kind,label] of [['vpn','VPN'],['identity','Identity monitoring']]) {
        const item = data.operations?.[kind] || {}, node = document.getElementById('operations-'+kind);
        const states = {not_connected:'No signed report connected',unavailable:'Evidence unavailable or invalid',stale:'Evidence stale',running:'Cycle in progress',preview:'Preview only',cycle_completed:'Worker cycle completed',degraded:'Degraded — review required',enrollment_queued:'Enrollment queued',revocation_queued:'Revocation queued',desired_state_changed:'Desired state changed'};
        const stamp = Number.isSafeInteger(item.attempted_at) && item.attempted_at>=0 && item.attempted_at<8640000000000 ? ' | Attempt: '+new Date(item.attempted_at*1000).toISOString() : '';
        node.dataset.state = ['degraded','stale','unavailable'].includes(item.state)?'caution':'idle';
        const counts = ['checked','exposed','unavailable','denied','revoked','removed','updated','deferred'].filter(k=>Number.isSafeInteger(item[k])&&item[k]>=0).map(k=>k+': '+item[k]);
        node.textContent = label+': '+(states[item.state]||'Evidence unavailable')+stamp+(counts.length?' | '+counts.join(', '):'')+' | Device protection not verified.';
      }
      const intel = data.intel || {};
      const intelRows=intel.lists||{}, workerRecent=intel.worker_health?.state==='recent';
      const listsCurrent=intel.database==='available' && ['MALWARE','SOCIAL_ENGINEERING','UNWANTED_SOFTWARE'].every(k=>intelRows[k]?.state==='not_due'&&intelRows[k]?.review_required===false);
      ownerState('intel-status',intel.configuration==='disabled'?'idle':intel.configuration==='configured'&&listsCurrent&&workerRecent&&Array.isArray(intel.warnings)&&!intel.warnings.length?'success':'caution');
      ownerState('intel-warnings',Array.isArray(intel.warnings)&&!intel.warnings.length?'idle':'caution');
      const intelText = (id, value) => { document.getElementById('intel-'+id).textContent = value; };
      const stamp = t => Number.isFinite(t) && Math.abs(t) < 8640000000000 ? new Date(t*1000).toISOString() : 'Not recorded';
      intelText('status', intel.configuration==='configured' ? (listsCurrent?'Threat lists current. ':'Threat list freshness not established. ')+(workerRecent?'Recent worker heartbeat recorded.':'Worker heartbeat not verified.') : ({disabled:'Automated updates disabled.',missing_key:'Provider credential missing.'})[intel.configuration] || 'Intelligence status unavailable.');
      intelText('budget', Number.isSafeInteger(intel.daily) ? `Update reservations (UTC): ${intel.daily} / ${intel.daily_limit} today; ${intel.monthly} / ${intel.monthly_limit} this month.` : 'Update allowance unavailable.');
      intelText('lists', Object.entries(intel.lists || {}).map(([kind, row]) => `${kind}: ${row.state}${row.review_required ? ' | Owner review required' : ''}\nLast update: ${stamp(row.last_update_utc_epoch)}\nNext eligible: ${stamp(row.next_eligible_utc_epoch)}`).join('\n\n') || 'No verified list data available.');
      intelText('warnings', Array.isArray(intel.warnings) ? intel.warnings.join('\n') : 'Warning status unavailable.');
      const a = data.alerts || {};
      ownerState('alert-state',a.state==='disabled'?'idle':'caution');
      document.getElementById('alert-state').textContent = ({disabled:'External email disabled (default).',incomplete:'Email configuration incomplete. No email will be sent.',configured:'Email configured — delivery not verified until SMTP accepts a message.',unavailable:'Email status unavailable.'})[a.state] || 'Email status unavailable.';
      document.getElementById('alert-test').disabled = a.state !== 'configured' || alertBusy;
      document.getElementById('alert-usage').textContent = Number.isSafeInteger(a.daily) ? 'Email attempts (UTC): '+a.daily+' / '+a.daily_limit+' today; '+a.monthly+' / '+a.monthly_limit+' this month.' : '';
      document.getElementById('alert-pending').textContent = Number.isSafeInteger(a.pending) ? 'Pending retained notice transitions: '+a.pending : '';
      document.getElementById('alert-history').textContent = Array.isArray(a.history) ? (a.history.map(e=>e.stamp+' | '+e.kind+' | '+e.outcome).join('\n') || 'No email attempts recorded.') : 'Email attempt history unavailable.';
      const probe = data.probe || {};
      ownerState('probe-status',probe.unavailable||probe.budget_hold||probe.enabled?'caution':'idle');
      document.getElementById("probe-status").textContent = probe.unavailable ? "Scheduled check status unavailable." : (probe.enabled ? "Scheduled checks enabled." : "Scheduled checks disabled (default).") + (probe.budget_hold ? " Budget hold." : "") + (probe.stamp ? " Last reserved attempt (UTC): " + probe.stamp + " | " + probe.outcome : " No scheduled attempts recorded.");
      const m = data.monitor || {};
      ownerState('monitor-state',m.state==='recent'?'success':m.state==='stale'?'caution':'idle');
      ownerState('monitor-notices',Array.isArray(m.notices)&&!m.notices.length?'idle':'caution');
      const monitorText = (id,value) => {document.getElementById('monitor-'+id).textContent=value;};
      monitorText('state',m.state==='recent'?'Recent background heartbeat recorded.':m.state==='stale'?'Background heartbeat stale — monitoring not verified.':m.state==='waiting'?'Waiting for first background heartbeat.':'Background monitor status unavailable.');
      monitorText('heartbeat',m.heartbeat?'Last background check (UTC): '+m.heartbeat:'');
      monitorText('changed',m.changed?'Notice state last changed (UTC): '+m.changed:'');
      monitorText('notices',Array.isArray(m.notices)?(m.notices.join('\n') || 'No active notices from recorded evidence.'):'No current notice data.');
      monitorText('history',Array.isArray(m.history)?(m.history.map(e=>e.stamp+' | '+e.kind.toUpperCase()+' | '+e.message).join('\n') || 'No recorded notifications.'):'Notice history unavailable.');
    } catch {
      for (const kind of ['vpn','identity']) {const n=document.getElementById('operations-'+kind);if(n){n.dataset.state='idle';n.textContent='Operations evidence unavailable.';}}
      for (const id of ['control-budget','control-health','control-status','intel-status','intel-warnings','alert-state','probe-status','monitor-state','monitor-notices']) ownerState(id,'idle');
      document.getElementById('intel-status').textContent='Intelligence status unavailable.';
      for (const id of ['budget','lists','warnings']) document.getElementById('intel-'+id).textContent='';
      document.getElementById('alert-state').textContent='Email status unavailable.';
      document.getElementById('alert-test').disabled=true;
      for (const id of ['usage','pending','history']) document.getElementById('alert-'+id).textContent='';
      for (const k of ['day','month']) controlText(k,'—');
      for (const k of ['day-left','month-left','success','failure']) controlText(k,'');
      controlText('budget','Allowance status unavailable.');
      controlText('health','Provider history unavailable.');
      controlText('status','Unable to load owner status.');
      document.getElementById('probe-status').textContent='Scheduled check status unavailable.';
      document.getElementById('monitor-state').textContent='Background monitor status unavailable.';
      for (const id of ['heartbeat','changed','notices','history']) document.getElementById('monitor-'+id).textContent='';
    } finally { controlBusy = false; }
  }
  document.getElementById('alert-test').addEventListener('click',async()=>{
    if(alertBusy) return;
    alertBusy=true;
    document.getElementById('alert-test').disabled=true;
    const output=document.getElementById('alert-result');
    output.textContent='Submitting owner test email…';
    try {
      const response=await fetch('/api/simo-security-preview/test-alert',{method:'POST',credentials:'same-origin',headers:{'X-Simo-Security-CSRF':document.getElementById('reputation-mode').dataset.token}});
      const data=await response.json();
      output.textContent=data.message || 'Email outcome unavailable.';
    } catch {output.textContent='Email outcome unknown. Check history before trying again.';}
    finally {alertBusy=false; refreshControl();}
  });
  document.getElementById('control-refresh').addEventListener('click',refreshControl);
  refreshControl();
  setInterval(()=>{if(!document.hidden) refreshControl();},30000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden) refreshControl();});
}
