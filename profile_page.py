"""
profile_page.py
---------------
The "Profile" page: an animated profile built from profile.json, a resume download
for visitors, and an owner-only editor that can rebuild the profile from an uploaded
resume.

Everything about the person lives in profile.json, so the easiest edits are:
  * on the site: open Profile, then "Edit my profile" (needs PROFILE_PASSWORD in Secrets)
  * by hand: edit profile.json on GitHub

Secrets used (Streamlit: Settings -> Secrets), all optional:
  PROFILE_PASSWORD  turns on the editor
  GITHUB_TOKEN      lets "Save" write profile.json and resume.pdf straight to GitHub
  GITHUB_REPO       defaults to "Vamsimuppa/AI-Data-Dashboard"
  GITHUB_BRANCH     defaults to "main"
  GROQ_API_KEY / ANTHROPIC_API_KEY   the AI that reads the resume
"""

import base64
import copy
import hmac
import html
import io
import json
import os
import re
import uuid
from datetime import date
from pathlib import Path

import requests
import streamlit as st

from ai_helper import ask_ai, current_api_key

HERE = Path(__file__).parent
PROFILE_FILE = HERE / "profile.json"
RESUME_FILE = "resume.pdf"


def _secret(name: str, default: str | None = None) -> str | None:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return os.getenv(name) or default


# ------------------------------------------------------------------ data
def load_profile() -> dict:
    try:
        return json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"name": "Your name", "roles": [], "stats": [], "experience": [], "skills": [],
                "education": [], "projects": [], "certs": []}


def _https(u) -> str:
    u = str(u or "").strip()
    return u if u.lower().startswith("https://") else ""


def _list(x):
    return x if isinstance(x, list) else []


