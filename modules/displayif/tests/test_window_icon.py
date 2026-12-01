# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Give an SDL window an icon through usdl2, as SDLDisplay does on Linux and macOS.

Runs under the unix port with ``SDL_VIDEODRIVER=dummy``: the dummy driver keeps
no icon, so this checks the bindings exist, take their arguments and refuse a
buffer too short for the surface. What a desktop shows is checked by hand.
"""

import usdl2

assert usdl2.SDL_Init(usdl2.SDL_INIT_VIDEO) == 0, usdl2.SDL_GetError()
win = usdl2.SDL_CreateWindow("icon test", 0, 0, 64, 64, usdl2.SDL_WINDOW_HIDDEN)
assert win, usdl2.SDL_GetError()

# A 4x4 icon, one byte each of red, green, blue and alpha per pixel: ABGR8888
# names a 32-bit pixel from its high byte down, which a little-endian host
# stores as R, G, B, A.
pixels = bytes((255, 0, 0, 255)) * 16
surface = usdl2.SDL_CreateRGBSurfaceWithFormatFrom(
    pixels, 4, 4, 32, 16, usdl2.SDL_PIXELFORMAT_ABGR8888
)
assert surface, usdl2.SDL_GetError()
usdl2.SDL_SetWindowIcon(win, surface)
usdl2.SDL_FreeSurface(surface)

try:
    usdl2.SDL_CreateRGBSurfaceWithFormatFrom(
        pixels[:-1], 4, 4, 32, 16, usdl2.SDL_PIXELFORMAT_ABGR8888
    )
except ValueError:
    pass
else:
    raise AssertionError("a short pixel buffer was accepted")

usdl2.SDL_DestroyWindow(win)
usdl2.SDL_Quit()
print("usdl2 window icon OK")
