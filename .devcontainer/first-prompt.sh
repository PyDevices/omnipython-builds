# Sourced by Bash in the dev container.
if [[ $- == *i* && -t 1 ]]; then
    _omnipython_build_prompt() {
        local build
        local marker="/tmp/omnipython-build-prompt-$UID"
        [[ ! -d $marker ]] || return 0

        case "$1" in
            esp32) build='./build.py --port esp32 --board ESP32_GENERIC_S3 --variant SPIRAM_OCT --flash 8MB --modules all' ;;
            rp2) build='./build.py --port rp2 --board RPI_PICO2 --modules all' ;;
            unix) build='./build.py --port unix --variant omnipython --modules all' ;;
            webassembly) build='./build.py --port webassembly --variant omnipython --modules all,pdwidgets' ;;
            windows) build='./build.py --port windows --variant omnipython --modules all' ;;
            *) return 0 ;;
        esac

        mkdir "$marker" 2>/dev/null || return 0
        printf 'To build, run %s\n' "$build"
        if [[ $1 == webassembly ]]; then
            printf 'To open the build in Workbench, run scripts/serve_workbench.sh.\n'
        fi
        printf 'Build guide: https://docs.omnipython.org/en/latest/firmware/guides/build-in-a-codespace.html\n'
    }

    # An interactive startup probe can have a TTY without ever drawing a prompt.
    # VS Code's Bash integration captures only the first PROMPT_COMMAND entry.
    PROMPT_COMMAND[0]="${PROMPT_COMMAND[0]:-}"$'\n'"_omnipython_build_prompt $1"
fi