# ------------------------------------------------------------------ the animated page
CSS = """
<style>
.ddt-pf{--pf-acc:#2f54eb;--pf-a1:#2f54eb;--pf-a2:#8b5cf6;--pf-a3:#14b8a6;
  --pf-line:rgba(127,127,127,.24);--pf-card:rgba(127,127,127,.06);--pf-muted:color-mix(in srgb,currentColor 62%,transparent);
  font-family:"Inter",system-ui,-apple-system,"Segoe UI",sans-serif;line-height:1.55}
.ddt-pf *{box-sizing:border-box}
.ddt-pf h1,.ddt-pf h2,.ddt-pf h3{font-family:"Syne","Inter",system-ui,sans-serif;letter-spacing:-.02em;margin:0;padding:0;scroll-margin-top:80px}
.ddt-pf .hero{position:relative;overflow:hidden;border-radius:22px;padding:44px 36px 36px;isolation:isolate;border:1px solid var(--pf-line)}
.ddt-pf .aur{position:absolute;inset:-25% -10%;z-index:-1;pointer-events:none}
.ddt-pf .aur i{position:absolute;width:38vmax;height:38vmax;border-radius:50%;filter:blur(70px);opacity:.32;animation:pfDrift 18s ease-in-out infinite alternate}
.ddt-pf .aur i:nth-child(1){background:var(--pf-a1);left:-10%;top:-35%}
.ddt-pf .aur i:nth-child(2){background:var(--pf-a2);right:-12%;top:-15%;animation-duration:22s;animation-delay:-6s}
.ddt-pf .aur i:nth-child(3){background:var(--pf-a3);left:30%;top:45%;animation-duration:26s;animation-delay:-12s}
@keyframes pfDrift{0%{transform:translate(0,0) scale(1)}50%{transform:translate(5vmax,3vmax) scale(1.12)}100%{transform:translate(-4vmax,6vmax) scale(.94)}}
.ddt-pf .top{display:flex;gap:28px;align-items:center;flex-wrap:wrap}
.ddt-pf .top > .txt{flex:1 1 320px;min-width:0}
.ddt-pf .ava{position:relative;width:140px;height:140px;flex:none;border-radius:50%;padding:5px}
.ddt-pf .ava::before{content:"";position:absolute;inset:0;border-radius:50%;background:conic-gradient(from 0deg,var(--pf-a1),var(--pf-a2),var(--pf-a3),var(--pf-a1));animation:pfSpin 6s linear infinite}
.ddt-pf .ava-in{position:relative;width:100%;height:100%;border-radius:50%;display:grid;place-items:center;overflow:hidden;
  background:#fff;color:#2f54eb;font:800 2.6rem/1 "Syne",system-ui,sans-serif}
.ddt-pf .ava-in img{width:100%;height:100%;object-fit:cover}
@keyframes pfSpin{to{transform:rotate(360deg)}}
.ddt-pf .badge{display:inline-flex;align-items:center;gap:8px;font:500 .78rem/1.3 ui-monospace,Menlo,monospace;border:1px solid var(--pf-line);border-radius:999px;padding:5px 12px;background:var(--pf-card)}
.ddt-pf .badge i{width:8px;height:8px;border-radius:50%;background:#22a565;box-shadow:0 0 0 3px rgba(34,165,101,.25);flex:none}
.ddt-pf .name{font-weight:800;font-size:clamp(2.2rem,5.5vw,4rem);line-height:1.04;margin:12px 0 8px}
.ddt-pf .name .w{display:inline-block;white-space:nowrap}
.ddt-pf.js .name .ch{display:inline-block;opacity:0;transform:translateY(.5em) rotate(4deg);animation:pfRise .7s cubic-bezier(.2,.8,.2,1) forwards;animation-delay:calc(var(--i) * 28ms)}
@keyframes pfRise{to{opacity:1;transform:none}}
.ddt-pf .role{font:500 clamp(1rem,2vw,1.2rem)/1.5 ui-monospace,Menlo,monospace;color:var(--pf-acc);min-height:1.6em;margin:0}
.ddt-pf .caret{display:inline-block;width:.55em;height:1.1em;background:var(--pf-acc);vertical-align:-.18em;margin-left:2px;animation:pfBlink 1s steps(1) infinite}
@keyframes pfBlink{50%{opacity:0}}
.ddt-pf .line{font-size:1.1rem;max-width:58ch;margin:16px 0 14px}
.ddt-pf .meta{display:flex;gap:8px 18px;flex-wrap:wrap;color:var(--pf-muted);font-size:.93rem;margin-bottom:18px}
.ddt-pf .cta{display:flex;gap:10px;flex-wrap:wrap}
.ddt-pf .btn{display:inline-flex;align-items:center;gap:6px;padding:10px 18px;border-radius:10px;font-weight:600;font-size:.94rem;text-decoration:none!important;border:1px solid var(--pf-line);color:inherit!important;background:var(--pf-card);transition:transform .15s}
.ddt-pf .btn.pri{background:var(--pf-acc);border-color:var(--pf-acc);color:#fff!important}
.ddt-pf .btn:hover{transform:translateY(-2px)}
.ddt-pf .sec{margin-top:44px}
.ddt-pf .sec-h{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap;margin-bottom:18px}
.ddt-pf .sec-h h2{font-size:clamp(1.5rem,3vw,2rem);font-weight:700}
.ddt-pf .lab{font:500 .72rem/1 ui-monospace,Menlo,monospace;letter-spacing:.08em;text-transform:uppercase;color:var(--pf-muted)}
.ddt-pf .card{background:var(--pf-card);border:1px solid var(--pf-line);border-radius:16px;padding:20px 22px;min-width:0}
.ddt-pf .stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.ddt-pf .stat{position:relative;overflow:hidden}
.ddt-pf .stat::after{content:"";position:absolute;left:0;right:0;bottom:0;height:3px;background:linear-gradient(90deg,var(--pf-a1),var(--pf-a2),var(--pf-a3));transform:scaleX(1);transform-origin:left;transition:transform 1.2s cubic-bezier(.2,.8,.2,1) .2s}
.ddt-pf.js .stat:not(.in)::after{transform:scaleX(0)}
.ddt-pf .big{font:800 clamp(1.8rem,3.6vw,2.5rem)/1.05 "Syne",system-ui,sans-serif;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.ddt-pf .big em{font-style:normal;color:var(--pf-acc)}
.ddt-pf .stat p{margin:8px 0 0;color:var(--pf-muted);font-size:.92rem}
.ddt-pf .about{display:grid;grid-template-columns:1.5fr 1fr;gap:30px;align-items:start}
.ddt-pf .about p{margin:0 0 12px;font-size:1.04rem;line-height:1.75}
.ddt-pf .quick{padding:4px 0}
.ddt-pf .quick div{display:flex;justify-content:space-between;gap:12px;padding:11px 18px;border-bottom:1px solid var(--pf-line)}
.ddt-pf .quick div:last-child{border-bottom:0}
.ddt-pf .quick span{color:var(--pf-muted);font-size:.9rem}
.ddt-pf .quick b{text-align:right;overflow-wrap:anywhere}
.ddt-pf .tl{position:relative;list-style:none;margin:0;padding:0 0 0 32px}
.ddt-pf .tl::before{content:"";position:absolute;left:8px;top:6px;bottom:6px;width:2px;background:linear-gradient(var(--pf-a1),var(--pf-a2),var(--pf-a3));transform-origin:top;transition:transform 1.6s cubic-bezier(.2,.8,.2,1)}
.ddt-pf.js .tl:not(.in)::before{transform:scaleY(0)}
.ddt-pf .tl > li{position:relative;margin:0 0 18px;padding:0}
.ddt-pf .tl > li::before{content:"";position:absolute;left:-30px;top:24px;width:14px;height:14px;border-radius:50%;background:var(--pf-acc);border:3px solid color-mix(in srgb,var(--pf-acc) 35%,transparent);background-clip:padding-box;box-shadow:0 0 0 5px rgba(47,84,235,.16)}
.ddt-pf .job-h{display:flex;justify-content:space-between;gap:4px 14px;flex-wrap:wrap;align-items:baseline}
.ddt-pf .job-h h3{font-size:1.2rem}
.ddt-pf .job-h h3 span{color:var(--pf-acc)}
.ddt-pf .when{font:500 .78rem/1.4 ui-monospace,Menlo,monospace;color:var(--pf-muted)}
.ddt-pf .where{color:var(--pf-muted);font-size:.9rem;margin:2px 0 8px}
.ddt-pf .job ul{margin:0;padding-left:20px}
.ddt-pf .job li{margin:0 0 5px;font-size:.95rem}
.ddt-pf .skills{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.ddt-pf .skills h3{font-size:1rem;margin-bottom:10px}
.ddt-pf .chips{display:flex;flex-wrap:wrap;gap:8px}
.ddt-pf .chip{border:1px solid var(--pf-line);border-radius:999px;padding:5px 12px;font-size:.86rem;transition:border-color .2s,color .2s}
.ddt-pf .chip:hover{border-color:var(--pf-acc);color:var(--pf-acc)}
.ddt-pf.js .card:not(.in) .chip{opacity:0;transform:scale(.6)}
.ddt-pf.js .card.in .chip{animation:pfPop .45s cubic-bezier(.3,1.4,.5,1) both;animation-delay:calc(var(--i) * 45ms)}
@keyframes pfPop{from{opacity:0;transform:scale(.6)}to{opacity:1;transform:none}}
.ddt-pf .grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.ddt-pf .deg .yr{font:500 .76rem/1.4 ui-monospace,Menlo,monospace;color:var(--pf-acc)}
.ddt-pf .deg h3{font-size:1.02rem;line-height:1.35;margin:6px 0 4px;font-family:"Inter",system-ui,sans-serif;font-weight:700;letter-spacing:0}
.ddt-pf .deg p{margin:0;color:var(--pf-muted);font-size:.9rem}
.ddt-pf .deg b{display:block;margin-top:8px;font-size:.88rem}
.ddt-pf .proj{transition:transform .25s ease,border-color .25s;transform:perspective(800px) rotateX(var(--rx,0deg)) rotateY(var(--ry,0deg))}
.ddt-pf .proj:hover{border-color:var(--pf-acc)}
.ddt-pf .proj h3{font-size:1.15rem;margin-bottom:6px}
.ddt-pf .proj p{margin:0 0 10px;color:var(--pf-muted);font-size:.93rem}
.ddt-pf .proj a{font-weight:600;font-size:.9rem;color:var(--pf-acc)!important}
.ddt-pf .tags{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
.ddt-pf .tag{font:500 .72rem/1 ui-monospace,Menlo,monospace;background:rgba(47,84,235,.12);color:var(--pf-acc);padding:4px 9px;border-radius:6px}
.ddt-pf .certs{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px}
.ddt-pf .cert{border:1px solid var(--pf-line);background:var(--pf-card);border-radius:12px;padding:9px 14px;font-size:.9rem}
.ddt-pf .cert::before{content:"✓ ";color:#22a565;font-weight:700}
.ddt-pf.js .rv{opacity:0;transform:translateY(22px);transition:opacity .7s ease,transform .7s cubic-bezier(.2,.8,.2,1)}
.ddt-pf.js .rv.in{opacity:1;transform:none}
@media (max-width:860px){.ddt-pf .about{grid-template-columns:1fr}.ddt-pf .stats,.ddt-pf .grid3{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:560px){.ddt-pf .stats,.ddt-pf .grid3,.ddt-pf .skills{grid-template-columns:1fr}.ddt-pf .hero{padding:30px 18px 24px}.ddt-pf .ava{width:110px;height:110px}}
@media (prefers-reduced-motion:reduce){.ddt-pf .aur i,.ddt-pf .ava::before,.ddt-pf .caret{animation:none}
  .ddt-pf.js .rv,.ddt-pf.js .name .ch,.ddt-pf.js .card .chip{opacity:1!important;transform:none!important;animation:none!important;transition:none}
  .ddt-pf.js .tl::before,.ddt-pf.js .stat::after{transform:none!important}}
</style>
"""

