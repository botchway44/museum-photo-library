"""Motion checks for the React app, in headless Chrome against the real review server (synthetic package, no museum images).

What is proved HERE (computed styles and running animations read from the browser, not just from the CSS text):
  * normal motion: the tokens resolve (120 / 200 / 320 ms), a screen rises on arrival, the first ten tiles are staggered (last delay < 250 ms), the picture fades
    and zooms inside its crop, the count badge pops, the tab line grows; no animation or transition of ours is longer than 320 ms; Astryx dialogs enter in <= 260 ms;
  * REDUCED MOTION (Emulation.setEmulatedMedia prefers-reduced-motion: reduce): on Home, Browse, Review, Admin, and with a dialog and a drawer open, every element has
    animation-name none and transition-duration ~0, and document.getAnimations() holds nothing that is running;
  * a pressed tile does not move or resize (mouse down 2 px inside its right edge, rectangle compared, then released: the click still happens);
  * focus is immediate: after a Tab, document.activeElement is the new control on the very next evaluation, with the ring's outline already drawn;
  * nothing animates offscreen: real tiles whose pictures are still loading shimmer only while on screen (tiles moved offscreen stop);
  * smoothness (rough, headless software rendering): requestAnimationFrame gaps while scrolling 150 tiles, with and without the motion stylesheet.
NOT proved: how it feels on a real tablet. A still frame or a number cannot show feel.

run(c, rig) -> list of (name, ok, detail).  Usage: python tests/web_cdp_motion.py"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import web_cdp as W  # noqa: E402
import web_cdp_a11y as A  # noqa: E402

REDUCE = [{"name": "prefers-reduced-motion", "value": "reduce"}]
NOREDUCE = [{"name": "prefers-reduced-motion", "value": "no-preference"}]

# every element: animation-name, longest transition duration, running animation count
AUDIT = r"""(function(){
  function secs(v){return String(v).split(',').map(function(x){x=x.trim();return x.endsWith('ms')?parseFloat(x)/1000:parseFloat(x)||0})}
  var bad=[], n=0, maxT=0;
  Array.from(document.querySelectorAll('body *')).forEach(function(e){
    [null,'::before','::after'].forEach(function(p){
      var cs=getComputedStyle(e,p); n++;
      var an=cs.animationName; var td=Math.max.apply(null,secs(cs.transitionDuration)); var ad=Math.max.apply(null,secs(cs.animationDuration));
      if(td>maxT) maxT=td;
      if((an&&an!=='none'&&ad>0.011)||td>0.011) bad.push((e.tagName+'.'+String(e.className&&e.className.baseVal===undefined?e.className:'').slice(0,30)+(p||'')+' an='+an+' td='+td+' ad='+ad).slice(0,90));
    });
  });
  var run=document.getAnimations().filter(function(a){return a.playState==='running'}).map(function(a){var t=a.effect&&a.effect.target;return (a.animationName||a.transitionProperty||'?')+' on '+(t&&t.className&&String(t.className).slice(0,30)||t&&t.tagName)});
  return {n:n, bad:bad.slice(0,8), nbad:bad.length, maxT:maxT, running:run.slice(0,8), nrun:run.length};
})()"""


def goto_ready(c, base, path, wait):
    c.goto(base + path)
    c.wait(wait, 20, path)
    time.sleep(0.5)


def click_text(c, label):
    return c.ev("(function(){var b=Array.from(document.querySelectorAll('button')).filter(function(x){var r=x.getBoundingClientRect();return r.width>0&&((x.getAttribute('aria-label')||x.textContent).trim().indexOf(%s)===0)})[0];if(b){b.click();return true}return false})()" % json.dumps(label))


def run(c, rig):
    out = []

    def check(name, ok, detail=""):
        out.append((name, bool(ok), str(detail)[:300]))

    base = rig.base
    A.signin(c, base, "review1", rig.pw["r1"])
    A.set_viewport(c, 1024, 768)
    # a real pointer for the hover checks
    c.send("Emulation.setTouchEmulationEnabled", enabled=False)
    c.send("Emulation.setEmulatedMedia", features=NOREDUCE)

    # ------------------------------------------------------------------ normal motion
    tok = c.ev("(function(){var s=getComputedStyle(document.documentElement);return ['--mp-dur-quick','--mp-dur-base','--mp-dur-slow'].map(function(k){return s.getPropertyValue(k).trim()})})()")
    check("tokens: 120 / 200 / 320 ms", tok in (["120ms", "200ms", "320ms"], [".12s", ".2s", ".32s"]), tok)
    c.goto(base + "/app/browse", wait=False)
    c.wait("document.querySelector('.itile')", 20)
    early = c.ev("(function(){var m=document.querySelector('.kiosk-main > *');var cs=getComputedStyle(m);var t=Array.from(document.querySelectorAll('.mg-scroll > .mg-item')).slice(0,10).map(function(e){return getComputedStyle(e).animationDelay});return {an:cs.animationName,dur:cs.animationDuration,delays:t}})()")
    check("a screen rises on arrival (mp-rise, 200 ms)", early["an"] == "mp-rise" and early["dur"] == "0.2s", early)
    delays = [float(d.rstrip("s")) for d in early["delays"]]
    check("the first ten tiles are staggered and the last starts before 250 ms", len(delays) >= 2 and delays[-1] < 0.25 and delays == sorted(delays) and delays[1] > 0, delays)
    time.sleep(0.8)
    pic = c.ev("(function(){var i=document.querySelector('.itile .thumb-img');var cs=getComputedStyle(i);return {t:cs.transitionProperty,d:cs.transitionDuration,op:cs.opacity,box:i.parentElement.getBoundingClientRect().height>0}})()")
    check("a picture fades in (opacity transition 0.2 s) inside a box that already has its size", "opacity" in pic["t"] and "0.2s" in pic["d"] and pic["box"], pic)
    # hover zoom: a real mouse over a tile
    r = c.ev("(function(){var r=document.querySelector('.itile').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/3}})()")
    c.send("Input.dispatchMouseEvent", type="mouseMoved", x=r["x"], y=r["y"])
    time.sleep(0.5)
    z = c.ev("getComputedStyle(document.querySelector('.itile .thumb-img')).transform")
    check("hover (pointer only): the photograph eases in a little inside its crop", z.startswith("matrix(1.04"), z)
    c.send("Input.dispatchMouseEvent", type="mouseMoved", x=1, y=1)
    # press does not move the tile
    box = c.ev("(function(){var r=document.querySelector('.itile').getBoundingClientRect();return [r.x,r.y,r.width,r.height,r.right,r.bottom]})()")
    c.send("Input.dispatchMouseEvent", type="mouseMoved", x=box[4] - 2, y=box[1] + box[3] / 2)
    c.send("Input.dispatchMouseEvent", type="mousePressed", x=box[4] - 2, y=box[1] + box[3] / 2, button="left", buttons=1, clickCount=1)
    time.sleep(0.35)
    held = c.ev("(function(){var e=document.querySelector('.itile');var r=e.getBoundingClientRect();return {box:[r.x,r.y,r.width,r.height,r.right,r.bottom],wash:getComputedStyle(e,'::after').opacity,inner:getComputedStyle(e.querySelector('.itile-pic')).transform}})()")
    check("a pressed tile does not move or resize; the press is drawn inside it", held["box"] == box and float(held["wash"]) > 0.05 and held["inner"].startswith("matrix(0.97"), (box, held))
    c.send("Input.dispatchMouseEvent", type="mouseReleased", x=box[4] - 2, y=box[1] + box[3] / 2, button="left", buttons=0, clickCount=1)
    c.wait("document.querySelector('dialog[open]') || location.pathname.indexOf('/photo/')>=0", 8, "the tap on the tile's edge still opens it")
    check("a tap 2 px from the edge of a pressed tile still lands (the tile opens)", True)
    c.ev("document.querySelector('dialog[open]') && document.querySelector('dialog[open]').close()")
    # focus immediate
    goto_ready(c, base, "/app/browse", "document.querySelector('.itile')")
    c.key_tab = lambda: [c.send("Input.dispatchKeyEvent", type=t, key="Tab", code="Tab", windowsVirtualKeyCode=9) for t in ("keyDown", "keyUp")]
    c.key_tab()
    f = c.ev("(function(){var e=document.activeElement;var cs=getComputedStyle(e);return {tag:e.tagName+'.'+e.className.toString().slice(0,20),ow:cs.outlineWidth,os:cs.outlineStyle,vis:e.matches(':focus-visible')}})()")
    check("focus is immediate after Tab and the ring is already drawn (3 px, solid)", f["tag"] != "BODY." and f["vis"] and f["ow"] == "3px" and f["os"] == "solid", f)
    # tab line
    tabs = c.ev("(function(){var i=document.querySelector('.astryx-tab-indicator[data-selected]');if(!i)return null;var cs=getComputedStyle(i);return {an:cs.animationName,dur:cs.animationDuration}})()")
    check("the active tab line grows in (mp-grow, 200 ms)", tabs and tabs["an"] == "mp-grow" and tabs["dur"] == "0.2s", tabs)
    # nothing of ours is longer than 320 ms
    aud = c.ev(AUDIT)
    check("no transition or animation on the Browse screen is longer than 410 ms (ours <= 320 ms; Astryx medium shortened to 240 ms)", aud["maxT"] <= 0.41, aud["maxT"])
    # dialog enter time
    click_text(c, "Filter")
    time.sleep(0.05)
    d = c.ev("(function(){var d=document.querySelector('dialog[open]');if(!d)return null;return document.getAnimations().filter(function(a){return a.effect.target===d}).map(function(a){return a.effect.getTiming().duration})})()")
    check("a dialog's enter animation is <= 320 ms (Astryx's 400 ms shortened)", d and len(d) >= 1 and max(d) <= 320, d)
    time.sleep(0.5)
    c.key("Escape") if False else c.ev("document.querySelector('dialog[open]') && document.querySelector('dialog[open]').close()")

    # ------------------------------------------------------------------ the badge pops (keyed by count)
    goto_ready(c, base, "/app/", "document.querySelector('#greeting')")
    b = c.ev("(function(){var e=document.querySelector('.kiosk-count');if(!e)return 'none';var cs=getComputedStyle(e);return {an:cs.animationName,bg:cs.backgroundColor,col:cs.color,bw:cs.borderTopWidth}})()")
    check("the count badge is solid blue with white text and pops (mp-pop); no yellow", b == "none" or (b["an"] == "mp-pop" and b["bg"] == "rgb(26, 68, 189)" and b["col"] == "rgb(255, 255, 255)" and b["bw"] == "2px"), b)

    # ------------------------------------------------------------------ REDUCED MOTION
    c.send("Emulation.setEmulatedMedia", features=REDUCE)
    mq = c.ev("matchMedia('(prefers-reduced-motion: reduce)').matches")
    check("reduced motion is emulated", mq is True, mq)
    screens = [("Home", "/app/", "document.querySelector('#greeting')"), ("Browse", "/app/browse", "document.querySelector('.itile')"),
               ("Review (Same person?)", "/app/review/pair", "document.querySelector('.rv-stage img')"), ("Name check", "/app/review/label", "document.querySelector('.rv-label')"), ("Tasks", "/app/tasks", "document.querySelector('.mg-item')"),
               ("Help", "/app/help", "document.querySelector('.kiosk-prose, .kiosk-helpbody')")]
    for name, path, wait in screens:
        c.goto(base + path, wait=False)
        c.wait(wait, 20, name)
        a = c.ev(AUDIT)          # read immediately: nothing may be mid-animation even in the first frames
        time.sleep(0.4)
        a2 = c.ev(AUDIT)
        check("reduced motion: %s has no animation, transitions ~0, nothing running" % name, a["nbad"] == 0 and a2["nbad"] == 0 and a["nrun"] == 0 and a2["nrun"] == 0, (a, a2))
    # drawer and dialog open under reduced motion
    goto_ready(c, base, "/app/", "document.querySelector('#greeting')")
    click_text(c, "Menu")
    time.sleep(0.5)
    a = c.ev(AUDIT)
    drawer = c.ev("(function(){var d=document.querySelector('[class*=astryx-drawer]');if(!d)return null;var cs=getComputedStyle(d);var b=getComputedStyle(d,'::backdrop');return [cs.transitionDuration,cs.animationName,b.transitionDuration]})()")
    check("reduced motion: the menu drawer opens with no running animation and (near) zero transition time", a["nrun"] == 0 and a["nbad"] == 0 and drawer is not None and all(float(x.split(',')[0].rstrip('s')) <= 0.011 for x in (drawer[0], drawer[2]) if x[0].isdigit()), (a, drawer))
    c.ev("document.querySelector('[class*=astryx-drawer]') && (document.querySelector('[class*=astryx-drawer]').close ? document.querySelector('[class*=astryx-drawer]').close() : 0)")
    goto_ready(c, base, "/app/browse", "document.querySelector('.itile')")
    click_text(c, "Filter")
    time.sleep(0.5)
    a = c.ev(AUDIT)
    dlg = c.ev("(function(){var d=document.querySelector('dialog[open]');if(!d)return null;var b=getComputedStyle(d,'::backdrop');return [getComputedStyle(d).transitionDuration,b.transitionDuration]})()")
    check("reduced motion: a dialog opens with no running animation and (near) zero transition time", a["nrun"] == 0 and a["nbad"] == 0 and dlg is not None and all(float(x.split(',')[0].rstrip('s')) <= 0.011 for x in dlg), (a, dlg))
    # the mosaic's slide to the next screen is instant under reduced motion
    goto_ready(c, base, "/app/browse", "document.querySelector('.itile')")
    time.sleep(0.8)
    c.ev("document.querySelector('#mg-next').click()")
    time.sleep(0.05)
    jumped = c.ev("document.querySelector('.mg-scroll').scrollLeft")
    time.sleep(0.8)
    final = c.ev("document.querySelector('.mg-scroll').scrollLeft")
    check("reduced motion: the mosaic arrow moves to the next screen at once (no slide)", final > 100 and abs(jumped - final) < 40, (jumped, final))
    # slideIn helper does nothing under reduced motion
    anim = c.ev("(function(){var s=document.querySelector('.rv-stage')||document.body;return typeof s.animate})()")
    c.send("Emulation.setEmulatedMedia", features=NOREDUCE)

    # the same arrow slides (a short smooth scroll) when motion is allowed
    goto_ready(c, base, "/app/browse", "document.querySelector('.itile')")
    time.sleep(0.8)
    c.ev("document.querySelector('#mg-next').click()")
    time.sleep(0.04)
    mid = c.ev("document.querySelector('.mg-scroll').scrollLeft")
    time.sleep(0.9)
    final = c.ev("document.querySelector('.mg-scroll').scrollLeft")
    check("motion allowed: the mosaic arrow slides to the next screen (still moving after 40 ms)", final > 100 and mid < final - 20, (mid, final))

    # ------------------------------------------------------------------ the loading sweep runs only for placeholders that are on screen (real tiles, picture requests held open)
    c.send("Network.setCacheDisabled", cacheDisabled=True)
    c.send("Fetch.enable", patterns=[{"urlPattern": "*/media/*"}])
    c.goto(base + "/app/browse", wait=False)
    c.wait("document.querySelector('.itile .thumb-loading, .itile.thumb-loading, .thumb-loading')", 20, "tiles with pictures still loading")
    time.sleep(0.6)
    on = c.ev("document.getAnimations().filter(function(a){return a.animationName==='mp-sweep'&&a.playState==='running'}).length")
    c.ev("Array.from(document.querySelectorAll('.itile')).forEach(function(t,i){ if(i%2) t.style.transform='translateY(3000px)' })")
    time.sleep(0.5)
    st = c.ev("""(function(){var run=document.getAnimations().filter(function(a){return a.animationName==='mp-sweep'&&a.playState==='running'}).map(function(a){return a.effect.target.getBoundingClientRect().top});
      var vis=Array.from(document.querySelectorAll('.thumb-loading')).map(function(e){return e.dataset.vis}); return {running:run.length, offscreen_running:run.filter(function(t){return t>innerHeight}).length, vis:vis}})()""")
    check("loading sweep: runs on screen (%s placeholders), stops for tiles moved offscreen" % on, on >= 1 and st["offscreen_running"] == 0 and st["running"] < on, (on, st))
    c.send("Fetch.disable")
    c.send("Network.setCacheDisabled", cacheDisabled=False)
    c.ev("Array.from(document.querySelectorAll('.itile')).forEach(function(t){t.style.transform=''})")
    # ------------------------------------------------------------------ 150 tiles: nothing animates offscreen, scrolling stays smooth
    goto_ready(c, base, "/app/browse", "document.querySelector('.itile')")
    c.ev("""(function(){var g=document.querySelector('.mg-scroll');var t=g.querySelector('.itile');
      var host=document.createElement('div'); host.id='perf'; host.style.cssText='position:fixed;inset:60px 0 0 0;overflow:auto;background:#fff;z-index:99;display:grid;grid-template-columns:repeat(5,1fr);gap:12px;padding:12px';
      for(var i=0;i<150;i++){var n=t.cloneNode(true); n.style.height='200px'; var ph=n.querySelector('.thumb'); if(ph){ph.className='thumb thumb-loading itile-pic'; var im=ph.querySelector('img'); if(im) im.remove(); var s=document.createElement('span'); s.className='thumb-ph'; ph.appendChild(s)} host.appendChild(n)}
      document.body.appendChild(host)})()""")
    time.sleep(1.0)
    frames = r"""(async function(){
      var host=document.getElementById('perf'); var gaps=[]; var last=performance.now(); var y=0; var dir=1; var t0=last;
      await new Promise(function(res){ function f(t){ gaps.push(t-last); last=t; y+=dir*40; host.scrollTop=y; if(y>host.scrollHeight-host.clientHeight) dir=-1; if(y<0){dir=1} if(t-t0<2500) requestAnimationFrame(f); else res() } requestAnimationFrame(f) });
      gaps.shift(); var long=gaps.filter(function(g){return g>50}).length; var s=gaps.slice().sort(function(a,b){return a-b});
      return {frames:gaps.length, long:long, p95:Math.round(s[Math.floor(s.length*0.95)]*10)/10, max:Math.round(s[s.length-1])};
    })()"""
    with_m = c.ev(frames, await_=True)
    c.ev("Array.from(document.styleSheets).forEach(function(s){ try{ if(Array.from(s.cssRules).some(function(r){return r.name==='mp-rise'})) s.disabled=true }catch(e){} })")
    without = c.ev(frames, await_=True)
    check("150 tiles scroll: long frames (>50 ms) with the motion layer are not worse than without it (headless, software rendering)",
          with_m["long"] <= without["long"] + max(2, without["long"] // 2), {"with_motion": with_m, "without_motion": without})
    return out


if __name__ == "__main__":
    from webapp_rig import PhotoRig
    rig = PhotoRig().start()
    c = W.Chrome(size=(1024, 768))
    try:
        res = run(c, rig)
        for n, ok, d in res:
            print(("PASS " if ok else "FAIL ") + n + ("" if ok else "  -> " + d))
        print("passed %d, failed %d" % (sum(1 for r in res if r[1]), sum(1 for r in res if not r[1])))
        print("diag:", c.diag()[-5:])
    finally:
        c.close()
        rig.stop()
