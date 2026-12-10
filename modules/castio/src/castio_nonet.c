// SPDX-License-Identifier: MIT
// castio on a firmware with no network stack: CircuitPython's ESP32-P4 port,
// which doesn't drive the boards' ESP32-C6 radio yet and so leaves lwIP out.
//
// castio's start() and Hls.start() refuse first (CASTIO_NO_NETWORK), so none
// of these runs; they are here so castio links. Each is weak, so a firmware
// that does carry lwIP links lwIP's own.

#include <errno.h>
#include "lwip/sockets.h"
#include "lwip/inet.h"
#include "lwip/def.h"

#define CASTIO_NONET __attribute__((weak))

static int castio_nonet(void) {
    errno = ENOSYS;
    return -1;
}

CASTIO_NONET int lwip_socket(int domain, int type, int protocol) {
    (void)domain; (void)type; (void)protocol;
    return castio_nonet();
}

CASTIO_NONET int lwip_setsockopt(int s, int level, int optname, const void *optval, socklen_t optlen) {
    (void)s; (void)level; (void)optname; (void)optval; (void)optlen;
    return castio_nonet();
}

CASTIO_NONET int lwip_bind(int s, const struct sockaddr *name, socklen_t namelen) {
    (void)s; (void)name; (void)namelen;
    return castio_nonet();
}

CASTIO_NONET int lwip_listen(int s, int backlog) {
    (void)s; (void)backlog;
    return castio_nonet();
}

CASTIO_NONET int lwip_accept(int s, struct sockaddr *addr, socklen_t *addrlen) {
    (void)s; (void)addr; (void)addrlen;
    return castio_nonet();
}

CASTIO_NONET int lwip_close(int s) {
    (void)s;
    return castio_nonet();
}

CASTIO_NONET int lwip_select(int maxfdp1, fd_set *readset, fd_set *writeset, fd_set *exceptset, struct timeval *timeout) {
    (void)maxfdp1; (void)readset; (void)writeset; (void)exceptset; (void)timeout;
    return castio_nonet();
}

CASTIO_NONET ssize_t lwip_recv(int s, void *mem, size_t len, int flags) {
    (void)s; (void)mem; (void)len; (void)flags;
    return castio_nonet();
}

CASTIO_NONET ssize_t lwip_send(int s, const void *dataptr, size_t size, int flags) {
    (void)s; (void)dataptr; (void)size; (void)flags;
    return castio_nonet();
}

CASTIO_NONET ssize_t lwip_sendto(int s, const void *dataptr, size_t size, int flags,
    const struct sockaddr *to, socklen_t tolen) {
    (void)s; (void)dataptr; (void)size; (void)flags; (void)to; (void)tolen;
    return castio_nonet();
}

CASTIO_NONET ssize_t lwip_recvfrom(int s, void *mem, size_t len, int flags,
    struct sockaddr *from, socklen_t *fromlen) {
    (void)s; (void)mem; (void)len; (void)flags; (void)from; (void)fromlen;
    return castio_nonet();
}
CASTIO_NONET int lwip_getsockname(int s, struct sockaddr *name, socklen_t *namelen) {
    (void)s; (void)name; (void)namelen;
    return castio_nonet();
}
// A little-endian chip: network order is the bytes swapped.
CASTIO_NONET u16_t lwip_htons(u16_t n) {
    return (u16_t)((n << 8) | (n >> 8));
}

CASTIO_NONET u32_t lwip_htonl(u32_t n) {
    return __builtin_bswap32(n);
}

// inet_addr(): IPADDR_NONE, an address that isn't one.
CASTIO_NONET u32_t ipaddr_addr(const char *cp) {
    (void)cp;
    return IPADDR_NONE;
}
