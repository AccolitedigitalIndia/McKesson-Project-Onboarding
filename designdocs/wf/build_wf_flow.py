"""NOTE: the published page is docs/public/3.Workflow_Engine/0.Step_By_Step_Playback_For_All_Teams.html. It was
generated from here up to flow v2.2 and then edited by hand (the Flow v2.3 tab has no source here), so it is now
maintained directly. Running this script writes an older v2.2 copy next to it, designdocs/wf/WF_V2_Flow.html: do not
copy that over the published page.

Builds WF_V2_Flow.html: ONE self-contained file with the tabs  Flow v2 | Flow v2.1 | Flow v2.2 | Open Items | Change log.

Sources (edit these, then run  python build_wf_flow.py):
  src/WF_V2_Flow_v2_2.src.html   the latest flow (a copy of v2.1, then edited)
  src/WF_V2_Flow_v2_1.src.html   the flow after the 10 Dec review
  src/WF_V2_Flow_v2_0.src.html   the flow before it
  WF_V2_OpenItems.js             the open items (shown in the Open Items tab and as TBD marks on both flows)
  WF_V2_ChangeLog.js             the change log
Nothing else is needed to open the result: send WF_V2_Flow.html alone.
"""
import json, pathlib, re, subprocess, os
here = pathlib.Path(__file__).parent
rd = lambda p: p.read_text(encoding='utf8')
oq, log = rd(here / 'WF_V2_OpenItems.js'), rd(here / 'WF_V2_ChangeLog.js')

def inner(name):
    s = rd(here / 'src' / name)
    for key, body in (('oq', oq), ('log', log)):
        block = '<script id="wf-data-%s">\n%s</script>' % (key, body.replace('</script>', '<\\/script>'))
        s, n = re.subn(r'<script id="wf-data-%s">.*?</script>' % key, lambda m: block, s, count=1, flags=re.S)
        assert n == 1, (name, key)
    # the wrapper owns the tab bar: hide the inner one
    s = s.replace('</head>', '<style>#tabs{display:none}</style>\n</head>', 1)
    return s

def node_labels():
    # the step names of the flow nodes, so the Open Items table says where an item shows
    js = re.findall(r'<script>(.*?)</script>', rd(here / 'src' / 'WF_V2_Flow_v2_2.src.html'), re.S)[-1]
    tmp = here / 'src' / '_labels_tmp.js'
    tmp.write_text(js + '\nconsole.log(JSON.stringify(Object.fromEntries(Object.values(NODES).map(n=>[n.id,n.label]))));', encoding='utf8')
    try:
        return json.loads(subprocess.run(['node', str(tmp)], capture_output=True, text=True, check=True).stdout)
    except Exception:
        return {}
    finally:
        tmp.unlink(missing_ok=True)

def js_str(html):  # a JSON string that is safe inside a <script> element
    return json.dumps(html).replace('</', '<\\/').replace('<!--', '<\\!--')

