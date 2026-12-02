// _picotts for CPython: the same module as src/modpicotts.c, for the picotts
// Python module (py/picotts.py) on a desktop. The two files keep the same API
// and the same rendering loop; a change to one belongs in the other.
//
//   engine = _picotts.Engine(ta, sg, memory)   # voice file contents, work area
//   engine.start(b"Hello.\0")                  # NUL-terminated UTF-8
//   n = engine.render(samples)                 # 16 kHz mono int16, n written
//   engine.speaking                            # False once the text is drained
//
// The engine reads the two voice buffers and its work area in place, so the
// Engine object holds a buffer view of each until deinit(). That also keeps
// a bytearray from being resized under the engine.
//
// SPDX-FileCopyrightText: 2026 Mikey Sklar for Adafruit Industries
// SPDX-FileCopyrightText: 2026 PyDevices
// SPDX-License-Identifier: MIT

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <stdbool.h>
#include <string.h>

#include "picoapi.h"

#define VOICE ((const pico_Char *)"en-US")

// pico_getData is asked for at most this many bytes, as in the SVOX examples.
#define CHUNK_BYTES (1024)

// Pico keeps a fixed 1,000,000-byte block in its work area; the rest is
// system overhead. Smaller areas fail in pico_initialize.
#define MIN_MEMORY (1100000)

// One engine is not safe to use from two threads at once. Without the GIL,
// each method holds a critical section on its own Engine, so a second
// caller waits instead of freeing what a render is reading. On a build with
// the GIL these are no-ops, and before 3.13 they do not exist.
#ifndef Py_BEGIN_CRITICAL_SECTION
#define Py_BEGIN_CRITICAL_SECTION(op) {
#define Py_END_CRITICAL_SECTION() }
#endif

typedef struct {
    PyObject_HEAD
    pico_System system;
    pico_Engine engine;
    Py_buffer memory;
    Py_buffer ta;
    Py_buffer sg;
    bool held;            // the three views above are held
    Py_buffer text;       // keeps the text alive while it renders
    bool has_text;
    size_t text_pos;
    // pico_getData fails if one output item does not fit, and items are up to
    // 255 bytes. When less room than that is left in the caller's buffer,
    // output goes here first.
    int16_t carry[128];
    uint16_t carry_len;
    uint16_t carry_pos;
} EngineObject;

static void clear_text(EngineObject *self) {
    if (self->has_text) {
        PyBuffer_Release(&self->text);
        self->has_text = false;
    }
    self->text_pos = 0;
    self->carry_len = 0;
    self->carry_pos = 0;
}

static void release(EngineObject *self) {
    if (self->engine != NULL) {
        pico_disposeEngine(self->system, &self->engine);
        self->engine = NULL;
    }
    if (self->system != NULL) {
        pico_terminate(&self->system);
        self->system = NULL;
    }
    clear_text(self);
    if (self->held) {
        PyBuffer_Release(&self->ta);
        PyBuffer_Release(&self->sg);
        PyBuffer_Release(&self->memory);
        self->held = false;
    }
}

static bool check_engine(EngineObject *self) {
    if (self->engine == NULL) {
        PyErr_SetString(PyExc_ValueError, "Engine deinitialized");
        return false;
    }
    return true;
}

static void set_status(pico_System system, pico_Status status, const char *hint) {
    pico_Retstring msg;
    msg[0] = 0;
    if (system != NULL) {
        pico_getSystemStatusMessage(system, status, msg);
    }
    PyErr_Format(PyExc_RuntimeError, "picotts failure %d: %s%s",
        (int)status, msg[0] ? (const char *)msg : "engine error", hint);
}

// psram() -> int: -1, the answer for a port with no idea of PSRAM, where the
// engine always fits.
static PyObject *picotts_psram(PyObject *module, PyObject *unused) {
    (void)module;
    (void)unused;
    return PyLong_FromLong(-1);
}

