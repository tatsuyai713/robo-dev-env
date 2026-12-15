#pragma once
#include "telemetry.hpp"
#ifdef __ANDROID__
#include <dlfcn.h>
#include <android/sensor.h>
#include <android/looper.h>
#endif
namespace s1 {
// Android SensorManager is optional on embedded systems. No synthetic readings.
class Sensors {
#ifdef __ANDROID__
    // Some API 19 boards ship bionic without Android framework libraries.
    void *library = nullptr;
    decltype(&::ALooper_prepare) fn_ALooper_prepare = nullptr;
    decltype(&::ASensorEventQueue_enableSensor) fn_ASensorEventQueue_enableSensor = nullptr;
    decltype(&::ASensorEventQueue_getEvents) fn_ASensorEventQueue_getEvents = nullptr;
    decltype(&::ASensorEventQueue_setEventRate) fn_ASensorEventQueue_setEventRate = nullptr;
    decltype(&::ASensorManager_createEventQueue) fn_ASensorManager_createEventQueue = nullptr;
    decltype(&::ASensorManager_destroyEventQueue) fn_ASensorManager_destroyEventQueue = nullptr;
    decltype(&::ASensorManager_getDefaultSensor) fn_ASensorManager_getDefaultSensor = nullptr;
    decltype(&::ASensorManager_getInstance) fn_ASensorManager_getInstance = nullptr;
    bool load() {
        library = dlopen("libandroid.so", RTLD_NOW | RTLD_LOCAL);
        if (!library)
            return false;
        fn_ALooper_prepare =
            reinterpret_cast<decltype(fn_ALooper_prepare)>(dlsym(library, "ALooper_prepare"));
        if (!fn_ALooper_prepare)
            return false;
        fn_ASensorEventQueue_enableSensor = reinterpret_cast<decltype(fn_ASensorEventQueue_enableSensor)>(
            dlsym(library, "ASensorEventQueue_enableSensor"));
        if (!fn_ASensorEventQueue_enableSensor)
            return false;
        fn_ASensorEventQueue_getEvents = reinterpret_cast<decltype(fn_ASensorEventQueue_getEvents)>(
            dlsym(library, "ASensorEventQueue_getEvents"));
        if (!fn_ASensorEventQueue_getEvents)
            return false;
        fn_ASensorEventQueue_setEventRate = reinterpret_cast<decltype(fn_ASensorEventQueue_setEventRate)>(
            dlsym(library, "ASensorEventQueue_setEventRate"));
        if (!fn_ASensorEventQueue_setEventRate)
            return false;
        fn_ASensorManager_createEventQueue =
            reinterpret_cast<decltype(fn_ASensorManager_createEventQueue)>(
                dlsym(library, "ASensorManager_createEventQueue"));
        if (!fn_ASensorManager_createEventQueue)
            return false;
        fn_ASensorManager_destroyEventQueue =
            reinterpret_cast<decltype(fn_ASensorManager_destroyEventQueue)>(
                dlsym(library, "ASensorManager_destroyEventQueue"));
        if (!fn_ASensorManager_destroyEventQueue)
            return false;
        fn_ASensorManager_getDefaultSensor =
            reinterpret_cast<decltype(fn_ASensorManager_getDefaultSensor)>(
                dlsym(library, "ASensorManager_getDefaultSensor"));
        if (!fn_ASensorManager_getDefaultSensor)
            return false;
        fn_ASensorManager_getInstance = reinterpret_cast<decltype(fn_ASensorManager_getInstance)>(
            dlsym(library, "ASensorManager_getInstance"));
        if (!fn_ASensorManager_getInstance)
            return false;
        return true;
    }
    ASensorManager *manager = nullptr;
    ASensorEventQueue *queue = nullptr;
#endif
    bool active = false;

  public:
    bool available() const noexcept { return active; }
    Sensors(const Sensors &) = delete;
    Sensors &operator=(const Sensors &) = delete;
    explicit Sensors(bool enabled) {
#ifdef __ANDROID__
        if (!enabled || !load())
            return;
        manager = fn_ASensorManager_getInstance();
        auto *loop = fn_ALooper_prepare(ALOOPER_PREPARE_ALLOW_NON_CALLBACKS);
        if (!manager || !loop)
            return;
        queue = fn_ASensorManager_createEventQueue(manager, loop, 1, nullptr, nullptr);
        if (!queue)
            return;
        for (int type : {ASENSOR_TYPE_GYROSCOPE, ASENSOR_TYPE_ACCELEROMETER}) {
            auto *sensor = fn_ASensorManager_getDefaultSensor(manager, type);
            if (sensor && fn_ASensorEventQueue_enableSensor(queue, sensor) == 0) {
                active = true;
                fn_ASensorEventQueue_setEventRate(queue, sensor, 50000);
            }
        }
#else
        (void)enabled;
#endif
    }
    ~Sensors() {
#ifdef __ANDROID__
        if (queue)
            fn_ASensorManager_destroyEventQueue(manager, queue);
        if (library)
            dlclose(library);
#endif
    }
    Sample read() {
        Sample frame;
#ifdef __ANDROID__
        if (!queue)
            return frame;
        ASensorEvent event{};
        while (fn_ASensorEventQueue_getEvents(queue, &event, 1) > 0) {
            Vector v{event.data[0], event.data[1], event.data[2]};
            if (event.type == ASENSOR_TYPE_GYROSCOPE)
                frame.gyro = v;
            if (event.type == ASENSOR_TYPE_ACCELEROMETER)
                frame.accel = v;
        }
#endif
        return frame;
    }
};
} // namespace s1
