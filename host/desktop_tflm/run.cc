// Desktop build of TensorFlow Lite Micro (reference kernels): reads 96x96 gray
// images from stdin, prints "not_person person" int8 scores, one line each.
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/schema/schema_generated.h"

extern "C" void DebugLog(const char *fmt, va_list args) { vfprintf(stderr, fmt, args); }
extern "C" int DebugVsnprintf(char *b, size_t n, const char *fmt, va_list a) { return vsnprintf(b, n, fmt, a); }

int main(int, char **argv)
{
    std::ifstream f(argv[1], std::ios::binary);
    std::vector<char> model((std::istreambuf_iterator<char>(f)), {});
    static tflite::MicroMutableOpResolver<5> ops;
    ops.AddAveragePool2D(); ops.AddConv2D(); ops.AddDepthwiseConv2D();
    ops.AddReshape(); ops.AddSoftmax();
    alignas(16) static uint8_t arena[256 * 1024];
    tflite::MicroInterpreter interp(tflite::GetModel(model.data()), ops, arena, sizeof(arena));
    if (interp.AllocateTensors() != kTfLiteOk) return 1;
    uint8_t img[96 * 96];
    while (fread(img, 1, sizeof(img), stdin) == sizeof(img)) {
        for (size_t i = 0; i < sizeof(img); i++) interp.input(0)->data.int8[i] = img[i] - 128;
        if (interp.Invoke() != kTfLiteOk) return 1;
        printf("%d %d\n", interp.output(0)->data.int8[0], interp.output(0)->data.int8[1]);
    }
}