// samples(n) -> memoryview: n zeroed int16 samples in one allocation, the
// same type picotts.py gets from the firmware's module.
static PyObject *picotts_samples(PyObject *module, PyObject *arg) {
    (void)module;
    Py_ssize_t n = PyLong_AsSsize_t(arg);
    if (n == -1 && PyErr_Occurred()) {
        return NULL;
    }
    if (n <= 0) {
        PyErr_SetString(PyExc_ValueError, "n must be > 0");
        return NULL;
    }
    if (n > PY_SSIZE_T_MAX / 2) {
        return PyErr_NoMemory();
    }
    PyObject *bytes = PyByteArray_FromStringAndSize(NULL, 2 * n);
    if (bytes == NULL) {
        return NULL;
    }
    memset(PyByteArray_AS_STRING(bytes), 0, (size_t)(2 * n));
    PyObject *raw = PyMemoryView_FromObject(bytes);
    Py_DECREF(bytes);
    if (raw == NULL) {
        return NULL;
    }
    PyObject *view = PyObject_CallMethod(raw, "cast", "s", "h");
    Py_DECREF(raw);
    return view;
}

static PyObject *Engine_new(PyTypeObject *type, PyObject *args, PyObject *kwds) {
    (void)args;
    (void)kwds;
    EngineObject *self = (EngineObject *)type->tp_alloc(type, 0);
    // tp_alloc zeroes the object: no engine, no views held, no text.
    return (PyObject *)self;
}

// Engine(ta, sg, memory): ta and sg are the contents of the two voice files,
// memory the engine's work area (at least 1,100,000 bytes).
static int Engine_init_unlocked(EngineObject *self, PyObject *args, PyObject *kwds) {
    PyObject *ta, *sg, *memory;
    static char *keywords[] = {"ta", "sg", "memory", NULL};
    if (!PyArg_ParseTupleAndKeywords(args, kwds, "OOO:Engine", keywords, &ta, &sg, &memory)) {
        return -1;
    }
    release(self);  // __init__ called again: start over

    if (PyObject_GetBuffer(ta, &self->ta, PyBUF_SIMPLE) < 0) {
        return -1;
    }
    if (PyObject_GetBuffer(sg, &self->sg, PyBUF_SIMPLE) < 0) {
        PyBuffer_Release(&self->ta);
        return -1;
    }
    if (PyObject_GetBuffer(memory, &self->memory, PyBUF_WRITABLE) < 0) {
        PyBuffer_Release(&self->ta);
        PyBuffer_Release(&self->sg);
        return -1;
    }
    self->held = true;
    if (self->memory.len < MIN_MEMORY) {
        release(self);
        PyErr_SetString(PyExc_ValueError, "memory must be at least 1100000 bytes");
        return -1;
    }

    pico_Status status = pico_initialize(self->memory.buf, (pico_Uint32)self->memory.len,
        &self->system);
    if (status == PICO_OK) {
        status = pico_defineVoice(self->system, VOICE, self->sg.buf, self->ta.buf);
    }
    if (status == PICO_OK) {
        status = pico_newEngine(self->system, VOICE, &self->engine);
    }
    if (status != PICO_OK) {
        set_status(self->system, status,
            self->system != NULL ? " (are the voice files whole?)" : "");
        release(self);
        return -1;
    }
    return 0;
}

static int Engine_init(PyObject *self, PyObject *args, PyObject *kwds) {
    int result;
    Py_BEGIN_CRITICAL_SECTION(self);
    result = Engine_init_unlocked((EngineObject *)self, args, kwds);
    Py_END_CRITICAL_SECTION();
    return result;
}

static void Engine_dealloc(EngineObject *self) {
    release(self);
    Py_TYPE(self)->tp_free((PyObject *)self);
}

// deinit(): release the engine and drop the buffers. Safe to call twice.
static PyObject *Engine_deinit(PyObject *self, PyObject *unused) {
    (void)unused;
    Py_BEGIN_CRITICAL_SECTION(self);
    release((EngineObject *)self);
    Py_END_CRITICAL_SECTION();
    Py_RETURN_NONE;
}

