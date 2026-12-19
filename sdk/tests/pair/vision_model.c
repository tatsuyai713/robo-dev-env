/* Stand-in for the vision node's model.c (onnx2c output of vision.onnx): the same entry point, a simple rule
   instead of the trained network. It finds the bench's bright square (Y above 200 on a grey frame) and answers
   [action, x, y, size, r, g, b] as the trained network does: action 0 with the square's centre, its diameter
   (the circle of the same area) and a red colour; action 1 without a square. */
#include <math.h>
#include <stdint.h>

void model_entry(const uint8_t x[1][360][1280], float y[1][7]) {
    double count = 0, sx = 0, sy = 0;
    for (int row = 0; row < 360; ++row)
        for (int col = 0; col < 640; ++col)
            if (x[0][row][2 * col] > 200) {
                count += 1;
                sx += col;
                sy += row;
            }
    const float seen = count > 0;
    y[0][0] = seen ? 0.f : 1.f;
    y[0][1] = seen ? (float)(sx / count) : 320.f;
    y[0][2] = seen ? (float)(sy / count) : 180.f;
    y[0][3] = (float)(2 * sqrt(count / 3.141592653589793));
    y[0][4] = seen ? .9f : 0.f;
    y[0][5] = seen ? .1f : 0.f;
    y[0][6] = seen ? .1f : 0.f;
}
