// Browser half of the builtin _wasm_bridge module. All buffer views are
// reacquired from HEAPU8 at the point of use so ALLOW_MEMORY_GROWTH is safe.
mergeInto(LibraryManager.library, {
    // Per-canvas display state (framebuffer/paint + its own input queue),
    // keyed by canvas id string. Everything else (audio, timers, http) stays
    // process-global — only display + input needs to be per-canvas, since
    // EncoderEmu-style secondary surfaces (lv_encoder_emu.py) register their
    // own canvas alongside the primary display.
    $omnipython_state: {
        displays: new Map(),
        animation: 0,
        timers: new Map(),
        firedTimers: [],
        flushingTimers: false,
        timerFirings: [],
        timerDeliveries: [],
        audioContext: null,
        audioEnabled: false,
        audioUnlock: null,
        microphoneEnabled: false,
        // A program opened the microphone before the page had it: it's
        // turned on at the next click or key press, or at once when audio
        // already runs.
        microphoneWanted: false,
        audioEnd: 0,
        audioSources: new Set(),
        audioQueuedBytes: 0,
        inputFrames: [],
        mediaStream: null,
        mediaNode: null,
        processor: null,
        // The speaker and microphone chosen for the page (a deviceId, '' for
        // the browser's default), and the last error routing to one, once.
        route: {out: '', in: '', camera: ''},
        routeErrors: {out: null, in: null},
        // The page's camera while a program has it open: its stream, the
        // video element that plays it, and where opening it stands.
        camera: null,
    },

    $omnipython_write_event: (ptr, event) => {
        const types={pointerdown:1,pointermove:2,pointerup:3,pointercancel:4,wheel:5,keydown:6,keyup:7,focus:8,blur:9};
        const pointerTypes={mouse:0,touch:1,pen:2};
        const ints=new Int32Array(HEAPU8.buffer,ptr,18);
        ints[0]=types[event.type]||0;
        ints[1]=event.x||0; ints[2]=event.y||0;
        ints[3]=event.movementX||0; ints[4]=event.movementY||0;
        ints[5]=event.button||0; ints[6]=event.buttons||0;
        ints[7]=Math.round((event.pressure||0)*1000); ints[8]=event.pointerId||0;
        ints[9]=pointerTypes[event.pointerType]||0; ints[10]=+!!event.primary;
        ints[11]=Math.round((event.deltaX||0)*1000); ints[12]=Math.round((event.deltaY||0)*1000);
        ints[13]=Math.round((event.deltaZ||0)*1000); ints[14]=event.deltaMode||0;
        ints[15]=event.location||0;
        ints[16]=(+!!event.altKey)|(+!!event.ctrlKey<<1)|(+!!event.metaKey<<2)|(+!!event.shiftKey<<3);
        ints[17]=+!!event.repeat;
        stringToUTF8(event.key||'',ptr+72,64);
        stringToUTF8(event.code||'',ptr+136,64);
        return ints[0];
    },

    $omnipython_get_display__deps: ['$omnipython_state'],
    $omnipython_get_display: (canvasId) => {
        let display = omnipython_state.displays.get(canvasId);
        if (!display) {
            display = {framebuffer:null, canvas:null, context:null, image:null, framesPainted:0, eventRing:null, events:[]};
            omnipython_state.displays.set(canvasId, display);
        }
        return display;
    },

    $omnipython_push_event__deps: ['$omnipython_get_display', '$omnipython_write_event'],
    $omnipython_push_event: (canvasId, event) => {
        const display = omnipython_get_display(canvasId);
        const ring = display.eventRing;
        if(ring && event.type!=='gamepad') {
            const base=ring.ptr, head=HEAPU32[base>>2], tail=HEAPU32[(base>>2)+1];
            if(event.type==='pointermove' && head!==tail) {
                const last=(head+ring.capacity-1)%ring.capacity;
                const lastPtr=base+8+last*ring.stride;
                if(HEAP32[lastPtr>>2]===2 && HEAP32[(lastPtr>>2)+8]===(event.pointerId||0)) {
                    omnipython_write_event(lastPtr,event); return;
                }
            }
            const recordPtr=base+8+head*ring.stride;
            if(omnipython_write_event(recordPtr,event)) {
                const next=(head+1)%ring.capacity;
                if(next===tail) HEAPU32[(base>>2)+1]=(tail+1)%ring.capacity;
                HEAPU32[base>>2]=next;
                return;
            }
        }
        const queue = display.events;
        const coalesced = event.type === 'pointermove'
            ? (candidate) => candidate.type === 'pointermove' && candidate.pointerId === event.pointerId
            : event.type === 'gamepad'
                ? (candidate) => candidate.type === 'gamepad' && candidate.index === event.index
                : null;
        if (coalesced) {
            const index = queue.findLastIndex(coalesced);
            if (index >= 0) { queue[index] = event; return; }
        }
        {
            if (queue.length >= 256) queue.shift();
            queue.push(event);
        }
    },

    $omnipython_relative_point: (canvas, event) => {
        const rect = canvas.getBoundingClientRect();
        return {
            x: Math.round((event.clientX - rect.left) * canvas.width / rect.width),
            y: Math.round((event.clientY - rect.top) * canvas.height / rect.height),
        };
    },

    $omnipython_install_input__deps: ['$omnipython_state', '$omnipython_push_event', '$omnipython_relative_point'],
    $omnipython_install_input: (canvas, canvasId) => {
        if (canvas.__omnipythonInputInstalled) return;
        canvas.__omnipythonInputInstalled = true;
        canvas.tabIndex = canvas.tabIndex >= 0 ? canvas.tabIndex : 0;
        const modifiers = (e) => ({altKey:e.altKey, ctrlKey:e.ctrlKey, metaKey:e.metaKey, shiftKey:e.shiftKey});
        // Named and tracked on the element (rather than anonymous closures) so a
        // future register on this same canvas - a new WASM instance after a VM
        // restart, most likely - can strip them via omnipython_release_canvas
        // before installing its own. Without that, events from a second
        // instance would keep calling into the first instance's closures - and
        // with them, its whole WASM heap - forever.
        const listeners = [];
        const on = (name, handler, opts) => {
            canvas.addEventListener(name, handler, opts);
            listeners.push([name, handler, opts]);
        };
        canvas.__omnipythonListeners = listeners;
        for (const name of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) {
            on(name, (e) => {
                const p = omnipython_relative_point(canvas, e);
                omnipython_push_event(canvasId, Object.assign({type:name, x:p.x, y:p.y, movementX:e.movementX||0, movementY:e.movementY||0, button:e.button, buttons:e.buttons, pressure:e.pressure, pointerId:e.pointerId, pointerType:e.pointerType, primary:e.isPrimary}, modifiers(e)));
                if (name === 'pointerdown') {
                    canvas.focus();
                    try { canvas.setPointerCapture(e.pointerId); } catch (_) { /* Synthetic events have no active pointer. */ }
                }
                e.preventDefault();
            });
        }
        on('wheel', (e) => {
            const p = omnipython_relative_point(canvas, e);
            omnipython_push_event(canvasId, Object.assign({type:'wheel', x:p.x, y:p.y, deltaX:e.deltaX, deltaY:e.deltaY, deltaZ:e.deltaZ, deltaMode:e.deltaMode}, modifiers(e)));
            e.preventDefault();
        }, {passive:false});
        for (const name of ['keydown', 'keyup']) {
            on(name, (e) => {
                omnipython_push_event(canvasId, Object.assign({type:name, key:e.key, code:e.code, repeat:e.repeat, location:e.location}, modifiers(e)));
                if (e.key === 'Backspace' || e.key === 'Escape' || e.key === 'BrowserBack') e.preventDefault();
            });
        }
        on('focus', () => omnipython_push_event(canvasId, {type:'focus'}));
        on('blur', () => omnipython_push_event(canvasId, {type:'blur'}));
        canvas.focus();
    },

    // The other half of $omnipython_install_input's guard: drops this instance's
    // listeners from a canvas so whichever WASM instance registers on it next -
    // typically a fresh one after a VM restart - can install its own instead of
    // silently reusing ours. Safe to call on a canvas that never had listeners.
    $omnipython_release_canvas: (canvas) => {
        for (const [name, handler, opts] of canvas.__omnipythonListeners || []) {
            canvas.removeEventListener(name, handler, opts);
        }
        canvas.__omnipythonListeners = null;
        canvas.__omnipythonInputInstalled = false;
    },

    // RGB565 to the canvas's RGBA, one entry for each of the 65536 values.
    $omnipython_rgba__deps: ['$omnipython_state'],
    $omnipython_rgba: () => {
        if (!omnipython_state.rgba) {
            const table = omnipython_state.rgba = new Uint32Array(65536);
            const color = new Uint8ClampedArray(4);
            const word = new Uint32Array(color.buffer);
            for (let value = 0; value < 65536; value++) {
                color[0] = ((value >> 11) & 31) * 255 / 31;
                color[1] = ((value >> 5) & 63) * 255 / 63;
                color[2] = (value & 31) * 255 / 31;
                color[3] = 255;
                table[value] = word[0];
            }
        }
        return omnipython_state.rgba;
    },

    $omnipython_paint__deps: ['$omnipython_state', '$omnipython_push_event', '$omnipython_rgba'],
    $omnipython_paint: () => {
        const state = omnipython_state;
        let active = false;
        for (const display of state.displays.values()) {
            const fb = display.framebuffer;
            if (!fb || !display.context) continue;
            active = true;
            // This scan runs every frame and shares its thread with the audio
            // writes, so it has to be cheap: a table lookup, and only for the
            // pixels that changed, and no canvas call when none did.
            const count = fb.width * fb.height;
            const src = fb.ptr & 1 ? new Uint16Array(HEAPU8.slice(fb.ptr, fb.ptr + count * 2).buffer)
                                   : new Uint16Array(HEAPU8.buffer, fb.ptr, count);
            const {shown, pixels} = display;
            const rgba = omnipython_rgba();
            let changed = !display.painted;
            for (let i = 0; i < count; i++) {
                const value = src[i];
                if (value !== shown[i]) {
                    shown[i] = value;
                    pixels[i] = rgba[value];
                    changed = true;
                }
            }
            if (changed) {
                display.context.putImageData(display.image, 0, 0);
                display.painted = true;
            }
            display.framesPainted++;
        }
        if (!active) { state.animation = 0; return; }
        if (navigator.getGamepads) {
            for (const pad of navigator.getGamepads()) if (pad) {
                for (const canvasId of state.displays.keys()) {
                    omnipython_push_event(canvasId, {type:'gamepad', index:pad.index, connected:pad.connected, buttons:pad.buttons.map(b => ({pressed:b.pressed, touched:b.touched, value:b.value})), axes:Array.from(pad.axes)});
                }
                break;
            }
        }
        state.animation = requestAnimationFrame(omnipython_paint);
    },

    $omnipython_export_host__deps: ['$omnipython_state', '$omnipython_release_canvas', '$omnipython_disarm_audio_unlock', '$omnipython_enable_audio', '$omnipython_route_out', '$omnipython_open_microphone', '$omnipython_camera_start', '$omnipython_camera_stop'],
    $omnipython_export_host: () => {
        if (Module.omnipythonBridge) return;
        Module.omnipythonBridge = {
            /*
             * Releases everything this instance holds in the host page: the
             * paint loop, the canvas listeners, pending timers, and any audio
             * still playing or recording. Meant to run right before an embedder
             * discards this Module for a fresh one - a VM restart, most likely -
             * so the old instance's WASM heap (kept alive otherwise by nothing
             * but its own rAF callback and DOM listeners) actually becomes
             * garbage instead of accumulating on every restart, and so canvas
             * input reaches whichever instance registers on it next rather than
             * silently continuing to reach this one.
             *
             * Idempotent - calling it twice, or on an instance that never
             * registered a display, does nothing harmful.
             */
            shutdown: () => {
                const state = omnipython_state;
                if (state.animation) {
                    cancelAnimationFrame(state.animation);
                    state.animation = 0;
                }
                for (const display of state.displays.values()) {
                    if (display.canvas) omnipython_release_canvas(display.canvas);
                }
                state.displays.clear();
                for (const timer of state.timers.values()) {
                    timer.periodic ? clearInterval(timer.handle) : clearTimeout(timer.handle);
                }
                state.timers.clear();
                state.firedTimers.length = 0;
                for (const source of state.audioSources) {
                    try { source.stop(); } catch (_) { /* already finished */ }
                }
                state.audioSources.clear();
                omnipython_disarm_audio_unlock();
                state.audioQueuedBytes = 0;
                state.inputFrames.length = 0;
                if (state.processor) { try { state.processor.disconnect(); } catch (_) {} }
                if (state.mediaNode) { try { state.mediaNode.disconnect(); } catch (_) {} }
                if (state.mediaStream) { for (const track of state.mediaStream.getTracks()) track.stop(); }
                state.processor = null;
                state.mediaNode = null;
                state.mediaStream = null;
                state.microphoneEnabled = false;
                state.microphoneWanted = false;
                if (state.audioContext) {
                    try { state.audioContext.close(); } catch (_) {}
                    state.audioContext = null;
                }
                state.audioEnabled = false;
                omnipython_camera_stop();
            },
            enableAudio: (microphone=false) => omnipython_enable_audio(microphone),
            /*
             * Sends the page's sound to a speaker ('out') or records from a
             * microphone ('in'): a deviceId from enumerateDevices, or '' for
             * the browser's default. It holds for audio not on yet, and moves
             * what's playing or recording now. routeError(way) hands back the
             * last failure once, or null.
             */
            route: (way, deviceId) => {
                const state = omnipython_state;
                state.route[way] = deviceId || '';
                if (way === 'out') return omnipython_route_out();
                if (way === 'camera') return omnipython_camera_start();
                if (state.microphoneEnabled && state.audioContext && state.processor) {
                    return omnipython_open_microphone().catch((error) => {
                        state.routeErrors.in = "can't record from that microphone: " + (error && error.message || error);
                    });
                }
                return Promise.resolve();
            },
            routeError: (way) => {
                const error = omnipython_state.routeErrors[way];
                omnipython_state.routeErrors[way] = null;
                return error;
            },
            permissions: () => ({audio:omnipython_state.audioEnabled, microphone:omnipython_state.microphoneEnabled}),
            stats: () => ({
                events:Array.from(omnipython_state.displays.values()).reduce((n,d)=>n+d.events.length,0),
                timers:omnipython_state.timers.size,
                frames:Array.from(omnipython_state.displays.values()).reduce((n,d)=>n+d.framesPainted,0),
                queuedAudioBytes:omnipython_state.audioQueuedBytes,
                queuedAudioMs:Math.max(0, (omnipython_state.audioEnd - (omnipython_state.audioContext?.currentTime || 0)) * 1000),
                timerFirings:omnipython_state.timerFirings.slice(),
                timerDeliveries:omnipython_state.timerDeliveries.slice(),
            }),
            resetTimerFirings: () => {
                omnipython_state.timerFirings.length = 0;
                omnipython_state.timerDeliveries.length = 0;
            },
            injectMicrophone: (channels, rate=48000) => {
                omnipython_state.microphoneEnabled = true;
                omnipython_state.inputFrames.push({channels:channels.map(x => Float32Array.from(x)), rate, offset:0});
            },
        };
    },

    omnipython_display_register__deps: ['$omnipython_get_display', '$omnipython_install_input', '$omnipython_paint', '$omnipython_export_host', '$omnipython_rgba'],
    omnipython_display_register: (ptr, len, width, height, canvasPtr) => {
        if (typeof document === 'undefined') return 0;
        const canvasId = UTF8ToString(canvasPtr);
        const canvas = document.getElementById(canvasId);
        if (!canvas) return 0;
        canvas.width = width; canvas.height = height;
        const context = canvas.getContext('2d', {alpha:false});
        const display = omnipython_get_display(canvasId);
        display.framebuffer = {ptr, len, width, height};
        display.canvas = canvas;
        display.context = context;
        display.image = context.createImageData(width, height);
        // What the canvas shows, as RGB565, and the same pixels as the words of
        // the image: both start black, to match the framebuffer's zeros.
        display.shown = new Uint16Array(width * height);
        display.pixels = new Uint32Array(display.image.data.buffer);
        display.pixels.fill(omnipython_rgba()[0]);
        display.painted = false;
        display.framesPainted = 0;
        omnipython_install_input(canvas, canvasId);
        omnipython_export_host();
        if (!omnipython_state.animation) omnipython_state.animation = requestAnimationFrame(omnipython_paint);
        return 1;
    },

    omnipython_display_unregister__deps: ['$omnipython_state'],
    omnipython_display_unregister: (canvasPtr) => {
        omnipython_state.displays.delete(UTF8ToString(canvasPtr));
    },

    omnipython_event_poll__deps: ['$omnipython_get_display'],
    omnipython_event_poll: (canvasPtr, lenPtr) => {
        const display = omnipython_get_display(UTF8ToString(canvasPtr));
        if (!display.events.length) return 0;
        const text = JSON.stringify(display.events.shift());
        const len = lengthBytesUTF8(text);
        const ptr = _malloc(len + 1);
        stringToUTF8(text, ptr, len + 1);
        HEAPU32[lenPtr >> 2] = len;
        return ptr;
    },
    omnipython_event_set_buffer__deps: ['$omnipython_get_display'],
    omnipython_event_set_buffer: (canvasPtr, ptr, capacity, stride) => {
        omnipython_get_display(UTF8ToString(canvasPtr)).eventRing = ptr ? {ptr,capacity,stride} : null;
    },
    omnipython_event_clear__deps: ['$omnipython_get_display'],
    omnipython_event_clear: (canvasPtr) => {
        const display = omnipython_get_display(UTF8ToString(canvasPtr));
        display.events.length = 0;
        const ring = display.eventRing;
        if(ring) { HEAPU32[ring.ptr>>2]=0; HEAPU32[(ring.ptr>>2)+1]=0; }
    },

    omnipython_host_reset__deps: ['$omnipython_state', '$omnipython_release_canvas'],
    omnipython_host_reset: () => {
        const state = omnipython_state;
        if (state.animation) {
            cancelAnimationFrame(state.animation);
            state.animation = 0;
        }
        for (const display of state.displays.values()) {
            if (display.canvas) omnipython_release_canvas(display.canvas);
        }
        state.displays.clear();
        state.firedTimers.length = 0;
        for (const timer of state.timers.values()) {
            timer.periodic ? clearInterval(timer.handle) : clearTimeout(timer.handle);
        }
        state.timers.clear();
        for (const source of state.audioSources) source.stop();
        state.audioSources.clear();
        state.audioQueuedBytes = 0;
        state.audioEnd = state.audioContext?.currentTime || 0;
        state.inputFrames.length = 0;
    },

    $omnipython_drop_fired__deps: ['$omnipython_state'],
    $omnipython_drop_fired: (id) => {
        const fired = omnipython_state.firedTimers;
        for (let i = fired.length - 1; i >= 0; i--) if (fired[i] === id) fired.splice(i, 1);
    },
    // os.dupterm input: a stream's os.dupterm_notify() leaves characters in
    // the port's stdin buffer, and the event-driven REPL takes them here, one
    // at a time, from the top of the event loop, so a line typed into a
    // dupterm stream may sleep or fetch as one typed at the page's REPL does.
    $omnipython_feed_repl__deps: ['$omnipython_state'],
    $omnipython_feed_repl: async () => {
        const state = omnipython_state;
        if (state.feedingRepl || !Module._mp_js_stdin_pending) return;
        state.feedingRepl = true;
        try {
            const pending = await mp_js_when_ready(() => {
                if (!Module._mp_js_stdin_pending()) return false;
                if (!Module._mp_js_repl_started()) Module.ccall('mp_js_repl_init', 'null', [], []);
                return true;
            });
            if (!pending) return;
            const feedChar = async () => {
                const c = Module._mp_js_stdin_rx_chr();
                if (c < 0) return false;
                await Module.ccall('mp_js_repl_process_char_async', 'number', ['number'], [c], {async: true});
                return true;
            };
            while (await mp_js_when_ready(feedChar)) {
                // Feed one character at a time so a suspended line finishes first.
            }
        } finally {
            state.feedingRepl = false;
        }
    },
    $omnipython_dispatch_timer__deps: ['$omnipython_state'],
    $omnipython_dispatch_timer: (id) => {
        // An idle timer callback can suspend in the bridge's sleep or fetch.
        // Use the same async entry tracking as the REPL and the Python proxies.
        // Ctrl-C can wake an idle timer without changing dupterm buffering.
        // Set the default before entering Python so kbd_intr can override it.
        Module.mpAsyncifyIdleInterruptChar = 0x03;
        const clear = () => { delete Module.mpAsyncifyIdleInterruptChar; };
        let done;
        try {
            done = Module.ccall('omnipython_timer_dispatch', 'null', ['number'], [id], {async: true});
        } finally {
            if (done && Asyncify.currData) done.then(clear, clear);
            else clear();
        }
        const deliveries = omnipython_state.timerDeliveries;
        deliveries.push({id, at:performance.now()});
        if (deliveries.length > 512) deliveries.shift();
    },
    omnipython_timer_start__deps: ['$omnipython_state', '$omnipython_drop_fired', '$omnipython_feed_repl',
        '$omnipython_dispatch_timer', 'omnipython_timer_flush_later'],
    omnipython_timer_start: (id, delay, periodic) => {
        const state = omnipython_state;
        const old = state.timers.get(id); if (old) old.periodic ? clearInterval(old.handle) : clearTimeout(old.handle);
        // A restart drops the old timer's firings that are still queued.
        omnipython_drop_fired(id);
        const fire = () => {
            // The callback can rearm this ID, so remove the expired handle first.
            if (!periodic) state.timers.delete(id);
            state.timerFirings.push({id, at:performance.now()});
            if (state.timerFirings.length > 512) state.timerFirings.shift();
            // Firings already waiting go first, so a timer whose callback takes
            // longer than its period can't keep every other timer out.
            const idle = typeof Asyncify === 'undefined' || !Asyncify.currData;
            if (idle && !state.firedTimers.length && Module._omnipython_timer_dispatch) {
                omnipython_dispatch_timer(id);
            } else if (!state.firedTimers.includes(id)) {
                // Like a board's soft timer, one that is already waiting doesn't
                // queue a second firing.
                state.firedTimers.push(id);
                if (idle) _omnipython_timer_flush_later();
            }
            // A one-shot firing during a sleep may be the last chance to
            // schedule the feed. It checks stdin once Python can run again.
            if (!state.feedingRepl && (Asyncify.currData || Module._mp_js_stdin_pending?.())) {
                setTimeout(omnipython_feed_repl, 0);
            }
        };
        const handle = periodic ? setInterval(fire, delay) : setTimeout(fire, delay);
        state.timers.set(id, {handle, periodic});
    },
    omnipython_timer_cancel__deps: ['$omnipython_state', '$omnipython_drop_fired'],
    omnipython_timer_cancel: (id) => { const t=omnipython_state.timers.get(id); if (t) { t.periodic ? clearInterval(t.handle) : clearTimeout(t.handle); omnipython_state.timers.delete(id); } omnipython_drop_fired(id); },
    // The next queued firing, which the C side then delivers, or -1.
    omnipython_timer_poll__deps: ['$omnipython_state'],
    omnipython_timer_poll: () => {
        const state = omnipython_state;
        if (!state.firedTimers.length) return -1;
        const id = state.firedTimers.shift();
        state.timerDeliveries.push({id, at:performance.now()});
        if (state.timerDeliveries.length > 512) state.timerDeliveries.shift();
        return id;
    },
    omnipython_timer_queued__deps: ['$omnipython_state'],
    omnipython_timer_queued: () => omnipython_state.firedTimers.length,
    // Firings still waiting when a program or an idle callback ended: the page
    // delivers them, one for each turn of its event loop. If Python is
    // suspended by then, its next sleep or its end delivers them instead.
    omnipython_timer_flush_later__deps: ['$omnipython_state', '$omnipython_dispatch_timer'],
    omnipython_timer_flush_later: () => {
        const state = omnipython_state;
        if (state.flushingTimers) return;
        state.flushingTimers = true;
        setTimeout(() => {
            state.flushingTimers = false;
            if (!state.firedTimers.length || Asyncify.currData) return;
            omnipython_dispatch_timer(state.firedTimers.shift());
        }, 0);
    },

    // Plays the page's sound on the chosen speaker, where the browser can.
    $omnipython_route_out__deps: ['$omnipython_state'],
    $omnipython_route_out: async () => {
        const state = omnipython_state;
        const context = state.audioContext;
        if (!context || !context.setSinkId || context.sinkId === state.route.out) return;
        try { await context.setSinkId(state.route.out); }
        catch (error) { state.routeErrors.out = "can't play on that speaker: " + (error && error.message || error); }
    },
    // Records from the chosen microphone: a new stream into the same processor.
    $omnipython_open_microphone__deps: ['$omnipython_state'],
    $omnipython_open_microphone: async () => {
        const state = omnipython_state;
        const id = state.route.in;
        // The signal as the microphone gives it, as a board's would: a
        // browser's voice-call processing takes the page's own sound back
        // out of the input (an instrument through effects comes and goes as
        // the output plays), gates quiet passages and rides the level.
        const raw = {echoCancellation:false, noiseSuppression:false, autoGainControl:false};
        const stream = await navigator.mediaDevices.getUserMedia({audio: id ? {deviceId: {exact: id}, ...raw} : raw});
        if (state.mediaNode) { try { state.mediaNode.disconnect(); } catch (_) {} }
        if (state.mediaStream) { for (const track of state.mediaStream.getTracks()) track.stop(); }
        state.mediaStream = stream;
        state.mediaNode = state.audioContext.createMediaStreamSource(stream);
        if (state.processor) state.mediaNode.connect(state.processor);
    },
    /*
     * The node that hands the microphone's samples to the page, in blocks of
     * at least 1024 frames. An AudioWorklet records on the audio thread and
     * posts each block, so a block waits in the page's queue while the
     * program is busy instead of being lost; a ScriptProcessorNode, where
     * there are no worklets, runs on the page's thread and loses a block
     * whenever the page is late for it.
     */
    $omnipython_make_recorder__deps: ['$omnipython_state'],
    $omnipython_make_recorder: async () => {
        const state = omnipython_state;
        const context = state.audioContext;
        const take = (channels, rate) => {
            state.inputFrames.push({channels, rate, offset:0});
            if (state.inputFrames.length > 64) state.inputFrames.shift();
        };
        if (context.audioWorklet && globalThis.AudioWorkletNode) {
            const code = `registerProcessor('omnipython-recorder', class extends AudioWorkletProcessor {
                constructor() { super(); this.blocks = []; this.frames = 0; }
                process(inputs) {
                    const input = inputs[0];
                    if (input && input.length) {
                        this.blocks.push(input.map((channel) => channel.slice()));
                        this.frames += input[0].length;
                        if (this.frames >= 1024) {
                            const channels = input.map((_, c) => {
                                const out = new Float32Array(this.frames);
                                let at = 0;
                                for (const block of this.blocks) { out.set(block[c] || block[0], at); at += block[0].length; }
                                return out;
                            });
                            this.port.postMessage(channels, channels.map((channel) => channel.buffer));
                            this.blocks = [];
                            this.frames = 0;
                        }
                    }
                    return true;
                }
            });`;
            const url = URL.createObjectURL(new Blob([code], {type:'application/javascript'}));
            try { await context.audioWorklet.addModule(url); } finally { URL.revokeObjectURL(url); }
            const node = new AudioWorkletNode(context, 'omnipython-recorder', {numberOfInputs:1, numberOfOutputs:1, channelCount:2, channelCountMode:'explicit'});
            node.port.onmessage = (event) => take(event.data, context.sampleRate);
            node.connect(context.destination);
            return node;
        }
        const node = context.createScriptProcessor(1024, 2, 2);
        node.onaudioprocess = (event) => {
            const channels = [];
            for (let c = 0; c < event.inputBuffer.numberOfChannels; c++) channels.push(new Float32Array(event.inputBuffer.getChannelData(c)));
            take(channels, event.inputBuffer.sampleRate);
        };
        node.connect(context.destination);
        return node;
    },
    $omnipython_enable_audio__deps: ['$omnipython_state', '$omnipython_route_out', '$omnipython_open_microphone', '$omnipython_make_recorder'],
    $omnipython_enable_audio: async (microphone=false) => {
        const state = omnipython_state;
        const AudioContext = globalThis.AudioContext || globalThis.webkitAudioContext;
        if (!AudioContext) throw new Error('Web Audio is unavailable');
        state.audioContext ||= new AudioContext();
        await omnipython_route_out();
        await state.audioContext.resume();
        state.audioEnabled = state.audioContext.state === 'running';
        // One click is a pointerdown and a pointerup, and each can get here
        // before the microphone is open: they share one opening, so the page
        // records through one processor and every block arrives once.
        if (microphone && !state.microphoneEnabled) {
            state.microphoneOpening ||= (async () => {
                await omnipython_open_microphone();
                if (!state.processor) {
                    state.processor = await omnipython_make_recorder();
                    state.mediaNode.connect(state.processor);
                }
                state.microphoneEnabled = true;
            })().finally(() => { state.microphoneOpening = null; });
            await state.microphoneOpening;
        }
        return {audio:state.audioEnabled, microphone:state.microphoneEnabled};
    },

    /*
     * A browser keeps audio suspended until the page gets a click, tap or key
     * press. Python asks "is audio on?" when it opens an output; when the
     * answer is no, the next gesture on the page turns it on, so a program
     * needs no Enable Audio button and no retry of its own. The listeners
     * come off once audio runs, and in shutdown().
     */
    $omnipython_disarm_audio_unlock__deps: ['$omnipython_state'],
    $omnipython_disarm_audio_unlock: () => {
        const state = omnipython_state;
        if (!state.audioUnlock) return;
        for (const name of state.audioUnlock.names) document.removeEventListener(name, state.audioUnlock.handler, true);
        state.audioUnlock = null;
    },
    $omnipython_arm_audio_unlock__deps: ['$omnipython_state', '$omnipython_disarm_audio_unlock', '$omnipython_enable_audio'],
    $omnipython_arm_audio_unlock: () => {
        const state = omnipython_state;
        if (state.audioUnlock || typeof document === 'undefined') return;
        const names = ['pointerdown', 'pointerup', 'keydown'];
        const done = () => state.audioEnabled && (state.microphoneEnabled || !state.microphoneWanted);
        const handler = () => {
            if (done()) { omnipython_disarm_audio_unlock(); return; }
            omnipython_enable_audio(state.microphoneWanted && !state.microphoneEnabled).then(
                () => { if (done()) omnipython_disarm_audio_unlock(); },
                () => { state.microphoneWanted = false; });
        };
        state.audioUnlock = {names, handler};
        for (const name of names) document.addEventListener(name, handler, true);
    },
    /*
     * Opening the microphone works the same way: a program that asks for it
     * before the page has it gets it at the next gesture (the browser asks
     * the person first), or at once when audio already runs, and reads
     * nothing until then, as a board's microphone does while it starts. If
     * the browser refuses, the next read says the microphone is off.
     */
    $omnipython_want_microphone__deps: ['$omnipython_state', '$omnipython_arm_audio_unlock', '$omnipython_enable_audio'],
    $omnipython_want_microphone: () => {
        const state = omnipython_state;
        if (state.microphoneEnabled || state.microphoneWanted) return;
        if (typeof navigator === 'undefined' || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
        state.microphoneWanted = true;
        if (state.audioEnabled) omnipython_enable_audio(true).catch(() => { state.microphoneWanted = false; });
        else omnipython_arm_audio_unlock();
    },
    omnipython_audio_state__deps: ['$omnipython_state', '$omnipython_arm_audio_unlock', '$omnipython_export_host', '$omnipython_want_microphone'],
    omnipython_audio_state: (input) => {
        // A page with sound but no display still gets the host's controls.
        omnipython_export_host();
        if (input) {
            omnipython_want_microphone();
            return +(omnipython_state.microphoneEnabled || omnipython_state.microphoneWanted);
        }
        if (!omnipython_state.audioEnabled) omnipython_arm_audio_unlock();
        return +omnipython_state.audioEnabled;
    },

    $omnipython_decode_pcm: (bytes, frames, channels, bits, signed, bigEndian) => {
        const result = Array.from({length:channels}, () => new Float32Array(frames));
        const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
        const width = bits >> 3, little = !bigEndian;
        for (let f=0; f<frames; f++) for (let c=0; c<channels; c++) {
            const p=(f*channels+c)*width; let v;
            if (bits===8) v=signed?view.getInt8(p):view.getUint8(p)-128;
            else if (bits===16) v=signed?view.getInt16(p,little):view.getUint16(p,little)-32768;
            else v=signed?view.getInt32(p,little):view.getUint32(p,little)-2147483648;
            result[c][f] = v / (bits===8?128:bits===16?32768:2147483648);
        }
        return result;
    },

    omnipython_audio_write__deps: ['$omnipython_state', '$omnipython_decode_pcm'],
    omnipython_audio_write: (ptr, len, rate, channels, bits, signed, bigEndian) => {
        const state=omnipython_state, ctx=state.audioContext;
        if (!state.audioEnabled || !ctx) return -1;
        const width=bits>>3, frames=Math.floor(len/(width*channels));
        const decoded=omnipython_decode_pcm(HEAPU8.subarray(ptr, ptr+frames*width*channels),frames,channels,bits,signed,bigEndian);
        const buffer=ctx.createBuffer(channels,frames,rate);
        for(let c=0;c<channels;c++) buffer.copyToChannel(decoded[c],c);
        const source=ctx.createBufferSource(); source.buffer=buffer; source.connect(ctx.destination);
        const start=Math.max(ctx.currentTime,state.audioEnd); state.audioEnd=start+frames/rate;
        const byteLength=frames*width*channels;
        state.audioQueuedBytes += byteLength;
        state.audioSources.add(source);
        source.onended=()=>{
            if(state.audioSources.delete(source)) state.audioQueuedBytes=Math.max(0,state.audioQueuedBytes-byteLength);
        };
        source.start(start);
        return byteLength;
    },

    $omnipython_encode_sample: (view, p, value, bits, signed, bigEndian) => {
        const little=!bigEndian, clamped=Math.max(-1,Math.min(1,value));
        if(bits===8) signed?view.setInt8(p,Math.round(clamped*127)):view.setUint8(p,Math.round((clamped+1)*127.5));
        else if(bits===16) signed?view.setInt16(p,Math.round(clamped*32767),little):view.setUint16(p,Math.round((clamped+1)*32767.5),little);
        else signed?view.setInt32(p,Math.round(clamped*2147483647),little):view.setUint32(p,Math.round((clamped+1)*2147483647.5),little);
    },

    omnipython_audio_read__deps: ['$omnipython_state', '$omnipython_encode_sample'],
    omnipython_audio_read: (ptr, len, rate, channels, bits, signed, bigEndian) => {
        const state=omnipython_state; if(!state.microphoneEnabled) return state.microphoneWanted ? 0 : -1;
        const width=bits>>3, capacity=Math.floor(len/(width*channels)); let written=0;
        const view=new DataView(HEAPU8.buffer,ptr,len);
        while(written<capacity && state.inputFrames.length){
            const frame=state.inputFrames[0];
            while(written<capacity && frame.offset<frame.channels[0].length){
                const sourceIndex=Math.min(frame.channels[0].length-1,Math.floor(frame.offset));
                for(let c=0;c<channels;c++) omnipython_encode_sample(view,(written*channels+c)*width,frame.channels[Math.min(c,frame.channels.length-1)][sourceIndex],bits,signed,bigEndian);
                written++; frame.offset += frame.rate/rate;
            }
            if(frame.offset>=frame.channels[0].length) state.inputFrames.shift();
        }
        return written*channels*width;
    },

    omnipython_audio_clear__deps: ['$omnipython_state'],
    omnipython_audio_clear: (input) => { const s=omnipython_state; if(input)s.inputFrames.length=0; else { for(const x of s.audioSources)x.stop(); s.audioSources.clear(); s.audioQueuedBytes=0; s.audioEnd=s.audioContext?.currentTime||0; } },
    omnipython_audio_queued__deps: ['$omnipython_state'],
    omnipython_audio_queued: (input) => input ? omnipython_state.inputFrames.reduce((n,f)=>n+(f.channels[0].length-f.offset)*f.channels.length*4,0) : omnipython_state.audioQueuedBytes,

    // The camera. Opening it asks the browser (getUserMedia), which may wait
    // on the person, so omnipython_camera_open only starts it and the
    // program polls omnipython_camera_state: 0 opening, 1 open, -1 not
    // allowed, -2 no such camera, -3 no camera API here, -4 another error.
    // A camera chosen while one is open (route('camera', id)) reopens it.
    $omnipython_camera_stop__deps: ['$omnipython_state'],
    $omnipython_camera_stop: () => {
        const cam = omnipython_state.camera;
        if (!cam) return;
        cam.token++;
        if (cam.stream) for (const track of cam.stream.getTracks()) track.stop();
        if (cam.video) { try { cam.video.pause(); cam.video.srcObject = null; } catch (_) {} }
        omnipython_state.camera = null;
    },
    $omnipython_camera_start__deps: ['$omnipython_state'],
    $omnipython_camera_start: async () => {
        const cam = omnipython_state.camera;
        if (!cam) return;
        const token = ++cam.token;
        const media = globalThis.navigator && navigator.mediaDevices;
        if (!media || !media.getUserMedia || typeof document === 'undefined') { cam.status = -3; return; }
        const id = omnipython_state.route.camera;
        try {
            const stream = await media.getUserMedia({video: id ? {deviceId: {exact: id}} : true, audio: false});
            if (token !== cam.token) { for (const track of stream.getTracks()) track.stop(); return; }
            if (cam.stream) for (const track of cam.stream.getTracks()) track.stop();
            cam.stream = stream;
            const video = cam.video ||= document.createElement('video');
            video.muted = true; video.playsInline = true; video.srcObject = stream;
            if (!video.videoWidth) await new Promise((resolve) => video.addEventListener('loadedmetadata', resolve, {once: true}));
            await video.play();
            if (token !== cam.token) return;
            cam.readTime = -1;
            cam.status = 1;
        } catch (error) {
            if (token !== cam.token) return;
            const name = error && error.name;
            cam.status = name === 'NotAllowedError' || name === 'SecurityError' ? -1
                : name === 'NotFoundError' || name === 'OverconstrainedError' ? -2 : -4;
            console.error('OmniPython camera:', error);
        }
    },
    // A canvas the size of what's drawn, with the frame on it turned as
    // flags say (1 flip, 2 mirror); null when no new frame has come.
    $omnipython_camera_draw__deps: ['$omnipython_state'],
    $omnipython_camera_draw: (w, h, flags, fresh) => {
        const cam = omnipython_state.camera;
        if (!cam || cam.status !== 1) return null;
        const video = cam.video;
        if (video.readyState < 2) return null;
        if (fresh) {
            if (video.currentTime === cam.readTime) return null;
            cam.readTime = video.currentTime;
        }
        const canvas = cam.canvas ||= document.createElement('canvas');
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;
        const context = cam.context ||= canvas.getContext('2d', {willReadFrequently: true});
        context.setTransform(flags & 2 ? -1 : 1, 0, 0, flags & 1 ? -1 : 1, flags & 2 ? w : 0, flags & 1 ? h : 0);
        context.drawImage(video, 0, 0, w, h);
        context.setTransform(1, 0, 0, 1, 0, 0);
        return {canvas, context};
    },
    omnipython_camera_open__deps: ['$omnipython_state', '$omnipython_camera_stop', '$omnipython_camera_start', '$omnipython_export_host'],
    omnipython_camera_open: () => {
        omnipython_export_host();
        omnipython_camera_stop();
        omnipython_state.camera = {token: 0, status: 0, stream: null, video: null, canvas: null, context: null, readTime: -1};
        omnipython_camera_start();
    },
    omnipython_camera_state__deps: ['$omnipython_state'],
    omnipython_camera_state: () => omnipython_state.camera ? omnipython_state.camera.status : -4,
    omnipython_camera_size__deps: ['$omnipython_state'],
    omnipython_camera_size: () => {
        const cam = omnipython_state.camera;
        if (!cam || cam.status !== 1) return 0;
        return ((cam.video.videoWidth & 0xffff) << 16) | (cam.video.videoHeight & 0xffff);
    },
    // The next frame scaled into the w x h block at (x, y) of a picW x picH
    // RGB565 picture at ptr, little-endian unless flags has 4 (swap). 1 when
    // written, 0 when no new frame has come, -1 when the camera isn't open.
    omnipython_camera_read__deps: ['$omnipython_state', '$omnipython_camera_draw'],
    omnipython_camera_read: (ptr, len, picW, picH, x, y, w, h, flags) => {
        const cam = omnipython_state.camera;
        if (!cam || cam.status !== 1) return -1;
        const drawn = omnipython_camera_draw(w, h, flags, true);
        if (!drawn) return 0;
        const rgba = drawn.context.getImageData(0, 0, w, h).data;
        const swap = flags & 4;
        for (let row = 0; row < h; row++) {
            let out = ptr + ((y + row) * picW + x) * 2, i = row * w * 4;
            for (let col = 0; col < w; col++, i += 4, out += 2) {
                const value = ((rgba[i] >> 3) << 11) | ((rgba[i + 1] >> 2) << 5) | (rgba[i + 2] >> 3);
                HEAPU8[out + (swap ? 1 : 0)] = value & 0xff;
                HEAPU8[out + (swap ? 0 : 1)] = value >> 8;
            }
        }
        return 1;
    },
    // The current frame at the camera's size as a JPEG in a malloc'd block,
    // its length at lenPtr; 0 when there's no frame.
    omnipython_camera_jpeg__deps: ['$omnipython_state', '$omnipython_camera_draw'],
    omnipython_camera_jpeg: (quality, flags, lenPtr) => {
        HEAPU32[lenPtr >> 2] = 0;
        const cam = omnipython_state.camera;
        if (!cam || cam.status !== 1) return 0;
        const drawn = omnipython_camera_draw(cam.video.videoWidth, cam.video.videoHeight, flags, false);
        if (!drawn) return 0;
        const text = atob(drawn.canvas.toDataURL('image/jpeg', Math.max(1, Math.min(100, quality)) / 100).split(',')[1]);
        const ptr = _malloc(text.length || 1);
        for (let i = 0; i < text.length; i++) HEAPU8[ptr + i] = text.charCodeAt(i);
        HEAPU32[lenPtr >> 2] = text.length;
        return ptr;
    },
    omnipython_camera_close__deps: ['$omnipython_camera_stop'],
    omnipython_camera_close: () => omnipython_camera_stop(),

    omnipython_http_get__deps: ['$Asyncify', '$mp_js_schedule_yield'],
    omnipython_http_get: (urlPtr, statusPtr, lenPtr, finalUrlPtr) => Asyncify.handleSleep((wakeUp) => {
        const url = UTF8ToString(urlPtr);
        const controller = new AbortController();
        let settled = false;
        let interrupted = false;
        const finish = (ptr, status, len, outUrl) => {
            if (settled) {
                if (ptr) _free(ptr);
                if (outUrl) _free(outUrl);
                return;
            }
            settled = true;
            Module.jspiInterrupt = null;
            HEAP32[statusPtr >> 2] = status;
            HEAPU32[lenPtr >> 2] = len;
            HEAPU32[finalUrlPtr >> 2] = outUrl;
            wakeUp(ptr);
        };
        Module.jspiInterrupt = {
            resolve: () => {
                if (settled || interrupted) return;
                interrupted = true;
                controller.abort();
                mp_js_schedule_yield(() => finish(0, -1, 0, 0));
            },
        };
        (async () => {
            let ptr = 0;
            let outUrl = 0;
            try {
                const response = await fetch(url, { signal: controller.signal });
                if (settled || interrupted) return;
                const bytes = new Uint8Array(await response.arrayBuffer());
                if (settled || interrupted) return;
                ptr = _malloc(bytes.length || 1);
                HEAPU8.set(bytes, ptr);
                const urlLen = lengthBytesUTF8(response.url);
                outUrl = _malloc(urlLen + 1);
                stringToUTF8(response.url, outUrl, urlLen + 1);
                if (interrupted) {
                    finish(0, -1, 0, 0);
                    _free(ptr);
                    _free(outUrl);
                    return;
                }
                finish(ptr, response.status, bytes.length, outUrl);
                ptr = 0;
                outUrl = 0;
            } catch (error) {
                if (ptr) _free(ptr);
                if (outUrl) _free(outUrl);
                if (interrupted) {
                    finish(0, -1, 0, 0);
                    return;
                }
                if (!settled) {
                    console.error('OmniPython fetch failed', error);
                    finish(0, 0, 0, 0);
                }
            }
        })();
    }),
    omnipython_sleep_ms__deps: ['mp_js_delay_ms'],
    omnipython_sleep_ms: (ms) => _mp_js_delay_ms(ms),
});
