# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Play what test_castif_rtsp serves with ffmpeg, the way a viewer does.

ffmpeg plays it over TCP and over UDP, then two viewers at once, and each must
decode every frame with no errors. A raw RTSP client checks the SDP and the
answers to a bad transport and an unknown method. Exit status 0 when all pass.

    python check_castif_rtsp.py ./test_castif_rtsp [PORT]
"""

import re
import socket
import subprocess
import sys
import threading
import time

SECONDS = 5       # each playback
MIN_FRAMES = 110  # of 150 at 30 fps: a viewer waits up to a second for a keyframe


def play(url, transport, out):
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-v", "verbose", "-rtsp_transport", transport,
           "-i", url, "-t", str(SECONDS), "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    m = re.search(r"(\d+) frames decoded; (\d+) decode errors", r.stderr)
    errors = [ln for ln in r.stderr.splitlines() if re.search(r"error while decoding|corrupt|concealing|RTP: missed|Invalid", ln)]
    out.append((transport, int(m.group(1)) if m else 0, int(m.group(2)) if m else -1, errors[:3]))


def rtsp(sock, req):
    sock.sendall(req.encode())
    data = b""
    while b"\r\n\r\n" not in data:
        data += sock.recv(4096)
    head, _, body = data.partition(b"\r\n\r\n")
    m = re.search(rb"Content-Length: (\d+)", head)
    want = int(m.group(1)) if m else 0
    while len(body) < want:
        body += sock.recv(4096)
    return head.decode(), body.decode()


def raw_checks(port):
    bad = []
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    head, _ = rtsp(s, "OPTIONS rtsp://127.0.0.1:%d/ RTSP/1.0\r\nCSeq: 1\r\n\r\n" % port)
    if "200 OK" not in head or "DESCRIBE" not in head or "CSeq: 1" not in head:
        bad.append("OPTIONS: " + head)
    head, sdp = rtsp(s, "DESCRIBE rtsp://127.0.0.1:%d/cam RTSP/1.0\r\nCSeq: 2\r\nAccept: application/sdp\r\n\r\n" % port)
    for want in ("packetization-mode=1", "sprop-parameter-sets=", "a=rtpmap:96 H264/90000", "a=control:track1"):
        if want not in sdp:
            bad.append("DESCRIBE: no %s" % want)
    if "Content-Base: rtsp://127.0.0.1:%d/cam/" % port not in head:
        bad.append("DESCRIBE: Content-Base: " + head)
    head, _ = rtsp(s, "SETUP rtsp://127.0.0.1:%d/cam/track1 RTSP/1.0\r\nCSeq: 3\r\nTransport: RTP/AVP;multicast\r\n\r\n" % port)
    if "461" not in head:
        bad.append("SETUP multicast: " + head)
    head, _ = rtsp(s, "RECORD rtsp://127.0.0.1:%d/ RTSP/1.0\r\nCSeq: 4\r\n\r\n" % port)
    if "501" not in head:
        bad.append("RECORD: " + head)
    head, _ = rtsp(s, "TEARDOWN rtsp://127.0.0.1:%d/ RTSP/1.0\r\nCSeq: 5\r\n\r\n" % port)
    s.settimeout(3)
    if "200 OK" not in head or s.recv(16) != b"":
        bad.append("TEARDOWN didn't close")
    s.close()
    return bad


def main():
    server, port = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 18554
    url = "rtsp://127.0.0.1:%d/" % port
    srv = subprocess.Popen([server, str(port), "40"], stdout=subprocess.PIPE, text=True)
    time.sleep(1)
    bad = raw_checks(port)
    results = []
    for transport in ("tcp", "udp"):
        play(url, transport, results)
    both = []
    threads = [threading.Thread(target=play, args=(url, "tcp", both)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    results += both
    for transport, frames, errors, lines in results:
        ok = frames >= MIN_FRAMES and errors == 0 and not lines
        print("%s %s: %d frames, %d decode errors %s" % ("ok  " if ok else "FAIL", transport, frames, errors, lines or ""))
        if not ok:
            bad.append(transport)
    srv.terminate()
    print(srv.communicate(timeout=10)[0].strip().splitlines()[0])
    for b in bad:
        print("FAIL", b)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
