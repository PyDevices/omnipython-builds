# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# tsmux: MPEG-TS from H.264 access units (and castio's LPCM track), and HLS
# segments with their playlist. C only, every port; castio muxes through its
# C core. Moved out of castio (media modules roadmap, Phase 4).
c_module(".")
