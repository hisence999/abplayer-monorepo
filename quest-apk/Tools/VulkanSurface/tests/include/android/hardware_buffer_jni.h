#pragma once
#include "hardware_buffer.h"
#include <jni.h>
inline AHardwareBuffer* AHardwareBuffer_fromHardwareBuffer(JNIEnv*, jobject b) {
    return reinterpret_cast<AHardwareBuffer*>(b);
}