JS = """
<script>
(function(){
  var root=document.getElementById('%ROOT%'); if(!root||root.dataset.ready)return; root.dataset.ready=1;
  var reduce=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
  root.classList.add('js');
  // typing titles
  var roles=JSON.parse(root.dataset.roles||'[]'), out=root.querySelector('.role b');
  if(out&&roles.length){
    if(reduce){out.textContent=roles.join(' · ');}
    else{var r=0,c=0,del=false;(function tick(){if(!root.isConnected)return;var w=roles[r%roles.length];
      if(!del){c++;out.textContent=w.slice(0,c);if(c>=w.length){del=true;return setTimeout(tick,1600);}}
      else{c--;out.textContent=w.slice(0,c);if(c<=0){del=false;r++;}}
      setTimeout(tick,del?35:70);})();}
  }
  function count(el){var to=parseFloat(el.dataset.to);if(isNaN(to)||reduce)return;var dec=(String(el.dataset.to).split('.')[1]||'').length,t0=null;
    (function step(t){if(!t0)t0=t;var k=Math.min(1,(t-t0)/1400),e=1-Math.pow(1-k,3);el.textContent=(to*e).toFixed(dec);if(k<1)requestAnimationFrame(step);})(performance.now());}
  var els=[].slice.call(root.querySelectorAll('.rv,.tl,.stat,.card'));
  if(reduce||!('IntersectionObserver' in window)){els.forEach(function(e){e.classList.add('in');});}
  else{var io=new IntersectionObserver(function(en){en.forEach(function(x){if(!x.isIntersecting)return;var el=x.target;io.unobserve(el);
      var sib=[].slice.call(el.parentNode.children).filter(function(c){return c.classList.contains('rv');}),d=Math.max(0,sib.indexOf(el))*90;
      setTimeout(function(){el.classList.add('in');},d);var n=el.querySelector('.num');if(n&&el.classList.contains('stat'))setTimeout(function(){count(n);},d);});},
      {threshold:.12});
    els.forEach(function(e){io.observe(e);});
    setTimeout(function(){els.forEach(function(e){e.classList.add('in');});},6000); // never leave anything hidden
  }
  if(!reduce)[].forEach.call(root.querySelectorAll('.proj'),function(c){
    c.addEventListener('pointermove',function(e){var b=c.getBoundingClientRect(),x=(e.clientX-b.left)/b.width,y=(e.clientY-b.top)/b.height;
      c.style.setProperty('--ry',((x-.5)*8).toFixed(2)+'deg');c.style.setProperty('--rx',((.5-y)*8).toFixed(2)+'deg');});
    c.addEventListener('pointerleave',function(){c.style.setProperty('--rx','0deg');c.style.setProperty('--ry','0deg');});});
})();
</script>
"""


