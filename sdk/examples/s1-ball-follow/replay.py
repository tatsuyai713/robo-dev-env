"""Display the predicted LED as a swatch at top left in the replay."""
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
