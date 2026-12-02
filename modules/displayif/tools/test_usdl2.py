# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Smoke test for usdl2 (MicroPython unix/windows or CircuitPython unix)."""

import struct
import usdl2

# SDL_INIT_VIDEO
assert usdl2.SDL_INIT_VIDEO == 0x00000020
assert usdl2.SDL_HINT_ORIENTATIONS == "SDL_IOS_ORIENTATIONS"
assert callable(usdl2.SDL_SetHint)
assert usdl2.SDL_Init(usdl2.SDL_INIT_VIDEO) == 0

# Joystick subsystem API (parity with the original displaydev SDL implementation)
assert usdl2.SDL_InitSubSystem(usdl2.SDL_INIT_JOYSTICK) == 0
assert isinstance(usdl2.SDL_NumJoysticks(), int)

win = usdl2.SDL_CreateWindow("usdl2 test", 100, 100, 320, 240, 0)
assert win

renderer = usdl2.SDL_CreateRenderer(win, -1, usdl2.SDL_RENDERER_ACCELERATED)
if not renderer:
    renderer = usdl2.SDL_CreateRenderer(win, -1, usdl2.SDL_RENDERER_SOFTWARE)
assert renderer

usdl2.SDL_SetRenderDrawColor(renderer, 32, 64, 128, 255)
usdl2.SDL_RenderClear(renderer)
usdl2.SDL_RenderPresent(renderer)

# SDL_Rect / SDL_Point helpers
rect = usdl2.SDL_Rect(1, 2, 3, 4)
assert len(rect) == 16
point = usdl2.SDL_Point(5, 6)
assert len(point) == 8

# Synthetic joystick events: verify Event subviews match SDL2 layout.
def _pack_event(event_type, payload):
    buf = bytearray(56)
    struct.pack_into("<I", buf, 0, event_type)
    buf[8:8 + len(payload)] = payload
    return usdl2.SDL_Event(buf)


axis_evt = _pack_event(
    usdl2.SDL_JOYAXISMOTION,
    struct.pack("<iBxxxh", 1, 2, -16384),
)
assert axis_evt.jaxis.which == 1
assert axis_evt.jaxis.axis == 2
assert axis_evt.jaxis.value == -16384

ball_evt = _pack_event(
    usdl2.SDL_JOYBALLMOTION,
    struct.pack("<iBxxxhh", 3, 1, 10, -5),
)
assert ball_evt.jball.which == 3
assert ball_evt.jball.ball == 1
assert ball_evt.jball.xrel == 10
assert ball_evt.jball.yrel == -5

hat_evt = _pack_event(
    usdl2.SDL_JOYHATMOTION,
    struct.pack("<iBBxx", 4, 0, 0x05),
)
assert hat_evt.jhat.which == 4
assert hat_evt.jhat.hat == 0
assert hat_evt.jhat.value == 0x05

btn_evt = _pack_event(
    usdl2.SDL_JOYBUTTONDOWN,
    struct.pack("<iBBBB", 5, 7, 1, 0, 0),
)
assert btn_evt.jbutton.which == 5
assert btn_evt.jbutton.button == 7
assert btn_evt.jbutton.state == 1

# SDL_TouchFingerEvent (event.tfinger.*) — SDL2 layout only.
assert usdl2.SDL_FINGERDOWN == 0x700
assert usdl2.SDL_FINGERUP == 0x701
assert usdl2.SDL_FINGERMOTION == 0x702
finger_evt = _pack_event(
    usdl2.SDL_FINGERDOWN,
    struct.pack("<qqfffffI", 9, 3, 0.25, 0.5, 0.01, -0.02, 0.75, 42),
)
assert finger_evt.tfinger.touchId == 9
assert finger_evt.tfinger.fingerId == 3
assert abs(finger_evt.tfinger.x - 0.25) < 1e-6
assert abs(finger_evt.tfinger.y - 0.5) < 1e-6
assert abs(finger_evt.tfinger.dx - 0.01) < 1e-6
assert abs(finger_evt.tfinger.dy - (-0.02)) < 1e-6
assert abs(finger_evt.tfinger.pressure - 0.75) < 1e-6
assert finger_evt.tfinger.windowID == 42

# SDL_Event helper
empty = usdl2.SDL_Event()
assert empty.type == 0
wrapped = usdl2.SDL_Event(btn_evt)
assert wrapped.jbutton.button == 7
assert usdl2.SDL_Event(btn_evt) is btn_evt

# Timer API (multimer / displaydev)
assert usdl2.SDL_INIT_TIMER == 0x00000001
assert usdl2.SDL_Init(usdl2.SDL_INIT_TIMER) == 0
assert usdl2.SDL_InitSubSystem(usdl2.SDL_INIT_TIMER) == 0
assert callable(usdl2.SDL_PumpEvents)

_timer_ticks = []


def _timer_cb(interval, _param):
    _timer_ticks.append(interval)
    return interval


_tcb = usdl2.SDL_TimerCallback(_timer_cb)
_timer = usdl2.SDL_AddTimer(50, _tcb, None)
assert _timer

import time

_poll = usdl2.SDL_Event()
_deadline = time.time() + 0.25
while time.time() < _deadline:
    usdl2.SDL_PumpEvents()
    while usdl2.SDL_PollEvent(_poll):
        pass
    time.sleep(0.01)

assert usdl2.SDL_RemoveTimer(_timer)
assert len(_timer_ticks) > 0

event = usdl2.SDL_Event()
while usdl2.SDL_PollEvent(event):
    if event.type == usdl2.SDL_QUIT:
        break