WRAP = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Workflow v2 - animated walkthrough</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#f4f6fa;--ink:#1b2333;--mut:#5b6478;--line:#d9deea}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;font:14px/1.45 system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink);display:flex;flex-direction:column}
#tabs{display:flex;gap:4px;padding:8px 20px 0;background:#101828;flex:none}
.tab{font:inherit;cursor:pointer;background:#1d2939;color:#cbd2e1;border:1px solid #344054;border-bottom:0;border-radius:8px 8px 0 0;padding:7px 16px}
.tab.on{background:#f4f6fb;color:#101828;font-weight:700}
.qn{background:#dc2626;color:#fff;border-radius:9px;padding:0 7px;font-size:11px;margin-left:4px}
#panes{flex:1;min-height:0;position:relative}
.pane{position:absolute;inset:0;display:none;overflow:auto}
.pane.on{display:block}
iframe{width:100%;height:100%;border:0;display:block}
.qwrap{max-width:1100px;margin:16px auto;padding:0 16px}
.qt{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line)}
.qt th,.qt td{border:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top;font-size:13.5px}
.qt th{background:#eef1f8}
.qt .own{font-weight:700;color:#1d4ed8}.qt .none{color:#dc2626;font-weight:700}
.hint{font-size:12px;color:var(--mut)}
.tbd{display:inline-block;background:#dc2626;color:#fff;border-radius:4px;padding:0 6px;font-size:10.5px;font-weight:800;letter-spacing:.05em;margin-left:6px;vertical-align:1px}
</style>
</head>
<body>
<nav id="tabs">
 <button class="tab" data-tab="v2">Flow v2</button>
 <button class="tab" data-tab="v21">Flow v2.1</button>
 <button class="tab on" data-tab="v22">Flow v2.2</button>
 <button class="tab" data-tab="q">Open Items <span class="qn" id="qcount"></span></button>
 <button class="tab" data-tab="log">Change log</button>
</nav>
<div id="panes">
 <div class="pane" id="pane-v2"></div>
 <div class="pane" id="pane-v21"></div>
 <div class="pane on" id="pane-v22"></div>
 <div class="pane" id="pane-q"><div class="qwrap">
  <h2 style="margin:0 0 4px">Open Items</h2>
  <p class="hint">An item still undecided. It shows as a red <span class="tbd">TBD</span> on its step in the Flow tabs. Owners are the people named in the design page or the call; empty means not yet assigned. An item that is decided or no longer relevant is removed.</p>
  <table class="qt"><thead><tr><th>#</th><th>Step</th><th>Open item</th><th>Where it shows</th><th>Owner</th></tr></thead><tbody id="qrows"></tbody></table>
 </div></div>
 <div class="pane" id="pane-log"><div class="qwrap">
  <h2 style="margin:0 0 4px">Change log</h2>
  <p class="hint">Every change round to the flow, newest first. Flow v2.2 is the latest version. Flow v2.1 is the version after the 10 Dec review. Flow v2 is the version before it.</p>
  <div id="logbody"></div>
 </div></div>
</div>
<script id="wf-data-oq">
@@OQ@@</script>
<script id="wf-data-log">
@@LOG@@</script>
<script>window.WF_LABELS=@@LABELS@@;</script>
<script type="application/json" id="page-v2">@@V2@@</script>
<script type="application/json" id="page-v21">@@V21@@</script>
<script type="application/json" id="page-v22">@@V22@@</script>
<script>
"use strict";
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]));
const OQ=window.WF_OQ||[];
$('qcount').textContent=OQ.length;
const labelOf={};
$('qrows').innerHTML=OQ.map(o=>`<tr><td><b>${esc(o.id)}</b></td><td>${esc(o.step)}</td><td>${esc(o.q)} <span class="tbd">TBD</span></td><td>${o.nodes.map(n=>esc((window.WF_LABELS||{})[n]||n)).join('<br>')}</td><td>${o.owner?`<span class="own">${esc(o.owner)}</span>`:'<span class="none">not assigned</span>'}</td></tr>`).join('');
$('logbody').innerHTML=(window.WF_LOG||[]).map(e=>`<h3 style="margin:18px 0 4px">${esc(e.date)}: ${esc(e.title)}</h3><p class="hint">${esc(e.source)}</p><table class="qt"><thead><tr><th>#</th><th>Step</th><th>Was</th><th>Now</th><th>Source</th></tr></thead><tbody>${e.rows.map(r=>'<tr>'+r.map((c,i)=>'<td>'+(i?'':'<b>')+esc(c)+(i?'':'</b>')+'</td>').join('')+'</tr>').join('')}</tbody></table>${e.notes?`<p class="hint">${esc(e.notes)}</p>`:''}`).join('');
const loaded={};
function load(k){if(loaded[k])return;loaded[k]=1;const f=document.createElement('iframe');f.title=k;f.srcdoc=JSON.parse($('page-'+k).textContent);$('pane-'+k).appendChild(f)}
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>{
 document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('on',x===b));
 document.querySelectorAll('.pane').forEach(p=>p.classList.toggle('on',p.id==='pane-'+b.dataset.tab));
 if(['v2','v21','v22'].includes(b.dataset.tab))load(b.dataset.tab)});
load('v22');
</script>
</body>
</html>
'''
out = (WRAP.replace('@@OQ@@', oq.replace('</script>', '<\\/script>')).replace('@@LOG@@', log.replace('</script>', '<\\/script>'))
       .replace('@@LABELS@@', json.dumps(node_labels()).replace('</', '<\\/')).replace('@@V2@@', js_str(inner('WF_V2_Flow_v2_0.src.html'))).replace('@@V21@@', js_str(inner('WF_V2_Flow_v2_1.src.html'))).replace('@@V22@@', js_str(inner('WF_V2_Flow_v2_2.src.html'))))
(here / 'WF_V2_Flow.html').write_text(out, encoding='utf8', newline='')
print('built WF_V2_Flow.html', len(out) // 1024, 'KB')
