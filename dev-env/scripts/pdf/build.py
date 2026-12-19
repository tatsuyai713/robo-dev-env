import sys
if __name__ == '__main__' and sys.argv[1:2] in (['--help'], ['-h']):
    print('リポジトリ直下で python3 dev-env/scripts/pdf/build.py  [文書名 ...]  指定した Markdown を PDF に変換します。省略時は全件です。')
    raise SystemExit(0)

from check import files,Path,re
# Project README templates are checked but are not standalone guides.
templates = {Path('sdk/policy/s1_app'), Path('sdk/policy/duck_app')}
# The READMEs inside an example belong to its source folders: checked, read there, not printed.
files = [p for p in files if p.parent not in templates and Path('sdk/examples') not in p.parents]
import os,html,sys,fitz,shutil,urllib.parse
from playwright.sync_api import sync_playwright
from markdown_it import MarkdownIt
docs=Path("docs/MD")
output=docs.parent/"PDF"
extras={Path(k):output/v for k,v in {'sdk/robot/s1/ros2/README.md': 'Technical/RoboMaster-S1/08-s1-ros2.pdf', 'sdk/sim/learning/s1/README.md': 'Technical/RoboMaster-S1/09-s1-learning.pdf', 'sdk/robot/s1/ros2/robomaster_description/NOTICE.md': 'Technical/RoboMaster-S1/10-s1-description-notice.pdf', 'sdk/robot/s1/ros2/robomaster_msgs/NOTICE.md': 'Technical/RoboMaster-S1/11-s1-msgs-notice.pdf', 'README.md': 'Technical/Environment/08-workspace.pdf', 'dev-env/README.md': 'Technical/Environment/09-dev-env.pdf', 'sdk/README.md': 'Technical/Environment/10-sdk.pdf', 'sdk/robot/README.md': 'Technical/Environment/11-sdk-robot.pdf', 'sdk/sim/README.md': 'Technical/Environment/12-sdk-sim.pdf', 'samples/README.md': 'Technical/Environment/13-samples.pdf', 'dev-env/containers/webtop/README.md': 'Technical/Environment/14-dev-env-containers-webtop.pdf'}.items()}
extras[Path('ci/README.md')] = output/'Technical/Environment/15-ci.pdf'
extras[Path('dev-env/VSCode-WSL.md')] = output/'Technical/Environment/19-vscode-wsl.pdf'
pdfs={p.resolve():(extras[p] if p in extras else output/p.relative_to(docs).with_suffix('.pdf')) for p in files}
css="""
@page{size:A4;margin:18mm 16mm 17mm}
*{box-sizing:border-box}
body{margin:0;width:178mm;font:14px/1.67 'Noto Sans CJK JP',sans-serif;color:#20394e;line-break:strict;overflow-wrap:anywhere}
h1,h2,h3,h4{break-after:avoid;line-height:1.42;color:#163452;margin:1.2em 0 .55em}
h1{font-size:1.8em;letter-spacing:-.04em;margin-top:0;border-top:5px solid var(--a);padding-top:12px}
h2{font-size:1.4em;padding-left:10px;border-left:5px solid var(--a)}
h3,h4{font-size:1.14em;color:var(--a)}
a{color:#116793;text-decoration:none}
p,ol,ul,pre,table,figure{margin:.72em 0}
p,li{orphans:2;widows:2}
li{margin:.33em 0}li::marker{color:var(--a);font-weight:700}ul,ol{padding-left:1.7em}
code{font: .91em/1.43 'DejaVu Sans Mono','Noto Sans CJK JP';color:#184e69;background:#eef4f7;padding:0 .15em;word-break:break-word}
pre{padding:.72em .96em;border-left:3px solid var(--a);background:#edf3f7;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.35;break-inside:avoid}
pre code{font-size:.85em;color:#15354f;padding:0;background:none}
table{border-collapse:collapse;font-size:.91em;width:100%;line-height:1.5}
th,td{padding:.48em .65em;vertical-align:top;text-align:left;border-bottom:1px solid #ccdae2}
th{color:white;background:#1d405e}tr:nth-child(even){background:#eff5f7}tr,figure,.chart,blockquote{break-inside:avoid}
td:first-child{font-weight:500}blockquote{margin:.8em 0;padding:.1em 1em;background:#edf8f6}
img,.chart svg{display:block;width:100%!important;max-width:100%!important;height:auto;max-height:185mm;object-fit:contain}
figcaption{font-size:.86em;color:#48627a;margin:.45em 0}
section{display:flow-root;break-before:page}section:first-child{break-before:auto}section>:first-child{margin-top:0}
strong{color:#123750}hr{border:0;border-top:1px solid #b8cbd7}
"""
md=MarkdownIt('commonmark',{'html':False}).enable(['table','strikethrough'])
def make(p,browser):
 out=pdfs[p.resolve()];g=out.parent.name
 out.parent.mkdir(parents=True,exist_ok=True)
 txt=p.read_text();s=md.render(txt)
 s=s.replace('<blockquote>\n<p><strong>警告｜RoboMaster S1', '<blockquote style="border-left:5px solid #b42318;background:#fff1ed;color:#791c13;font-size:0.94em"><p><strong>警告｜RoboMaster S1')
 title=html.escape(txt.splitlines()[0].strip('# '))
 s=re.sub('<p>(<img [^>]*alt="([^"]*)"[^>]*>)</p>',r'<figure>\1<figcaption>\2</figcaption></figure>',s)
 s=re.sub('<pre><code class="language-mermaid">(.*?)</code></pre>',r'<div class="chart">\1</div>',s,flags=re.S)
 def link(m):
  h=m[1].split('#')[0]
  if ':' in h or not h:return m[0]
  q=Path(os.path.normpath(p.parent/h)).resolve()
  t=pdfs.get(q,q if q.suffix=='.pdf' else None)
  if not t:return 'class="source"'
  return 'href="https://pdf.local/'+os.path.relpath(t.resolve(),output.resolve())+'"'
 s=re.sub('href="([^"]+)"',link,s)
 course=p==docs/'User/RoboMaster-S1/00-start.md'
 book=p.stem.endswith('-workflow')
 fixed=course or book or re.sub(r"^\d+-","",p.stem) in ('robotd-internals','microduck-architecture','development-guide','microduck-development','capacity','s1-architecture','s1-deployment') or p in (docs/"User/README.md",docs/"Technical/README.md")
 if fixed:
  if book:
   s=re.sub(r'(?=<h2>(システム|[AB][1-6]\.|試験結果)|<h3>(記録から|速度指令))','</section><section>',s)
   s=s.replace('</section><section><h2>A4.','<h2>A4.')
   s=s.replace('<table>\n<thead>\n<tr>\n<th>観測ブロック','</section><section><h2>観測ベクトルの配置</h2><table>\n<thead>\n<tr>\n<th>観測ブロック')
   s=s.replace('</section><section><h2>B5.', '<h2>B5.')
  elif p==docs/"User/README.md":s=s.replace("<h2>Microduck","</section><section><h2>Microduck")
  elif p==docs/"Technical/README.md":s=re.sub(r"(?=<h2>(Microduck|RoboMaster S1|開発環境))","</section><section>",s)
  elif course:
   s=s.replace('<h2>', '</section><section><h2>').replace('</section><section><h2>', '<h2>', 1)
  elif p!=docs/'README.md':s=re.sub('(?=<h2>0[2-9])','</section><section>',s)
  s='<section>'+s+'</section>'
 accent='#087869' if g=='Microduck' else '#265fa2' if g=='Environment' else '#a94822'
 if 'lwrcl-workflow' in p.name:accent='#235ea5'
 if p.stem.endswith('lwrcl-yocto'):s='<section>'+s.replace('<h2>Native を','</section><section><h2>Native を')+'</section>'
 page=browser.new_page(viewport={'width':800,'height':1100})
 page.route('http**',lambda r:r.abort())
 page.emulate_media(media='print')
 tmp=work/'page.html'
 tmp.write_text(f'<!doctype html><html lang="ja"><meta charset="utf-8"><base href="{p.parent.resolve().as_uri()}/"><title>{title}</title><style>:root{{--a:{accent}}}'+css+'</style><body>'+s+'</body></html>')
 page.goto(tmp.as_uri())
 if 'class="chart"' in s:
  page.add_script_tag(path=str(Path(__file__).with_name('mermaid.js')))
  page.evaluate("""async()=>{mermaid.initialize({startOnLoad:false,securityLevel:'strict',theme:'base',themeVariables:{fontFamily:'Noto Sans CJK JP',primaryColor:'#eef5fd',primaryTextColor:'#102b48',primaryBorderColor:'#336394',lineColor:'#48627a',clusterBkg:'#eff9f6',clusterBorder:'#75ab9e'},flowchart:{htmlLabels:false,nodeSpacing:20,rankSpacing:25}});let n=0;for(let d of document.querySelectorAll('.chart')){let {svg}=await mermaid.render('chart'+(++n),d.textContent);d.innerHTML=svg}}""")
 dims=page.evaluate("""async()=>{await document.fonts.ready;for(let i of document.images){await i.decode()}return Array.from(document.querySelectorAll('section')).map(e=>{let z=15;while(e.offsetHeight>976 && z>9){z-=.2;e.style.fontSize=z+'px'}return [e.offsetHeight,z.toFixed(1)]})}""")
 head='MICRODUCK   /   B     LWRCL' if 'lwrcl-workflow' in p.name else 'MICRODUCK   /   A     ROBOTD' if 'robotd-workflow' in p.name else g.upper()
 def band(left,right):
  return f'<div style="margin:0 16mm;display:flex;justify-content:space-between;width:100%;color:#456078;font:9px sans-serif;letter-spacing:1px"><span>{left}</span><span>{right}</span></div>'
 # Avoid a separate final sheet for a single link or the end of a paragraph.
 # Leave the explicitly paginated reference sections and notices alone.
 for size in (14, 13.7, 13.4, 13.1):
  if size != 14:
   page.evaluate("size => {document.body.style.fontSize = size + 'px'}", size)
  page.pdf(path=str(work/'temp.pdf'),format='A4',prefer_css_page_size=True,print_background=True,outline=True,display_header_footer=True,header_template=band('SDK RESEARCH' if 'Research' in out.parts else 'TECHNICAL REFERENCE' if 'Technical' in out.parts else 'ROBOT DEVELOPMENT',head),footer_template=band(out.stem,'<span class="pageNumber"></span>   /   <span class="totalPages"></span>'))
  doc=fitz.open(str(work/'temp.pdf'))
  if fixed or len(doc)==1 or size==13.1:
   break
  words=doc[-1].get_text("words")
  if any(140 <= w[3] < 810 for w in words):
   break
  doc.close()
 page.close()
 if course or p.stem=='12-s1-deployment':
  headings=re.findall(r'^## (.+)$',txt,re.M)
  if len(doc)!=len(headings): raise ValueError(f"Expected one page per section in {out}")
  doc.set_toc([[1,heading,i] for i,heading in enumerate(headings,1)])
 for pg in doc:
  pg.set_rotation(0)
  if pg.rect.width >= pg.rect.height: raise ValueError(f"Expected portrait page in {out}")
  for l in pg.get_links():
   if l.get('uri','').startswith('https://pdf.local/'):
    path=output/urllib.parse.unquote(l['uri'].split('pdf.local/')[1])
    l.update(kind=fitz.LINK_GOTOR,file=os.path.relpath(path,out.parent),page=0,to=fitz.Point(0,0))
    pg.update_link(l)
 print(out,len(doc),dims,flush=True)
 dest=work/out.name
 doc.save(dest,garbage=4,deflate=True)
 doc.close();shutil.copyfile(dest,out)
from tempfile import TemporaryDirectory
with TemporaryDirectory() as folder, sync_playwright() as pw:
 work=Path(folder)
 b=pw.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--allow-file-access-from-files'])
 for p in sorted(files,key=lambda p:('-workflow.' not in p.name,str(p))):
  if len(sys.argv)>1 and p.stem not in sys.argv[1:]:continue
  try:make(p,b)
  except Exception as ex:raise RuntimeError(str(p)) from ex
 b.close()