# Window and renderer sizes, and reading the renderer's pixels back.
assert usdl2.SDL_GetWindowSize(win) == (320, 240)
out_w, out_h = usdl2.SDL_GetRendererOutputSize(renderer)
assert out_w > 0 and out_h > 0
usdl2.SDL_SetRenderDrawColor(renderer, 10, 20, 30, 255)
usdl2.SDL_RenderClear(renderer)
pixels = bytearray(4 * 4 * 4)
usdl2.SDL_RenderReadPixels(renderer, usdl2.SDL_Rect(0, 0, 4, 4), usdl2.SDL_PIXELFORMAT_ARGB8888, pixels, 16)
assert struct.unpack_from("<I", pixels, 0)[0] & 0xFFFFFF == 0x0A141E

# Blend modes are SDL's own values, so each draws as its name says: a
# half-transparent red pixel over opaque blue replaces it, mixes with it, or
# adds to it.
assert (usdl2.SDL_BLENDMODE_NONE, usdl2.SDL_BLENDMODE_BLEND, usdl2.SDL_BLENDMODE_ADD,
        usdl2.SDL_BLENDMODE_MOD, usdl2.SDL_BLENDMODE_MUL) == (0, 1, 2, 4, 8)
texture = usdl2.SDL_CreateTexture(
    renderer, usdl2.SDL_PIXELFORMAT_ARGB8888, usdl2.SDL_TEXTUREACCESS_STREAMING, 1, 1)
assert texture, usdl2.SDL_GetError()
assert usdl2.SDL_UpdateTexture(texture, None, struct.pack("<I", 0x80FF0000), 4) == 0


def _drawn_over_blue(mode):
    usdl2.SDL_SetRenderDrawColor(renderer, 0, 0, 255, 255)
    usdl2.SDL_RenderClear(renderer)
    assert usdl2.SDL_SetTextureBlendMode(texture, mode) == 0, usdl2.SDL_GetError()
    usdl2.SDL_RenderCopy(renderer, texture, None, usdl2.SDL_Rect(0, 0, 4, 4))
    usdl2.SDL_RenderReadPixels(renderer, usdl2.SDL_Rect(0, 0, 1, 1), usdl2.SDL_PIXELFORMAT_ARGB8888, pixels, 4)
    argb = struct.unpack_from("<I", pixels, 0)[0]
    return (argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF


assert _drawn_over_blue(usdl2.SDL_BLENDMODE_NONE) == (255, 0, 0)
red, green, blue = _drawn_over_blue(usdl2.SDL_BLENDMODE_BLEND)
assert green == 0 and 120 <= red <= 136 and 120 <= blue <= 136, (red, green, blue)
red, green, blue = _drawn_over_blue(usdl2.SDL_BLENDMODE_ADD)
assert (green, blue) == (0, 255) and 120 <= red <= 136, (red, green, blue)
usdl2.SDL_DestroyTexture(texture)

# SDL's virtual joystick: a pad with two axes, four buttons and a hat,
# read back through the same calls a real one is read with.
assert usdl2.SDL_WasInit(usdl2.SDL_INIT_JOYSTICK)
assert usdl2.SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS == "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"
assert usdl2.SDL_JoystickEventState(usdl2.SDL_QUERY) in (usdl2.SDL_IGNORE, usdl2.SDL_ENABLE)
before = usdl2.SDL_NumJoysticks()
index = usdl2.SDL_JoystickAttachVirtual(usdl2.SDL_JOYSTICK_TYPE_GAMECONTROLLER, 2, 4, 1)
assert index >= 0, usdl2.SDL_GetError()
assert usdl2.SDL_NumJoysticks() == before + 1
pad = usdl2.SDL_JoystickOpen(index)
assert pad, usdl2.SDL_GetError()
assert isinstance(usdl2.SDL_JoystickName(pad), str)
assert usdl2.SDL_JoystickGetAttached(pad) == 1
assert usdl2.SDL_JoystickNumAxes(pad) == 2
assert usdl2.SDL_JoystickNumButtons(pad) == 4
assert usdl2.SDL_JoystickNumHats(pad) == 1
assert usdl2.SDL_JoystickSetVirtualAxis(pad, 1, -12345) == 0
assert usdl2.SDL_JoystickSetVirtualButton(pad, 2, 1) == 0
assert usdl2.SDL_JoystickSetVirtualHat(pad, 0, usdl2.SDL_HAT_UP | usdl2.SDL_HAT_RIGHT) == 0
usdl2.SDL_JoystickUpdate()
assert usdl2.SDL_JoystickGetAxis(pad, 1) == -12345
assert usdl2.SDL_JoystickGetButton(pad, 2) == 1
assert usdl2.SDL_JoystickGetButton(pad, 0) == 0
assert usdl2.SDL_JoystickGetHat(pad, 0) == usdl2.SDL_HAT_UP | usdl2.SDL_HAT_RIGHT
assert usdl2.SDL_JoystickDetachVirtual(index) == 0
usdl2.SDL_JoystickUpdate()
assert usdl2.SDL_JoystickGetAttached(pad) == 0
usdl2.SDL_JoystickClose(pad)
usdl2.SDL_QuitSubSystem(usdl2.SDL_INIT_JOYSTICK)
assert not usdl2.SDL_WasInit(usdl2.SDL_INIT_JOYSTICK)

usdl2.SDL_DestroyRenderer(renderer)
usdl2.SDL_DestroyWindow(win)
usdl2.SDL_Quit()

print("usdl2 smoke test ok")
