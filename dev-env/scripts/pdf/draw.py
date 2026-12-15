import sys
if __name__ == '__main__' and sys.argv[1:2] in (['--help'], ['-h']):
    print('リポジトリ直下で python3 dev-env/scripts/pdf/draw.py  Microduck のガイド用 SVG 図を作成します。')
    raise SystemExit(0)

from pathlib import Path
import json,html
root=Path('dev-env/docs/MD/Technical/Microduck/figures')
root.mkdir(parents=True,exist_ok=True)
navy='#173451';teal='#00796e'; blue='#205da3'; orange='#ac4d1a'; gray='#466078'
def start(h):
 global a
 a=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 {h}" width="1000" height="{h}" font-family="Noto Sans CJK JP, sans-serif"><rect width="100%" height="100%" rx="18" fill="#f2f6fa"/><defs><marker id="end" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0L8 4L0 8Z" fill="{gray}"/></marker></defs>']
def label(x,y,s,size=21,color=navy,weight=500,anchor='middle'):
 a.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" font-weight="{weight}" fill="{color}">{html.escape(s)}</text>')
def rect(x,y,w,h,c='white',stroke='none',r=9):
 a.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}" rx="{r}" stroke="{stroke}" stroke-width="1.6"/>')
def edge(d):
 a.append(f'<path d="{d}" fill="none" stroke="{gray}" stroke-width="2.5" marker-end="url(#end)"/>')
def node(x,y,t,sub,c,w=260):
 rect(x-w/2,y,w,84,'white',c)
 label(x,y+34,t,23,c,700);label(x,y+64,sub,18)
def save(n):
 (root/(n+'.svg')).write_text('\n'.join(a+['</svg>']))
def row(y,data,c,rev=False):
 for x,item in zip([180,500,820],data):node(x,y,*item,c)
 for x in (310,630):edge(f'M{x+57 if rev else x+3} {y+42}h{-52 if rev else 52}')
def grid(n,head,rows):
 start(470);label(40,41,head,25,navy,700,'start')
 for i,(tag,c,items) in enumerate(rows):
  y=62+132*i;rect(28,y,944,119,'white');rect(28,y,156,119,c)
  for j,line in enumerate(tag):label(106,y+51+j*29,line,20,'white',700)
  for j,(title,sub) in enumerate(items):
   x=320+250*j; label(x,y+50,title,21,c,700);label(x,y+82,sub,17)
   if j!=2:edge(f'M{x+99} {y+59}h40')
 save(n)
