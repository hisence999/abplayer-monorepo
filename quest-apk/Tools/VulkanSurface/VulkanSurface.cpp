#include "IUnityGraphics.h"
#include "IUnityGraphicsVulkan.h"
#include "VulkanFrames.h"
#include <android/hardware_buffer_jni.h>
#include <android/log.h>
#include <algorithm>
#include <atomic>
#include <cstring>
#include <memory>
#include <mutex>
#include <utility>
#include <vector>

namespace {
IUnityGraphics* graphics;
IUnityGraphicsVulkanV2* unity;
UnityVulkanInstance context{};
std::unique_ptr<VulkanFrames> frames;
int eventBase;
std::vector<int32_t> retirements;
std::atomic<bool> waitingForGpu{false};

// Preserve the rest of Unity/OpenXR's device creation chain. These extensions
// run on the project's Vulkan 1.1+ device; their other dependencies are core.
PFN_vkGetInstanceProcAddr nextProc;
PFN_vkCreateDevice nextCreate;
PFN_vkEnumerateDeviceExtensionProperties enumerateExtensions;

VKAPI_ATTR VkResult VKAPI_CALL createDevice(VkPhysicalDevice physical, const VkDeviceCreateInfo* original,
                                             const VkAllocationCallbacks* allocator, VkDevice* device) {
    const char* required[] = {VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME,
                              VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME};
    std::vector<const char*> names;
    for (uint32_t i = 0; i < original->enabledExtensionCount; ++i) names.push_back(original->ppEnabledExtensionNames[i]);
    uint32_t count = 0;
    if (!enumerateExtensions || enumerateExtensions(physical, nullptr, &count, nullptr) != VK_SUCCESS)
        return nextCreate(physical, original, allocator, device);
    std::vector<VkExtensionProperties> supported(count);
    if (enumerateExtensions(physical, nullptr, &count, supported.data()) != VK_SUCCESS)
        return nextCreate(physical, original, allocator, device);
    for (const char* name : required) {
        if (std::any_of(names.begin(), names.end(), [name](const char* ext) { return std::strcmp(ext, name) == 0; })) continue;
        if (std::none_of(supported.begin(), supported.end(), [name](const auto& ext) { return std::strcmp(ext.extensionName, name) == 0; })) {
            __android_log_print(ANDROID_LOG_ERROR, "ABPlayerVulkan", "Missing device extension %s", name);
            return nextCreate(physical, original, allocator, device);
        }
        names.push_back(name);
    }
    VkDeviceCreateInfo info = *original;
    info.enabledExtensionCount = static_cast<uint32_t>(names.size());
    info.ppEnabledExtensionNames = names.data();
    return nextCreate(physical, &info, allocator, device);
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL getProc(VkInstance instance, const char* name) {
    auto original = nextProc(instance, name);
    if (!original || std::strcmp(name, "vkCreateDevice") != 0) return original;
    nextCreate = reinterpret_cast<PFN_vkCreateDevice>(original);
    enumerateExtensions = reinterpret_cast<PFN_vkEnumerateDeviceExtensionProperties>(
        nextProc(instance, "vkEnumerateDeviceExtensionProperties"));
    return reinterpret_cast<PFN_vkVoidFunction>(createDevice);
}

PFN_vkGetInstanceProcAddr UNITY_INTERFACE_API intercept(PFN_vkGetInstanceProcAddr next, void*) {
    nextProc = next;
    return getProc;
}

struct Pending { AHardwareBuffer* buffer = nullptr; int32_t id = 0; bool scene = false; };
std::mutex mailbox;
bool accepting = false;
// Two scene frames can arrive between Unity render events. Keep them in
// producer order. Only one image may be published to Unity at a time.
Pending pending, following;
FrameView published;
JavaVM* vm;
jclass playerClass;
jmethodID releaseMethod;

// The Java producer keeps ImageReader, Image and HardwareBuffer alive by id
// until this callback. Closing just the NDK reference cannot return an Image.
void returnImage(int32_t id) {
    JNIEnv* env = nullptr;
    const auto status = vm->GetEnv(reinterpret_cast<void**>(&env), JNI_VERSION_1_6);
    if (status == JNI_EDETACHED) {
        if (vm->AttachCurrentThread(&env, nullptr) != JNI_OK) return;
    } else if (status != JNI_OK) return;
    env->CallStaticVoidMethod(playerClass, releaseMethod, static_cast<jint>(id));
    if (env->ExceptionCheck()) { env->ExceptionDescribe(); env->ExceptionClear(); }
    if (status == JNI_EDETACHED) vm->DetachCurrentThread();
}

void drain(bool closingDevice) {
    Pending unused[2];
    {
        std::lock_guard<std::mutex> guard(mailbox);
        if (closingDevice) accepting = false;
        unused[0] = std::exchange(pending, {});
        unused[1] = std::exchange(following, {});
        published = {};
    }
    for (auto& frame : unused) {
        if (!frame.buffer) continue;
        AHardwareBuffer_release(frame.buffer);
        returnImage(frame.id);
    }
    if (frames) frames->drain(context.graphicsQueue);
    retirements.clear();
    waitingForGpu = false;
}

void UNITY_INTERFACE_API deviceEvent(UnityGfxDeviceEventType type) {
    if (type == kUnityGfxDeviceEventShutdown || type == kUnityGfxDeviceEventBeforeReset) {
        drain(true);
        frames.reset();
        context = {};
        return;
    }
    if ((type != kUnityGfxDeviceEventInitialize && type != kUnityGfxDeviceEventAfterReset) ||
        frames || !unity || graphics->GetRenderer() != kUnityGfxRendererVulkan) return;
    context = unity->Instance();
    if (!context.device) return;
    auto getDeviceProc = reinterpret_cast<PFN_vkGetDeviceProcAddr>(context.getInstanceProcAddr(context.instance, "vkGetDeviceProcAddr"));
    if (!getDeviceProc) return;
    auto properties = reinterpret_cast<PFN_vkGetAndroidHardwareBufferPropertiesANDROID>(
        getDeviceProc(context.device, "vkGetAndroidHardwareBufferPropertiesANDROID"));
    if (!properties) {
        __android_log_print(ANDROID_LOG_ERROR, "ABPlayerVulkan", "Unity device did not enable the AHB import extension");
        return;
    }
    UnityVulkanPluginEventConfig tick{kUnityVulkanRenderPass_EnsureOutside, kUnityVulkanGraphicsQueueAccess_DontCare,
                                     kUnityVulkanEventConfigFlag_EnsurePreviousFrameSubmission};
    unity->ConfigureEvent(eventBase, &tick);
    UnityVulkanPluginEventConfig final{kUnityVulkanRenderPass_EnsureOutside, kUnityVulkanGraphicsQueueAccess_Allow,
        kUnityVulkanEventConfigFlag_FlushCommandBuffers | kUnityVulkanEventConfigFlag_SyncWorkerThreads};
    unity->ConfigureEvent(eventBase + 1, &final);
    frames = std::make_unique<VulkanFrames>(context.device, context.queueFamilyIndex, properties, returnImage);
    std::lock_guard<std::mutex> guard(mailbox);
    accepting = true;
}

void UNITY_INTERFACE_API render(int event, void* data) {
    if (!frames) return;
    if (event == eventBase + 1) { drain(false); return; }
    if (event != eventBase) return;
    if (data) {
        retirements.push_back(static_cast<int32_t>(reinterpret_cast<intptr_t>(data)));
        waitingForGpu = true;
    }
    UnityVulkanRecordingState state{};
    if (!unity->CommandRecordingState(&state, kUnityVulkanGraphicsQueueAccess_DontCare) || !state.commandBuffer) return;
    for (auto id : retirements) frames->retire(state.commandBuffer, id, state.currentFrameNumber);
    retirements.clear();
    waitingForGpu = frames->collect(state.safeFrameNumber);

    Pending input;
    {
        std::lock_guard<std::mutex> guard(mailbox);
        if (published.texture || !pending.buffer) return;
        input = pending;
        pending = std::exchange(following, {});
    }
    auto view = frames->acquire(state.commandBuffer, input.buffer, input.id);
    AHardwareBuffer_release(input.buffer);
    if (!view.texture) { returnImage(input.id); return; }
    std::lock_guard<std::mutex> guard(mailbox);
    published = view;
}
} // namespace

extern "C" void UNITY_INTERFACE_EXPORT UNITY_INTERFACE_API UnityPluginLoad(IUnityInterfaces* interfaces) {
    graphics = interfaces->Get<IUnityGraphics>();
    unity = interfaces->Get<IUnityGraphicsVulkanV2>();
    eventBase = graphics->ReserveEventIDRange(2);
    if (unity) unity->AddInterceptInitialization(intercept, nullptr, 0);
    graphics->RegisterDeviceEventCallback(deviceEvent);
    deviceEvent(kUnityGfxDeviceEventInitialize);
}

extern "C" void UNITY_INTERFACE_EXPORT UNITY_INTERFACE_API UnityPluginUnload() {
    graphics->UnregisterDeviceEventCallback(deviceEvent);
    if (unity) unity->RemoveInterceptInitialization(intercept);
}

extern "C" UnityRenderingEventAndData UNITY_INTERFACE_EXPORT UNITY_INTERFACE_API GetUpdateTextureFunction() { return render; }
extern "C" int UNITY_INTERFACE_EXPORT UNITY_INTERFACE_API GetSurfaceEventBase() { return eventBase; }

extern "C" int UNITY_INTERFACE_EXPORT UNITY_INTERFACE_API TryTakeSurfaceFrame(FrameView* view) {
    if (!view) return 0;
    std::lock_guard<std::mutex> guard(mailbox);
    *view = std::exchange(published, {});
    // An idle discovery page needs no render event or Vulkan render-pass break.
    if (view->texture) return 1;
    return pending.buffer || waitingForGpu ? -1 : 0;
}

extern "C" JNIEXPORT jboolean JNICALL Java_com_abplayer_xr_PlayerAPI_SendHardwareBufferToNative(
    JNIEnv* env, jobject player, jobject hardwareBuffer, jint id, jboolean scene) {
    if (!hardwareBuffer || !id) return JNI_FALSE;
    auto* buffer = AHardwareBuffer_fromHardwareBuffer(env, hardwareBuffer);
    if (!buffer) return JNI_FALSE;
    std::lock_guard<std::mutex> guard(mailbox);
    if (!accepting || (pending.buffer && (!scene || !pending.scene || following.buffer || published.texture)))
        return JNI_FALSE;
    if (!playerClass) {
        auto local = env->GetObjectClass(player);
        if (!local) return JNI_FALSE;
        releaseMethod = env->GetStaticMethodID(local, "releaseSpecificResource", "(I)V");
        if (releaseMethod && env->GetJavaVM(&vm) == JNI_OK)
            playerClass = static_cast<jclass>(env->NewGlobalRef(local));
        env->DeleteLocalRef(local);
        if (!playerClass) return JNI_FALSE;
    }
    AHardwareBuffer_acquire(buffer);
    auto& slot = pending.buffer ? following : pending;
    slot = {buffer, id, scene == JNI_TRUE};
    return JNI_TRUE;
}

extern "C" JNIEXPORT void JNICALL JNI_OnUnload(JavaVM* unloading, void*) {
    JNIEnv* env = nullptr;
    if (playerClass && unloading->GetEnv(reinterpret_cast<void**>(&env), JNI_VERSION_1_6) == JNI_OK) {
        env->DeleteGlobalRef(playerClass);
        playerClass = nullptr;
    }
}
