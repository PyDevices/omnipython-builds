// Direct browser services for the OmniPython MicroPython WebAssembly variant.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include <emscripten/emscripten.h>

#include "py/mperrno.h"
#include "py/mphal.h"
#include "py/mpprint.h"
#include "py/nlr.h"
#include "py/runtime.h"
#include "py/objstr.h"
#include "py/objlist.h"
#include "proxy_c.h"

const char omnipython_help_text[] =
    "Welcome to OmniPython!\n"
    "\n"
    "To fill the display, enter these lines:\n"
    "  from board_config import display_drv\n"
    "  from palettes import get_palette\n"
    "  display_drv.fill(get_palette().BLUE)\n"
    "\n"
    "pygraphics draws shapes and text, lvgl builds interfaces,\n"
    "and appdev handles touch and timers.\n"
    "To install a package, enter import omip, then omip.install(\"name\").\n"
    "Documentation: https://docs.omnipython.org/\n"
    "\n"
    "Control commands:\n"
    "  Ctrl-A  Enter raw REPL mode on a blank line\n"
    "  Ctrl-B  Return to the standard REPL on a blank line\n"
    "  Ctrl-C  Interrupt a running program\n"
    "  Ctrl-D  Exit or soft reset on a blank line\n"
    "  Ctrl-E  Enter paste mode on a blank line\n"
    "\n"
    "For help on an object, type help(obj). To list modules, type help('modules').\n";

typedef struct {
    int32_t type;
    int32_t x;
    int32_t y;
    int32_t movement_x;
    int32_t movement_y;
    int32_t button;
    int32_t buttons;
    int32_t pressure_milli;
    int32_t pointer_id;
    int32_t pointer_type;
    int32_t primary;
    int32_t delta_x_milli;
    int32_t delta_y_milli;
    int32_t delta_z_milli;
    int32_t delta_mode;
    int32_t location;
    int32_t flags;
    int32_t repeat;
    char key[64];
    char code[64];
} omnipython_event_record_t;

typedef struct {
    volatile uint32_t head;
    volatile uint32_t tail;
    omnipython_event_record_t records[256];
} omnipython_event_ring_t;

// One ring per registered canvas — EncoderEmu-style secondary displays
// (lv_encoder_emu.py) register alongside the primary, and each needs its own
// input queue so events route to the display that received them.
#define OMNIPYTHON_MAX_DISPLAYS 4
static omnipython_event_ring_t event_rings[OMNIPYTHON_MAX_DISPLAYS];
static char event_ring_canvas_ids[OMNIPYTHON_MAX_DISPLAYS][64];
static int timer_callback_ids[64];
// py/scheduler.c's record that a Ctrl-C was raised in Python code.
extern bool sched_kbd_raised;

static bool timer_callback_active = false;
static bool idle_dispatch_active = false;
MP_REGISTER_ROOT_POINTER(mp_obj_t wasm_timer_callbacks[64]);

extern int omnipython_display_register(uintptr_t, size_t, int, int, const char *);
extern void omnipython_display_unregister(const char *);
extern uintptr_t omnipython_event_poll(const char *, size_t *);
extern void omnipython_event_set_buffer(const char *, uintptr_t, size_t, size_t);
extern void omnipython_event_clear(const char *);
extern void omnipython_timer_start(int, int, int);
extern void omnipython_timer_cancel(int);
extern int omnipython_timer_poll(void);
extern int omnipython_timer_queued(void);
extern void omnipython_timer_flush_later(void);
extern int omnipython_audio_state(int);
extern int omnipython_audio_write(uintptr_t, size_t, int, int, int, int, int);
extern int omnipython_audio_read(uintptr_t, size_t, int, int, int, int, int);
extern void omnipython_audio_clear(int);
extern int omnipython_audio_queued(int);
extern uintptr_t omnipython_http_get(const char *, int *, size_t *, uintptr_t *);
extern int omnipython_sleep_ms(int);
extern void omnipython_camera_open(void);
extern int omnipython_camera_state(void);
extern int omnipython_camera_size(void);
extern int omnipython_camera_read(uintptr_t, size_t, int, int, int, int, int, int, int);
extern uintptr_t omnipython_camera_jpeg(int, int, size_t *);
extern void omnipython_camera_close(void);
extern void omnipython_host_reset(void);
extern void external_call_depth_inc(void);
// MicroPython v1.29.0 gives the decrement the object to keep rooted while
// the call unwinds (ports/webassembly/main.c). Declaring it without that
// argument compiled, but the call went through an invoke_* wrapper with the
// wrong signature and every timer callback ended in "null function or
// function signature mismatch": fatal under node, a console error in a page.
extern void external_call_depth_dec(mp_obj_t root_obj);

