#ifndef QRIO_QUIRC_H
#define QRIO_QUIRC_H

// ESP vision also embeds quirc. Keep this copy's linker symbols private to qrio.
#define quirc_begin qrio_quirc_begin
#define quirc_count qrio_quirc_count
#define quirc_decode qrio_quirc_decode
#define quirc_destroy qrio_quirc_destroy
#define quirc_end qrio_quirc_end
#define quirc_extract qrio_quirc_extract
#define quirc_flip qrio_quirc_flip
#define quirc_new qrio_quirc_new
#define quirc_resize qrio_quirc_resize
#define quirc_strerror qrio_quirc_strerror
#define quirc_version qrio_quirc_version
#define quirc_version_db qrio_quirc_version_db

#include "../third_party/quirc/quirc.h"

#endif
