"""Trained model.onnx -> C source for the robot.

The conversion is done by onnx2c (https://github.com/kraiskil/onnx2c). Its output is plain C
that only needs the C math library, so the robot needs no ONNX runtime.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np

SDK = Path(__file__).resolve().parents[1]
DEV = Path('/robo-dev-env/dev-env') if SDK == Path('/sdk') else SDK.parent/'dev-env'
ENTRY = 'model_entry'  # name of the C function in model.c


def tool():
    """Path of onnx2c. The first use builds it with dev-env/scripts/build-onnx2c."""
    found = os.environ.get('ONNX2C') or shutil.which('onnx2c')
    if found:
        return found
    build = subprocess.run([DEV/'scripts/build-onnx2c'], stdout=subprocess.PIPE, text=True)
    if build.returncode:
        raise ValueError('onnx2c を用意できませんでした。dev-env/scripts/build-onnx2c を実行して、エラーを確認してください。')
    return build.stdout.strip().splitlines()[-1]


def convert(onnx):
    """C source of the model. One function: void model_entry(const float x[1][N], float y[1][M])."""
    onnx = Path(onnx)
    run = subprocess.run([tool(), '-f', ENTRY, onnx.name], cwd=onnx.parent, capture_output=True, text=True)
    if run.returncode or ENTRY not in run.stdout:
        raise ValueError('onnx2c が model.onnx を C に変換できませんでした。onnx2c が対応していない演算を model.py で使っている可能性があります。\n'
                         + '\n'.join(run.stderr.strip().splitlines()[-8:]))
    body = run.stdout.split('\n', 2)[2]  # drop the two lines with the command line of this PC
    return ('// 学習済みモデル model.onnx から onnx2c（https://github.com/kraiskil/onnx2c）が生成した C のコードです。\n'
            '// このファイルに自分で書く場所はありません。モデルを変えるときは、学習用プロジェクトの model.py を直して学習し直します。\n'
            f'// 呼び出し口は一番下の {ENTRY}() です。C++ からは model.hpp の model::forward() を使います。\n' + body)


# ONNX element types that a model input may have, as C types (onnx TensorProto: FLOAT 1, UINT8 2).
INPUT_TYPES = {1: 'float', 2: 'uint8_t'}


def signature(onnx):
    """(C type, shape without the batch dimension) of the single input of a model.onnx."""
    import onnx as onnx_lib
    graph = onnx_lib.load(str(onnx)).graph
    if len(graph.input) != 1 or len(graph.output) != 1:
        raise ValueError(f'{onnx}: 入力と出力が 1 個ずつのモデルにしてください')
    tensor = graph.input[0].type.tensor_type
    if tensor.elem_type not in INPUT_TYPES:
        raise ValueError(f'{onnx}: 入力の型は float32 か uint8 にしてください')
    return INPUT_TYPES[tensor.elem_type], [d.dim_value for d in tensor.shape.dim][1:]


def header(inputs, outputs, onnx=None):
    """model.hpp. The C++ entrance of the generated C code, model::forward(x, y).

    inputs: the names of the input values (io.yaml model.inputs); one name for a whole array such as an image.
    onnx: the model.onnx, for a model whose input is not a row of float values (an image of uint8, [1][360][1280])."""
    kind, shape = signature(onnx) if onnx is not None else ('float', [len(inputs)])
    n, m = int(np.prod(shape)), len(outputs)
    if len(inputs) not in (1, n):
        raise ValueError(f'model の入力が {len(inputs)} 個ですが、model.onnx の入力は {n} 個の値です')
    if len(inputs) == n:
        names = [f'//   x[{i}] {text}' for i, text in enumerate(inputs)]
    else:
        names = [f'//   x[0..{n - 1}] {inputs[0]}（{"×".join(map(str, shape))} 個の {kind}）']
    names += [f'//   y[{i}] {text}' for i, text in enumerate(outputs)]
    dims = ''.join(f'[{d}]' for d in shape)
    if kind == 'float' and len(shape) == 1:
        # a row of values: copied into the [1][N] array that the C function takes
        call = ['    float in[1][inputs], out[1][outputs];  // model.c の関数は、形 [1][個数] の配列を受け取ります',
                '    std::copy(x, x + inputs, in[0]);', f'    {ENTRY}(in, out);']
    else:
        # an array (an image): passed as it is, without a copy, in the shape the C function takes
        call = [f'    float out[1][outputs];  // model.c の関数は、入力を形 [1]{dims} の配列で受け取ります',
                f'    {ENTRY}(reinterpret_cast<const Input(*){dims}>(x), out);']
    return '\n'.join([
        '// 学習済みモデルを C++ から呼ぶためのファイルです。学習結果から自動生成。このファイルに自分で書く場所はありません。',
        '// モデルの計算と重みは model.c にあります（model.onnx から onnx2c が生成した C のコード）。',
        '//', '// 入力と出力の並び（学習時の io.yaml の model）', *names,
        '#pragma once', '#include <algorithm>', *(['#include <cstdint>'] if kind != 'float' else []), '',
        f'extern "C" void {ENTRY}(const {kind} x[1]{dims}, float y[1][{m}]);  // model.c', '',
        'namespace model {',
        f'using Input = {kind};  // 入力の値の型',
        f'inline constexpr int inputs = {n}, outputs = {m};', '',
        '// 入力 x（inputs 個）から出力 y（outputs 個）を計算します。',
        'inline void forward(const Input* x, float* y) {', *call,
        '    std::copy(out[0], out[0] + outputs, y);',
        '}', '}', ''])


def library(source, hpp, folder):
    """Compile model.c with model.hpp on this PC into folder/model.so (ctypes) with
    void run_batch(const model::Input* x, float* y, int n): model::forward on n rows, as an app calls it."""
    folder = Path(folder)
    (folder/'model.c').write_text(source)
    (folder/'model.hpp').write_text(hpp)
    (folder/'batch.cpp').write_text('#include "model.hpp"\n'
                                    'extern "C" void run_batch(const model::Input* x, float* y, int n) {\n'
                                    '    for (int i = 0; i < n; ++i) model::forward(x + i*model::inputs, y + i*model::outputs);\n'
                                    '}\n')
    # -O3 as the robot's Release build (cmake/RobotSDKConfig.cmake)
    for command in (['gcc', '-std=c99', '-O3', '-fPIC', '-c', 'model.c', '-o', 'model.o'],
                    ['g++', '-std=c++17', '-O3', '-fPIC', '-shared', 'batch.cpp', 'model.o', '-lm', '-o', 'model.so']):
        build = subprocess.run(command, cwd=folder, capture_output=True, text=True)
        if build.returncode:
            raise ValueError('生成した model.c をコンパイルできません:\n' + build.stderr[-2000:])
    import ctypes
    function = ctypes.CDLL(str(folder/'model.so')).run_batch
    function.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    return function


def run(source, hpp, xs, outputs):
    """Compile model.c with model.hpp on this PC and return the outputs for the rows of xs."""
    program = '''#include "model.hpp"
#include <cstdio>
int main() {
    float x[model::inputs], y[model::outputs];
    for (;;) {
        for (float& v : x) if (std::scanf("%f", &v) != 1) return 0;
        model::forward(x, y);
        for (float v : y) std::printf("%.9g ", v);
        std::printf("\\n");
    }
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp/'model.c').write_text(source)
        (tmp/'model.hpp').write_text(hpp)
        (tmp/'check.cpp').write_text(program)
        for command in (['gcc', '-std=c99', '-O1', '-c', 'model.c', '-o', 'model.o'],
                        ['g++', '-std=c++17', '-O1', 'check.cpp', 'model.o', '-lm', '-o', 'check']):
            build = subprocess.run(command, cwd=tmp, capture_output=True, text=True)
            if build.returncode:
                raise ValueError('生成した model.c をコンパイルできません:\n' + build.stderr[-2000:])
        text = '\n'.join(' '.join(f'{v:.9g}' for v in x) for x in xs)
        output = subprocess.run([tmp/'check'], input=text, text=True, capture_output=True, check=True).stdout
    actual = np.array([[float(v) for v in line.split()] for line in output.splitlines()])
    if actual.shape != (len(xs), outputs):
        raise ValueError('生成した model.c の出力の個数が学習時と違います')
    return actual