static PyObject *Engine_start_unlocked(EngineObject *self, PyObject *text) {
    if (!check_engine(self)) {
        return NULL;
    }
    Py_buffer buf;
    if (PyObject_GetBuffer(text, &buf, PyBUF_SIMPLE) < 0) {
        return NULL;
    }
    if (buf.len == 0 || ((const char *)buf.buf)[buf.len - 1] != 0) {
        PyBuffer_Release(&buf);
        PyErr_SetString(PyExc_ValueError, "text must end in a NUL byte");
        return NULL;
    }
    pico_resetEngine(self->engine, PICO_RESET_SOFT);
    clear_text(self);
    self->text = buf;
    self->has_text = true;
    Py_RETURN_NONE;
}

// start(text): start rendering text, NUL-terminated UTF-8 bytes. Drops any
// text not yet rendered.
static PyObject *Engine_start(PyObject *self, PyObject *text) {
    PyObject *result;
    Py_BEGIN_CRITICAL_SECTION(self);
    result = Engine_start_unlocked((EngineObject *)self, text);
    Py_END_CRITICAL_SECTION();
    return result;
}

// stop(): drop any text not yet rendered.
static PyObject *Engine_stop(PyObject *self, PyObject *unused) {
    (void)unused;
    PyObject *result = NULL;
    Py_BEGIN_CRITICAL_SECTION(self);
    EngineObject *engine = (EngineObject *)self;
    if (check_engine(engine)) {
        pico_resetEngine(engine->engine, PICO_RESET_SOFT);
        clear_text(engine);
        result = Py_NewRef(Py_None);
    }
    Py_END_CRITICAL_SECTION();
    return result;
}

static PyObject *fail(EngineObject *self, pico_Status status) {
    pico_resetEngine(self->engine, PICO_RESET_SOFT);
    clear_text(self);
    set_status(self->system, status, "");
    return NULL;
}

static PyObject *Engine_render_unlocked(EngineObject *self, PyObject *out) {
    if (!check_engine(self)) {
        return NULL;
    }
    Py_buffer buf;
    if (PyObject_GetBuffer(out, &buf, PyBUF_WRITABLE) < 0) {
        return NULL;
    }
    int16_t *buffer = buf.buf;
    size_t length = (size_t)buf.len / sizeof(int16_t);
    size_t n = 0;
    while (n < length) {
        if (self->carry_pos < self->carry_len) {
            size_t k = length - n;
            if (k > (size_t)(self->carry_len - self->carry_pos)) {
                k = self->carry_len - self->carry_pos;
            }
            memcpy(buffer + n, self->carry + self->carry_pos, k * sizeof(int16_t));
            self->carry_pos += (uint16_t)k;
            n += k;
            continue;
        }
        if (!self->has_text) {
            break;
        }
        size_t text_len = (size_t)self->text.len;
        if (self->text_pos < text_len) {
            size_t remaining = text_len - self->text_pos;
            pico_Int16 sent = 0;
            pico_Status status = pico_putTextUtf8(self->engine,
                (const pico_Char *)self->text.buf + self->text_pos,
                (pico_Int16)(remaining < 32767 ? remaining : 32767), &sent);
            if (status != PICO_OK) {
                PyBuffer_Release(&buf);
                return fail(self, status);
            }
            self->text_pos += (size_t)sent;
        }
        // Straight into the caller's buffer when an item surely fits, else
        // through carry.
        bool direct = (length - n) * sizeof(int16_t) >= sizeof(self->carry);
        int16_t *dest = direct ? buffer + n : self->carry;
        size_t want = sizeof(self->carry);
        if (direct) {
            want = (length - n) * sizeof(int16_t);
            if (want > CHUNK_BYTES) {
                want = CHUNK_BYTES;
            }
        }
        pico_Int16 got = 0;
        pico_Int16 type = 0;
        pico_Status status = pico_getData(self->engine, dest, (pico_Int16)want, &got, &type);
        if (direct) {
            n += (size_t)got / sizeof(int16_t);
        } else {
            self->carry_len = (uint16_t)((size_t)got / sizeof(int16_t));
            self->carry_pos = 0;
        }
        if (status == PICO_STEP_IDLE && self->text_pos >= text_len) {
            // All text is in and the engine has nothing more: done once carry
            // drains.
            PyBuffer_Release(&self->text);
            self->has_text = false;
        } else if (status != PICO_STEP_BUSY && status != PICO_STEP_IDLE) {
            PyBuffer_Release(&buf);
            return fail(self, status);
        }
    }
    PyBuffer_Release(&buf);
    return PyLong_FromSize_t(n);
}