void omnipython_bridge_deinit(void) {
    omnipython_host_reset();
    timer_callback_active = false;
    idle_dispatch_active = false;
    memset(event_rings, 0, sizeof(event_rings));
    memset(event_ring_canvas_ids, 0, sizeof(event_ring_canvas_ids));
    memset(timer_callback_ids, 0, sizeof(timer_callback_ids));
    for (size_t i = 0; i < 64; ++i) {
        MP_STATE_VM(wasm_timer_callbacks)[i] = MP_OBJ_NULL;
    }
}

// Find the ring slot for canvas_id; allocate the first free slot when
// requested and none exists yet. Returns -1 when not found / table full.
static int find_event_ring_slot(const char *canvas_id, bool allocate) {
    int free_slot = -1;
    for (int i = 0; i < OMNIPYTHON_MAX_DISPLAYS; ++i) {
        if (event_ring_canvas_ids[i][0] != '\0' && strcmp(event_ring_canvas_ids[i], canvas_id) == 0) {
            return i;
        }
        if (free_slot < 0 && event_ring_canvas_ids[i][0] == '\0') {
            free_slot = i;
        }
    }
    if (!allocate || free_slot < 0) {
        return -1;
    }
    strncpy(event_ring_canvas_ids[free_slot], canvas_id, sizeof(event_ring_canvas_ids[free_slot]) - 1);
    return free_slot;
}

static mp_obj_t bridge_display_register(size_t n_args, const mp_obj_t *args) {
    mp_buffer_info_t buf;
    mp_get_buffer_raise(args[0], &buf, MP_BUFFER_READ);
    int width = mp_obj_get_int(args[1]);
    int height = mp_obj_get_int(args[2]);
    const char *canvas = n_args > 3 ? mp_obj_str_get_str(args[3]) : "display_canvas";
    if (buf.len < (size_t)width * (size_t)height * 2) {
        mp_raise_ValueError(MP_ERROR_TEXT("framebuffer is smaller than width*height*2"));
    }
    int slot = find_event_ring_slot(canvas, true);
    if (slot < 0) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("too many WASM displays registered"));
    }
    memset(&event_rings[slot], 0, sizeof(event_rings[slot]));
    omnipython_event_set_buffer(canvas, (uintptr_t)&event_rings[slot], 256, sizeof(omnipython_event_record_t));
    return mp_obj_new_bool(omnipython_display_register((uintptr_t)buf.buf, buf.len, width, height, canvas));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_display_register_obj, 3, 4, bridge_display_register);

