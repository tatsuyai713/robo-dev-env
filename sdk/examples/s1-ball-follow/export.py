"""Verify the full uint8 YUY2 -> CNN -> motion and LED graph on all backends."""
import ctypes
from pathlib import Path
import subprocess
import sys
import numpy as np
import onnxruntime as ort
import torch
import visual
from image_actor import Deploy, visible

visual.torch = torch
torch.set_num_threads(2)
result, tmp = map(Path, sys.argv[1:])
actor = visual.load_weights(result/'visual.json','cpu')
with (tmp/'actor.hpp').open('w') as f:
    print('#pragma once\nnamespace actor {',file=f)
    if hasattr(actor,'context'):
        print('#define BALL_CONTEXT_CNN 1',file=f)
    for key,w in actor.named_parameters():
        if w.ndim == 4:
            w=w.permute(2,3,1,0)
        values=w.detach().flatten().tolist()
        print(f'constexpr float {key.replace(".", "_")}[]={{',file=f)
        for i in range(0,len(values),8):
            print(','.join(x.hex()+'f' for x in values[i:i+8])+',',file=f)
        print('};',file=f)
    print('}',file=f)

palette = torch.tensor([[225,35,35],[25,215,40],[30,55,225],[230,210,25],[220,35,180],[25,195,215]])
z=torch.zeros(6)
frames=visual.camera(torch.linspace(.54,1.,6),torch.linspace(-.1,.1,6),z,z,z,palette)
frames=torch.cat([frames,visual.camera(z+.75,z,z,z,z,palette*0+125)[:1]])
from backgrounds import backdrop
bg=backdrop(6,'cpu',742015)
mixed=visual.camera(z+.85,torch.linspace(-.12,.12,6),z,z,z,palette,background=bg)
empty=visual.camera(z-1,z,z,z,z,palette,background=bg)
frames=torch.cat([frames,mixed,empty])
pan=torch.cat([torch.linspace(-.45,.45,7),torch.linspace(-.3,.3,12)])
with torch.no_grad():
    deploy=Deploy(actor).eval()
    commands,prediction=deploy(frames,pan)
    expected=prediction.numpy()
    mask=visible(prediction).numpy()
assert mask[:7].tolist()==[True]*6+[False], (mask,expected)
torch.onnx.export(deploy,(frames[:1],pan[:1]),str(tmp/'actor.onnx'),input_names=['yuy2','pan'],output_names=['commands','policy'],
                  opset_version=17,dynamic_axes={'commands':{0:'batch'},'pan':{0:'batch'},'yuy2':{0:'batch'},'policy':{0:'batch'}},dynamo=False)
options=ort.SessionOptions()
options.intra_op_num_threads=2
session=ort.InferenceSession(str(tmp/'actor.onnx'),options,providers=['CPUExecutionProvider'])
assert session.get_inputs()[0].shape==['batch',360,1280]
subprocess.run(['c++','-std=c++17','-O3','-shared','-fPIC','-I'+str(tmp),
                str(visual.HERE/'demo.cpp'),'-o',str(tmp/'policy.so')],check=True)
predict=ctypes.CDLL(str(tmp/'policy.so')).predict
predict.argtypes=[ctypes.c_void_p,ctypes.c_float,ctypes.c_void_p]
actual=np.empty((len(frames),20),dtype=np.float32)
for frame,angle,row,ok in zip(frames,pan,actual,mask):
    assert bool(predict(frame.data_ptr(),float(angle),row.ctypes.data))==ok
onnx_commands,onnx_raw=session.run(None,{'yuy2':frames.numpy(),'pan':pan.numpy()})
for backend in (actual[:,:12],onnx_raw):
    np.testing.assert_allclose(backend,expected,rtol=1e-4,atol=1e-4)
for backend in (actual[:,12:],onnx_commands):
    np.testing.assert_allclose(backend,commands.numpy(),rtol=1e-4,atol=1e-4)
rgb=np.rint(actual[:6,-3:]*255)
print('PyTorch / ONNX / C++ agree. YUY2 uint8 [N,360,1280]. Predicted LED RGB:',rgb.astype(int).tolist())
if np.max(abs(rgb-palette.numpy()))>45:
    raise ValueError('LED calibration failed. Train longer with at least six environments.')
(result/'actor.onnx').write_bytes((tmp/'actor.onnx').read_bytes())