def build_html(p: dict, has_resume: bool) -> str:
    e = html.escape
    root = "pf" + uuid.uuid4().hex[:8]
    name = str(p.get("name") or "")
    i = 0
    words = []
    for w in name.split():
        chars = []
        for ch in w:
            chars.append(f'<span class="ch" style="--i:{i}">{e(ch)}</span>')
            i += 1
        words.append('<span class="w">' + "".join(chars) + "</span>")
    initials = "".join(w[0] for w in name.split()[:2]).upper() or "?"
    photo = str(p.get("photo") or "")
    ava = (f'<img alt="Photo of {e(name)}" src="{photo}">'
           if re.match(r"^data:image/(png|jpe?g|webp);base64,[A-Za-z0-9+/=]+$", photo) else e(initials))
    roles = [str(r) for r in _list(p.get("roles")) if r]
    meta = []
    if p.get("location"):
        meta.append(f"📍 {e(p['location'])}")
    if p.get("email"):
        meta.append(f"✉️ {e(p['email'])}")
    if p.get("phone"):
        meta.append(f"📞 {e(p['phone'])}")
    cta = ['<a class="btn pri" href="#pf-contact">Get in touch</a>']
    if has_resume:
        cta.append('<a class="btn" href="#pf-resume">📄 Download my resume</a>')
    elif _https(p.get("resume")):
        cta.append(f'<a class="btn" href="{e(_https(p["resume"]))}" target="_blank" rel="noopener">📄 My resume ↗</a>')
    for key, label in (("linkedin", "LinkedIn"), ("github", "GitHub")):
        if _https(p.get(key)):
            cta.append(f'<a class="btn" href="{e(_https(p[key]))}" target="_blank" rel="noopener">{label} ↗</a>')

    stats = "".join(
        f'<div class="card stat rv"><div class="big"><em>{e(str(s.get("prefix", "")))}</em>'
        f'<span class="num" data-to="{e(str(s.get("number", "")))}">{e(str(s.get("number", "")))}</span>'
        f'<em>{e(str(s.get("suffix", "")))}</em></div><p>{e(str(s.get("label", "")))}</p></div>'
        for s in _list(p.get("stats")) if isinstance(s, dict))
    about = "".join(f"<p>{e(par.strip())}</p>" for par in re.split(r"\n\s*\n", str(p.get("about") or "")) if par.strip())
    exp = _list(p.get("experience"))
    edu = _list(p.get("education"))
    quick = [("Based in", p.get("location")), ("Most recent", f"{exp[0].get('role', '')} · {exp[0].get('company', '')}" if exp else ""),
             ("Studying", edu[0].get("degree") if edu else ""),
             ("Open to", re.sub(r"(?i)^open to\s*", "", str(p.get("status") or "")))]
    quick_html = "".join(f"<div><span>{e(k)}</span><b>{e(str(v))}</b></div>" for k, v in quick if v)
    jobs = "".join(
        f'<li class="rv"><div class="card job"><div class="job-h"><h3>{e(str(j.get("role", "")))} <span>· {e(str(j.get("company", "")))}</span></h3>'
        f'<span class="when">{e(str(j.get("dates", "")))}</span></div><div class="where">{e(str(j.get("place", "")))}</div><ul>'
        + "".join(f"<li>{e(str(pt))}</li>" for pt in _list(j.get("points")) if pt) + "</ul></div></li>"
        for j in exp if isinstance(j, dict))
    skills = "".join(
        f'<div class="card"><h3>{e(str(g.get("group", "")))}</h3><div class="chips">'
        + "".join(f'<span class="chip" style="--i:{k}">{e(str(s))}</span>' for k, s in enumerate(_list(g.get("items"))) if s)
        + "</div></div>" for g in _list(p.get("skills")) if isinstance(g, dict))
    degs = "".join(
        f'<div class="card deg rv"><span class="yr">{e(str(d.get("years", "")))}</span><h3>{e(str(d.get("degree", "")))}</h3>'
        f'<p>{e(str(d.get("school", "")))}</p>' + (f'<b>{e(str(d["note"]))}</b>' if d.get("note") else "") + "</div>"
        for d in edu if isinstance(d, dict))
    projs = "".join(
        f'<div class="card proj rv"><h3>{e(str(pr.get("name", "")))}</h3><p>{e(str(pr.get("text", "")))}</p>'
        + (f'<a href="{e(_https(pr.get("link")))}" target="_blank" rel="noopener">Open project ↗</a>' if _https(pr.get("link")) else "")
        + '<div class="tags">' + "".join(f'<span class="tag">{e(str(t))}</span>' for t in _list(pr.get("tags")) if t) + "</div></div>"
        for pr in _list(p.get("projects")) if isinstance(pr, dict))
    certs = "".join(f'<span class="cert">{e(str(c))}</span>' for c in _list(p.get("certs")) if c)
    roles_attr = e(json.dumps(roles))

    page = f"""
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Syne:wght@700;800&family=Inter:wght@400;500;600;700&display=swap">
{CSS}
<div class="ddt-pf" id="{root}" data-roles="{roles_attr}">
  <div class="hero">
    <div class="aur" aria-hidden="true"><i></i><i></i><i></i></div>
    <div class="top">
      <div class="ava"><div class="ava-in">{ava}</div></div>
      <div class="txt">
        <span class="badge"><i></i>{e(str(p.get("status") or ""))}</span>
        <h1 class="name" aria-label="{e(name)}">{" ".join(words)}</h1>
        <p class="role"><b>{e(roles[0]) if roles else ""}</b><span class="caret" aria-hidden="true"></span></p>
      </div>
    </div>
    <p class="line">{e(str(p.get("line") or ""))}</p>
    <div class="meta">{"".join(f"<span>{m}</span>" for m in meta)}</div>
    <div class="cta">{"".join(cta)}</div>
  </div>
  {f'<div class="sec"><div class="sec-h"><h2>Impact in numbers</h2><span class="lab">From my work</span></div><div class="stats">{stats}</div></div>' if stats else ""}
  <div class="sec"><div class="sec-h"><h2>About me</h2><span class="lab">Business + data + AI</span></div>
    <div class="about"><div class="rv">{about}</div><div class="card quick rv">{quick_html}</div></div></div>
  {f'<div class="sec"><div class="sec-h"><h2>Experience</h2><span class="lab">Where I have worked</span></div><ol class="tl">{jobs}</ol></div>' if jobs else ""}
  {f'<div class="sec"><div class="sec-h"><h2>Skills</h2><span class="lab">What I work with</span></div><div class="skills">{skills}</div></div>' if skills else ""}
  {f'<div class="sec"><div class="sec-h"><h2>Education</h2><span class="lab">Degrees</span></div><div class="grid3">{degs}</div></div>' if degs else ""}
  {f'<div class="sec"><div class="sec-h"><h2>Projects &amp; certifications</h2><span class="lab">What I build</span></div><div class="grid3">{projs}</div><div class="certs">{certs}</div></div>' if projs or certs else ""}
</div>
{JS.replace("%ROOT%", root)}
"""
    return page


