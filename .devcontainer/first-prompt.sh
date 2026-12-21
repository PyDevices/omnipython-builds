# Sourced by Bash in the dev container.
if [[ $- == *i* && -t 1 ]]; then
    (
        case "$1" in
            esp32) build='./build.py --port esp32 --board ESP32_GENERIC_S3 --variant SPIRAM_OCT --flash 8MB --modules all' ;;
            rp2) build='./build.py --port rp2 --board RPI_PICO2 --modules all' ;;
            unix) build='./build.py --port unix --variant omnipython --modules all' ;;
            webassembly) build='./build.py --port webassembly --variant omnipython --modules all,pdwidgets' ;;
            windows) build='./build.py --port windows --variant omnipython --modules all' ;;
            *) exit 0 ;;
        esac

        mkdir "/tmp/omnipython-build-prompt-$UID" 2>/dev/null || exit 0
        printf 'To build, run %s\n' "$build"
        if [[ $1 == webassembly ]]; then
            printf 'To open the build in Workbench, run scripts/serve_workbench.sh.\n'
        fi
        printf 'Build guide: https://docs.omnipython.org/en/latest/firmware/guides/build-in-a-codespace.html\n'
    )
fi
