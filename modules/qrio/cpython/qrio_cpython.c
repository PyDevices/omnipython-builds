// qrio for CPython: the same engine as the MicroPython module (src/qrio_core.c
// over quirc), as a C extension built from the sources in this folder.
//
//   import qrio
//   decoder = qrio.QRDecoder(320, 240)
//   for info in decoder.decode(frame, qrio.PixelPolicy.RGB565):
//       print(info.payload)
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdlib.h>

#ifndef QRIO_REVISION
#define QRIO_REVISION "unknown"
#endif

#include "qrio_alloc.h"
#include "qrio_core.h"

void *qrio_alloc(size_t size) {
    return malloc(size);
}

void qrio_free(void *ptr) {
    free(ptr);
}

typedef struct {
    PyObject_HEAD
    qrio_t *q;
} decoder_obj;

static PyObject *QRInfo;
static PyObject *QRPosition;

static PyObject *raise_for(int err) {
    switch (err) {
        case QRIO_E_MEMORY:
            return PyErr_NoMemory();
        case QRIO_E_SHORT:
        case QRIO_E_INDEX:
            PyErr_SetString(PyExc_IndexError, qrio_strerror(err));
            return NULL;
    }
    PyErr_SetString(PyExc_ValueError, qrio_strerror(err));
    return NULL;
}

static int decoder_init(decoder_obj *self, PyObject *args, PyObject *kwds) {
    static char *kwlist[] = {"width", "height", NULL};
    long width, height;
    if (!PyArg_ParseTupleAndKeywords(args, kwds, "ll", kwlist, &width, &height)) {
        return -1;
    }
    int err = qrio_check_size(width, height);
    if (err != 0) {
        raise_for(err);
        return -1;
    }
    qrio_t *q = qrio_create((int)width, (int)height);
    if (q == NULL) {
        PyErr_NoMemory();
        return -1;
    }
    // __init__ called a second time replaces the engine.
    qrio_destroy(self->q);
    self->q = q;
    return 0;
}

static void decoder_dealloc(decoder_obj *self) {
    qrio_destroy(self->q);
    Py_TYPE(self)->tp_free((PyObject *)self);
}

static int check_alive(decoder_obj *self) {
    if (self->q == NULL) {
        PyErr_SetString(PyExc_ValueError, "QRDecoder is not initialised");
        return -1;
    }
    return 0;
}

static PyObject *data_type_of(const qrio_result_t *r) {
    if (r->eci == 0) {
        Py_RETURN_NONE;
    }
    const char *name = qrio_eci_name(r->eci);
    if (name != NULL) {
        return PyUnicode_FromString(name);
    }
    return PyLong_FromUnsignedLong(r->eci);
}

// Run the scan the call asked for. On success the number of codes, with the
// buffer already released: the engine has finished with it.
static int scan(decoder_obj *self, PyObject *args, PyObject *kwds) {
    static char *kwlist[] = {"buffer", "pixel_policy", NULL};
    Py_buffer view;
    int policy = QRIO_EVERY_BYTE;
    if (!PyArg_ParseTupleAndKeywords(args, kwds, "y*|i", kwlist, &view, &policy)) {
        return -1;
    }
    int n = qrio_scan(self->q, view.buf, (size_t)view.len, policy);
    PyBuffer_Release(&view);
    if (n < 0) {
        raise_for(n);
        return -1;
    }
    return n;
}

static PyObject *decoder_decode(decoder_obj *self, PyObject *args, PyObject *kwds) {
    if (check_alive(self) != 0) {
        return NULL;
    }
    int n = scan(self, args, kwds);
    if (n < 0) {
        return NULL;
    }
    PyObject *list = PyList_New(0);
    if (list == NULL) {
        return NULL;
    }
    for (int i = 0; i < n; i++) {
        qrio_result_t r;
        int err = qrio_decode(self->q, i, &r);
        if (err == QRIO_E_MEMORY) {
            Py_DECREF(list);
            return PyErr_NoMemory();
        }
        if (err != 0) {
            continue;   // found, but not readable: left out, as in CircuitPython
        }
        PyObject *payload = PyBytes_FromStringAndSize((const char *)r.payload, (Py_ssize_t)r.length);
        PyObject *dtype = payload ? data_type_of(&r) : NULL;
        PyObject *info = dtype ? PyObject_CallFunctionObjArgs(QRInfo, payload, dtype, NULL) : NULL;
        Py_XDECREF(payload);
        Py_XDECREF(dtype);
        if (info == NULL || PyList_Append(list, info) != 0) {
            Py_XDECREF(info);
            Py_DECREF(list);
            return NULL;
        }
        Py_DECREF(info);
    }
    return list;
}

