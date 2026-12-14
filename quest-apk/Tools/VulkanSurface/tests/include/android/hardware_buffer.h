#pragma once
#include <cstdint>
// Host double for the four NDK calls exercised by the producer and import path.
struct AHardwareBuffer_Desc { uint32_t width, height, layers, format; uint64_t usage; };
constexpr uint64_t AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE = 1u << 8;
struct AHardwareBuffer { AHardwareBuffer_Desc desc; int references = 1; };
inline void AHardwareBuffer_describe(AHardwareBuffer* b, AHardwareBuffer_Desc* d) { *d = b->desc; }
inline void AHardwareBuffer_acquire(AHardwareBuffer* b) { ++b->references; }
inline void AHardwareBuffer_release(AHardwareBuffer* b) { --b->references; }