static mp_obj_t bridge_display_unregister(size_t n_args, const mp_obj_t *args) {
    const char *canvas = n_args > 0 ? mp_obj_str_get_str(args[0]) : "display_canvas";
    omnipython_display_unregister(canvas);
    omnipython_event_set_buffer(canvas, 0, 0, 0);
    int slot = find_event_ring_slot(canvas, false);
    if (slot >= 0) {
        memset(&event_rings[slot], 0, sizeof(event_rings[slot]));
        event_ring_canvas_ids[slot][0] = '\0';
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_display_unregister_obj, 0, 1, bridge_display_unregister);

static mp_obj_t bridge_pointer_event(const omnipython_event_record_t *event, mp_obj_t contract) {
    size_t count;
    mp_obj_t *types;
    mp_obj_get_array(contract, &count, &types);
    if (count < 3 || event->type < 1 || event->type > 4) {
        return MP_OBJ_NULL;
    }
    mp_obj_t pos_items[] = { mp_obj_new_int(event->x), mp_obj_new_int(event->y) };
    mp_obj_t pos = mp_obj_new_tuple(2, pos_items);
    bool touch = event->pointer_type != 0;
    if (event->type == 2) {
        if (touch) {
            mp_obj_t args[] = { mp_obj_new_int(0x702), pos, mp_obj_new_int(event->pointer_id), mp_const_none };
            return mp_call_function_n_kw(types[2], 4, 0, args);
        }
        mp_obj_t rel_items[] = { mp_obj_new_int(event->movement_x), mp_obj_new_int(event->movement_y) };
        mp_obj_t button_items[] = {
            mp_obj_new_int(event->buttons & 1 ? 1 : 0),
            mp_obj_new_int(event->buttons & 4 ? 1 : 0),
            mp_obj_new_int(event->buttons & 2 ? 1 : 0),
        };
        mp_obj_t args[] = {
            mp_obj_new_int(0x400), pos, mp_obj_new_tuple(2, rel_items),
            mp_obj_new_tuple(3, button_items), mp_const_false, mp_const_none,
        };
        return mp_call_function_n_kw(types[0], 6, 0, args);
    }
    bool down = event->type == 1;
    mp_obj_t button_args[] = {
        mp_obj_new_int(down ? 0x401 : 0x402), pos, mp_obj_new_int(event->button + 1),
        mp_obj_new_bool(touch), mp_const_none,
    };
    mp_obj_t button = mp_call_function_n_kw(types[1], 5, 0, button_args);
    if (!touch) {
        return button;
    }
    mp_obj_t finger_args[] = {
        mp_obj_new_int(down ? 0x700 : 0x701), pos,
        mp_obj_new_int(event->pointer_id), mp_const_none,
    };
    mp_obj_t output[2] = {
        mp_call_function_n_kw(types[2], 4, 0, finger_args), button,
    };
    return mp_obj_new_list(2, output);
}

static mp_obj_t bridge_fast_event(const omnipython_event_record_t *event, mp_obj_t contract) {
    if (contract != mp_const_none) {
        mp_obj_t converted = bridge_pointer_event(event, contract);
        if (converted != MP_OBJ_NULL) {
            return converted;
        }
    }
    if (event->type >= 1 && event->type <= 4) {
        mp_obj_t items[] = {
            mp_obj_new_int(event->type), mp_obj_new_int(event->x),
            mp_obj_new_int(event->y), mp_obj_new_int(event->movement_x),
            mp_obj_new_int(event->movement_y), mp_obj_new_int(event->button),
            mp_obj_new_int(event->buttons), mp_obj_new_int(event->pointer_id),
            mp_obj_new_int(event->pointer_type),
        };
        return mp_obj_new_tuple(sizeof(items) / sizeof(items[0]), items);
    }
    if (event->type == 5) {
        mp_obj_t items[] = {
            mp_obj_new_int(event->type), mp_obj_new_int(event->x),
            mp_obj_new_int(event->y), mp_obj_new_int(event->delta_x_milli),
            mp_obj_new_int(event->delta_y_milli),
        };
        return mp_obj_new_tuple(sizeof(items) / sizeof(items[0]), items);
    }
    if (event->type == 6 || event->type == 7) {
        mp_obj_t items[] = {
            mp_obj_new_int(event->type), mp_obj_new_str(event->key, strlen(event->key)),
            mp_obj_new_str(event->code, strlen(event->code)), mp_obj_new_int(event->location),
            mp_obj_new_int(event->flags),
        };
        return mp_obj_new_tuple(sizeof(items) / sizeof(items[0]), items);
    }
    return mp_obj_new_tuple(1, (mp_obj_t[]){ mp_obj_new_int(event->type) });
}

static mp_obj_t bridge_poll_event(size_t n_args, const mp_obj_t *args) {
    const char *canvas = mp_obj_str_get_str(args[0]);
    mp_obj_t contract = n_args > 1 ? args[1] : mp_const_none;
    int slot = find_event_ring_slot(canvas, false);
    if (slot >= 0 && event_rings[slot].tail != event_rings[slot].head) {
        uint32_t tail = event_rings[slot].tail;
        mp_obj_t result = bridge_fast_event(&event_rings[slot].records[tail], contract);
        event_rings[slot].tail = (tail + 1) % 256;
        return result;
    }
    size_t len = 0;
    uintptr_t ptr = omnipython_event_poll(canvas, &len);
    if (!ptr) {
        return mp_const_none;
    }
    mp_obj_t result = mp_obj_new_str((const char *)ptr, len);
    free((void *)ptr);
    return result;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_poll_event_obj, 1, 2, bridge_poll_event);

static mp_obj_t bridge_poll_events(mp_obj_t canvas_obj, mp_obj_t contract) {
    const char *canvas = mp_obj_str_get_str(canvas_obj);
    mp_obj_t output = mp_obj_new_list(0, NULL);
    size_t raw_count = 0;
    int slot = find_event_ring_slot(canvas, false);
    omnipython_event_ring_t *ring = slot >= 0 ? &event_rings[slot] : NULL;
    while (ring != NULL && ring->tail != ring->head) {
        uint32_t tail = ring->tail;
        if (ring->records[tail].type < 1 || ring->records[tail].type > 4) {
            raw_count++;
        }
        mp_obj_t event = bridge_fast_event(&ring->records[tail], contract);
        ring->tail = (tail + 1) % 256;
        if (mp_obj_get_type(event) == &mp_type_list) {
            size_t count;
            mp_obj_t *items;
            mp_obj_get_array(event, &count, &items);
            for (size_t i = 0; i < count; ++i) {
                mp_obj_list_append(output, items[i]);
            }
        } else {
            mp_obj_list_append(output, event);
        }
    }
    while (true) {
        size_t len = 0;
        uintptr_t ptr = omnipython_event_poll(canvas, &len);
        if (!ptr) {
            break;
        }
        mp_obj_list_append(output, mp_obj_new_str((const char *)ptr, len));
        raw_count++;
        free((void *)ptr);
    }
    mp_obj_t items[] = {
        ((mp_obj_list_t *)MP_OBJ_TO_PTR(output))->len ? output : mp_const_none,
        mp_obj_new_int_from_uint(raw_count),
    };
    return mp_obj_new_tuple(2, items);
}
static MP_DEFINE_CONST_FUN_OBJ_2(bridge_poll_events_obj, bridge_poll_events);

static mp_obj_t bridge_clear_events(mp_obj_t canvas_obj) {
    const char *canvas = mp_obj_str_get_str(canvas_obj);
    int slot = find_event_ring_slot(canvas, false);
    if (slot >= 0) {
        event_rings[slot].head = event_rings[slot].tail = 0;
    }
    omnipython_event_clear(canvas);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(bridge_clear_events_obj, bridge_clear_events);

static mp_obj_t bridge_timer_start(size_t n_args, const mp_obj_t *args) {
    int id = mp_obj_get_int(args[0]);
    if (n_args == 4) {
        bool stored = false;
        for (size_t i = 0; i < 64; ++i) {
            if (MP_STATE_VM(wasm_timer_callbacks)[i] == MP_OBJ_NULL || timer_callback_ids[i] == id) {
                timer_callback_ids[i] = id;
                MP_STATE_VM(wasm_timer_callbacks)[i] = args[3];
                stored = true;
                break;
            }
        }
        if (!stored) {
            mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("WASM timer callback table is full"));
        }
    }
    omnipython_timer_start(id, mp_obj_get_int(args[1]), mp_obj_is_true(args[2]));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_timer_start_obj, 3, 4, bridge_timer_start);

// Call the callback timer `id` holds, printing what it raises. A timer
// cancelled since it fired holds none, and its firing is dropped.
static void timer_deliver(int id) {
    for (size_t i = 0; i < 64; ++i) {
        mp_obj_t callback = MP_STATE_VM(wasm_timer_callbacks)[i];
        if (callback != MP_OBJ_NULL && timer_callback_ids[i] == id) {
            nlr_buf_t nlr;
            if (nlr_push(&nlr) == 0) {
                mp_call_function_0(callback);
                nlr_pop();
            } else {
                nlr_buf_t print_nlr;
                if (nlr_push(&print_nlr) == 0) {
                    mp_obj_print_exception(&mp_plat_print, MP_OBJ_FROM_PTR(nlr.ret_val));
                    nlr_pop();
                }
            }
            return;
        }
    }
}

// The page calls this when a timer fires while the VM is idle.
EMSCRIPTEN_KEEPALIVE void omnipython_timer_dispatch(int id) {
    external_call_depth_inc();
    idle_dispatch_active = true;
    timer_callback_active = true;
    timer_deliver(id);
    timer_callback_active = false;
    idle_dispatch_active = false;
    if (omnipython_timer_queued() > 0) {
        omnipython_timer_flush_later();
    }
    external_call_depth_dec(mp_const_none);
}

#if MICROPY_CAN_SUSPEND
// Whether sleep_ms and http_get may suspend here: in an async entry, or in a
// callback the page delivered while the VM was idle, whose call is the
// outermost one and returns nothing to the page. Only these two suspend in
// such a callback. It never yields by itself in the middle of a loop, since a
// program started from the prompt then would be nested and couldn't suspend.
static bool bridge_can_suspend(void) {
    if (!idle_dispatch_active) {
        return mp_js_can_suspend();
    }
    bool prev = mp_js_allow_suspend_begin();
    bool can_suspend = mp_js_can_suspend();
    mp_js_allow_suspend_end(prev);
    return can_suspend;
}
#endif

// A timer that fires while Python is suspended in Asyncify (time.sleep,
// sleep_ms, http_get, or a VM-hook yield) can't be called then, so the page
// queues the firing, at most one for each timer. Sleeps, http_get and the end
// of an async entry deliver the queue inside the async entry on the one stack,
// leaving call depth unchanged so a queued callback may still suspend.
//
// One delivery calls each queued timer once. What its callbacks' own sleeps
// queue waits for the next, so a periodic timer faster than its callback
// can't starve the program. Returns false if a Ctrl-C stopped a callback. The
// press was meant for the program the callback interrupted, so it is marked
// pending again there, however the callback ended, as the scheduler does for
// the callbacks it runs. The rest of the queue waits.
//
// A callback is never interrupted by another, or by itself, as on a board: a
// wait inside one delivers nothing, and what comes due meanwhile stays queued.
static bool timer_deliver_batch(void) {
    if (timer_callback_active) {
        return true;
    }
    bool completed = true;
    timer_callback_active = true;
    for (int count = omnipython_timer_queued(); count > 0; --count) {
        int id = omnipython_timer_poll();
        if (id < 0) {
            break;
        }
        sched_kbd_raised = false;
        timer_deliver(id);
        if (sched_kbd_raised) {
            sched_kbd_raised = false;
            mp_sched_keyboard_interrupt();
            completed = false;
            break;
        }
    }
    timer_callback_active = false;
    return completed;
}

// The MICROPY_INTERNAL_EVENT_HOOK path, which time.sleep and the end of an
// async entry take. If the program has ended, nothing comes later to deliver
// what is left, so the page does it.
void omnipython_timer_deliver_queued(void) {
    if (timer_callback_active) {
        return;
    }
    timer_deliver_batch();
    if (omnipython_timer_queued() > 0) {
        omnipython_timer_flush_later();
    }
}

static mp_obj_t bridge_timer_cancel(mp_obj_t id) {
    int timer_id = mp_obj_get_int(id);
    omnipython_timer_cancel(timer_id);
    for (size_t i = 0; i < 64; ++i) {
        if (MP_STATE_VM(wasm_timer_callbacks)[i] != MP_OBJ_NULL && timer_callback_ids[i] == timer_id) {
            MP_STATE_VM(wasm_timer_callbacks)[i] = MP_OBJ_NULL;
            break;
        }
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(bridge_timer_cancel_obj, bridge_timer_cancel);

// Delivers any queued firings to their callbacks and returns None. It once
// returned the queued ids for the caller to deliver; a caller that loops
// until None still works, and one that kept only its own id no longer loses
// everyone else's firings.
static mp_obj_t bridge_timer_poll(void) {
    timer_deliver_batch();
    mp_handle_pending(MP_HANDLE_PENDING_CALLBACKS_AND_EXCEPTIONS);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(bridge_timer_poll_obj, bridge_timer_poll);

static mp_obj_t bridge_audio_state(mp_obj_t input) {
    return mp_obj_new_int(omnipython_audio_state(mp_obj_is_true(input)));
}
static MP_DEFINE_CONST_FUN_OBJ_1(bridge_audio_state_obj, bridge_audio_state);

static mp_obj_t bridge_audio_write(size_t n_args, const mp_obj_t *args) {
    mp_buffer_info_t buf;
    mp_get_buffer_raise(args[0], &buf, MP_BUFFER_READ);
    int result = omnipython_audio_write((uintptr_t)buf.buf, buf.len,
        mp_obj_get_int(args[1]), mp_obj_get_int(args[2]), mp_obj_get_int(args[3]),
        mp_obj_is_true(args[4]), mp_obj_is_true(args[5]));
    if (result < 0) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("audio output is not enabled"));
    }
    return mp_obj_new_int(result);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_audio_write_obj, 6, 6, bridge_audio_write);

static mp_obj_t bridge_audio_read(size_t n_args, const mp_obj_t *args) {
    mp_buffer_info_t buf;
    mp_get_buffer_raise(args[0], &buf, MP_BUFFER_WRITE);
    int result = omnipython_audio_read((uintptr_t)buf.buf, buf.len,
        mp_obj_get_int(args[1]), mp_obj_get_int(args[2]), mp_obj_get_int(args[3]),
        mp_obj_is_true(args[4]), mp_obj_is_true(args[5]));
    if (result < 0) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("microphone is not enabled"));
    }
    return mp_obj_new_int(result);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_audio_read_obj, 6, 6, bridge_audio_read);

