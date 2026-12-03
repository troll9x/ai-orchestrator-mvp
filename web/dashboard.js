'use strict';

const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>"']/g, char =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
const statuses = {planning:'Lập kế hoạch', starting:'Khởi động', working:'Đang làm', submitted:'Đã bàn giao',
  reviewing:'Đang review', approved_in_integration:'Đã duyệt', plugin_started:'Gọi công cụ',
  plugin_finished:'Công cụ hoàn tất', check_passed:'Kiểm thử đạt', awaiting_merge:'Chờ duyệt merge',
  merged:'Đã merge', merge_declined:'Giữ bản tích hợp', blocked:'Bị chặn', stopped:'Đã dừng', pending:'Chờ giao việc',
  team_role_started:'Vai trò đang xử lý', team_role_finished:'Đã chốt kết luận', team_message:'Tin nhắn nghiệp vụ',
  team_tool_started:'Vai trò gọi công cụ', team_tool_finished:'Vai trò đã nhận dữ liệu', team_accepted:'CEO đã nghiệm thu',
  team_document:'Hồ sơ nghiệp vụ',plan_ready:'Đã chốt kế hoạch',review_saved:'Đã lưu review',agent_usage:'Số liệu token'};
const providers = {codex:'Codex', agy:'Google Antigravity', ollama:'Ollama cục bộ'};
const key = 'orchestrator-studio-draft-v3';
const option = (value, label, selected) => `<option value="${esc(value)}"${value === selected ? ' selected' : ''}>${esc(label)}</option>`;
const select = (name, choices, selected) => `<select name="${name}">${choices.map(([value,label]) => option(value,label,selected)).join('')}</select>`;
const field = (label, body) => `<label class="field"><span>${esc(label)}</span>${body}</label>`;
const input = (name,value) => `<input name="${name}" value="${esc(value)}">`;
const area = (name,value,rows=2) => `<textarea name="${name}" rows="${rows}">${esc(value)}</textarea>`;
const lines = value => [...new Set(String(value).split(/[\r\n,]+/).map(item => item.trim()).filter(Boolean))];
const short = value => value?.slice(0,9) ?? '';
const badge = state => `<span class="badge ${esc(state)}">${esc(statuses[state] ?? 'Bản nháp')}</span>`;

let boot, draft, selected, run, runId = '', tab = 'config', busy = false, timer, roleFilter = '', activeRole = '', sourceStream, connected = false;
const quotas = new Map(), loginLinks = new Map();
let pluginPreview = null;
const agent = id => draft.agents.find(item => item.id === id);
const plugin = id => boot.plugins.find(item => item.id === id);
const profession = id => boot.professions[id];
const activeTask = () => draft.tasks.find(item => item.id === selected);
const locked = () => busy || !!run?.alive;
const shownTasks = () => run?.config?.tasks ?? draft.tasks;
const business = () => (run?.config ?? draft).team;
const roleName = role => boot.roles?.[role]?.name ?? role;
const defaultAccount = {codex:'codex-default',agy:'agy-default',ollama:'ollama-local'};
const accountKey = profile => profile.account || defaultAccount[profile.provider];
const profileOptions = provider => (boot.accounts ?? []).filter(item=>item.provider===provider).map(item=>[item.id,item.name]);

function notify(message = '', error = false) {
  const node = $('#notice');
  node.textContent = message;
  node.hidden = !message;
  node.classList.toggle('error', error);
}

async function api(path, body) {
  const init = body === undefined ? {} : {method:'POST', body:JSON.stringify(body),
    headers:{'Content-Type':'application/json','X-Orchestrator-Token':boot.token}};
  const response = await fetch(path, init);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error ?? `HTTP ${response.status}`);
  return result;
}

function save() {
  try { localStorage.setItem(key, JSON.stringify(draft)); } catch { /* Keep editing in memory. */ }
}

function modelLabel(provider,id) {
  return !id ? 'Mặc định CLI' : boot.models[provider]?.find(item => item[0] === id)?.[1] ?? id;
}

function modelChoices(provider,model,inherit=false) {
  const choices = [['','Mặc định CLI'], ...(boot.models[provider] ?? [])];
  if (model && !choices.some(item => item[0] === model)) choices.push([model,model]);
  if (inherit) choices.unshift(['@inherit','Theo Agent']);
  choices.push(['@custom','Nhập model ID…']);
  return choices;
}

function taskStatus(id) {
  const state = (run?.events ?? []).filter(event => event.task === id &&
    ['working','submitted','reviewing','approved_in_integration'].includes(event.event)).at(-1)?.event;
  return run?.status === 'blocked' && state && state !== 'approved_in_integration' ? 'blocked' : state ?? 'pending';
}