grid('a-system','実行場所とデータの受け渡し',[
(('開発 PC','学習'),blue,[('microduck-train','GPU ／ mjlab'),('model_N.pt','チェックポイント'),('walk.onnx','正規化込み')]),
(('開発 PC','SIL'),teal,[('MuJoCo','body_server'),('robotd --sim','TCP 127.0.0.1:7801'),('ROS 2 ブリッジ','状態通知 → MCAP')]),
(('実機','観測'),orange,[('IMU・サーボ','機体のバス'),('robotd','/run/robotd.sock'),('PC の robotd-live','SSH 転送 → MCAP')])])
grid('b-system','ビルド・配備・運用の境界',[
(('開発 PC','x86_64'),blue,[('C++・ONNX','ソース・モデル'),('SIL・CTest','MuJoCo ／ ログ再生'),('Yocto SDK','ARM64 へビルド')]),
(('機体','ARM64'),teal,[('センサー I/O','IMU・関節角'),('制御プロセス','観測・推論・制限'),('出力ドライバー','独立監視・バス所有')]),
(('計測系','別プロセス'),orange,[('Native 購読','状態・目標・時刻'),('ローカル記録','欠落数を保存'),('PC へ転送','Zenoh → ROS 2')])])
start(502)
label(45,42,'歩行モデルを交換し、同じ robotd で比較する',25,navy,700,'start')
row(73,[('学習済み ONNX','walk スロット'),('robotd','観測 → 推論 → 目標角'),('機体または MuJoCo','関節・IMU の応答')],teal)
edge('M820 160v52H500v-51');label(660,202,'次周期のセンサー値',18,gray)
edge('M409 160v92H180v42');label(274,244,'robot.state',19,gray)
row(298,[('状態購読','Unix ソケット'),('ROS 2 ブリッジ','関節・姿勢・生の状態'),('MCAP 記録','基準版と候補版を比較')],blue)
edge('M954 115h21v319H820v-48');label(560,442,'SIL 限定　MuJoCo の真値を別に取得',19,orange,700)
save('a-loop')
start(506)
label(45,42,'機体内の制御ループと非同期の記録経路',25,navy,700,'start')
row(76,[('指令選択','速度・有効期限'),('観測生成','関節・IMU・前回行動'),('ONNX Runtime','行動ベクトル')],teal)
edge('M820 163v75');label(863,207,'行動',18,gray)
row(242,[('機体 I/O','読出し・書込み・監視'),('出力判定','姿勢・期限・可動域'),('関節目標への変換','基準角・スケール')],blue,True)
edge('M180 239v-39H500v-36');label(330,191,'センサー値',18,gray)
for x in [180,500,820]:edge(f'M{x} 329v57')
rect(50,391,900,85,'#ffeddf')
label(500,426,'LWRCL Native　状態・目標・推論時間を連番で照合',22,orange,700)
label(500,456,'記録ノードで保存し、PC に必要な情報だけを転送',19,navy)
save('b-loop')
start(398)
label(38,42,'1 周期の順序と、遅れた目標の扱い',25,navy,700,'start')
for x,s in [(152,'周期開始'),(805,'次の周期　20 ms')]:
 label(x,91,s,19,gray,700)
 a.append(f'<path d="M{x} 102v217" stroke="{gray}" stroke-dasharray="6 6" stroke-width="2"/>')
for i,(t,c) in enumerate(zip(['採取','観測','推論','制限','書込み'],[blue,blue,teal,teal,navy])):
 x=157+i*127;rect(x,120,119,62,c);label(x+59,159,t,21,'white',700)
label(83,158,'通常',22,teal,700)
label(83,267,'遅延',22,orange,700)
rect(157,228,245,62,blue);label(280,267,'採取・観測',21,'white',700)
rect(411,228,433,62,'#ffe2d1');label(625,267,'推論が期限を超過',21,orange,700)
label(911,266,'棄却',23,orange,700)
label(500,358,'各処理の幅は模式図。採取・推論開始・推論終了・書込み完了を実測する。',20,gray)
save('b-timing')
s,g=json.load(Path(__file__).with_name('trace.json').open())
start(422);label(40,42,'同梱モデルの 800 通知　前進量の比較',25,navy,700,'start')
x=lambda i:90+705*(s[i][0]-s[0][0])/16e9
y=lambda v:322-v*208
rect(90,78,705,265,'white')
k=next(i for i,z in enumerate(s) if z[2]>0)
rect(x(k),78,795-x(k),265,'#dff3f0')
label(x(k)+12,104,'前進指令を適用',17,teal,700,'start')
for v in [0,.25,.5,.75,1]:
 label(77,y(v)+6,f'{v:g}',17,gray,500,'end');rect(90,y(v),705,1,'#cad7e0')
for i in range(0,17,2):label(90+i*705/16,370,str(i),17,gray)
label(435,404,'最初の通知からの経過時間（秒）',18)
label(50,86,'m',18)
for vals,c,title,off in [([z[1] for z in s],blue,'推定',0),(g,teal,'真値',64)]:
 pts=' '.join(f'{x(i):.1f},{y(v-vals[0]):.1f}' for i,v in enumerate(vals))
 a.append(f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="3.5"/>')
 label(812,116+off,title,18,c,700,'start');label(812,144+off,f'{vals[-1]-vals[0]:.3f} m',22,c,700,'start')
save('a-trace')