static mp_obj_t bridge_audio_clear(mp_obj_t input) {
    omnipython_audio_clear(mp_obj_is_true(input));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(bridge_audio_clear_obj, bridge_audio_clear);

static mp_obj_t bridge_audio_queued(mp_obj_t input) {
    return mp_obj_new_int(omnipython_audio_queued(mp_obj_is_true(input)));
}
static MP_DEFINE_CONST_FUN_OBJ_1(bridge_audio_queued_obj, bridge_audio_queued);

static mp_obj_t bridge_http_get(mp_obj_t url_obj) {
    mp_handle_pending(MP_HANDLE_PENDING_CALLBACKS_AND_EXCEPTIONS);
    #if MICROPY_CAN_SUSPEND
    if (!bridge_can_suspend()) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("http_get: cannot suspend in this context"));
    }
    #endif
    const char *url = mp_obj_str_get_str(url_obj);
    int status = 0;
    size_t len = 0;
    uintptr_t final_url_ptr = 0;
    #if MICROPY_CAN_SUSPEND
    mp_js_suspension_begin();
    #endif
    uintptr_t data_ptr = omnipython_http_get(url, &status, &len, &final_url_ptr);
    #if MICROPY_CAN_SUSPEND
    mp_js_suspension_end();
    #endif
    if (status < 0) {
        free((void *)data_ptr);
        free((void *)final_url_ptr);
        mp_sched_keyboard_interrupt();
        mp_handle_pending(MP_HANDLE_PENDING_CALLBACKS_AND_EXCEPTIONS);
    }
    if (!timer_deliver_batch()) {
        free((void *)data_ptr);
        free((void *)final_url_ptr);
        mp_handle_pending(MP_HANDLE_PENDING_CALLBACKS_AND_EXCEPTIONS);
    }
    if (!data_ptr && status == 0) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("Fetch failed: %s"), url);
    }
    mp_obj_t items[3] = {
        mp_obj_new_int(status),
        mp_obj_new_bytes((const byte *)data_ptr, len),
        final_url_ptr ? mp_obj_new_str((const char *)final_url_ptr, strlen((const char *)final_url_ptr)) : url_obj,
    };
    free((void *)data_ptr);
    free((void *)final_url_ptr);
    return mp_obj_new_tuple(3, items);
}
static MP_DEFINE_CONST_FUN_OBJ_1(bridge_http_get_obj, bridge_http_get);

