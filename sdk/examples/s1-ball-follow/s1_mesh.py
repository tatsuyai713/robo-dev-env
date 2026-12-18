"""RoboMaster S1 visual links and kinematics for the training replay."""
from pathlib import Path
from xml.etree import ElementTree as ET

import collada
import numpy as np
from PIL import Image
import xacro


def wheel_angles(poses):
    """Integrate FL/FR/RL/RR in the robot frame, resetting at each rollout."""
    xyw = poses[..., :3]
    delta = np.diff(xyw, axis=1, prepend=xyw[:, :1])
    yaw = xyw[..., 2] - delta[..., 2] * .5
    c, s = np.cos(yaw), np.sin(yaw)
    dx, dy, dw = np.moveaxis(delta, -1, 0)
    forward, left = c*dx+s*dy, c*dy-s*dx
    turn = .2*dw
    return np.stack((forward-left-turn, forward+left+turn,
                     forward+left-turn, forward-left+turn), -1).cumsum(axis=1)/.05


def rotation(axis, a):
    R = np.broadcast_to(np.eye(4), np.shape(a)+(4, 4)).copy()
    i, j = (axis+1)%3, (axis+2)%3
    R[..., i,i] = R[..., j,j] = np.cos(a)
    R[..., i,j], R[..., j,i] = -np.sin(a), np.sin(a)
    return R


def origin(element):
    o = element.find('origin')
    if o is None:
        return np.eye(4)
    r,p,y = np.fromstring(o.get('rpy','0 0 0'),sep=' ')
    T = rotation(2,y) @ rotation(1,p) @ rotation(0,r)
    T[:3,3] = np.fromstring(o.get('xyz','0 0 0'),sep=' ')
    return T


def geometry(path, visual, led):
    scale = np.fromstring(visual.find('geometry/mesh').get('scale','1 1 1'),sep=' ')
    transform = origin(visual)
    for geom in collada.Collada(str(path)).scene.objects('geometry'):
        for part in geom.primitives():
            pos = part.vertex[part.vertex_index].reshape(-1,3)
            normal = part.normal[part.normal_index].reshape(-1,3)
            xyz = (pos*scale) @ transform[:3,:3].T + transform[:3,3]
            normals = (normal/scale) @ transform[:3,:3].T
            value = part.material.effect.diffuse
            if led:
                colors = -np.ones_like(pos)
            elif isinstance(value, collada.material.Map):
                filename = Path(value.sampler.surface.image.path).name
                tex = np.asarray(Image.open(path.with_name(filename)).convert('RGB'))
                uv = part.texcoordset[0][part.texcoord_indexset[0]].reshape(-1,2)
                u,v = np.floor(uv*tex.shape[1::-1]).astype(int).T
                colors = tex[-1-v%len(tex),u%tex.shape[1]]/255.
            else:
                colors = np.broadcast_to(np.sqrt(value[:3]),pos.shape)
            yield np.column_stack((xyz,normals,colors)).astype('f4')


class RoboMaster:
    def __init__(self, ctx, count):
        base=Path(__file__).resolve().parents[2]/'robot/s1/ros2/robomaster_description'
        xml=xacro.process_file(str(base/'urdf/robomaster_s1.urdf.xacro')).toxml()
        root=ET.fromstring(xml)
        self.program=ctx.program(vertex_shader="""
            #version 330
            uniform mat4 camera;
            in vec3 pos, normal, color, led;
            in vec4 a,b,c;
            out vec3 rgb,n,world;
            void main(){
                mat3 R=transpose(mat3(a.xyz,b.xyz,c.xyz));
                world=R*pos+vec3(a.w,b.w,c.w);
                n=R*normal;
                rgb=color.x<0.? -led : color;
                gl_Position=camera*vec4(world,1.);
            }
        """,fragment_shader="""
            #version 330
            uniform vec3 eye;
            in vec3 rgb,n,world;
            out vec4 frag;
            void main(){
                vec3 N=normalize(n), V=normalize(eye-world);
                vec3 L=normalize(vec3(.45,-.6,1.));
                float spec=pow(max(0.,dot(N,normalize(V+L))),40.);
                float rim=pow(1.-max(0.,dot(N,V)),3.);
                vec3 surface=rgb*(.48+.26*N.z+.69*max(0.,dot(N,L)))+
                             .22*spec+vec3(.11,.15,.19)*rim;
                frag=vec4(rgb.x<0.? -rgb : surface,1.);
            }
        """)
        self.links={}
        self.joints={}
        for j in root.findall('joint'):
            self.joints[j.find('child').get('link')]=(j.find('parent').get('link'),origin(j),j.get('name'))
        for link in root.findall('link'):
            name=link.get('name')
            pieces=[]
            for v in link.findall('visual'):
                mesh=v.find('geometry/mesh')
                if mesh is None:
                    continue
                path=base/'meshes'/Path(mesh.get('filename')).name
                pieces.extend(geometry(path,v,'led_link' in name))
            if pieces:
                vertices=np.vstack(pieces)
                buf=ctx.buffer(reserve=count*15*4)
                vao=ctx.vertex_array(self.program,[(ctx.buffer(vertices),'3f 3f 3f','pos','normal','color'),
                                                  (buf,'4f 4f 4f 3f /i','a','b','c','led')])
                self.links[name]=(buf,vao)

    def draw(self, camera, eye, positions, state, angles):
        self.program['camera'].write(camera)
        self.program['eye'].value=tuple(eye)
        base=rotation(2,state[:,2])
        base[:,:2,3]=positions
        frames={'base_link':base}
        motion={'gimbal_joint':rotation(2,state[:,3]),'blaster_joint':rotation(1,state[:,4])}
        for i,wheel in enumerate(('front_left','front_right','rear_left','rear_right')):
            motion[wheel+'_wheel_joint']=rotation(1,angles[:,i])

        def pose(name):
            if name not in frames:
                parent,T,joint=self.joints[name]
                frame=pose(parent) @ T
                frames[name]=frame @ motion[joint] if joint in motion else frame
            return frames[name]

        leds=np.clip(state[:,11:14]/200.,.015,1.)
        for name,(buf,vao) in self.links.items():
            xform=pose(name)[:,:3,:].reshape(-1,12)
            buf.write(np.column_stack((xform,leds)).astype('f4'))
            vao.render(instances=len(state))
