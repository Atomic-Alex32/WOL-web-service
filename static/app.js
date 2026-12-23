const $ = selector => document.querySelector(selector);
const dialog = $('dialog');
let devices = [], found = [], editing;

async function request(path, method = 'GET', body = {}) {
  const options = method === 'GET' ? {} : {
    method, headers: {'Content-Type':'application/json','X-WOL':'1'},
    body: JSON.stringify(body)
  };
  const response = await fetch('api/' + path, options);
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'Request failed');
  return result;
}

function notify(message, error = false) {
  $('#notice').className = error ? 'error' : '';
  $('#notice').textContent = message;
}
function element(tag, text, cls = '') {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
}
function button(label, handler, cls) {
  const el = element('button', label, cls);
  el.onclick = async () => {
    el.disabled = true;
    try { await handler(); }
    catch (e) { notify(e.message, true); }
    finally { el.disabled = false; }
  };
  return el;
}
function render(target, rows, saved) {
  target.replaceChildren();
  if (!rows.length) {
    target.append(element('div', saved ? 'No saved devices yet. Scan your network or add a device manually.' :
      'No new devices found.', 'empty'));
    return;
  }
  const head = element('div','','row head');
  for (const label of ['Device','MAC address','IP address','Status','']) head.append(element('span',label));
  target.append(head);
  for (const d of rows) {
    const row = element('div','','row');
    const actions = element('div','','actions');
    const path = 'devices/' + d.id;
    if (saved) {
      actions.append(button('Wake', async () => {
        await request(path+'/wake','POST');
        notify('Magic packet sent to '+d.name+'. Power state unconfirmed.');
      }, 'primary'), button('Edit', () => edit(d)), button('Delete', async () => {
        if (!confirm('Delete '+d.name+' from saved devices?')) return;
        await request(path,'DELETE');
        notify('Device deleted.');
        await refresh();
      }, 'delete'));
    } else actions.append(button('Save', () => edit(d), 'primary'));
    const online = !saved || d.seen > 0;
    row.append(element('strong',d.name || 'Unnamed device'),element('code',d.mac),
      element('span',d.ip || '—','ip'),element('span',online ? 'Online at scan' :
        d.seen === 0 ? 'Not detected' : 'Unknown',online ? 'status online':'status'),actions);
    target.append(row);
  }
}
async function refresh() {
  devices = await request('devices');
  $('#count').textContent = devices.length;
  render($('#saved'),devices,true);
  render($('#found'),found.filter(d => !devices.some(s => s.mac === d.mac)),false);
}
function edit(d = {}) {
  editing = d.id;
  $('#title').textContent = editing ? 'Edit device' : 'Add device';
  $('#friendly').value = d.name || d.ip || '';
  $('#mac').value = d.mac || '';
  $('#addr').value = d.ip || '';
  $('[role=alert]').textContent = '';
  dialog.showModal();
}
$('#add').onclick = () => edit();
$('#cancel').onclick = () => dialog.close();
$('form').onsubmit = async event => {
  event.preventDefault();
  const submit = event.submitter;
  submit.disabled = true;
  try {
    await request(editing ? 'devices/'+editing : 'devices',editing ? 'PUT':'POST',
      {name:$('#friendly').value,mac:$('#mac').value,ip:$('#addr').value});
    dialog.close();
    notify('Device saved.');
    await refresh();
  } catch (e) {
    if (dialog.open) $('[role=alert]').textContent = e.message;
    else notify(e.message,true);
  } finally { submit.disabled = false; }
};
$('#scan').onclick = async () => {
  $('#scan').disabled = true;
  notify('Scanning the local network…');
  $('#results').hidden = true;
  try {
    found = await request('scan','POST');
    await refresh();
    $('#results').hidden = false;
    notify('Scan complete. Devices detected: '+found.length+'.');
  } catch(e) { notify(e.message,true); }
  finally { $('#scan').disabled = false; }
};
refresh().catch(e => notify(e.message,true));
