// Replay-only observation of the arguments handed to the OpenXR runtime.
// No extra XR calls, changes to inputs/outputs, image reads or managed callbacks.
#include <openxr/openxr.h>
#include <android/log.h>
#include <atomic>
#include <cmath>
#include <cstring>
#include <mutex>

namespace {
#define TRACE(...) __android_log_print(ANDROID_LOG_INFO, "ABPlayerFrame", __VA_ARGS__)
std::atomic<PFN_xrGetInstanceProcAddr> getProc;
std::atomic<PFN_xrEndFrame> endFrame;
std::atomic<PFN_xrLocateViews> locateViews;
std::atomic<PFN_xrCreateSwapchain> createSwapchain;

// Unity may locate the next frame from a different thread. Never hold this
// lock across a runtime call. Keep only small copies, never runtime pointers.
struct Located {
    XrSession session;
    XrSpace space;
    XrTime time;
    XrViewStateFlags flags;
    XrPosef eyes[2];
};
struct Image {
    XrSwapchain handle;
    uint32_t width, height, layers;
};
std::mutex guard;
Located recent[16]{};
Image images[128]{};
unsigned locateIndex, imageIndex, frames, rejected, warnings, previousCount;

XrResult XRAPI_CALL locate(XrSession session, const XrViewLocateInfo* info, XrViewState* state,
                          uint32_t capacity, uint32_t* count, XrView* views) {
    XrResult r = locateViews.load()(session, info, state, capacity, count, views);
    if (XR_SUCCEEDED(r) && info && state && count && *count == 2 && capacity >= 2 && views) {
        std::lock_guard<std::mutex> lock(guard);
        recent[locateIndex++ % 16] = {session, info->space, info->displayTime,
                                     state->viewStateFlags, {views[0].pose, views[1].pose}};
    }
    return r;
}

XrResult XRAPI_CALL create(XrSession session, const XrSwapchainCreateInfo* info, XrSwapchain* chain) {
    XrResult r = createSwapchain.load()(session, info, chain);
    if (XR_SUCCEEDED(r) && info && chain && *chain) {
        std::lock_guard<std::mutex> lock(guard);
        images[imageIndex++ % 128] = {*chain, info->width, info->height, info->arraySize};
    }
    return r;
}

float norm2(XrQuaternionf q) { return q.x*q.x + q.y*q.y + q.z*q.z + q.w*q.w; }
bool valid(XrPosef p) {
    return std::isfinite(p.position.x) && std::isfinite(p.position.y) && std::isfinite(p.position.z)
        && std::abs(std::sqrt(norm2(p.orientation)) - 1.f) <= .01f;
}
bool validFov(XrFovf f) {
    // OpenXR permits flipped images and asymmetric frusta.
    return std::abs(f.angleLeft) < 1.571f && std::abs(f.angleRight) < 1.571f &&
        std::abs(f.angleUp) < 1.571f && std::abs(f.angleDown) < 1.571f &&
        std::abs(f.angleRight - f.angleLeft) > .01f && std::abs(f.angleUp - f.angleDown) > .01f;
}
XrVector3f baseline(XrPosef a, XrPosef b) {
    // Rotate the world-space eye separation into the left eye's axes.
    auto q = a.orientation;
    float x = b.position.x - a.position.x, y = b.position.y - a.position.y, z = b.position.z - a.position.z;
    return {x*(1-2*(q.y*q.y+q.z*q.z)) + 2*y*(q.x*q.y+q.z*q.w) + 2*z*(q.x*q.z-q.y*q.w),
            y*(1-2*(q.x*q.x+q.z*q.z)) + 2*x*(q.x*q.y-q.z*q.w) + 2*z*(q.y*q.z+q.x*q.w),
            z*(1-2*(q.x*q.x+q.y*q.y)) + 2*x*(q.x*q.z+q.y*q.w) + 2*y*(q.y*q.z-q.x*q.w)};
}
float length(XrVector3f v) { return std::sqrt(v.x*v.x + v.y*v.y + v.z*v.z); }

// 0 = invalid, -1 = no creation record, positive = anonymous swapchain slot.
int region(const XrSwapchainSubImage& image) {
    auto r = image.imageRect;
    if (!image.swapchain || r.offset.x < 0 || r.offset.y < 0 || r.extent.width <= 0 || r.extent.height <= 0)
        return 0;
    for (unsigned i = 1; i <= 128 && i <= imageIndex; ++i) {
        unsigned slot = (imageIndex-i) % 128;
        const Image& info = images[slot];
        if (info.handle == image.swapchain)
            return image.imageArrayIndex < info.layers &&
                uint32_t(r.offset.x) + r.extent.width <= info.width &&
                uint32_t(r.offset.y) + r.extent.height <= info.height ? int(slot + 1) : 0;
    }
    return -1;
}
bool overlap(const XrSwapchainSubImage& a, const XrSwapchainSubImage& b) {
    if (a.swapchain != b.swapchain || a.imageArrayIndex != b.imageArrayIndex) return false;
    auto l = a.imageRect, r = b.imageRect;
    return l.offset.x < int64_t(r.offset.x) + r.extent.width && r.offset.x < int64_t(l.offset.x) + l.extent.width &&
           l.offset.y < int64_t(r.offset.y) + r.extent.height && r.offset.y < int64_t(l.offset.y) + l.extent.height;
}

bool projection(XrSession session, XrTime time, unsigned index, const XrCompositionLayerProjection& layer, bool log) {
    if (layer.viewCount != 2 || !layer.views) {
        if (log) TRACE("frame=%u layer=%u projection views=%u", frames, index, layer.viewCount);
        return false;
    }
    auto& l = layer.views[0];
    auto& r = layer.views[1];
    const Located* match = nullptr;
    for (unsigned i = 1; i <= 16 && i <= locateIndex; ++i) {
        auto& record = recent[(locateIndex-i) % 16];
        if (record.session == session && record.space == layer.space && record.time == time) {
            match = &record;
            break;
        }
    }
    bool reference = match && (match->flags & 3) == 3;
    auto delta = baseline(l.pose, r.pose);
    auto expected = reference ? baseline(match->eyes[0], match->eyes[1]) : XrVector3f{};
    float ipd = length(delta);
    bool shared = overlap(l.subImage, r.subImage);
    bool ok = !shared && ipd > .02f && ipd < .12f && delta.x > 0 &&
              std::abs(delta.y - expected.y) < .002f && (!reference || std::abs(ipd - length(expected)) < .002f);
    for (unsigned eye = 0; eye < 2; ++eye) {
        auto& v = layer.views[eye];
        auto& image = v.subImage;
        int slot = region(image);
        bool pose = valid(v.pose), fov = validFov(v.fov);
        ok &= pose && fov && slot != 0;
        if (log) TRACE("frame=%u layer=%u eye=%u pose=%d q2=%.6f fov=%d(%.4f,%.4f,%.4f,%.4f) image=%d:%u rect=%d,%d,%d,%d",
            frames, index, eye, pose, norm2(v.pose.orientation), fov, v.fov.angleLeft, v.fov.angleRight,
            v.fov.angleUp, v.fov.angleDown, slot, image.imageArrayIndex, image.imageRect.offset.x,
            image.imageRect.offset.y, image.imageRect.extent.width, image.imageRect.extent.height);
    }
    if (log) TRACE("frame=%u layer=%u projection ok=%d ipdMm=%.3f eyeDeltaMm=%.3f,%.3f,%.3f overlap=%d locateFlags=%d locatedIpdMm=%.3f",
        frames, index, ok, ipd*1000, delta.x*1000, delta.y*1000, delta.z*1000, shared,
        match ? int(match->flags) : -1, length(expected)*1000);
    return ok;
}

bool layers(XrSession session, const XrFrameEndInfo& frame, bool log) {
    if (frame.layerCount && !frame.layers) return false;
    bool ok = true;
    for (unsigned i = 0; i < frame.layerCount; ++i) {
        auto h = frame.layers[i];
        if (!h) { ok = false; continue; }
        const XrPosef* pose = nullptr;
        XrPosef cube{};
        switch (h->type) {
            case XR_TYPE_COMPOSITION_LAYER_PROJECTION:
                ok &= projection(session, frame.displayTime, i, *reinterpret_cast<const XrCompositionLayerProjection*>(h), log);
                continue;
            case XR_TYPE_COMPOSITION_LAYER_QUAD: pose = &reinterpret_cast<const XrCompositionLayerQuad*>(h)->pose; break;
            case XR_TYPE_COMPOSITION_LAYER_CYLINDER_KHR: pose = &reinterpret_cast<const XrCompositionLayerCylinderKHR*>(h)->pose; break;
            case XR_TYPE_COMPOSITION_LAYER_EQUIRECT_KHR: pose = &reinterpret_cast<const XrCompositionLayerEquirectKHR*>(h)->pose; break;
            case XR_TYPE_COMPOSITION_LAYER_EQUIRECT2_KHR: pose = &reinterpret_cast<const XrCompositionLayerEquirect2KHR*>(h)->pose; break;
            case XR_TYPE_COMPOSITION_LAYER_FISHEYE_PICO: pose = &reinterpret_cast<const XrCompositionLayerFisheyePICO*>(h)->pose; break;
            case XR_TYPE_COMPOSITION_LAYER_CUBE_KHR:
                cube.orientation = reinterpret_cast<const XrCompositionLayerCubeKHR*>(h)->orientation;
                pose = &cube;
                break;
            default: break; // Passthrough and vendor layers need not have a pose.
        }
        if (pose) ok &= valid(*pose);
        if (log) TRACE("frame=%u layer=%u type=%d pose=%d q2=%.6f space=%d",
            frames, i, int(h->type), pose ? int(valid(*pose)) : -1, pose ? norm2(pose->orientation) : -1.f, h->space != XR_NULL_HANDLE);
    }
    return ok;
}

XrResult XRAPI_CALL end(XrSession session, const XrFrameEndInfo* frame) {
    XrResult result = endFrame.load()(session, frame);
    if (!frame) return result;
    std::lock_guard<std::mutex> lock(guard);
    ++frames;
    bool ok = layers(session, *frame, false);
    if (XR_FAILED(result)) ++rejected;
    if (!ok) ++warnings;
    // Detailed startup, first failures and bounded periodic evidence only.
    if (frames <= 3 || (frames <= 60 && previousCount != frame->layerCount) ||
        (XR_FAILED(result) && rejected <= 5) || (!ok && warnings <= 3) || frames == 60 || frames % 600 == 0) {
        TRACE("frame=%u result=%d layers=%u ok=%d rejected=%u warnings=%u", frames,
              int(result), frame->layerCount, ok, rejected, warnings);
        layers(session, *frame, true);
    }
    previousCount = frame->layerCount;
    return result;
}

template<typename T>
void observe(PFN_xrVoidFunction* proc, std::atomic<T>& next, T observer) {
    auto actual = reinterpret_cast<T>(*proc);
    if (!actual || actual == observer) return;
    next.store(actual);
    *proc = reinterpret_cast<PFN_xrVoidFunction>(observer);
}
XrResult XRAPI_CALL resolve(XrInstance instance, const char* name, PFN_xrVoidFunction* proc) {
    auto r = getProc.load()(instance, name, proc);
    if (XR_SUCCEEDED(r) && proc && name) {
        if (!std::strcmp(name, "xrEndFrame")) observe(proc, endFrame, end);
        else if (!std::strcmp(name, "xrLocateViews")) observe(proc, locateViews, locate);
        else if (!std::strcmp(name, "xrCreateSwapchain")) observe(proc, createSwapchain, create);
    }
    return r;
}
} // namespace

extern "C" __attribute__((visibility("default"))) PFN_xrGetInstanceProcAddr ObserveFrames(PFN_xrGetInstanceProcAddr next) {
    if (!next || next == resolve) return next;
    getProc.store(next);
    TRACE("read-only frame observer enabled");
    return resolve;
}