static PyObject *decoder_find(decoder_obj *self, PyObject *args, PyObject *kwds) {
    if (check_alive(self) != 0) {
        return NULL;
    }
    int n = scan(self, args, kwds);
    if (n < 0) {
        return NULL;
    }
    PyObject *list = PyList_New(0);
    if (list == NULL) {
        return NULL;
    }
    for (int i = 0; i < n; i++) {
        qrio_position_t p;
        if (qrio_position(self->q, i, &p) != 0) {
            continue;
        }
        PyObject *info = PyObject_CallFunction(QRPosition, "iiiiiiiii",
            p.x[0], p.y[0], p.x[1], p.y[1], p.x[2], p.y[2], p.x[3], p.y[3], p.size);
        if (info == NULL || PyList_Append(list, info) != 0) {
            Py_XDECREF(info);
            Py_DECREF(list);
            return NULL;
        }
        Py_DECREF(info);
    }
    return list;
}

static PyObject *get_width(decoder_obj *self, void *closure) {
    if (check_alive(self) != 0) {
        return NULL;
    }
    return PyLong_FromLong(qrio_width(self->q));
}

static PyObject *get_height(decoder_obj *self, void *closure) {
    if (check_alive(self) != 0) {
        return NULL;
    }
    return PyLong_FromLong(qrio_height(self->q));
}

static int set_size(decoder_obj *self, PyObject *value, int is_width) {
    if (check_alive(self) != 0) {
        return -1;
    }
    if (value == NULL) {
        PyErr_SetString(PyExc_AttributeError, "cannot delete the size");
        return -1;
    }
    long v = PyLong_AsLong(value);
    if (v == -1 && PyErr_Occurred()) {
        return -1;
    }
    long w = is_width ? v : qrio_width(self->q);
    long h = is_width ? qrio_height(self->q) : v;
    int err = qrio_check_size(w, h);
    if (err == 0) {
        err = qrio_resize(self->q, (int)w, (int)h);
    }
    if (err != 0) {
        raise_for(err);
        return -1;
    }
    return 0;
}

static int set_width(decoder_obj *self, PyObject *value, void *closure) {
    return set_size(self, value, 1);
}

static int set_height(decoder_obj *self, PyObject *value, void *closure) {
    return set_size(self, value, 0);
}

static PyObject *decoder_deinit(decoder_obj *self, PyObject *unused) {
    qrio_destroy(self->q);
    self->q = NULL;
    Py_RETURN_NONE;
}

static PyObject *decoder_enter(decoder_obj *self, PyObject *unused) {
    if (check_alive(self) != 0) {
        return NULL;
    }
    Py_INCREF(self);
    return (PyObject *)self;
}

static PyObject *decoder_exit(decoder_obj *self, PyObject *args) {
    return decoder_deinit(self, NULL);
}

static PyMethodDef decoder_methods[] = {
    {"deinit", (PyCFunction)decoder_deinit, METH_NOARGS, "Free the decoder's memory now"},
    {"__enter__", (PyCFunction)decoder_enter, METH_NOARGS, NULL},
    {"__exit__", (PyCFunction)decoder_exit, METH_VARARGS, NULL},
    {"decode", (PyCFunction)(void (*)(void))decoder_decode, METH_VARARGS | METH_KEYWORDS,
     "decode(buffer, pixel_policy=PixelPolicy.EVERY_BYTE) -> list of QRInfo"},
    {"find", (PyCFunction)(void (*)(void))decoder_find, METH_VARARGS | METH_KEYWORDS,
     "find(buffer, pixel_policy=PixelPolicy.EVERY_BYTE) -> list of QRPosition"},
    {NULL},
};

