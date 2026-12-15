import sys
if __name__ == '__main__' and sys.argv[1:2] in (['--help'], ['-h']):
    print('リポジトリ直下で python3 dev-env/scripts/pdf/qa.py  生成済み PDF のレイアウトを検査して一覧画像を作成します。')
    raise SystemExit(0)

import fitz,os
from pathlib import Path
from PIL import Image,ImageDraw
docs=Path('dev-env/docs/PDF')
imgs=[]
for p in sorted(docs.rglob('*.pdf')):
 doc=fitz.open(p)
 for i,pg in enumerate(doc):
  words=[w for w in pg.get_text('words') if 30<w[1]<810]
  if not words or max(w[3] for w in words)<140:print('short',p.stem,i+1)
  if any(w[2]>567 for w in words):print('wide',p.stem,i+1)
  for link in pg.get_links():
   if 'file' in link and not (p.parent/link['file']).exists():print('bad',link['file'])
  pix=pg.get_pixmap(matrix=fitz.Matrix(.20,.20));im=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
  imgs.append(im)
 if p.stem=='README':print('index',doc[0].get_links()[:1])
print('pages',len(imgs))
im=Image.new('RGB',(1240,175*((len(imgs)+9)//10)),'#dddddd')
for i,img in enumerate(imgs):im.paste(img,(124*(i%10),175*(i//10)))
im.save('dev-env/artifacts/pdf-preview.jpg')
