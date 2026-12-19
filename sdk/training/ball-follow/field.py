"""Offline 3D replay of the actual PPO rollout poses. Requires moderngl, Pillow, ffmpeg."""
import argparse
import json
import math
import subprocess
from pathlib import Path

from s1_mesh import RoboMaster, wheel_angles
import moderngl as gl
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W,H = 1920,1080
parser=argparse.ArgumentParser()
parser.add_argument('folder',type=Path)
parser.add_argument('--preview', action='store_true')
args=parser.parse_args()
folder=args.folder
data=np.load(folder/'field.npz')
poses=data['trace']
steps,frames,count,_=poses.shape
fps=round(1/float(data['dt']))
stats=[json.loads(s) for s in (folder/'metrics.jsonl').read_text().splitlines()]
engine=json.loads((folder/'plan.json').read_text())['engine']
cols=math.ceil(math.sqrt(count))
rows=math.ceil(count/cols)
ctx=gl.create_context(standalone=True,backend='egl')
fb=ctx.simple_framebuffer((W,H),samples=4)
dst=ctx.simple_framebuffer((W,H))
ctx.enable(gl.DEPTH_TEST)
program=ctx.program(vertex_shader="""
#version 330
in vec3 pos, normal, offset, dims, color;
in vec2 rotation;
uniform mat4 camera;
out vec3 rgb, n, world;
mat3 rot(float a, float b){
    return mat3(cos(a),sin(a),0,-sin(a),cos(a),0,0,0,1)*
           mat3(cos(b),0,-sin(b),0,1,0,sin(b),0,cos(b));
}
void main(){
    mat3 r=rot(rotation.x,rotation.y);
    world=offset+r*(pos*dims);
    gl_Position=camera*vec4(world,1);
    n=r*normal;
    rgb=color;
}
""",fragment_shader="""
#version 330
in vec3 rgb,n,world;
out vec4 frag;
uniform vec3 eye;
void main(){
    vec3 light=normalize(vec3(-.45,-.65,1));
    vec3 v=normalize(eye-world);
    vec3 N=normalize(n);
    float lambert=max(0.,dot(N,light));
    vec3 col=rgb*(.48+.57*lambert);
    col+=.13*pow(max(0.,dot(N,normalize(light+v))),24.);
    if(rgb.r<0.) col=-rgb;
    if(world.z<-.03){
        vec2 g=abs(fract(world.xy*2.-.5)-.5)/fwidth(world.xy*2.);
        col=vec3(.05,.076,.11)+.028*(1.-min(min(g.x,g.y),1.));
    }
    frag=vec4(col,1);
}
""")

def mesh(kind):
    vertices=[]
    def quad(points,normals):
        for i in (0,1,2,2,3,0):
            vertices.append((*points[i],*normals[i]))
    if kind=='box':
        for k in range(3):
            for sign in [-1,1]:
                pts=[np.roll((sign,a,b),k) for a,b in [(-1,-1),(1,-1),(1,1),(-1,1)]]
                quad(pts,[np.roll((sign,0,0),k)]*4)
    else:
        for i in range(24):
            a,b=[j*math.pi/12 for j in (i,i+1)]
            for j in range(12):
                c,d=[k*math.pi/12 for k in (j,j+1)]
                p=[(math.sin(t)*math.cos(s),math.sin(t)*math.sin(s),math.cos(t))
                   for s,t in [(a,c),(a,d),(b,d),(b,c)]]
                quad(p,p)
    buf=ctx.buffer(reserve=11*4*(count*64+20))
    vao=ctx.vertex_array(program,[(ctx.buffer(np.array(vertices,'f4')),'3f 3f','pos','normal'),
                                  (buf,'3f 3f 3f 2f /i','offset','dims','color','rotation')])
    return vao,buf

meshes={k:mesh(k) for k in ['box','sphere']}
s1=RoboMaster(ctx,count)
angles=wheel_angles(poses)
def unit(x):
    return x/np.linalg.norm(x)

def view(eye,center):
    z=unit(eye-center)
    x=unit(np.cross([0.,0.,1.],z))
    R=np.array([x,np.cross(z,x),z])
    camera=np.eye(4)
    camera[:3,:3]=R
    camera[:3,3]=-R@eye
    f=2.5
    P=np.array([[f*H/W,0,0,0],[0,f,0,0],[0,0,-1.001,-.2],[0,0,-1,0]])
    program['camera'].write((P@camera).T.astype('f4').tobytes())
    program['eye'].value=tuple(eye)

    return (P@camera).T.astype('f4').tobytes()

