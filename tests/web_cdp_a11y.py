"""Accessibility scan of every screen and dialog of the React app, in headless Chrome, on synthetic data only.

What it does (AUTOMATED, not a conformance claim):
  * runs axe-core (the exact version pinned in webapp/package.json, loaded from webapp/node_modules, injected through the browser's debugging
    protocol, so the page's strict CSP is not loosened) with the wcag2a/2aa, wcag21a/21aa, wcag22aa and best-practice rule sets on every screen
    and every dialog / drawer, at 1024x768 (landscape) and 768x1024 (portrait), with touch emulation;
  * per screen, by script: every interactive element has a name, a visible keyboard focus indicator on every control reached with Tab,
    targets of 48 px, the Tab walk reaches every visible control;
  * per dialog: opening with the keyboard, focus lands inside, Tab stays inside (focus trap), Escape closes, focus returns to the opener;
  * live regions on toasts / notices, state shown by colour alone (heuristic), 200% text size (nothing clipped, nothing unreachable),
    reduced motion (animations and transitions that still run).
NOT covered: real screen readers (VoiceOver, TalkBack, NVDA), a real tablet, switch / voice control, cognitive review, the full WCAG success criteria.

run(c, rig, out) -> dict (also written as JSON to `out`).  Usage:  python tests/web_cdp_a11y.py <out.json>
"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import web_cdp as W  # noqa: E402

AXE_JS = (HERE.parent / "webapp" / "node_modules" / "axe-core" / "axe.min.js").read_text()
import os
ONLY = [x for x in os.environ.get('A11Y_ONLY', '').split(',') if x]
NEWPW = "Brand-new-passphrase-77"
VIEWPORTS = [("landscape 1024x768", 1024, 768), ("portrait 768x1024", 768, 1024)]

# ---------------------------------------------------------------------------------------------------------------------------- in-page helpers
AXE_RUN = r"""(async function(){
  if(!window.axe){ throw new Error('axe missing') }
  var r = await axe.run(document, {runOnly:{type:'tag', values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa','best-practice']}, resultTypes:['violations','incomplete']});
  function nodes(v){return v.nodes.slice(0,6).map(function(n){return {t:(n.target||[]).join(' ').slice(0,110), h:(n.html||'').replace(/\s+/g,' ').slice(0,130), s:(n.failureSummary||'').replace(/\s+/g,' ').slice(0,200)}})}
  return {violations:r.violations.map(function(v){return {id:v.id,impact:v.impact,help:v.help,count:v.nodes.length,nodes:nodes(v)}}),
          incomplete:r.incomplete.map(function(v){return {id:v.id,count:v.nodes.length}})};
})()"""

VISIBLE = "function vis(e){var r=e.getBoundingClientRect(),cs=getComputedStyle(e);return r.width>1&&r.height>1&&cs.visibility!=='hidden'&&cs.display!=='none'&&!e.closest('[inert],[hidden],dialog:not([open])')&&!(e.closest('details:not([open])')&&!e.closest('summary')&&!(e.parentElement&&e.parentElement.tagName==='DETAILS'))}"
INTERACTIVE = "button,a[href],input:not([type=hidden]),select,textarea,[role=button],[role=tab],[role=link],[role=checkbox],[role=switch],[role=menuitem],[role=option],[role=slider],[tabindex]:not([tabindex='-1'])"

NAMES = r"""(function(){ %s
  function txt(e){return (e.textContent||'').replace(/\s+/g,' ').trim()}
  function name(e){
    var a=e.getAttribute('aria-labelledby'); if(a){var t=a.split(/\s+/).map(function(i){var x=document.getElementById(i);return x?txt(x):''}).join(' ').trim(); if(t) return t}
    if(e.getAttribute('aria-label')) return e.getAttribute('aria-label').trim();
    if(e.labels&&e.labels.length){var l=Array.from(e.labels).map(txt).join(' ').trim(); if(l) return l}
    var lab=e.closest('label'); if(lab&&txt(lab)) return txt(lab);
    var im=e.querySelector('img[alt]:not([alt=""]),svg[aria-label],svg title'); if(im&&!txt(e)) return (im.getAttribute('alt')||im.getAttribute('aria-label')||im.textContent||'').trim();
    if(txt(e)) return txt(e);
    if(e.getAttribute('title')) return e.getAttribute('title').trim();
    return '';
  }
  var bad=[], n=0;
  Array.from(document.querySelectorAll("%s")).forEach(function(e){ if(!vis(e)||e.closest('.kiosk-skip')&&false) return; n++;
    if(!name(e)) bad.push((e.tagName+'.'+(e.className&&e.className.baseVal===undefined?String(e.className).slice(0,40):'')+'#'+e.id).slice(0,70)) });
  return {n:n,bad:bad.slice(0,12)};
})()""" % (VISIBLE, INTERACTIVE)

TARGETS = r"""(function(){ %s
  var bad=[], n=0;
  Array.from(document.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,[role=button],[role=tab],[role=slider],summary')).forEach(function(e){
    if(!vis(e)) return;
    var r=e.getBoundingClientRect(), w=r.width, h=r.height;
    if(e.getAttribute('role')==='slider'){var sc=e.closest('.astryx-slider-control'); if(sc){var q0=sc.getBoundingClientRect(); w=Math.max(w,q0.width); h=Math.max(h,q0.height)}}
    if(e.tagName==='INPUT'&&(e.type==='checkbox'||e.type==='radio')){var l=(e.labels&&e.labels[0])||e.closest('label'); if(l){var q=l.getBoundingClientRect(); w=Math.max(w,q.width); h=Math.max(h,q.height)}}
    if(e.tagName==='INPUT'&&e.type==='file'){var fc=e.closest('[class*=astryx-file-input]'); if(fc){var q2=fc.getBoundingClientRect(); w=q2.width; h=q2.height} else {var l2=(e.labels&&e.labels[0])||e.closest('label'); if(l2){var q3=l2.getBoundingClientRect(); w=Math.max(w,q3.width); h=Math.max(h,q3.height)} else if(getComputedStyle(e).opacity==='0') return}}
    n++; if(Math.min(w,h)<47.5) bad.push(((e.getAttribute('aria-label')||e.textContent||e.id||e.tagName).trim().slice(0,28))+' '+Math.round(w)+'x'+Math.round(h));
  });
  return {n:n,bad:bad.slice(0,12)};
})()""" % VISIBLE

LIVE = r"""(function(){ %s
  var bad=[], n=0;
  Array.from(document.querySelectorAll('.rv-toast,.an-toast,.gm-msg,.an-note,.rv-alert,.kiosk-error,.ad-msg,[class*=toast],[class*=Toast]')).forEach(function(e){
    if(!vis(e)) return; n++;
    var ok=e.getAttribute('role')==='status'||e.getAttribute('role')==='alert'||e.getAttribute('role')==='log'||e.getAttribute('aria-live')||e.closest('[aria-live],[role=status],[role=alert],[role=log]');
    if(!ok) bad.push(e.className.toString().slice(0,40));
  });
  return {n:n,bad:bad};
})()""" % VISIBLE

# state shown by colour alone: an element in a pressed / selected / current state is compared with a sibling control that is not; only colour-type
# properties differ and nothing else (weight, underline, border width, size, an added icon or glyph) -> candidate
COLOUR_ONLY = r"""(function(){ %s
  function props(e){var s=getComputedStyle(e),b=getComputedStyle(e,'::before'),a=getComputedStyle(e,'::after');return [s.fontWeight,s.textDecorationLine,s.borderTopWidth,s.borderBottomWidth,s.outlineWidth,s.fontStyle,b.content,a.content,e.querySelectorAll('svg,img').length,(e.textContent||'').trim(),Math.round(e.getBoundingClientRect().height)].join('|')}
  var out=[], seen=0;
  Array.from(document.querySelectorAll('[aria-pressed=true],[aria-selected=true],[aria-current=page],[aria-current=true],[aria-checked=true]')).forEach(function(e){
    if(!vis(e)) return;
    var attr=e.hasAttribute('aria-pressed')?'aria-pressed':e.hasAttribute('aria-selected')?'aria-selected':e.hasAttribute('aria-current')?'aria-current':'aria-checked';
    var sib=Array.from(e.parentElement?e.parentElement.querySelectorAll(e.tagName):[]).filter(function(x){return x!==e&&vis(x)&&(attr==='aria-current'?x.getAttribute(attr)==null:x.getAttribute(attr)==='false')})[0];
    if(!sib) return; seen++;
    var same=props(e).split('|'), other=props(sib).split('|');
    // text content differs between different buttons, so ignore index 9 and 10 (text, height)
    var differs=same.some(function(v,i){return i!==9&&i!==10&&v!==other[i]});
    if(!differs) out.push(((e.getAttribute('aria-label')||e.textContent||e.id||e.tagName).trim().slice(0,30))+' ['+attr+']');
  });
  return {compared:seen,candidates:out.slice(0,10)};
})()""" % VISIBLE

MOTION = r"""(function(){ %s
  var anim=document.getAnimations().filter(function(a){var t=a.effect&&a.effect.getComputedTiming?a.effect.getComputedTiming():{};return a.playState==='running'&&(t.duration>20||t.iterations===Infinity)}).length;
  var withAnim=0,withTrans=0;
  Array.from(document.querySelectorAll('body *')).forEach(function(e){if(!vis(e)) return; var s=getComputedStyle(e);
    if(s.animationName!=='none'&&parseFloat(s.animationDuration)>0.02) withAnim++;
    var d=s.transitionDuration.split(',').map(parseFloat); if(Math.max.apply(null,d)>0.02&&s.transitionProperty!=='none') withTrans++});
  return {running:anim,animated:withAnim,transitioned:withTrans};
})()""" % VISIBLE

# 200% text: every control reachable (by scrolling its scroll container or the page) and not covered; no text clipped in a box that cannot scroll
ZOOM = r"""(function(){ %s
  var clipped=[], unreachable=[], covered=[];
  Array.from(document.querySelectorAll('body *')).forEach(function(e){
    if(!vis(e)||e.children.length>6) return; var s=getComputedStyle(e);
    if((s.overflowX==='hidden'||s.overflowX==='clip'||s.overflowY==='hidden'||s.overflowY==='clip')&&s.textOverflow!=='ellipsis'&&(e.scrollWidth>e.clientWidth+2||e.scrollHeight>e.clientHeight+2)&&(e.textContent||'').trim()&&!e.matches('img,canvas,svg,video'))
      clipped.push((e.tagName+'.'+String(e.className).slice(0,30)+' '+e.scrollWidth+'x'+e.scrollHeight+' in '+e.clientWidth+'x'+e.clientHeight));
  });
  Array.from(document.querySelectorAll("%s")).forEach(function(e){
    if(!vis(e)||e.closest('.kiosk-skip')) return;
    e.scrollIntoView({block:'center',inline:'center'});
    var r=e.getBoundingClientRect(), cx=Math.min(innerWidth-1,Math.max(0,r.left+r.width/2)), cy=Math.min(innerHeight-1,Math.max(0,r.top+r.height/2));
    var lbl=(e.getAttribute('aria-label')||e.textContent||e.id||e.tagName).trim().slice(0,26);
    if(r.bottom<0||r.top>innerHeight||r.right<0||r.left>innerWidth){unreachable.push(lbl);return}
    var h=document.elementFromPoint(cx,cy); if(h&&!(e.contains(h)||h.contains(e)||e.closest('label')&&e.closest('label').contains(h))) covered.push(lbl+' under '+(h.className&&String(h.className).slice(0,24)||h.tagName));
  });
  window.scrollTo(0,0);
  var d=document.documentElement;
  return {clipped:clipped.slice(0,8),unreachable:unreachable.slice(0,8),covered:covered.slice(0,8),hscroll:d.scrollWidth>innerWidth+1};
})()""" % (VISIBLE, INTERACTIVE)

FOCUS_PROBE = r"""(function(){
  var e=document.activeElement; if(!e||e===document.body||e===document.documentElement) return null;
  function snap(n){var s=getComputedStyle(n);return [s.outlineStyle,s.outlineWidth,s.outlineColor,s.boxShadow,s.borderTopColor,s.backgroundColor,s.textDecorationLine,s.color,s.filter].join('|')}
  var chain=[e], p=e.parentElement; for(var i=0;i<3&&p;i++){chain.push(p);p=p.parentElement}
  if(e.parentElement){Array.from(e.parentElement.querySelectorAll('*')).slice(0,12).forEach(function(x){if(chain.indexOf(x)<0)chain.push(x)})}
  var on=chain.map(snap); var kp=e.matches(':focus-visible');
  var cs=getComputedStyle(e); var ring=(cs.outlineStyle!=='none'&&parseFloat(cs.outlineWidth)>=1);
  e.blur(); var off=chain.map(snap); e.focus({focusVisible:true});
  var diff=on.some(function(v,i){return v!==off[i]});
  var r=e.getBoundingClientRect();
  return {d:(e.tagName+':'+(e.getAttribute('aria-label')||e.textContent||e.id||'').trim().slice(0,26)), fv:kp, ring:ring, diff:diff, vis:r.width>0&&r.height>0,
          dlg:!!e.closest('dialog,[role=dialog],[role=alertdialog],[class*=astryx-drawer]')};
})()"""

FOCUS_ELEMENT = "function(){return 0}"


def tab(c, back=False):
    for t in ("rawKeyDown", "keyUp"):
        c.send("Input.dispatchKeyEvent", type=t, key="Tab", code="Tab", windowsVirtualKeyCode=9, modifiers=8 if back else 0)
    time.sleep(0.03)


def esc(c):
    for t in ("rawKeyDown", "keyUp"):
        c.send("Input.dispatchKeyEvent", type=t, key="Escape", code="Escape", windowsVirtualKeyCode=27)
    time.sleep(0.45)


def enter(c):
    for t, extra in (("keyDown", {"text": "\r"}), ("keyUp", {})):
        c.send("Input.dispatchKeyEvent", type=t, key="Enter", code="Enter", windowsVirtualKeyCode=13, **extra)
    time.sleep(0.5)


def find_js(label, scope="document"):
    """JS expression: the first visible control (button, link, tab, summary) whose aria-label or text starts with / equals `label`."""
    return ("Array.from(%s.querySelectorAll('button,a[href],[role=tab],summary,[role=button]')).filter(function(e){var r=e.getBoundingClientRect();"
            "return r.width>0&&r.height>0&&!e.closest('[inert]')&&(((e.getAttribute('aria-label')||e.textContent).trim()).indexOf(%s)===0)})[0]" % (scope, json.dumps(label)))


def inject_axe(c):
    if not c.ev("!!window.axe"):
        c.ev(AXE_JS)


def signin(c, base, user, pw):
    c.goto(base + "/app/login")
    c.wait("document.querySelector('#login-h')", 15)
    for label, text in (("Username", user), ("Password", pw)):
        c.ev("(function(){var l=Array.from(document.querySelectorAll('label')).filter(function(x){return x.textContent.trim().indexOf(%s)===0})[0];var e=document.getElementById(l.getAttribute('for'))||l.querySelector('input');var d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');d.set.call(e,%s);e.dispatchEvent(new Event('input',{bubbles:true}))})()" % (json.dumps(label), json.dumps(text)))
    c.click("button[type=submit]")
    c.wait("location.pathname==='/app/password' || document.querySelector('#greeting')", 15)
    if c.ev("location.pathname") == "/app/password":
        for label, text in (("Current password", pw), ("New password", NEWPW), ("New password again", NEWPW)):
            c.ev("(function(){var l=Array.from(document.querySelectorAll('label')).filter(function(x){return x.textContent.trim().indexOf(%s)===0})[0];var e=document.getElementById(l.getAttribute('for'))||l.querySelector('input');var d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');d.set.call(e,%s);e.dispatchEvent(new Event('input',{bubbles:true}))})()" % (json.dumps(label), json.dumps(text)))
        c.click("button[type=submit]")
        c.wait("document.querySelector('#greeting')", 15)
    time.sleep(0.6)
    if c.ev("!!document.querySelector('dialog[open] #tour-skip')"):
        c.ev("document.querySelector('#tour-skip').click()")
        time.sleep(0.5)


def signout(c):
    W.page_api(c, "POST", "/api/logout")


def set_viewport(c, w, h):
    c.send("Emulation.setTouchEmulationEnabled", enabled=False)
    c.send("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=True)
    c.send("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
    time.sleep(0.4)


def tab_walk(c, limit=70):
    """Tab through the page from the top; returns (reached element descriptions, focus problems)."""
    c.ev("(function(){if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();window.scrollTo(0,0)})()")
    c.ev("(function(){var s=document.createElement('span');s.tabIndex=-1;document.body.insertBefore(s,document.body.firstChild);s.id='__a11y_start';s.focus()})()")
    seen, problems, first = [], [], None
    for _ in range(limit):
        tab(c)
        p = c.ev(FOCUS_PROBE)
        if not p:
            break
        if first is None:
            first = p["d"]
        elif p["d"] == first and len(seen) > 2:
            break
        seen.append(p["d"])
        if p["vis"] and not p["diff"] and not p["ring"]:
            problems.append(p["d"])
    c.ev("(function(){var s=document.getElementById('__a11y_start');if(s)s.remove()})()")
    return seen, problems


def reached_all(c, seen):
    """Visible interactive elements that Tab never reached (roving-tabindex tabs and radio groups are reached with arrow keys, so they are listed apart)."""
    js = ("(function(){ " + VISIBLE + " var out=[]; Array.from(document.querySelectorAll(\"button,a[href],input:not([type=hidden]),select,textarea,[role=button],[tabindex]:not([tabindex='-1'])\")).forEach(function(e){"
          " if(!vis(e)||e.closest('.kiosk-skip,[inert]')) return;"
          " out.push({d:(e.tagName+':'+(e.getAttribute('aria-label')||e.textContent||e.id||'').trim().slice(0,26)), role:e.getAttribute('role'), type:e.type||''}) }); return out})()")
    r = c.ev(js)
    s = set(seen)
    return [x["d"] for x in r if x["d"] not in s and x["role"] != "tab" and x["type"] != "radio"][:12]


# ---------------------------------------------------------------------------------------------------------------------------- the stops
class Stop:
    def __init__(self, name, user, path, open_steps=(), dialog=False, wait="document.querySelector('main, #main, .kiosk-screen')", zoom=False, pre=None, post=None):
        self.name, self.user, self.path, self.open_steps, self.dialog, self.wait, self.zoom, self.pre, self.post = name, user, path, list(open_steps), dialog, wait, zoom, pre, post


def stops(rig, photo_id):
    S = Stop
    R, B = "review1", "boss"
    sh = "Settings"
    return [
        S("Sign-in", None, "/app/login", wait="document.querySelector('#login-h')", zoom=True),
        S("Home", R, "/app/", wait="document.querySelector('#greeting')", zoom=True),
        S("Home: about a task", R, "/app/", ["About "], True, wait="document.querySelector('#greeting')"),
        S("Tasks", R, "/app/tasks", wait="document.querySelector('.mg-item')", zoom=True),
        S("Tasks: about a task", R, "/app/tasks", ["About "], True, wait="document.querySelector('.mg-item')"),
        S("Menu drawer", R, "/app/", ["Menu"], True, wait="document.querySelector('#greeting')"),
        S("Notification drawer", R, "/app/", ["Tasks"], True, wait="document.querySelector('#greeting')"),
        S("Settings dialog", R, "/app/", [sh], True, wait="document.querySelector('#greeting')"),
        S("Sign-out confirmation", R, "/app/", ["Sign out"], True, wait="document.querySelector('#greeting')"),
        S("Quick tour dialog", R, "/app/", [sh, "Show the quick tour"], True, wait="document.querySelector('#greeting')"),
        S("Keyboard shortcuts dialog", R, "/app/", [sh, "Keyboard shortcuts"], True, wait="document.querySelector('#greeting')"),
        S("Help", R, "/app/help", zoom=True),
        S("Face labelling rules", R, "/app/policy", wait="document.querySelector('.pol-body')", zoom=True),
        S("Change password", R, "/app/password", wait="document.querySelector('form, input')"),
        S("Not found", R, "/app/nothing-here"),
        S("Browse: photographs", R, "/app/browse", wait="document.querySelector('.itile')", zoom=True),
        S("Browse: names", R, "/app/browse", ["Names"], wait="document.querySelector('.itile')"),
        S("Browse: albums", R, "/app/browse", ["Albums"], wait="document.querySelector('.itile')"),
        S("Browse: filter dialog", R, "/app/browse", ["Filter"], True, wait="document.querySelector('.itile')"),
        S("Browse: page jump dialog", R, "/app/browse", ["Page 1 of"], True, wait="document.querySelector('.itile')"),
        S("Photo", R, "/app/photo/" + photo_id, wait="document.querySelector('main img, main .fit-in')", zoom=True),
        S("Photo: flag a problem dialog", R, "/app/photo/" + photo_id, ["Flag"], True, wait="document.querySelector('main img, main .fit-in')"),
        S("Graph (look-alike map)", R, "/app/graph", wait="document.querySelector('main svg, main canvas')", zoom=True),
        S("Graph: options dialog", R, "/app/graph", ["Options"], True, wait="document.querySelector('main svg, main canvas')"),
        S("Family: collection", R, "/app/family/hierarchy", wait="document.querySelector('[role=tab]')", zoom=True),
        S("Family: tree", R, "/app/family/tree", wait="document.querySelector('[role=tab]')"),
        S("Family: picture tree", R, "/app/family/picture", wait="document.querySelector('[role=tab]')"),
        S("Family: choose a person dialog", R, "/app/family/tree", ["Choose a person"], True, wait="document.querySelector('[role=tab]')"),
        S("Family: propose a relationship dialog", R, "/app/family/tree", ["Propose a relationship"], True, wait="document.querySelector('[role=tab]')"),
        S("Name check", R, "/app/review/label", wait="document.querySelector('.rv-label')", zoom=True),
        S("Name check: more dialog", R, "/app/review/label", ["More"], True, wait="document.querySelector('.rv-label')"),
        S("Same person?", R, "/app/review/pair", wait="document.querySelector('.rv-stage img')", zoom=True),
        S("Same person?: more dialog", R, "/app/review/pair", ["More"], True, wait="document.querySelector('.rv-stage img')"),
        S("Same photograph?", R, "/app/review/dup", wait="document.querySelector('.rv-stage img')"),
        S("Same name?", R, "/app/review/alias", wait="document.querySelector('.rv-stage, .rv-agrid, .rv-done')"),
        S("Blind pass (Face labelling, first pass)", R, "/app/annotate", wait="document.querySelector('main canvas, main img, main svg')", zoom=True),
        S("Face labelling: more dialog", R, "/app/annotate", ["More"], True, wait="document.querySelector('main canvas, main img, main svg')"),
        S("Face labelling: skip dialog", R, "/app/annotate", ["Skip this image"], True, wait="document.querySelector('main canvas, main img, main svg')"),
        S("Team", B, "/app/team", wait="document.querySelector('#team-content')", zoom=True),
        S("Admin", B, "/app/admin", wait="document.querySelector('.ad-tabs')", zoom=True),
        S("Admin: Find faces switch confirmation", B, "/app/admin", ["Find faces", "#ps-toggle"], True, wait="document.querySelector('.ad-tabs')",
          pre=lambda c: W.page_api(c, "PUT", "/api/admin/photo-search", {"enabled": False}), post=lambda c: W.page_api(c, "PUT", "/api/admin/photo-search", {"enabled": True})),
        S("Find faces (on)", R, "/app/findfaces", wait="document.querySelector('#ps-choose, #ps-off')", zoom=True),
    ]


def open_stop(c, rig, st, base):
    c.goto(base + st.path)
    c.wait(st.wait, 20, st.name)
    time.sleep(0.9)
    inject_axe(c)
    opener = None
    for k, label in enumerate(st.open_steps):
        last = k == len(st.open_steps) - 1
        expr = "document.querySelector(%s)" % json.dumps(label) if label.startswith("#") else find_js(label)
        if label == "Find faces" and k == 0:       # a tab on the Admin screen
            c.ev("(function(){var b=%s;b&&b.click()})()" % find_js("Find faces"))
            time.sleep(0.6)
            continue
        ok = c.ev("!!(%s)" % expr)
        if not ok:
            return None, "trigger not found: " + label
        if last and st.dialog:
            c.ev("(function(){var b=%s; b.setAttribute('data-a11y-opener','1'); b.focus()})()" % expr)
            opener = True
            enter(c)
        else:
            c.ev("(function(){var b=%s; b.click()})()" % expr)
            time.sleep(0.7)
    if st.dialog:
        got = c.ev("!!document.querySelector('dialog[open]')")
        if not got:
            return None, "dialog did not open"
        time.sleep(1.0)
    return opener, None


def scan_stop(c, rig, st, vp, base, results, do_extra):
    rec = {"stop": st.name, "viewport": vp, "dialog": st.dialog}
    if st.user is None:
        signout(c)
    opener, err = open_stop(c, rig, st, base)
    if err:
        rec["error"] = err
        results.append(rec)
        return
    inject_axe(c)
    rec["axe"] = c.ev(AXE_RUN, True)
    rec["names"] = c.ev(NAMES)
    rec["targets"] = c.ev(TARGETS)
    rec["live"] = c.ev(LIVE)
    rec["colour_only"] = c.ev(COLOUR_ONLY)
    if st.dialog:
        # focus trap, Escape, focus return (keyboard only)
        inside, outside = 0, []
        first_focus = c.ev("(function(){var e=document.activeElement;return !!(e&&e.closest('dialog,[role=dialog],[role=alertdialog],[class*=astryx-drawer]'))})()")
        for _ in range(16):
            tab(c)
            p = c.ev(FOCUS_PROBE)
            if p and p["dlg"]:
                inside += 1
                if p["vis"] and not p["diff"] and not p["ring"]:
                    rec.setdefault("focus_problems", []).append(p["d"])
            else:
                outside.append(p["d"] if p else "document body")
        presses = 0
        for _ in range(2):           # a tooltip that shows on keyboard focus takes the first Escape (WCAG 1.4.13 asks for that); the dialog the second
            esc(c)
            presses += 1
            for _ in range(30):      # the exit animation takes a moment
                if not c.ev("!!document.querySelector('dialog[open]')"):
                    break
                time.sleep(0.1)
            if not c.ev("!!document.querySelector('dialog[open]')"):
                break
        time.sleep(0.2)
        still = c.ev("!!document.querySelector('dialog[open]')")
        back = c.ev("(function(){var e=document.activeElement;return !!(e&&e.getAttribute('data-a11y-opener'))})()")
        after = c.ev("(function(){var e=document.activeElement;return e?(e.tagName+':'+(e.getAttribute('aria-label')||e.textContent||'').trim().slice(0,24)):''})()")
        rec["dialog_behaviour"] = {"focus_moved_in": first_focus, "tab_stays_inside": not outside, "escaped_to": outside[:3], "esc_closes": not still, "esc_presses": presses, "focus_returns": back, "focus_after": after, "chained": len(st.open_steps) > 1}
        c.ev("(function(){var b=document.querySelector('[data-a11y-opener]'); if(b) b.removeAttribute('data-a11y-opener')})()")
        if still:
            esc(c)
    else:
        seen, problems = tab_walk(c)
        rec["focus_problems"] = problems
        rec["tab_stops"] = len(seen)
        rec["not_reached_by_tab"] = reached_all(c, seen)
        esc(c)
    if do_extra and not st.dialog:
        c.send("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        c.goto(base + st.path)
        c.wait(st.wait, 20, st.name)
        time.sleep(0.9)
        rec["motion_reduce"] = c.ev(MOTION)
        c.send("Emulation.setEmulatedMedia", features=[])
        c.goto(base + st.path)
        c.wait(st.wait, 20, st.name)
        time.sleep(0.9)
        rec["motion_normal"] = c.ev(MOTION)
        if st.zoom:
            c.ev("(function(){document.documentElement.style.fontSize='229%'})()")
            time.sleep(0.6)
            rec["zoom200"] = c.ev(ZOOM)
            c.ev("(function(){document.documentElement.style.fontSize=''})()")
    results.append(rec)


def run(c, rig, out):
    base = rig.base
    # the admin switches Find faces on so that the screen can be scanned
    signin(c, base, "boss", rig.pw["admin"])
    signout(c)
    signin(c, base, "review1", rig.pw["r1"])
    ov = W.page_get(c, "/api/overview")["json"]
    photo_id = next(iter(ov.get("covers", {}).values()))["id"] if ov.get("covers") else rig.package["images"][0]["id"]
    results = []
    cur_user = None
    for vp, w, h in VIEWPORTS:
        set_viewport(c, w, h)
        for st in stops(rig, photo_id):
            if ONLY and not any(o.lower() in st.name.lower() for o in ONLY):
                continue
            want = st.user
            if want is not None and want != cur_user:
                signout(c)
                signin(c, base, want, NEWPW)
                cur_user = want
            if want is None:
                cur_user = None
            try:
                if st.pre:
                    c.goto(base + "/app/")
                    c.wait("document.querySelector('#greeting')", 15)
                    st.pre(c)
                scan_stop(c, rig, st, vp, base, results, do_extra=(vp == VIEWPORTS[0][0] or st.zoom))
                if st.post:
                    c.goto(base + "/app/")
                    c.wait("document.querySelector('#greeting')", 15)
                    st.post(c)
            except Exception as e:
                import traceback
                results.append({"stop": st.name, "viewport": vp, "error": "scan failed: %r %s" % (e, traceback.format_exc()[-300:])})
    summary = {"axe_version": json.loads((HERE.parent / "webapp" / "node_modules" / "axe-core" / "package.json").read_text())["version"], "results": results}
    Path(out).write_text(json.dumps(summary, indent=1))
    return summary


if __name__ == "__main__":
    from webapp_rig import PhotoRig
    out = sys.argv[1] if len(sys.argv) > 1 else "a11y.json"
    rig = PhotoRig().start()
    c = W.Chrome(size=(1024, 768))
    try:
        s = run(c, rig, out)
        n = sum(len(r.get("axe", {}).get("violations", [])) for r in s["results"])
        print("stops:", len(s["results"]), "axe violation entries:", n, "errors:", [(r["stop"], r["error"]) for r in s["results"] if "error" in r])
    finally:
        c.close()
        rig.stop()