// sleep_ms(ms, deliver=True): give the page ms milliseconds when the
// suspension gate allows it, waking at once on Ctrl-C, then deliver the timer
// firings that came meanwhile. With deliver False they stay queued for the
// next sleep or poll, so the wait runs no Python, as a board's blocking call
// doesn't: the page's espdl waits on its model this way, and a frame it hands
// back is drawn on before the screen refreshes. When the gate forbids
// suspending (runPython, a JS event handler), fall back to a synchronous
// delay that still checks pending exceptions.
static mp_obj_t bridge_sleep_ms(size_t n_args, const mp_obj_t *args) {
    mp_int_t ms = mp_obj_get_int(args[0]);
    bool deliver = n_args < 2 || mp_obj_is_true(args[1]);
    mp_handle_pending(MP_HANDLE_PENDING_CALLBACKS_AND_EXCEPTIONS);
    #if MICROPY_CAN_SUSPEND
    if (!bridge_can_suspend()) {
        if (ms > 0) {
            mp_hal_delay_ms((mp_uint_t)ms);
        }
        return mp_const_none;
    }
    mp_js_suspension_begin();
    #endif
    int interrupted = omnipython_sleep_ms(ms > 0 ? (int)ms : 0);
    #if MICROPY_CAN_SUSPEND
    mp_js_suspension_end();
    #endif
    if (interrupted) {
        mp_sched_keyboard_interrupt();
        mp_handle_pending(MP_HANDLE_PENDING_CALLBACKS_AND_EXCEPTIONS);
    }
    if (deliver) {
        timer_deliver_batch();
    }
    mp_handle_pending(MP_HANDLE_PENDING_CALLBACKS_AND_EXCEPTIONS);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_sleep_ms_obj, 1, 2, bridge_sleep_ms);

