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


def header(inputs, outputs):
    """model.hpp. The C++ entrance of the generated C code, model::forward(x, y)."""
    names = [f'//   x[{i}] {text}' for i, text in enumerate(inputs)] + [f'//   y[{i}] {text}' for i, text in enumerate(outputs)]
    n, m = len(inputs), len(outputs)
    return '\n'.join([
        '// 学習済みモデルを C++ から呼ぶためのファイルです。学習結果から自動生成。このファイルに自分で書く場所はありません。',
        '// モデルの計算と重みは model.c にあります（model.onnx から onnx2c が生成した C のコード）。',
        '//', '// 入力と出力の並び（学習時の io.yaml の model）', *names,
        '#pragma once', '#include <algorithm>', '',
        f'extern "C" void {ENTRY}(const float x[1][{n}], float y[1][{m}]);  // model.c', '',
        'namespace model {',
        f'inline constexpr int inputs = {n}, outputs = {m};', '',
        '// 入力 x（inputs 個）から出力 y（outputs 個）を計算します。',
        'inline void forward(const float* x, float* y) {',
        '    float in[1][inputs], out[1][outputs];  // model.c の関数は、形 [1][個数] の配列を受け取ります',
        '    std::copy(x, x + inputs, in[0]);',
        f'    {ENTRY}(in, out);',
        '    std::copy(out[0], out[0] + outputs, y);',
        '}', '}', ''])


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
