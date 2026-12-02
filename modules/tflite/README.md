# tflite — TensorFlow Lite Micro inference

`import tflite` runs a `.tflite` model on an ESP32-P4, ESP32-S3 or ESP32-S31, in
a browser page, or on a computer with the unix or windows port: load it
with `tflite.Model`, hand `predict()` the input, and read the output as ulab
arrays. It is esp-vision's module, the API OpenMV's `ml` module uses, and it
also runs streaming (stateful) models such as the microWakeWord models ESPHome
publishes.

It is opt-in on a board: `--modules all` leaves it out there because it adds
TensorFlow Lite Micro to the image. Name it, and ulab, which `predict()` takes
and returns:

```bash
./build.py --port esp32 --board ESP32_GENERIC_P4 --variant C6_WIFI --flash 16MB --modules ulab,tflite
```

The webassembly, unix and windows ports build it the same way, with the
portable TensorFlow Lite Micro kernels in place of the chips' esp-nn ones. On
unix and windows `--modules all` takes it, for Wake word, and the
[all-apps page](../../docs/guides/build-the-all-apps-page.md) has it too.

```python
import tflite

model = tflite.Model("sine.tflite")
in_scale, in_zero = model.input_scale[0], model.input_zero_point[0]
out_scale, out_zero = model.output_scale[0], model.output_zero_point[0]
print("Loaded %s: %d bytes, %d bytes of working memory" % ("sine.tflite", model.len, model.ram))


def predict(x):
    def fill(buf, shape, dtype):
        buf[0] = max(-128, min(127, round(x / in_scale) + in_zero)) & 0xFF

    output = model.predict([fill])[0]
    return (output[0][0] - out_zero) * out_scale
```

[`examples/tflite_simpletest.py`](examples/tflite_simpletest.py) is that
program whole: it asks a model that learned `sin(x)` for eight values and
prints each beside `math.sin`. Its docstring says where to get the model.

[`tflite.pyi`](tflite.pyi) lists every name, with its arguments.
[Use esp-vision's modules](../../docs/guides/use-esp-vision-modules.md) covers
streaming models and lists the models that have run, each with an example and
its arena size and time.