# ------------------------------------------------------------------ resume -> profile
def resume_text(name: str, data: bytes) -> str:
    low = name.lower()
    if low.endswith(".pdf"):
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join((pg.extract_text() or "") for pg in pdf.pages[:8])
    if low.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(data))
        parts = [para.text for para in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    return data.decode("utf-8", errors="replace")


SHAPE = ('{"name":"","location":"","email":"","linkedin":"","github":"","roles":[""],"line":"","about":"",'
         '"stats":[{"prefix":"","number":"","suffix":"","label":""}],'
         '"experience":[{"role":"","company":"","place":"","dates":"","points":[""]}],'
         '"skills":[{"group":"","items":[""]}],"education":[{"degree":"","school":"","years":"","note":""}],'
         '"projects":[{"name":"","text":"","link":"","tags":[""]}],"certs":[""]}')

PROMPT = """Turn this resume into data for a personal website profile.
Rules: use ONLY facts written in the resume. Never invent employers, dates, numbers, skills or links. Leave a field empty if the resume does not have it. Do not include the phone number.
- roles: 3 or 4 short job titles that fit this person.
- line: one first-person sentence that introduces them, based on their summary.
- about: 2 or 3 short first-person paragraphs, separated by a blank line.
- stats: 3 to 6 of the strongest measurable results in the resume. "number" holds only digits (for example 40), "prefix" and "suffix" hold the rest (for example "~", "%", "M", "B+", " yrs"), "label" is under 10 words. Use [] if the resume has no numbers.
- experience: newest first; "dates" like "Sep 2024 – Feb 2026"; each point is one clear sentence.
- skills: grouped, 3 to 7 groups. education: "note" holds the GPA if given. Links must start with https://.
Reply with only JSON in exactly this shape:
""" + SHAPE + "\n\nRESUME:\n"


def _parse_json(text: str):
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        text = m.group(1)
    a, b = text.find("{"), text.rfind("}")
    return json.loads(text[a:b + 1]) if a >= 0 and b > a else None


def ai_read_resume(text: str) -> tuple[dict | None, str]:
    """(profile data from the AI, who answered or why it failed)."""
    prompt = PROMPT + text[:40000]
    key = _secret("GROQ_API_KEY")
    if key:
        from market_chat import ask_groq
        ans, err = ask_groq([{"role": "system", "content": "You convert resumes into JSON. Reply with JSON only."},
                             {"role": "user", "content": prompt}], key)
        if ans:
            try:
                return _parse_json(ans), "free open-source AI (Groq)"
            except Exception:
                pass
    claude = current_api_key()
    if claude:
        ans, _ = ask_ai(prompt, claude, max_tokens=4000, system="You convert resumes into JSON. Reply with JSON only.")
        if ans:
            try:
                return _parse_json(ans), "Claude"
            except Exception:
                pass
    if not key and not claude:
        return None, "no_key"
    return None, "failed"


def _s(x) -> str:
    return x.strip() if isinstance(x, str) else ""


def _ss(x) -> list[str]:
    return [_s(v) for v in _list(x) if _s(v)]


def merge_resume(p: dict, r: dict) -> dict:
    """New profile = old profile with everything the resume provides replaced.
    Photo, status, phone and the resume file always stay as they are."""
    if not isinstance(r, dict):
        raise ValueError("bad")
    n = copy.deepcopy(p)
    for k in ("name", "location", "email", "line", "about"):
        if _s(r.get(k)):
            n[k] = _s(r[k])
    for k in ("linkedin", "github"):
        if _https(r.get(k)):
            n[k] = _https(r[k])
    if _ss(r.get("roles")):
        n["roles"] = _ss(r["roles"])[:5]
    n["stats"] = [{"prefix": _s(s.get("prefix")), "number": re.sub(r"[^\d.]", "", str(s.get("number", ""))),
                   "suffix": _s(s.get("suffix")), "label": _s(s.get("label"))}
                  for s in _list(r.get("stats")) if isinstance(s, dict) and str(s.get("number", "")).strip() and _s(s.get("label"))][:6]
    exp = [{"role": _s(j.get("role")), "company": _s(j.get("company")), "place": _s(j.get("place")),
            "dates": _s(j.get("dates")), "points": _ss(j.get("points"))}
           for j in _list(r.get("experience")) if isinstance(j, dict) and (_s(j.get("role")) or _s(j.get("company")))]
    n["experience"] = exp
    sk = [{"group": _s(g.get("group")) or "Skills", "items": _ss(g.get("items"))}
          for g in _list(r.get("skills")) if isinstance(g, dict) and _ss(g.get("items"))]
    n["skills"] = sk
    ed = [{"degree": _s(d.get("degree")), "school": _s(d.get("school")), "years": _s(d.get("years")), "note": _s(d.get("note"))}
          for d in _list(r.get("education")) if isinstance(d, dict) and _s(d.get("degree"))]
    n["education"] = ed
    pr = [{"name": _s(x.get("name")), "text": _s(x.get("text")), "link": _https(x.get("link")), "tags": _ss(x.get("tags"))}
          for x in _list(r.get("projects")) if isinstance(x, dict) and _s(x.get("name"))]
    names = {x["name"].lower() for x in pr}
    pr += [x for x in _list(p.get("projects")) if isinstance(x, dict) and _https(x.get("link"))
           and str(x.get("name", "")).lower() not in names]  # keep website projects the resume doesn't mention
    n["projects"] = pr
    n["certs"] = _ss(r.get("certs"))
    if not _s(r.get("name")) and not exp:
        raise ValueError("bad")
    return n


# ------------------------------------------------------------------ saving to GitHub
def _gh(method: str, path: str, **body):
    token = _secret("GITHUB_TOKEN")
    repo = _secret("GITHUB_REPO", "Vamsimuppa/AI-Data-Dashboard")
    branch = _secret("GITHUB_BRANCH", "main")
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    r = requests.get(url, headers=headers, params={"ref": branch}, timeout=20)
    sha = r.json().get("sha") if r.status_code == 200 else None
    if method == "DELETE":
        if not sha:
            return True
        r = requests.delete(url, headers=headers, json={"message": body["message"], "sha": sha, "branch": branch}, timeout=20)
    else:
        payload = {"message": body["message"], "content": base64.b64encode(body["content"]).decode(), "branch": branch}
        if sha:
            payload["sha"] = sha
        r = requests.put(url, headers=headers, json=payload, timeout=30)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"GitHub said {r.status_code}: {r.json().get('message', '') if r.content else ''}")
    return True