// The page's camera: open starts asking the browser, and state says when it's
// open (1), still opening (0) or failed (below 0).
static mp_obj_t bridge_camera_open(void) {
    omnipython_camera_open();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(bridge_camera_open_obj, bridge_camera_open);

static mp_obj_t bridge_camera_state(void) {
    return mp_obj_new_int(omnipython_camera_state());
}
static MP_DEFINE_CONST_FUN_OBJ_0(bridge_camera_state_obj, bridge_camera_state);

static mp_obj_t bridge_camera_size(void) {
    int size = omnipython_camera_size();
    mp_obj_t items[2] = {
        mp_obj_new_int((size >> 16) & 0xffff),
        mp_obj_new_int(size & 0xffff),
    };
    return mp_obj_new_tuple(2, items);
}
static MP_DEFINE_CONST_FUN_OBJ_0(bridge_camera_size_obj, bridge_camera_size);

// camera_readinto(buf, pic_w, pic_h, x, y, w, h, flags): the next frame into
// the w x h block at (x, y) of a pic_w x pic_h RGB565 picture. 1 when written,
// 0 when no new frame has come.
static mp_obj_t bridge_camera_read(size_t n_args, const mp_obj_t *args) {
    mp_buffer_info_t buf;
    mp_get_buffer_raise(args[0], &buf, MP_BUFFER_WRITE);
    mp_int_t pic_w = mp_obj_get_int(args[1]), pic_h = mp_obj_get_int(args[2]);
    mp_int_t x = mp_obj_get_int(args[3]), y = mp_obj_get_int(args[4]);
    mp_int_t w = mp_obj_get_int(args[5]), h = mp_obj_get_int(args[6]);
    if (pic_w <= 0 || pic_h <= 0 || w <= 0 || h <= 0 || x < 0 || y < 0 || x + w > pic_w || y + h > pic_h) {
        mp_raise_ValueError(MP_ERROR_TEXT("block outside the picture"));
    }
    if ((size_t)(pic_w * pic_h * 2) > buf.len) {
        mp_raise_ValueError(MP_ERROR_TEXT("buffer smaller than the picture"));
    }
    int result = omnipython_camera_read((uintptr_t)buf.buf, buf.len, pic_w, pic_h, x, y, w, h,
        mp_obj_get_int(args[7]));
    if (result < 0) {
        mp_raise_OSError(MP_ENODEV);
    }
    return mp_obj_new_int(result);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(bridge_camera_read_obj, 8, 8, bridge_camera_read);

static mp_obj_t bridge_camera_jpeg(mp_obj_t quality, mp_obj_t flags) {
    size_t len = 0;
    uintptr_t data_ptr = omnipython_camera_jpeg(mp_obj_get_int(quality), mp_obj_get_int(flags), &len);
    if (!data_ptr) {
        return mp_const_none;
    }
    mp_obj_t out = mp_obj_new_bytes((const byte *)data_ptr, len);
    free((void *)data_ptr);
    return out;
}
static MP_DEFINE_CONST_FUN_OBJ_2(bridge_camera_jpeg_obj, bridge_camera_jpeg);

static mp_obj_t bridge_camera_close(void) {
    omnipython_camera_close();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(bridge_camera_close_obj, bridge_camera_close);

static const mp_rom_map_elem_t bridge_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR__wasm_bridge) },
    { MP_ROM_QSTR(MP_QSTR_register_framebuffer), MP_ROM_PTR(&bridge_display_register_obj) },
    { MP_ROM_QSTR(MP_QSTR_unregister_framebuffer), MP_ROM_PTR(&bridge_display_unregister_obj) },
    { MP_ROM_QSTR(MP_QSTR_poll_event), MP_ROM_PTR(&bridge_poll_event_obj) },
    { MP_ROM_QSTR(MP_QSTR_poll_events), MP_ROM_PTR(&bridge_poll_events_obj) },
    { MP_ROM_QSTR(MP_QSTR_clear_events), MP_ROM_PTR(&bridge_clear_events_obj) },
    { MP_ROM_QSTR(MP_QSTR_timer_start), MP_ROM_PTR(&bridge_timer_start_obj) },
    { MP_ROM_QSTR(MP_QSTR_timer_cancel), MP_ROM_PTR(&bridge_timer_cancel_obj) },
    { MP_ROM_QSTR(MP_QSTR_timer_poll), MP_ROM_PTR(&bridge_timer_poll_obj) },
    { MP_ROM_QSTR(MP_QSTR_audio_state), MP_ROM_PTR(&bridge_audio_state_obj) },
    { MP_ROM_QSTR(MP_QSTR_audio_write), MP_ROM_PTR(&bridge_audio_write_obj) },
    { MP_ROM_QSTR(MP_QSTR_audio_readinto), MP_ROM_PTR(&bridge_audio_read_obj) },
    { MP_ROM_QSTR(MP_QSTR_audio_clear), MP_ROM_PTR(&bridge_audio_clear_obj) },
    { MP_ROM_QSTR(MP_QSTR_audio_queued_size), MP_ROM_PTR(&bridge_audio_queued_obj) },
    { MP_ROM_QSTR(MP_QSTR_http_get), MP_ROM_PTR(&bridge_http_get_obj) },
    { MP_ROM_QSTR(MP_QSTR_sleep_ms), MP_ROM_PTR(&bridge_sleep_ms_obj) },
    { MP_ROM_QSTR(MP_QSTR_camera_open), MP_ROM_PTR(&bridge_camera_open_obj) },
    { MP_ROM_QSTR(MP_QSTR_camera_state), MP_ROM_PTR(&bridge_camera_state_obj) },
    { MP_ROM_QSTR(MP_QSTR_camera_size), MP_ROM_PTR(&bridge_camera_size_obj) },
    { MP_ROM_QSTR(MP_QSTR_camera_readinto), MP_ROM_PTR(&bridge_camera_read_obj) },
    { MP_ROM_QSTR(MP_QSTR_camera_jpeg), MP_ROM_PTR(&bridge_camera_jpeg_obj) },
    { MP_ROM_QSTR(MP_QSTR_camera_close), MP_ROM_PTR(&bridge_camera_close_obj) },
};
static MP_DEFINE_CONST_DICT(bridge_globals, bridge_globals_table);

const mp_obj_module_t wasm_bridge_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&bridge_globals,
};
MP_REGISTER_MODULE(MP_QSTR__wasm_bridge, wasm_bridge_module);
