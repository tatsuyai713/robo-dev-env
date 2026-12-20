"""学習した 65 入力の方策を、純正 robotd の ONNX 契約に合わせる。"""
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def stock_graph(net):
    """重みはそのままにし、純正の観測と再帰状態から方策内部の特徴量を作る。"""
    graph = net.graph
    meta = {p.key: p.value for p in net.metadata_props}
    layout = meta.get('layout')
    if layout not in ('mouth-v1', 'rhythm-v1', 'timed-v1'):
        raise ValueError('65 入力の locomotion 用モデルを指定してください')
    onnx.checker.check_model(net)
    obs, = graph.input
    action, = graph.output
    for value, width in [(obs, 65), (action, 15)]:
        tensor = value.type.tensor_type
        if tensor.elem_type != TensorProto.FLOAT or [d.dim_value for d in tensor.shape.dim] != [1, width]:
            raise ValueError('float32 [1,65] → [1,15] が必要です')
    original = obs.name
    obs.name = 'obs'
    if action.name != 'actions':
        graph.node.append(helper.make_node('Identity', [action.name], ['actions']))
        action.name = 'actions'
    if layout == 'mouth-v1':
        for node in graph.node:
            for i, name in enumerate(node.input):
                if name == original:
                    node.input[i] = 'obs'
        return net

    # h は一周期内の位置、c は起動からの経過 tick。純正側が初期化・受け渡しを行う。
    period = int(meta['period_ticks'])
    delay = int(meta.get('delay_ticks', 0))
    if not 2 <= period <= 10000 or delay < 0:
        raise ValueError('歩行周期または起立時間が不正です')
    for key in ('h', 'c'):
        graph.input.append(helper.make_tensor_value_info(key+'_in', TensorProto.FLOAT, [1, 1, 1]))
        graph.output.append(helper.make_tensor_value_info(key+'_out', TensorProto.FLOAT, [1, 1, 1]))
    nodes = []

    def const(name, value, dtype=np.float32):
        graph.initializer.append(numpy_helper.from_array(np.asarray(value, dtype=dtype), 'clock_'+name))
        return 'clock_'+name

    def op(kind, args, name, **attrs):
        nodes.append(helper.make_node(kind, args, [name], **attrs))
        return name

    one = const('one', 1)
    # sitstand の vx=1 は着座保持、0 は起立。保持中は毎回最初の座位目標を出す。
    # walk の通常速度はこのフラグを使わない。
    h, c = 'h_in', 'c_in'
    if layout == 'timed-v1':
        flag = op('Gather', ['obs', const('flag', [51], np.int64)], 'posture', axis=1)
        sit = op('Equal', [flag, one], 'sit')
        zero = const('reset', 0)
        h = op('Where', [sit, zero, h], 'phase_reset')
        c = op('Where', [sit, zero, c], 'time_reset')
    next_h = op('Mod', [op('Add', [h, one], 'phase_next'), const('period', period)], 'next_h', fmod=1)
    next_c = op('Add', [c, one], 'next_c')
    for name, value in [('h_out', next_h), ('c_out', next_c)]:
        if layout == 'timed-v1':
            op('Where', [sit, zero, value], name)
        else:
            op('Identity', [value], name)
    index = op('Cast', [op('Reshape', [h, const('index', [1], np.int64)], 'phase_index')],
               'phase_int', to=TensorProto.INT64)
    # 三角関数を周期表にして、長時間の再生でも位相の丸め誤差を蓄積しない。
    angle = 2*np.pi*(np.arange(period)-delay)/period
    table = const('table', np.column_stack((np.sin(angle), np.cos(angle))))
    wave = op('Gather', [table, index], 'wave', axis=0)
    tick = op('Flatten', [c], 'elapsed_ticks', axis=1)
    # 立ち上がりも学習時と同じく倍精度で振幅を掛けた後、一度だけ float32 に丸める。
    # 先に単精度に丸めると足が接地する瞬間の微差が、その後の姿勢に蓄積する。
    times = np.arange(20)
    ramp = np.clip((times-8)/12, 0, 1)
    start = 2*np.pi*times/period
    onset = const('onset', np.column_stack((ramp*np.sin(start), ramp*np.cos(start))))
    elapsed = op('Sub', [tick, const('delay', delay)], 'ramp_time')
    bounded = op('Clip', [elapsed, const('zero', 0), const('last', 19)], 'ramp_bound')
    row = op('Cast', [bounded], 'ramp_row', to=TensorProto.INT64)
    start_wave = op('Gather', [onset, op('Reshape', [row, 'clock_index'], 'ramp_index')], 'start_wave')
    phase = op('Where', [op('Less', [elapsed, const('end', 20)], 'starting'), start_wave, wave], 'phase')
    # 元の方策は頭部と姿勢の指令を学習していない。純正の指令値を時刻として解釈しない。
    prefix = op('Gather', ['obs', const('prefix', np.arange(54), np.int64)], 'sensors', axis=1)
    mouth = op('Gather', ['obs', const('mouth', [64], np.int64)], 'mouth_command', axis=1)
    time = tick if layout == 'timed-v1' else const('no_time', [[0]])
    op('Concat', [prefix, phase, time, const('padding', np.zeros((1, 7))), mouth], original, axis=1)
    for node in reversed(nodes):
        graph.node.insert(0, node)
    meta.update(layout='mouth-v1', clock='phase-tick-v1')
    helper.set_model_props(net, meta)
    onnx.checker.check_model(net)
    return net


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = stock_graph(onnx.load(args.source))
    with args.output.open('xb') as stream:
        stream.write(result.SerializeToString())
