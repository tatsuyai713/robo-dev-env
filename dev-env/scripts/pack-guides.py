"""Bundle the rendered User, Technical and Research trees with PyMuPDF."""
import sys
if __name__ == '__main__' and sys.argv[1:2] in (['--help'], ['-h']):
    print('リポジトリ直下で python3 dev-env/scripts/pack-guides.py  分類別 PDF と配布用 ZIP を docs/Bundle に出力します。')
    raise SystemExit(0)

from pathlib import Path
import os
import re
import zipfile
import fitz

docs = Path(__file__).resolve().parents[2]/'docs'
base = docs/'PDF'
out = docs/'Bundle'
index = base/'README.pdf'


def listed(group):
    directory = base/group
    source = docs/'MD'/group/'README.md'
    names = re.findall(r'\[PDF\]\(([^)]+)\)', source.read_text())
    paths = [directory/'README.pdf', *((source.parent/n).resolve() for n in names)]
    if len(set(paths)) != len(paths) or set(paths) != set(directory.rglob('*.pdf')):
        raise ValueError(f'Check {source} against rendered files')
    return paths


users = listed('User')
technical = listed('Technical')
research = listed('Research')
all_docs = [index]+users+technical+research+[base/'LICENSES.pdf']
if set(all_docs) != set(base.rglob('*.pdf')):
    raise ValueError('Unclassified PDF')
books = {
    'User/guide.pdf': users,
    'Research/records.pdf': research,
    'Technical/reference.pdf': technical,
    'robot-development.pdf': all_docs,
}
books['User/Microduck.pdf'] = [p for p in users if p.parent.name=='Microduck']
s1_course = base/'User/RoboMaster-S1/00-start.pdf'
books['User/RoboMaster-S1.pdf'] = [s1_course]
books['User/S1-examples.pdf'] = [p for p in users if p.parent.name=='RoboMaster-S1' and p!=s1_course]

for category in ('Environment','Microduck','RoboMaster-S1'):
    books[f'Technical/{category}.pdf'] = [p for p in technical if p.parent.name==category]

sources = {p:fitz.open(p) for p in all_docs}
starts = {}
for name, paths in books.items():
    offset = 0
    for path in paths:
        starts[name,path] = offset
        offset += len(sources[path])


def bundle(name, paths):
    book = fitz.open()
    links, toc = [], []
    file = out/name
    file.parent.mkdir(exist_ok=True,parents=True)
    for path in paths:
        doc = sources[path]
        offset = len(book)
        title = doc.metadata['title'] or path.stem
        if path.stem.endswith('-notice'):
            title = '出典 ｜ '+path.stem
        toc.append([1,title,offset+1])
        for level,heading,page in doc.get_toc():
            if page>0 and level==(1 if path==s1_course else 2):
                toc.append([2,heading,page+offset])
        for i,page in enumerate(doc):
            for link in page.get_links():
                kind = link['kind']
                if kind == fitz.LINK_GOTOR:
                    target = (path.parent/link['file']).resolve()
                    if target in paths:
                        dest = dict(kind=fitz.LINK_GOTO,page=starts[name,target],to=fitz.Point(0,0))
                    else:
                        other = ('User/guide.pdf' if target in users else
                                 'Technical/reference.pdf' if target in technical else
                                 'Research/records.pdf' if target in research else 'robot-development.pdf')
                        dest = dict(kind=kind,file=os.path.relpath(out/other,file.parent),
                                    page=starts[other,target],to=fitz.Point(0,0))
                elif kind == fitz.LINK_URI:
                    dest = dict(kind=kind,uri=link['uri'])
                elif kind == fitz.LINK_GOTO:
                    dest = dict(kind=kind,page=offset+link['page'],to=link['to'])
                else:
                    continue
                dest['from'] = link['from']
                links.append((offset+i,dest))
        book.insert_pdf(doc,links=False)
    for i,link in links:
        book[i].insert_link(link)
    book.set_toc(toc)
    book.set_metadata({'title':toc[0][1] if paths[0].name=='README.pdf' or paths==[s1_course] else file.stem+' ｜ 開発ガイド'})
    book.save(file,garbage=4,deflate=True)
    with fitz.open(file) as result:
        assert len(result.get_toc())==len(toc)
        assert all(0<=l['page']<len(result) for p in result for l in p.get_links() if l['kind']==fitz.LINK_GOTO)
        print(name, len(paths), len(result), len(links))


for name,paths in books.items():
    bundle(name,paths)
(out/'User/Common.pdf').unlink(missing_ok=True)
for name,paths in [('User/guides.zip',users),('Technical/reference.zip',technical),('Research/records.zip',research),
                   ('robot-development-pdfs.zip',all_docs)]:
    with zipfile.ZipFile(out/name,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(path,path.relative_to(base))
    with zipfile.ZipFile(out/name) as archive:
        assert archive.testzip() is None