ink=(.12,.16,.20)
def render(state,phase,shot,wheels):
    fb.use()
    fb.clear(.04,.07,.1)
    scale=max(cols/6,rows/6,.35)
    angle=[-.33,.38,-.48,.22,-.27,.45,-.23,.26][shot%8]+.12*phase
    zoom=[1.15,.56,.78,.38,.82,.49,.68,1.15][shot%8]*(1.03-.08*phase)
    target=np.array([0.,-.48*scale,0.])
    eye=target+np.array([math.sin(angle)*11,-math.cos(angle)*11,11])*scale*zoom
    if shot in (1,3,5):
        k=(rows//2)*cols+cols//2
        k=min(k,count-1)
        target=np.array([(k%cols-(cols-1)/2)*2.64-.65+state[k,0]+.12,
                         (k//cols-(rows-1)/2)*1.58+state[k,1],.153])
        azimuth=.5+.48*phase
        dist=[0,1.47,0,.86,0,2.25][shot]
        eye=target+dist*np.array([math.sin(azimuth),-math.cos(azimuth),.4+.18*phase])
    camera=view(eye,target)
    positions=[]
    parts={k:[] for k in meshes}
    def add(kind,x,y,z,l,w,h,c,yaw=0,pitch=0):
        parts[kind].append((x,y,z,l,w,h,*c,yaw,pitch))
    add('box',0,0,-.15,70,70,.1,ink)
    for i,row in enumerate(state.tolist()):
        x,y,yaw,pan,tilt,bx,by,bz,*colors=row
        X=(i%cols-(cols-1)/2)*2.64
        Y=(i//cols-(rows-1)/2)*1.58
        add('box',X,Y,-.025,1.30,.765,.025,(.18,.237,.285))
        for j in (-1,1):
            add('box',X,Y+j*.73,.002,1.24,.005,.002,(.32,.43,.49))
            for k in (-1,1):
                add('box',X+1.24*k,Y+j*.67,.003,.007,.064,.003,(.55,.66,.69))
        X-=.65
        x+=X; y+=Y
        bx+=X; by+=Y
        ball=tuple(min(1,v/185) for v in colors[:3])
        add('sphere',bx+.022,by+.03,.005,.05,.046,.004,ink)
        # bz: ball centre height above the floor (BALL_RADIUS: on the floor). Before the camera model
        # fix the trace held the height relative to the camera (0.225 m), a value within +-0.07.
        add('sphere',bx,by,bz if bz>.049 and bz<.051 else .225+bz,.05,.05,.05,ball)
        add('sphere',x+.035,y+.04,.006,.182,.13,.002,(.085,.122,.162),yaw)
        positions.append((x,y))
    for k,(vao,buf) in meshes.items():
        buf.write(np.asarray(parts[k],'f4'))
        vao.render(instances=len(parts[k]))
    s1.draw(camera,eye,positions,state,wheels)
    ctx.copy_framebuffer(dst,fb)
    return Image.frombytes('RGB',(W,H),dst.read(components=3)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)

def font(name,n):
    return ImageFont.truetype('/usr/share/fonts/truetype/'+name+'.ttf',n)
bold=font('space-grotesk/SpaceGrotesk-Bold',36)
mono=font('dm-mono/DMMono-Medium',22)
tiny=font('dm-mono/DMMono-Regular',19)
teal='#5cf2c9'
episodes=sorted(set(round(x*(steps-1)) for x in (0,.06,.16,.31,.5,.72,.88,1)))
def overlay(im,i,j):
    d=ImageDraw.Draw(im,'RGBA')
    d.rectangle((0,0,W,94),(9,18,30,245))
    d.rectangle((0,H-84,W,H),(9,18,30,245))
    d.rectangle((48,28,54,67),teal)
    d.text((74,22),'RoboMaster S1    /    Visual pursuit',font=bold,fill='white')
    d.text((W-48,46),f'{engine.upper()}     /     CNN + PPO     /     {count:02d} ENVIRONMENTS',anchor='rm',font=mono,fill=teal)
    d.text((48,H-45),f'ITERATION   {i+1:02d} / {steps}',font=mono,anchor='lm',fill='white')
    d.text((425,H-45),f"MEAN REWARD   {stats[i]['reward']:+.3f}",font=mono,anchor='lm',fill=teal)
    d.text((W-48,H-45),f'ROLLOUT   {j/fps:.2f} s',font=tiny,anchor='rm',fill='white')
    scores=[s['reward'] for s in stats]
    points=[(875+680*k/max(steps-1,1),H-21-43*(v-min(scores))/max(1e-6,max(scores)-min(scores))) for k,v in enumerate(scores)]
    d.line([(875,H-20),(1555,H-20)],fill='#415266',width=2)
    d.line(points[:i+1],fill=teal,width=3)
    x,y=points[i]
    d.ellipse((x-5,y-5,x+5,y+5),fill=teal)
    return im

if args.preview:
    overlay(render(poses[-1,20],.5,3,angles[-1,20]),steps-1,20).save(folder/'field.png')
else:
    with subprocess.Popen(['/usr/bin/ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24',
                           '-s',f'{W}x{H}','-r',str(fps),'-i','-','-c:v','libx264','-threads','6','-crf','17',
                           '-pix_fmt','yuv420p','-movflags','+faststart',str(folder/'field.mp4')],stdin=subprocess.PIPE) as proc:
        for shot,i in enumerate(episodes):
            for j,state in enumerate(poses[i]):
                proc.stdin.write(overlay(render(state,j/frames,shot,angles[i,j]),i,j).tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError('ffmpeg failed')