function renderOverview() {
  const config = run?.config ?? draft;
  $('#mode').textContent = config.mode === 'demo' ? 'Demo cục bộ' : 'Tài khoản CLI · Dự án Git';
  $('#goal').textContent = config.goal;
  $('#start').textContent = draft.team?.enabled ? (draft.mode === 'demo' ? '▶  Demo đội nghiệp vụ' : '▶  Chạy đội nghiệp vụ') :
    (draft.mode === 'demo' ? '▶  Chạy demo' : '▶  Chạy workflow');
  for (const id of ['start','plan','add']) $(`#${id}`).disabled = locked() || Boolean(runId);
  $('#plan').hidden = business()?.enabled === true;
  $('#add').textContent = business()?.enabled ? '＋ Thêm nhóm file' : '＋ Thêm việc';
  $('#flow-caption').textContent = business()?.enabled ? (runId ? 'Phân công và phụ thuộc do Quản lý dự án chốt' :
    'Khai báo phạm vi file để đội nghiệp vụ tự chia việc') : 'Nhiệm vụ và thứ tự phụ thuộc';
  const ids = [...new Set([runId, ...boot.runs].filter(Boolean))];
  $('#history').innerHTML = option('', 'Bản nháp', runId) + ids.map(id => option(id,id,runId)).join('');
  $('#history').disabled = locked();
  const done = (run?.events ?? []).filter(event => event.event === 'approved_in_integration').length;
  const active = run?.alive ? shownTasks().filter(task => ['working','reviewing','submitted'].includes(taskStatus(task.id))).length : 0;
  $('#metrics').innerHTML = [['Nhiệm vụ',shownTasks().length],['Đang xử lý',active],['Đã review',`${done}/${shownTasks().length}`],
    ['Tích hợp',run?.status === 'merged' ? 'Đã merge' : run?.status === 'awaiting_merge' ? 'Chờ duyệt' : '—']]
    .map(([label,value]) => `<div class="metric"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join('');
}

function renderGraph() {
  const team = business();
  const profile = id => run?.config?.agents[id] ?? agent(id);
  const messages = (run?.events ?? []).filter(event => event.event === 'team_message');
  const newest = messages.at(-1);
  const graphNodes = [], links = [];
  let size = [1000,365];
  if (team?.enabled) {
    const layout = {ceo:[17,143],product:[213,60],ba:[213,228],ux:[410,32],project:[410,143],
      devops:[410,254],frontend:[609,32],backend:[609,143],mobile:[609,254],qa:[810,143]};
    const labels = {ux:'UI/UX',devops:'DevOps',frontend:'Frontend',backend:'Backend',mobile:'Mobile'};
    for (const [role,[x,y]] of Object.entries(layout)) {
      const assigned = profile(team.roles[role]?.agent);
      graphNodes.push({id:role,x,y,label:labels[role] ?? roleName(role),subtitle:assigned ? modelLabel(assigned.provider,assigned.model) : 'Chưa gán Agent',
        selected:activeRole===role,active:run?.alive && (newest?.sender===role || newest?.recipient===role)});
    }
    const recent = [...new Map(messages.map(event=>[`${event.sender}/${event.recipient}`,event])).values()]
      .sort((left,right)=>left.sequence-right.sequence).slice(-12);
    links.push(...[['ceo','product'],['product','ba'],['ba','ux'],['ux','frontend'],['project','backend'],['backend','qa'],['mobile','qa'],['qa','devops']]
      .map(([from,to])=>({from,to})).filter(link=>!recent.some(event=>event.sender===link.from && event.recipient===link.to)));
    links.push(...recent.map(event=>({from:event.sender,to:event.recipient,observed:true})));
  } else {
    graphNodes.push({id:'coordinator',x:22,y:137,label:'Điều phối',subtitle:profile(draft.lead)?.name ?? 'Agent đầu não'});
    const columns = new Map();
    for (const task of shownTasks()) {
      const depth = 1 + Math.max(0,...task.depends_on.map(id=>columns.get(id) ?? 0));
      const row = [...columns.values()].filter(value=>value===depth).length;
      columns.set(task.id,depth);
      const assigned = profile(task.agent);
      graphNodes.push({id:`task:${task.id}`,x:22+depth*191,y:29+row*76,label:task.title,
        subtitle:modelLabel(assigned?.provider,task.model ?? assigned?.model),selected:selected===task.id,
        active:run?.alive && ['working','reviewing'].includes(taskStatus(task.id))});
      links.push(...(task.depends_on.length ? task.depends_on.map(id=>`task:${id}`) : ['coordinator'])
        .map(from=>({from,to:`task:${task.id}`,observed:true})));
    }
    size = [Math.max(410,...graphNodes.map(node=>node.x+174)),Math.max(272,...graphNodes.map(node=>node.y+80))];
  }
  window.WorkflowCanvas.render({nodes:graphNodes,links,size,layout:`${team?.enabled ? 'business' : 'manual'}:${runId}`,
    select(id) {
      if (id === 'coordinator') { showDialog('agents'); return; }
      if (id.startsWith('task:')) { selected=id.slice(5); activeRole=''; }
      else activeRole=id;
      renderGraph(); renderDetail();
    }});
  $('#link-summary').innerHTML = newest ? `<strong>${esc(roleName(newest.sender))} → ${esc(roleName(newest.recipient))}</strong> · ${esc(newest.content)}` :
    (team?.enabled ? 'Nét đứt là luồng dự kiến. Đường nối sáng lên khi có tin nhắn.' : 'Đường nối thể hiện phụ thuộc giữa các nhiệm vụ.');
  $('#canvas-tasks').hidden = !team?.enabled;
  $('#canvas-tasks').innerHTML = team?.enabled ? shownTasks().map(task=>`<button data-task="${esc(task.id)}" class="${selected===task.id && !activeRole ? 'selected' : ''}">${esc(task.title)} · ${esc(statuses[taskStatus(task.id)])}</button>`).join('') : '';
  $('#stream-state').textContent = connected ? 'Đang nhận trực tiếp' : run?.alive ? 'Đang nối luồng' : runId ? 'Lịch sử' : 'Bản nháp';
  $('#stream-state').classList.toggle('connected',connected);
}

function renderDetail() {
  if (activeRole && business()?.enabled) {
    const role = boot.roles[activeRole];
    const id = business().roles[activeRole]?.agent;
    const assigned = run?.config?.agents[id] ?? agent(id);
    const messages = (run?.events ?? []).filter(event=>event.event==='team_message' && [event.sender,event.recipient].includes(activeRole)).slice(-5).reverse();
    $('#task-head').innerHTML = `<div><h2>${esc(role.name)}</h2><p>${esc(assigned?.name)} · ${esc(modelLabel(assigned?.provider,assigned?.model))}</p></div>`;
    $('#detail').innerHTML = `<p class="muted">${esc(role.duties)}</p><br><div class="actions"><button data-dialog="team">Gán Agent</button><button data-dialog="agents">Chọn model</button></div><br>` +
      messages.map(event=>`<div class="result"><strong>${esc(roleName(event.sender))} → ${esc(roleName(event.recipient))}</strong><p>${esc(event.content)}</p></div>`).join('');
    return;
  }
  const task = shownTasks().find(item => item.id === selected);
  document.querySelectorAll('[data-tab]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.tab === tab)));
  $('#task-head').innerHTML = `<div><h2>${esc(task?.title ?? 'Chi tiết nhiệm vụ')}</h2><p>${esc(task?.profession_label || profession(task?.profession)?.name || task?.id || '')}</p></div>`;
  if (!task) { $('#detail').textContent = 'Chọn một nhiệm vụ.'; return; }
  if (tab === 'result') {
    const log = run?.events.filter(event => event.task === task.id) ?? [];
    const worked = log.find(event => event.event === 'working');
    const submitted = log.filter(event => event.event === 'submitted').at(-1);
    const result = run?.details[task.id] ?? {};
    $('#detail').innerHTML = [
      worked && boot.vscode && `<div class="vscode-actions"><button data-vscode="${esc(task.id)}">Mở worktree trong VS Code</button></div>`,
      worked && `<div class="result"><h3>Git worktree</h3><code>${esc(worked.branch)}</code><p class="muted">${esc(providers[worked.provider] ?? worked.provider)} · ${esc(modelLabel(worked.provider,worked.model))}</p></div>`,
      submitted && `<div class="result"><h3>Commit ${esc(short(submitted.head))}</h3>${esc(submitted.summary)}</div>`,
      result.plugin && `<details class="result" open><summary>${esc(plugin(result.plugin.plugin)?.name ?? result.plugin.plugin)}</summary><pre>${esc(JSON.stringify(result.plugin.output,null,2))}</pre></details>`,
      result.review && `<div class="result"><h3>${result.review.approve ? 'Review đã duyệt' : 'Review yêu cầu chỉnh sửa'}</h3>${esc(result.review.notes)}</div>`,
      result.diff && `<details class="result"><summary>Diff đã review</summary><pre>${esc(result.diff)}</pre></details>`
    ].filter(Boolean).join('') || '<p class="muted">Kết quả sẽ xuất hiện sau khi nhiệm vụ chạy.</p>';
    return;
  }
  if (business()?.enabled && !runId) {
    const choices = [['','Để đội tự chọn'], ...['frontend','backend','mobile','devops'].map(role => [role,roleName(role)]),
      ...(task.profession === 'release' ? [['release','DevOps / Hạ tầng']] : [])];
    $('#detail').innerHTML = `<fieldset class="editor" ${locked() ? 'disabled' : ''}>
      <p class="muted scope-hint">Agent tự chốt người phụ trách, model theo vai trò và thứ tự triển khai. File bên dưới là phạm vi được phép sửa.</p>
      ${field('Tên nhóm phạm vi',input('title',task.title))}
      ${field('Vai trò gợi ý',select('profession',choices,task.profession ?? ''))}
      <label class="check scope-hint"><input type="checkbox" name="pin" ${task.pin ? 'checked' : ''}> Ghim Agent và model cho nhóm file</label>
      ${task.pin ? field('Agent được ghim',select('agent',draft.agents.map(item=>[item.id,item.name]),task.agent)) +
        field('Model được ghim',select('model',modelChoices(agent(task.agent)?.provider,task.model,true),task.model ?? '@inherit')) : ''}
      ${field('File được phép sửa',area('files',task.files.join('\n')))}
      ${field('Gợi ý triển khai',area('instructions',task.instructions,3))}
      <button id="remove-task" class="danger">Xóa nhóm phạm vi</button></fieldset>`;
    return;
  }
  const profile = agent(task.agent);
  const previous = shownTasks().slice(0,shownTasks().indexOf(task));
  const crossReview = draft.agents.filter(other => other.id !== profile?.id);
  $('#detail').innerHTML = `<fieldset class="editor" ${locked() || runId ? 'disabled' : ''}>
    ${field('Nhiệm vụ nghề nghiệp',select('profession',[['','Tùy chỉnh'], ...Object.entries(boot.professions).map(([id,value]) => [id,value.name])],task.profession ?? ''))}
    ${field('Tên việc',input('title',task.title))}
    <div class="row">${field('Agent thực hiện',select('agent',draft.agents.map(item => [item.id,item.name]),task.agent))}
    ${field('Reviewer',select('reviewer',[['','Tự chọn chéo'],...crossReview.map(item => [item.id,item.name])],task.reviewer_agent ?? task.reviewer ?? ''))}</div>
    ${field('Model xử lý',select('model',modelChoices(profile?.provider,task.model,true),task.model ?? '@inherit'))}
    ${field('Công cụ của nhiệm vụ',select('plugin',[['','Không gán công cụ'],...boot.plugins.map(item => [item.id,`${item.name} · ${item.type === 'mcp' ? 'MCP' : 'Local'}`])],task.plugin ?? '') +
      `<small>${esc(plugin(task.plugin)?.description ?? '')}</small>`)}
    ${field('File được sửa',area('files',task.files.join('\n')))}
    ${field('Yêu cầu thực hiện',area('instructions',task.instructions,3))}
    ${previous.length ? `<div class="field"><span>Chờ hoàn thành</span>${previous.map(item =>
      `<label class="check"><input type="checkbox" name="dependency" value="${esc(item.id)}"${task.depends_on.includes(item.id) ? ' checked' : ''}> ${esc(item.title)}</label>`).join('')}</div>` : ''}
    <button id="remove-task" class="danger">Xóa nhiệm vụ</button></fieldset>`;
}

function renderActivity() {
  $('#run-state').outerHTML = badge(run?.status ?? '').replace('<span ','<span id="run-state" ');
  $('#run-path').textContent = run?.directory ?? 'Nhật ký sẽ xuất hiện khi bắt đầu lượt chạy.';
  $('#integration-editor').hidden = !boot.vscode || !run?.events.some(event=>['plan_ready','working','merged'].includes(event.event));
  $('#events').innerHTML = [...(run?.events ?? [])].slice(-30).reverse().map(event => `<li>
    <time>${esc(new Date(event.time).toLocaleTimeString('vi-VN'))}</time>
    <div><strong>${esc(statuses[event.event] ?? event.event)}</strong>${esc([event.task,event.role && roleName(event.role),event.plugin,event.detail].filter(Boolean).map(item => ` · ${item}`).join(''))}</div></li>`).join('');
  const merge = $('#merge');
  merge.hidden = run?.status !== 'awaiting_merge';
  merge.innerHTML = merge.hidden ? '' : `<div>${business()?.enabled ? 'CEO đã nghiệm thu.' : 'Review và kiểm thử đã đạt.'} Cập nhật <code>${esc(run.config?.branch ?? draft.branch)}</code> trong bản sao?</div>
    <div class="actions"><button data-merge="false">Giữ bản tích hợp</button><button data-merge="true" class="primary">Duyệt merge</button></div>`;
}

function renderConversation() {
  const enabled = business()?.enabled === true;
  $('#team-progress').hidden = !enabled;
  $('#conversations').hidden = !enabled;
  if (!enabled) return;
  const events = run?.events ?? [];
  const reached = events.some(event => event.event === 'team_accepted') ? 3 :
    events.some(event => event.stage === 'qa-release') ? 2 : events.some(event => event.event === 'working') ? 1 : 0;
  $('#team-progress').innerHTML = ['Định hướng và phân việc','Triển khai và review','QA và DevOps','CEO nghiệm thu']
    .map((label,index) => `<div class="team-step ${index < reached || (reached === 3 && index === 3) ? 'complete' : index === reached ? 'current' : ''}">${esc(label)}</div>`).join('');
  $('#role-filter').innerHTML = option('', 'Tất cả vai trò', roleFilter) + Object.keys(boot.roles).map(role => option(role, roleName(role), roleFilter)).join('');
  const documents = events.filter(event => event.event === 'team_document' && (!roleFilter || event.role === roleFilter));
  const documentPanel = $('#team-documents');
  const openDocuments = [...documentPanel.querySelectorAll('details[open]')].map(node => node.dataset.document);
  const labels = {outcomes:'Kết quả cần đạt',acceptance:'Tiêu chí chấp nhận',market:'Phân tích thị trường',roadmap:'Lộ trình',
    rules:'Quy tắc',screens:'Màn hình',flow:'Luồng thao tác',states:'Trạng thái',accessibility:'Khả năng tiếp cận',
    cases:'Ca kiểm thử',exit_criteria:'Điều kiện hoàn thành',deployment:'Triển khai',rollback:'Rollback'};
  documentPanel.hidden = !documents.length;
  const renderWireframes = wireframes => wireframes?.length ? `<div class="wireframes">${wireframes.map(screen =>
    `<figure><figcaption>${esc(screen.name)}</figcaption>${screen.blocks.map(block =>
      `<div class="wire-block wire-${esc(block.kind)}">${esc(block.label)}</div>`).join('')}</figure>`).join('')}</div>` : '';
  documentPanel.innerHTML = documents.map(document => `<details data-document="${esc(document.stage)}" ${openDocuments.includes(document.stage) ? 'open' : ''}>
    <summary>${esc(document.title)} · ${esc(roleName(document.role))}</summary><dl>${Object.entries(document.sections).map(([name,value]) =>
      `<dt>${esc(labels[name] ?? name)}</dt><dd>${esc(value)}</dd>`).join('')}</dl>${renderWireframes(document.wireframes)}</details>`).join('');
  const kinds = {proposal:'Đề xuất',question:'Câu hỏi',answer:'Trả lời',handoff:'Bàn giao',finding:'Phát hiện QA',decision:'Quyết định'};
  const messages = events.filter(event => event.event === 'team_message' && (!roleFilter || [event.sender,event.recipient].includes(roleFilter)));
  $('#team-messages').innerHTML = messages.slice().reverse().map(event => `<li><strong>${esc(roleName(event.sender))} → ${esc(roleName(event.recipient))}</strong>
    <small> · ${esc(kinds[event.kind] ?? event.kind)}${event.task ? ` · ${esc(event.task)}` : ''}</small><p>${esc(event.content)}</p></li>`).join('') ||
    '<li class="muted">Tin nhắn sẽ xuất hiện khi các vai trò bắt đầu trao đổi.</li>';
}

function quotaLabel(account) {
  if (account==='ollama-local') return 'Cục bộ';
  const value = quotas.get(account);
  if (!value) return 'Chưa kiểm tra';
  if (value.windows?.length) return value.windows.map(window=> {
    const reset = window.reset ? new Date(window.reset*1000).toLocaleString('vi-VN',{dateStyle:'short',timeStyle:'short'}) : '';
    return `<span class="quota-line">${esc(window.bucket)} · ${esc(window.used)}% đã dùng${window.minutes ? ` / ${esc(window.minutes)} phút` : ''}${reset ? ` · đặt lại ${esc(reset)}` : ''}</span>`;
  }).join('');
  return esc({connected:'Đã kết nối · chưa có số quota',connecting:'Đang chờ đăng nhập',signed_out:'Chưa đăng nhập',
    loading:'Đang đọc', unavailable:'Nhà cung cấp chưa trả quota',local:'Cục bộ'}[value.state] ?? 'Chưa có dữ liệu');
}

function renderUsage() {
  const profiles = run?.config ? Object.values(run.config.agents) : draft.agents;
  const events = (run?.events ?? []).filter(event=>event.event==='agent_usage');
  const rows = profiles.map(profile=>{
    const usage = events.filter(event=>event.agent===profile.id);
    const known = usage.map(item=>item.tokens).filter(Boolean);
    const stats = key => {
      const values = known.map(item=>item[key]).filter(Number.isInteger);
      return values.length ? new Intl.NumberFormat('vi-VN').format(values.reduce((sum,n)=>sum+n,0)) + (values.length<usage.length ? ' +' : '') : '—';
    };
    const account = accountKey(profile);
    const actual = [...new Set(usage.map(item=>item.model).filter(Boolean))];
    return `<tr><td><strong>${esc(profile.name)}</strong></td><td>${esc(actual.join(', ') || modelLabel(profile.provider,profile.model))}</td>
      <td>${esc((boot.accounts ?? []).find(item=>item.id===account)?.name ?? account)}</td>
      <td>${stats('input')}</td><td>${stats('output')}</td><td>${stats('total')}</td><td>${quotaLabel(account)}</td></tr>`;
  }).join('');
  $('#agent-usage').innerHTML = `<table class="usage-table"><thead><tr><th>Agent</th><th>Model</th><th>Tài khoản</th><th>Token vào</th><th>Token ra</th><th>Tổng</th><th>Quota tài khoản</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function readQuota(id) {
  quotas.set(id,{state:'loading'});
  renderUsage();
  try { quotas.set(id,await api(`/api/accounts/${id}/quota`)); }
  catch { quotas.set(id,{state:'unavailable'}); }
  renderUsage();
}

function render() { renderOverview(); renderGraph(); renderDetail(); renderActivity(); renderConversation(); renderUsage(); }

function identifier(items,base) {
  let count = 1;
  while (items.some(item => item.id === `${base}-${count}`)) count += 1;
  return `${base}-${count}`;
}

function newTask() {
  return {id:identifier(draft.tasks,'viec'),title:'Nhiệm vụ mới',agent:draft.agents.find(item => item.id !== draft.lead)?.id ?? draft.lead,
    reviewer:'',model:null,plugin:'',profession:'',files:[],depends_on:[],instructions:''};
}

function chooseModel(value,fallback) {
  if (value !== '@custom') return value === '@inherit' ? null : value;
  return window.prompt('Nhập model ID theo CLI')?.trim() || fallback;
}

function changeTask(event) {
  const task = activeTask();
  if (!task || locked() || runId) return;
  const {name,value} = event.target;
  if (name === 'profession') {
    const preset = profession(value);
    task.profession = value;
    if (preset && !draft.team?.enabled) {
      task.plugin = preset.plugin;
      if (!task.instructions || task.title === 'Nhiệm vụ mới') task.instructions = preset.instructions;
      if (task.title === 'Nhiệm vụ mới') task.title = preset.name;
      const preferred = draft.agents.find(item => item.id === value && item.provider === preset.provider) ??
        draft.agents.find(item => item.id !== draft.lead && item.provider === preset.provider);
      if (preferred) { task.agent = preferred.id; task.model = null; task.reviewer = ''; }
    }
  } else if (name === 'model') task.model = chooseModel(value,task.model);
  else if (name === 'agent') { task.agent = value; task.model = null; task.reviewer = ''; }
  else if (name === 'pin') task.pin = event.target.checked;
  else if (name === 'files') task.files = lines(value);
  else if (name === 'dependency') task.depends_on = [...$('#detail').querySelectorAll('[name=dependency]:checked')].map(item => item.value);
  else if (['reviewer','plugin','title','instructions'].includes(name)) task[name] = value;
  else return;
  save(); renderGraph();
  if (['profession','agent','model','plugin','title','pin'].includes(name)) renderDetail();
}

function showDialog(kind) {
  const modal = $('#modal');
  const body = $('#modal-body');
  const buttons = `<button class="primary" ${locked() ? 'disabled' : ''}>`;
  if (kind === 'github') {
    $('#modal-title').textContent = 'Nhập repo GitHub';
    body.innerHTML = `<form data-command="github">${field('URL GitHub hoặc chủ-repo/tên-repo',input('url',''))}
      ${field('Nhánh muốn tải (tùy chọn)',input('branch',''))}<p class="muted">Tải bản sao cục bộ. Repo riêng dùng thông tin đăng nhập Git đã cấu hình trên máy.</p><br>${buttons}Tải repo</button></form>`;
  } else if (kind === 'settings') {
    $('#modal-title').textContent = 'Thiết lập dự án';
    body.innerHTML = `<form data-command="settings">
      ${field('Chế độ',select('mode',[['demo','Demo · AI mô phỏng'],['live','Tài khoản thật']],draft.mode))}
      ${field('Repo Git cục bộ',input('repo',draft.repo))}${field('Nhánh đích',input('branch',draft.branch))}
      ${field('Mục tiêu',area('goal',draft.goal))}${field('File ngữ cảnh chỉ đọc',area('context',draft.context.join('\n')))}
      ${field('Lệnh kiểm thử (mảng JSON)',area('checks',JSON.stringify(draft.checks,null,2),3))}
      <label class="check"><input type="checkbox" name="gate" ${draft.gate ? 'checked' : ''}> Duyệt thủ công trước khi merge</label><br>${buttons}Lưu thiết lập</button></form>`;
  } else if (kind === 'tools') {
    $('#modal-title').textContent = 'Công cụ MCP';
    body.innerHTML = `<p class="muted">Chọn công cụ trong cấu hình mỗi nhiệm vụ. Harness gọi công cụ đã chọn qua MCP stdio và chuyển kết quả cho model.</p><br>` +
      boot.plugins.map(item => `<div class="card"><header><h3>${esc(item.name)}</h3><span class="badge">${item.type === 'mcp' ? 'MCP stdio' : 'Local'}</span></header><p>${esc(item.description)}</p><code>${esc(item.id)}</code></div>`).join('') +
      '<div class="actions"><button data-dialog="plugin-github">Nhập plugin MCP từ GitHub</button></div>';
  } else if (kind === 'plugin-github') {
    $('#modal-title').textContent = 'Plugin MCP từ GitHub';
    if (!pluginPreview) {
      body.innerHTML = `<form data-command="plugin-inspect">${field('Repo GitHub',input('url',''))}${field('Nhánh (tùy chọn)',input('branch',''))}
      ${field('File manifest (tùy chọn)',input('manifest',''))}<p class="muted">Tự tìm .mcp.json, mcp.json hoặc .vscode/mcp.json. Xem cấu hình trước khi cho phép sử dụng.</p><br>${buttons}Xem trước plugin</button></form>`;
    } else {
      const serverNames = Object.keys(pluginPreview.servers);
      body.innerHTML = `<form data-command="plugin-register"><p class="muted">Nguồn ${esc(pluginPreview.source)}. Plugin chỉ được gọi khi được gán cho một việc hoặc vai trò.</p>
        ${field('Server MCP',select('server',serverNames.map(name=>[name,name]),serverNames[0]))}<pre id="manifest-command" class="manifest-preview">${esc(JSON.stringify(pluginPreview.servers[serverNames[0]],null,2))}</pre>
        <div class="row">${field('ID plugin',input('id',''))}${field('Tên hiển thị',input('name',''))}</div>
        ${field('Tên MCP tool',input('tool',''))}${field('Arguments JSON',area('arguments','{}'))}
        <label class="check"><input name="includeFiles" type="checkbox"> Cho phép nhận nội dung file trong phạm vi nhiệm vụ</label>
        <label class="check"><input name="trusted" type="checkbox" required> Tôi đã kiểm tra và tin cậy lệnh khởi chạy này</label><br>${buttons}Đăng ký công cụ</button></form>`;
    }
  } else if (kind === 'accounts') {
    $('#modal-title').textContent = 'Tài khoản Agent';
    body.innerHTML = (boot.accounts ?? []).map(item=>`<div class="card account-line"><div><strong>${esc(item.name)}</strong>
      <small>${esc(providers[item.provider])} · ${quotaLabel(item.id)}</small>${loginLinks.has(item.id) ? `<a class="account-link" href="${esc(loginLinks.get(item.id))}" target="_blank" rel="noopener noreferrer">Mở trang xác thực ChatGPT</a>` : ''}</div>
      <div class="actions">${item.provider==='codex' && item.id!=='codex-default' ? `<button data-login="${esc(item.id)}">Tạo liên kết đăng nhập</button>` : ''}
      ${item.provider==='codex' ? `<button data-quota="${esc(item.id)}">Kiểm tra</button>` : ''}</div></div>`).join('') +
      `<form data-command="account-create">${field('Tên hồ sơ Codex mới',input('name',''))}${buttons}Thêm hồ sơ</button></form>`;
  } else if (kind === 'team') {
    $('#modal-title').textContent = 'Đội nghiệp vụ';
    const profiles = [['','Chọn Agent'], ...draft.agents.map(item => [item.id,`${item.name} · ${modelLabel(item.provider,item.model)}`])];
    const tools = [['','Không dùng công cụ'], ...boot.plugins.map(item => [item.id,item.name])];
    body.innerHTML = `<form data-command="team"><fieldset class="editor" ${locked() ? 'disabled' : ''}>
      <div class="team-options"><label class="check"><input type="checkbox" name="enabled" ${draft.team.enabled ? 'checked' : ''}> Tự trao đổi và phân việc</label>
      <label class="check"><input type="checkbox" name="mobile" ${draft.team.mobileDelivery ? 'checked' : ''}> Cho phép viết mã Mobile</label></div>
      <p class="muted">Model lấy theo Agent được chọn. Mobile vẫn có thể góp ý khi chưa được giao code.</p>
      <div class="role-grid">${Object.entries(boot.roles).map(([role, info]) => `<section class="card"><h3>${esc(info.name)}</h3>
        <p class="muted">${esc(info.duties)}</p>${field(`Agent ${info.name}`,select(`role-${role}`,profiles,draft.team.roles[role]?.agent ?? ''))}
        ${field('Công cụ',select(`tool-${role}`,tools,draft.team.roles[role]?.plugin ?? ''))}</section>`).join('')}</div>
      <br>${buttons}Lưu đội nghiệp vụ</button></fieldset></form>`;
  } else if (kind === 'agents') {
    $('#modal-title').textContent = 'Đội Agent';
    body.innerHTML = `<div id="agent-editor"><fieldset class="editor" ${locked() ? 'disabled' : ''}>${field('Agent điều phối',select('lead',draft.agents.map(item => [item.id,item.name]),draft.lead))}
      ${boot.models.ollama?.length ? '<div class="actions scope-hint"><button id="assign-ollama" type="button">Dùng Ollama cho toàn đội</button></div>' : ''}
      ${draft.agents.map(item => `<section class="card" data-agent="${esc(item.id)}"><header><strong>${esc(item.name)}</strong><small>${boot.installed[item.provider] ? 'Đã cài CLI' : 'Chưa cài CLI'}</small></header>
        <div class="row">${field('Tên Agent',input('name',item.name))}${field('Nhà cung cấp',select('provider',Object.entries(providers),item.provider))}</div>
        ${field('Tài khoản',select('account',profileOptions(item.provider),accountKey(item)))}
        ${field('Model mặc định',select('agent-model',modelChoices(item.provider,item.model),item.model))}
        <button type="button" class="danger" data-remove-agent="${esc(item.id)}">Xóa Agent</button></section>`).join('')}
      <button id="add-agent" type="button">＋ Thêm Agent</button></fieldset></div>`;
  }
  if (!modal.open) modal.showModal();
}

function changeAgent(event) {
  if (locked()) return;
  const {name,value} = event.target;
  const profile = agent(event.target.closest('[data-agent]')?.dataset.agent);
  if (name === 'lead') draft.lead = value;
  else if (!profile) return;
  else if (name === 'name') profile.name = value;
  else if (name === 'account') profile.account = value;
  else if (name === 'agent-model') profile.model = chooseModel(value,profile.model);
  else if (name === 'provider') {
    profile.provider = value; profile.model = ''; profile.account = defaultAccount[value];
    for (const task of draft.tasks) {
      if (task.agent === profile.id) task.model = null;
    }
  }
  save(); render(); showDialog('agents');
}

async function modalSubmit(event) {
  const command = event.target.dataset.command;
  if (!command) return;
  event.preventDefault();
  if (locked()) return;
  const values = Object.fromEntries(new FormData(event.target));
  if (['account-create','plugin-inspect','plugin-register'].includes(command)) {
    const submit = event.target.querySelector('button.primary');
    submit.disabled=true;
    try {
      if (command==='account-create') {
        const profile=await api('/api/accounts',{name:values.name});
        boot.accounts.push(profile); showDialog('accounts');
      } else if (command==='plugin-inspect') {
        pluginPreview=await api('/api/plugins/github/inspect',values); showDialog('plugin-github');
      } else {
        const registered=await api('/api/plugins/github/register',{...values,handle:pluginPreview.handle,
          arguments:JSON.parse(values.arguments),trusted:!!values.trusted,includeFiles:!!values.includeFiles});
        boot.plugins.push(registered); pluginPreview=null; showDialog('tools');
        notify(`Đã đăng ký ${registered.name}. Công cụ đã có trong danh sách gán cho Agent.`);
      }
    } catch(error) { window.alert(error.message); }
    finally { submit.disabled=false; }
    return;
  }
  if (command === 'team') {
    const roles = Object.fromEntries(Object.keys(boot.roles).map(role => [role,{agent:values[`role-${role}`],plugin:values[`tool-${role}`]}]));
    if (values.enabled && Object.values(roles).some(role => !role.agent)) { window.alert('Chọn Agent cho đầy đủ mười vai trò.'); return; }
    draft.team = {enabled:!!values.enabled,mobileDelivery:!!values.mobile,roles};
    run = null; runId = ''; selected = draft.tasks[0]?.id; tab = 'config'; save(); render(); $('#modal').close(); return;
  }
  if (command === 'settings') {
    try {
      const checks = JSON.parse(values.checks || '[]');
      if (!Array.isArray(checks) || checks.some(item => !Array.isArray(item))) throw new Error('Lệnh kiểm thử phải là mảng các mảng JSON.');
      Object.assign(draft,{mode:values.mode,repo:values.repo,branch:values.branch,goal:values.goal,context:lines(values.context),checks,gate:!!values.gate});
      run = null; runId = ''; selected = draft.tasks[0]?.id; save(); render(); $('#modal').close();
    } catch(error) { window.alert(error.message); }
    return;
  }
  busy = true; event.target.querySelector('button').disabled = true; renderOverview();
  try {
    const repo = await api('/api/repositories/github',values);
    const reset = draft.mode === 'demo' || draft.repo !== repo.repo;
    Object.assign(draft,{mode:'live',repo:repo.repo,branch:repo.branch,goal:reset ? `Làm việc trên ${repo.name}` : draft.goal});
    if (reset) { draft.tasks = []; draft.tasks.push(newTask()); draft.context = []; draft.checks = []; }
    selected = draft.tasks[0]?.id; tab = 'config'; runId = ''; run = null;
    save(); $('#modal').close(); notify(`Đã tải ${repo.name} · ${repo.branch}. Chọn vai trò và khai báo các file cần xử lý.`);
  } catch(error) { window.alert(error.message); }
  finally { busy = false; event.target.querySelector('button').disabled = false; render(); }
}

function stopStream() {
  sourceStream?.close(); sourceStream = null; connected = false; clearTimeout(timer);
}

async function hydrate(id) {
  try {
    const snapshot = await api(`/api/runs/${id}`);
    if (runId !== id) return;
    if (run?.events.length > snapshot.events.length) {
      snapshot.events = run.events;
      snapshot.status = run.status;
      snapshot.alive = run.alive;
    }
    run = snapshot;
    if (shownTasks().length && !shownTasks().some(task=>task.id===selected)) selected = shownTasks()[0].id;
    if (run.status === 'blocked') notify(run.events.at(-1)?.detail ?? 'Lượt chạy bị chặn.',true);
    render();
  } catch(error) { if (runId === id) notify(error.message,true); }
}

function connect(id,initialOffset=0) {
  stopStream();
  const stream = new EventSource(`/api/runs/${id}/events?after=${initialOffset}`);
  sourceStream = stream;
  stream.onopen = () => {
    if (stream !== sourceStream) return;
    connected = true; clearTimeout(timer); renderGraph();
  };
  stream.onmessage = event => {
    if (stream !== sourceStream || runId !== id) return;
    const entry = JSON.parse(event.data);
    const index = Number(event.lastEventId);
    if (index > run.events.length) {
      run.events.push(entry);
      run.status = entry.event;
      run.alive = !['merged','blocked','merge_declined'].includes(entry.event);
      renderOverview(); renderGraph(); renderActivity(); renderConversation();
      if (entry.event==='agent_usage') renderUsage();
      if (activeRole || tab === 'result') renderDetail();
    }
    if (entry.event === 'team_message') window.WorkflowCanvas.lightConnection(entry.sender,entry.recipient);
    if (['plan_ready','plugin_finished','review_saved','awaiting_merge','merged','blocked','merge_declined'].includes(entry.event) ||
        (!run.config && entry.event==='planning')) hydrate(id);
  };
  stream.addEventListener('end', () => { if (stream === sourceStream) { stopStream(); hydrate(id); } });
  stream.onerror = () => {
    if (stream !== sourceStream) return;
    connected = false; renderGraph(); clearTimeout(timer);
    timer = setTimeout(async () => {
      if (stream!==sourceStream || connected) return;
      await hydrate(id);
      if (runId===id && !run?.alive) stopStream();
    },1500);
  };
}

async function start(plan=false) {
  if (locked() || runId) return;
  if (plan && draft.mode === 'demo' && !window.confirm('Nạp lại kế hoạch mẫu?')) return;
  busy = true; notify(plan ? 'Đang chuẩn bị kế hoạch…' : 'Đang khởi động lượt chạy…'); render();
  try {
    if (plan) {
      const proposed = await api('/api/plan',draft);
      if (draft.mode === 'demo') { draft = structuredClone(boot.defaults); draft.team.enabled = false; }
      draft.tasks = proposed.tasks; selected = draft.tasks[0]?.id; tab = 'config'; save();
      notify('Kế hoạch đã sẵn sàng để chọn vai trò, Agent, model và công cụ.');
    } else {
      const started = await api('/api/runs',draft);
      runId = started.id; boot.runs.unshift(runId);
      run = {status:'starting',alive:true,events:[],details:{}}; notify(); tab = 'result'; activeRole='';
      connect(runId);
    }
  } catch(error) { notify(error.message,true); }
  finally { busy = false; render(); }
}

function bind() {
  document.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || button.disabled) return;
    if (button.dataset.dialog) showDialog(button.dataset.dialog);
    if (button.dataset.task) { selected = button.dataset.task; activeRole=''; renderGraph(); renderDetail(); }
    if ('vscode' in button.dataset && runId) {
      const task = button.dataset.vscode || null;
      api(`/api/runs/${runId}/vscode`,{task}).then(result=>notify(`Đã gửi worktree đến VS Code: ${result.folder}`))
        .catch(error=>notify(error.message,true));
    }
    if (button.dataset.login) {
      const id=button.dataset.login;
      button.disabled=true;
      api(`/api/accounts/${id}/login`,{}).then(result=>{loginLinks.set(id,result.url);showDialog('accounts');})
        .catch(error=>{window.alert(error.message);button.disabled=false;});
    }
    if (button.dataset.quota) readQuota(button.dataset.quota).then(()=>showDialog('accounts'));
    if (button.dataset.tab) { tab = button.dataset.tab; renderDetail(); }
    if (button.id === 'add' && !locked() && !runId && draft.tasks.length < 8) {
      const task = newTask(); draft.tasks.push(task); selected = task.id; activeRole=''; tab = 'config'; save(); render();
    }
    if (button.id === 'remove-task' && !locked() && !runId) {
      draft.tasks = draft.tasks.filter(task => task.id !== selected);
      for (const task of draft.tasks) task.depends_on = task.depends_on.filter(id => id !== selected);
      selected = draft.tasks[0]?.id; save(); render();
    }
    if (button.id === 'add-agent' && !locked() && draft.agents.length < 12) {
      draft.agents.push({id:identifier(draft.agents,'agent'),name:`Agent ${draft.agents.length+1}`,provider:'codex',model:''});
      save(); render(); showDialog('agents');
    }
    if (button.id === 'assign-ollama' && !locked()) {
      const choices = boot.models.ollama;
      const model = choices.find(item=>item[0]==='qwen3:4b-instruct')?.[0] ?? choices[0]?.[0];
      if (model) {
        for (const profile of draft.agents) { profile.provider='ollama'; profile.model=model; profile.account='ollama-local'; }
        for (const task of draft.tasks) task.model=null;
        save(); render(); showDialog('agents');
      }
    }
    if (button.dataset.removeAgent && !locked()) {
      const id = button.dataset.removeAgent;
      if (draft.lead === id || Object.values(draft.team.roles).some(role => role.agent === id) ||
          draft.tasks.some(task => task.agent === id || task.reviewer === id)) {
        window.alert('Đổi Agent điều phối hoặc các nhiệm vụ đang gán cho Agent này trước khi xóa.'); return;
      }
      if (draft.agents.length <= 2) {
        window.alert('Cần giữ ít nhất hai Agent để review.'); return;
      }
      draft.agents = draft.agents.filter(item => item.id !== id); save(); render(); showDialog('agents');
    }
  });
  $('#detail').addEventListener('change',changeTask);
  $('#modal-body').addEventListener('change',event => { if (event.target.closest('#agent-editor')) changeAgent(event); });
  $('#modal-body').addEventListener('change',event => {
    if (pluginPreview && event.target.name==='server') $('#manifest-command').textContent=JSON.stringify(pluginPreview.servers[event.target.value],null,2);
  });
  $('#modal-body').addEventListener('submit',modalSubmit);
  $('#start').addEventListener('click',() => start());
  $('#plan').addEventListener('click',() => start(true));
  $('#role-filter').addEventListener('change',event => { roleFilter = event.target.value; renderConversation(); });
  $('#refresh-quota').addEventListener('click',async event=>{
    const button=event.currentTarget; button.disabled=true;
    const profiles=run?.config ? Object.values(run.config.agents) : draft.agents;
    try { for (const id of new Set(profiles.map(accountKey))) await readQuota(id); }
    finally { button.disabled=false; }
  });
  $('#history').addEventListener('change',async event => {
    stopStream(); runId = event.target.value; run = null; activeRole=''; selected = draft.tasks[0]?.id;
    if (runId) {
      try { run = await api(`/api/runs/${runId}`); selected = shownTasks()[0]?.id; tab = 'result'; }
      catch(error) { notify(error.message,true); runId = ''; }
    } else { tab = 'config'; notify(); }
    render(); if (run?.alive) connect(runId,run.events.length);
  });
  $('#merge').addEventListener('click',async event => {
    const decision = event.target.dataset.merge;
    if (!decision || !runId) return;
    event.target.disabled = true;
    try { await api(`/api/runs/${runId}/merge`,{approve:decision === 'true'}); }
    catch(error) { notify(error.message,true); event.target.disabled = false; }
  });
}

(async () => {
  try {
    boot = await api('/api/bootstrap');
    try { draft = JSON.parse(localStorage.getItem(key)); } catch { draft = null; }
    if (!draft?.agents || !draft?.tasks) draft = structuredClone(boot.defaults);
    if (!draft.team) {
      draft.team = structuredClone(boot.defaults.team);
      for (const profile of boot.defaults.agents) {
        if (!agent(profile.id) && draft.agents.length < 12) draft.agents.push(structuredClone(profile));
      }
      for (const role of Object.values(draft.team.roles)) if (!agent(role.agent)) role.agent = '';
    }
    selected = draft.tasks[0]?.id; bind(); render();
    if (boot.active_run) {
      runId = boot.active_run;
      await hydrate(runId);
      if (run?.alive) connect(runId,run.events.length);
    }
  } catch(error) { notify(`Không kết nối được dashboard. ${error.message}`,true); }
})();