static PyGetSetDef decoder_getset[] = {
    {"width", (getter)get_width, (setter)set_width, "The width of picture the decoder expects", NULL},
    {"height", (getter)get_height, (setter)set_height, "The height of picture the decoder expects", NULL},
    {NULL},
};

static PyTypeObject decoder_type = {
    PyVarObject_HEAD_INIT(NULL, 0)
    .tp_name = "qrio.QRDecoder",
    .tp_basicsize = sizeof(decoder_obj),
    .tp_flags = Py_TPFLAGS_DEFAULT,
    .tp_doc = "QRDecoder(width, height): reads QR codes from pictures of that size",
    .tp_new = PyType_GenericNew,
    .tp_init = (initproc)decoder_init,
    .tp_dealloc = (destructor)decoder_dealloc,
    .tp_methods = decoder_methods,
    .tp_getset = decoder_getset,
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT,
    "qrio",
    "Read QR codes from camera pictures, after CircuitPython's qrio.",
    -1,
    NULL,
};

// collections.namedtuple(name, fields), with the module named so repr and
// pickling say qrio.
static PyObject *make_namedtuple(const char *name, const char *fields) {
    PyObject *collections = PyImport_ImportModule("collections");
    if (collections == NULL) {
        return NULL;
    }
    PyObject *t = PyObject_CallMethod(collections, "namedtuple", "ss", name, fields);
    Py_DECREF(collections);
    if (t != NULL) {
        PyObject *modname = PyUnicode_FromString("qrio");
        if (modname == NULL || PyObject_SetAttrString(t, "__module__", modname) != 0) {
            Py_XDECREF(modname);
            Py_DECREF(t);
            return NULL;
        }
        Py_DECREF(modname);
    }
    return t;
}

static int add_policy(PyObject *cls, const char *name, int value) {
    PyObject *v = PyLong_FromLong(value);
    if (v == NULL) {
        return -1;
    }
    int rc = PyObject_SetAttrString(cls, name, v);
    Py_DECREF(v);
    return rc;
}

PyMODINIT_FUNC PyInit_qrio(void) {
    if (PyType_Ready(&decoder_type) < 0) {
        return NULL;
    }
    PyObject *m = PyModule_Create(&module);
    if (m == NULL) {
        return NULL;
    }
    QRInfo = make_namedtuple("QRInfo", "payload data_type");
    QRPosition = make_namedtuple("QRPosition",
        "top_left_x top_left_y top_right_x top_right_y "
        "bottom_right_x bottom_right_y bottom_left_x bottom_left_y size");
    // PixelPolicy is a class of numbers: they are the pixel-format numbers the
    // firmware modules use, so cameraio's pixel_format goes straight in.
    PyObject *policy = PyObject_CallFunction((PyObject *)&PyType_Type, "s(O){}", "PixelPolicy", (PyObject *)&PyBaseObject_Type);
    if (QRInfo == NULL || QRPosition == NULL || policy == NULL
        || add_policy(policy, "EVERY_BYTE", QRIO_EVERY_BYTE) != 0
        || add_policy(policy, "EVEN_BYTES", QRIO_EVEN_BYTES) != 0
        || add_policy(policy, "ODD_BYTES", QRIO_ODD_BYTES) != 0
        || add_policy(policy, "RGB565", QRIO_RGB565) != 0
        || add_policy(policy, "RGB565_SWAPPED", QRIO_RGB565_SWAPPED) != 0
        || PyModule_AddObjectRef(m, "QRDecoder", (PyObject *)&decoder_type) != 0
        || PyModule_AddObjectRef(m, "QRInfo", QRInfo) != 0
        || PyModule_AddObjectRef(m, "QRPosition", QRPosition) != 0
        || PyModule_AddObjectRef(m, "PixelPolicy", policy) != 0
        || PyModule_AddStringConstant(m, "__revision__", QRIO_REVISION) != 0) {
        Py_XDECREF(policy);
        Py_DECREF(m);
        return NULL;
    }
    Py_DECREF(policy);
    return m;
}
