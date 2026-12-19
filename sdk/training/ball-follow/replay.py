"""Display the predicted LED as a swatch at top left in the replay."""
import json
import sys
import subprocess
import numpy as np
from PIL import Image, ImageDraw

def render(frame, led):
    pixels = frame.reshape(360,320,4)
    y = frame[:,::2].astype(np.float32)
    u,v = [pixels[:,:,i].repeat(2,1).astype(np.float32)-128 for i in (1,3)]
    l = 1.164*(y-16)
    rgb = np.stack([l+1.596*v, l-.392*u-.813*v, l+2.017*u], axis=-1)
    image = Image.fromarray(rgb.clip(0,255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    draw.ellipse((288,148,352,212), outline='white')
    draw.rectangle((10,10,48,48), fill=tuple(map(int,led)))
    draw.text((56,20), 'LED %d %d %d'%tuple(led), fill='white')
    return image.tobytes()

path = sys.argv[1]
with np.load(path+'.npz') as data:
    subprocess.run(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24',
                    '-s','640x360','-r','20','-i','-','-pix_fmt','yuv420p',path+'.mp4'],
                   input=b''.join(map(render, data['frames'], data['led'])), check=True)
print(path+'.mp4')

# A short reading of play-*.json for the guide (00 06B). Better = the policy beats the idle run.
r = json.load(open(path+'.json'))
idle, pol = r['idle'], r['policy']
def mark(ok): return '良い' if ok else '改善なし'
print('結果の読み方（idle は静止して灰色を点灯、policy は学習したモデル。誤差は小さいほど良い）')
print(f"  LED の色の誤差 led_mae: idle {idle['led_mae']:.0f} → policy {pol['led_mae']:.0f}（{mark(pol['led_mae'] < idle['led_mae'])}）")
print(f"  見かけの直径の誤差 xy_d_mae[2]: idle {idle['xy_d_mae'][2]:.1f} → policy {pol['xy_d_mae'][2]:.1f} 画素（{mark(pol['xy_d_mae'][2] < idle['xy_d_mae'][2])}）")
print(f"  横位置の誤差 xy_d_mae[0]: idle {idle['xy_d_mae'][0]:.1f} → policy {pol['xy_d_mae'][0]:.1f} 画素（{mark(pol['xy_d_mae'][0] < idle['xy_d_mae'][0])}）")
print(f"  背景だけで反応した割合: {r['background_only']['false_positives']}/{r['background_only']['total']}")
print(f"  左右の静止球の方へ向きを変えて近づけた数: 左 {r['left']['passed']}/{r['left']['total']}、右 {r['right']['passed']}/{r['right']['total']}")
print('  これらは学習名どうしを比べる目安です。プロジェクトを作れるかは、このあとの確認（run）で決まります。')
