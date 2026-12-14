#pragma once
#include <cstdio>
#include <cstdarg>
constexpr int ANDROID_LOG_ERROR = 6;
inline int __android_log_print(int, const char* tag, const char* fmt, ...) {
    std::fprintf(stderr, "%s: ", tag);
    va_list args;
    va_start(args, fmt);
    int written = std::vfprintf(stderr, fmt, args);
    va_end(args);
    std::fputc('\n', stderr);
    return written;
}