# ------------------------------------------------------------------ owner editor
QUICK = ["status", "location", "email", "phone", "linkedin", "github"]


def _sync_widgets(d: dict):
    """Put the profile's values into the edit boxes (after AI fill, undo or a text edit)."""
    for f in QUICK:
        st.session_state["pfw_" + f] = str(d.get(f) or "")
    st.session_state["pfw_roles"] = "\n".join(str(r) for r in _list(d.get("roles")))
    st.session_state["pfw_raw"] = st.session_state["pf_raw_base"] = json.dumps(d, ensure_ascii=False, indent=1)


def _photo_data_url(file) -> str:
    from PIL import Image
    img = Image.open(file).convert("RGB")
    s = min(img.size)
    img = img.crop(((img.width - s) // 2, (img.height - s) // 2, (img.width + s) // 2, (img.height + s) // 2)).resize((320, 320))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def editor(saved: dict):
    pw = _secret("PROFILE_PASSWORD")
    if not pw:
        return
    with st.expander("✏️ Edit my profile (owner only)", expanded=bool(st.session_state.get("pf_owner"))):
        if not st.session_state.get("pf_owner"):
            typed = st.text_input("Password", type="password", key="pf_pw")
            if typed and hmac.compare_digest(typed, pw):
                st.session_state["pf_owner"] = True
                st.rerun()
            elif typed:
                st.error("That password isn't right.")
            return

        draft = st.session_state.setdefault("pf_draft", copy.deepcopy(saved))
        files = st.session_state.setdefault("pf_files", {})  # path -> bytes, or None to delete

        st.markdown("#### 📄 Resume")
        has_file = (HERE / RESUME_FILE).exists() and files.get(RESUME_FILE, b"") is not None
        if files.get(RESUME_FILE):
            st.success(f"New resume ready: **{st.session_state.get('pf_res_name', RESUME_FILE)}** (not saved yet)")
        elif has_file and draft.get("resume_file"):
            st.info("Your site has a resume that visitors can download.")
        else:
            st.caption("No resume on your site yet.")
        up = st.file_uploader("Upload your resume (PDF, Word .docx or .txt)", type=["pdf", "docx", "txt"], key="pf_up")
        fill = st.checkbox("Update my whole profile from it (AI reads it; your photo, status and phone stay the same)",
                           value=True, key="pf_fill")
        c1, c2 = st.columns(2)
        if c1.button("Use this resume", type="primary", disabled=up is None, width="stretch"):
            data = up.getvalue()
            if up.name.lower().endswith(".pdf"):
                files[RESUME_FILE] = data
                st.session_state["pf_res_name"] = up.name
                draft["resume_file"] = RESUME_FILE
            if fill:
                with st.spinner("AI is reading your resume and filling in your profile…"):
                    try:
                        text = resume_text(up.name, data)
                    except Exception:
                        text = ""
                    if len(re.sub(r"\s", "", text)) < 80:
                        st.error("No text could be read from this file. If it's a scanned PDF, upload the Word or text version.")
                    else:
                        result, who = ai_read_resume(text)
                        if who == "no_key":
                            st.error("Add GROQ_API_KEY (free) or ANTHROPIC_API_KEY in Settings → Secrets so AI can read the resume.")
                        elif not result:
                            st.error("AI couldn't read this resume clearly. Try again, or try the PDF version.")
                        else:
                            try:
                                st.session_state["pf_draft"] = merge_resume(draft, result)
                                _sync_widgets(st.session_state["pf_draft"])
                                st.session_state["pf_msg"] = f"Profile updated from your resume by {who}. Check the preview above, then press Save."
                                st.rerun()
                            except ValueError:
                                st.error("AI couldn't find your details in this file. Is it your resume?")
            if not fill and up.name.lower().endswith(".pdf"):
                st.session_state["pf_msg"] = "Resume added. Press Save to put it on your site."
                st.rerun()
            if not up.name.lower().endswith(".pdf"):
                st.info("Visitors can only download a PDF resume. Upload the PDF version too if you want a download button.")
        if c2.button("🗑️ Delete my resume", disabled=not (draft.get("resume_file") or files.get(RESUME_FILE)), width="stretch"):
            files[RESUME_FILE] = None
            draft["resume_file"] = ""
            st.session_state["pf_msg"] = "Resume removed. Press Save to take it off your site."
            st.rerun()
        if st.session_state.get("pf_msg"):
            st.success(st.session_state["pf_msg"])

        st.markdown("#### 🙂 Quick edits")
        if "pfw_email" not in st.session_state:
            _sync_widgets(draft)
        a, b = st.columns(2)
        draft["status"] = a.text_input("Status (green badge)", key="pfw_status")
        draft["location"] = b.text_input("Location", key="pfw_location")
        draft["email"] = a.text_input("Email", key="pfw_email")
        draft["phone"] = b.text_input("Phone (leave empty to hide)", key="pfw_phone")
        draft["linkedin"] = a.text_input("LinkedIn link (https://…)", key="pfw_linkedin")
        draft["github"] = b.text_input("GitHub link (https://…)", key="pfw_github")
        draft["roles"] = [r.strip() for r in st.text_area("Rotating titles (one per line)", key="pfw_roles").splitlines() if r.strip()]
        photo = st.file_uploader("Photo (square looks best)", type=["png", "jpg", "jpeg", "webp"], key="pf_photo")
        if photo is not None and st.session_state.get("pf_photo_name") != photo.name:
            draft["photo"] = _photo_data_url(photo)
            st.session_state["pf_photo_name"] = photo.name
        if draft.get("photo") and st.button("Remove photo"):
            draft["photo"] = ""
            st.session_state["pf_photo_name"] = "(removed)"
            st.rerun()

        with st.expander("Everything else (advanced: edit the text directly)"):
            st.caption("Change anything here (experience, skills, education, projects, numbers), then press Apply.")
            cur = json.dumps(draft, ensure_ascii=False, indent=1)
            if st.session_state.get("pfw_raw") == st.session_state.get("pf_raw_base"):  # not typed in: follow quick edits
                st.session_state["pfw_raw"] = st.session_state["pf_raw_base"] = cur
            raw = st.text_area("Profile data", height=360, key="pfw_raw")
            if st.button("Apply this text"):
                try:
                    st.session_state["pf_draft"] = json.loads(raw)
                    _sync_widgets(st.session_state["pf_draft"])
                    st.rerun()
                except Exception as ex:
                    st.error(f"That text isn't valid: {ex}")

        st.divider()
        s1, s2 = st.columns([1, 1])
        changed = draft != saved or bool(files)
        if s1.button("💾 Save to my site", type="primary", disabled=not changed, width="stretch"):
            if not _secret("GITHUB_TOKEN"):
                st.session_state["pf_manual"] = True
            else:
                try:
                    with st.spinner("Saving to GitHub…"):
                        for path, data in files.items():
                            if data is None:
                                _gh("DELETE", path, message="Remove resume from profile")
                            else:
                                _gh("PUT", path, message="Update resume", content=data)
                        _gh("PUT", "profile.json", message="Update profile",
                            content=json.dumps(draft, ensure_ascii=False, indent=1).encode("utf-8"))
                    for k in ("pf_draft", "pf_files", "pf_msg"):
                        st.session_state.pop(k, None)
                    st.success("Saved! Your app restarts with the new profile in about a minute.")
                except Exception as ex:
                    st.error(f"Saving didn't work: {ex}. Check GITHUB_TOKEN in Secrets.")
        if s2.button("↩️ Undo all changes", disabled=not changed, width="stretch"):
            for k in ("pf_draft", "pf_files", "pf_msg"):
                st.session_state.pop(k, None)
            _sync_widgets(saved)
            st.rerun()
        if st.session_state.get("pf_manual"):
            st.info("To save without a GitHub token: download these files and upload them to your GitHub repo "
                    "(Add file → Upload files → Commit changes). Or add GITHUB_TOKEN in Secrets to save in one click.")
            st.download_button("Download profile.json", json.dumps(draft, ensure_ascii=False, indent=1).encode("utf-8"),
                               "profile.json", "application/json")
            if files.get(RESUME_FILE):
                st.download_button("Download resume.pdf", files[RESUME_FILE], RESUME_FILE, "application/pdf")
            if files.get(RESUME_FILE, b"") is None:
                st.caption("You removed your resume: also delete resume.pdf from GitHub.")


# ------------------------------------------------------------------ page
def page_profile():
    saved = load_profile()
    draft = st.session_state.get("pf_draft") if st.session_state.get("pf_owner") else None
    files = st.session_state.get("pf_files", {}) if draft is not None else {}
    shown = draft if draft is not None else saved
    if draft is not None and (draft != saved or files):
        st.warning("👀 Preview of your unsaved changes. Visitors still see the saved profile.")

    if RESUME_FILE in files:
        resume_bytes = files[RESUME_FILE]
    else:
        f = HERE / RESUME_FILE
        resume_bytes = f.read_bytes() if shown.get("resume_file") and f.exists() else None

    page = build_html(shown, bool(resume_bytes))
    try:
        st.html(page, unsafe_allow_javascript=True)
    except TypeError:  # older Streamlit: show it without animations
        st.html(page)

    st.markdown('<div id="pf-resume"></div>', unsafe_allow_html=True)
    if resume_bytes:
        first = str(shown.get("name") or "resume").split()[0]
        st.download_button(f"📄 Download {first}'s resume (PDF)", resume_bytes,
                           file_name=f"{str(shown.get('name') or 'Resume').replace(' ', '_')}_Resume.pdf",
                           mime="application/pdf", type="primary")

    st.markdown('<div id="pf-contact"></div>', unsafe_allow_html=True)
    with st.container(border=True):
        c1, c2 = st.columns([3, 2], vertical_alignment="center")
        c1.markdown("### Let's talk.\nHiring for a business or data analyst role, or want to build something together? "
                    "Send me an email.")
        if shown.get("email"):
            c2.code(shown["email"], language=None)
        links = [f"[{lab} ↗]({_https(shown.get(k))})" for k, lab in (("linkedin", "LinkedIn"), ("github", "GitHub"))
                 if _https(shown.get(k))]
        if links:
            c2.markdown(" · ".join(links))

    editor(saved)
    st.caption(f"Profile last loaded {date.today():%B %-d, %Y}.")
