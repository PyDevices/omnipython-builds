// SPDX-FileCopyrightText: 2026 PyDevices
//
// SPDX-License-Identifier: MIT

#include <stddef.h>

char *strcpy(char *dest, const char *src) {
    char *out = dest;
    while ((*dest++ = *src++)) {}
    return out;
}
char *strcat(char *dest, const char *src) {
    char *out = dest;
    while (*dest) dest++;
    while ((*dest++ = *src++)) {}
    return out;
}
int strncmp(const char *a, const char *b, size_t n) {
    while (n && *a && (unsigned char)*a == (unsigned char)*b) { a++; b++; n--; }
    return n ? (unsigned char)*a - (unsigned char)*b : 0;
}
int strcmp(const char *a, const char *b) {
    while (*a && (unsigned char)*a == (unsigned char)*b) { a++; b++; }
    return (unsigned char)*a - (unsigned char)*b;
}
char *strstr(const char *s, const char *needle) {
    if (!*needle) return (char *)s;
    for (; *s; s++) {
        const char *a = s, *b = needle;
        while (*b && *a == *b) { a++; b++; }
        if (!*b) return (char *)s;
    }
    return NULL;
}
int atoi(const char *s) {
    unsigned int value = 0;
    int negative = 0;
    while (*s == ' ' || (*s >= '\t' && *s <= '\r')) s++;
    if (*s == '-' || *s == '+') { negative = *s == '-'; s++; }
    while (*s >= '0' && *s <= '9') value = value * 10 + (*s++ - '0');
    return (int)(negative ? 0u - value : value);
}
