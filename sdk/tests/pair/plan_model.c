/* Stand-in for the plan node's model.c (onnx2c output of plan.onnx): the same entry point and the same meaning
   of the values, a simple rule instead of the trained network. Input [action, x, y, size, r, g, b, pan, tilt];
   output [forward, turn, gimbal yaw, pitch, LED r, g, b]: forward and the gimbal towards the ball when it is seen
   (action 0), nothing moves and the LED is off when it is not. */
void model_entry(const float x[1][9], float y[1][7]) {
    const float seen = x[0][0] < .5f;
    y[0][0] = seen ? .3f : 0.f;
    y[0][1] = seen ? -(x[0][1] - 320) / 640 : 0.f;
    y[0][2] = seen ? -(x[0][1] - 320) / 320 : 0.f;
    y[0][3] = seen ? (x[0][2] - 180) / 360 : 0.f;
    for (int i = 0; i < 3; ++i) y[0][4 + i] = seen ? x[0][4 + i] : 0.f;
}