// render(out) -> int: samples written to out, a writable buffer of int16
// samples. Fewer than out holds only when the text is finished.
static PyObject *Engine_render(PyObject *self, PyObject *out) {
    PyObject *result;
    Py_BEGIN_CRITICAL_SECTION(self);
    result = Engine_render_unlocked((EngineObject *)self, out);
    Py_END_CRITICAL_SECTION();
    return result;
}

static PyObject *Engine_get_speaking(PyObject *self, void *closure) {
    (void)closure;
    bool speaking;
    Py_BEGIN_CRITICAL_SECTION(self);
    EngineObject *engine = (EngineObject *)self;
    speaking = engine->has_text || engine->carry_pos < engine->carry_len;
    Py_END_CRITICAL_SECTION();
    return PyBool_FromLong(speaking);
}

static PyMethodDef Engine_methods[] = {
    {"deinit", Engine_deinit, METH_NOARGS, "Release the engine and drop its buffers. Safe to call twice."},
    {"start", Engine_start, METH_O, "Start rendering text, which must end in a NUL byte."},
    {"stop", Engine_stop, METH_NOARGS, "Drop any text not yet rendered."},
    {"render", Engine_render, METH_O, "Render speech into a buffer of int16 samples; return how many."},
    {NULL, NULL, 0, NULL},
};

static PyGetSetDef Engine_getset[] = {
    {"speaking", Engine_get_speaking, NULL,
     "True while text is waiting to be rendered or rendered samples are still held.", NULL},
    {NULL, NULL, NULL, NULL, NULL},
};

static PyTypeObject EngineType = {
    PyVarObject_HEAD_INIT(NULL, 0)
    .tp_name = "_picotts.Engine",
    .tp_basicsize = sizeof(EngineObject),
    .tp_flags = Py_TPFLAGS_DEFAULT,
    .tp_doc = "One speech engine with one voice loaded.",
    .tp_new = Engine_new,
    .tp_init = Engine_init,
    .tp_dealloc = (destructor)Engine_dealloc,
    .tp_methods = Engine_methods,
    .tp_getset = Engine_getset,
};

static PyMethodDef module_methods[] = {
    {"psram", picotts_psram, METH_NOARGS, "Bytes of PSRAM the board has: -1 on a desktop."},
    {"samples", picotts_samples, METH_O, "Allocate n signed 16-bit samples, zeroed, as one block."},
    {NULL, NULL, 0, NULL},
};

// _picotts.__revision__: which picotts this was built from. The build passes
// PICOTTS_REVISION; a build with no git says "unknown" rather than guessing.
#ifndef PICOTTS_REVISION
#define PICOTTS_REVISION "unknown"
#endif

static int picotts_exec(PyObject *module) {
    if (PyType_Ready(&EngineType) < 0) {
        return -1;
    }
    if (PyModule_AddObjectRef(module, "Engine", (PyObject *)&EngineType) < 0) {
        return -1;
    }
    if (PyModule_AddStringConstant(module, "__revision__", PICOTTS_REVISION) < 0) {
        return -1;
    }
    if (PyModule_AddIntConstant(module, "SAMPLE_RATE", 16000) < 0) {
        return -1;
    }
    return 0;
}

static PyModuleDef_Slot picotts_slots[] = {
    {Py_mod_exec, picotts_exec},
    #ifdef Py_mod_gil
    // Each Engine method holds its own Engine's critical section, and the
    // module has no other state, so threads with an engine each need nothing
    // more.
    {Py_mod_gil, Py_MOD_GIL_NOT_USED},
    #endif
    {0, NULL},
};

static struct PyModuleDef picotts_module = {
    PyModuleDef_HEAD_INIT,
    .m_name = "_picotts",
    .m_doc = "The SVOX Pico speech engine. Use picotts.TTS rather than this module.",
    .m_size = 0,
    .m_methods = module_methods,
    .m_slots = picotts_slots,
};

PyMODINIT_FUNC PyInit__picotts(void) {
    return PyModuleDef_Init(&picotts_module);
}
