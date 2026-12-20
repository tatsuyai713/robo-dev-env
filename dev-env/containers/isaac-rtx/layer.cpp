// Isaac Sim 5.1 の Vulkan レンダラーに限って、無制限を表す UINT64_MAX を
// 検証済みの有限値にする。物理メモリ容量、ドライバーの版、CUDA は変えない。
// VK_LAYER_LINK_INFO を使い、各インスタンスの次のレイヤーへ問い合わせを転送する。
#include <vulkan/vk_layer.h>

#include <cstdio>
#include <cstring>
#include <mutex>
#include <unordered_map>

namespace {
struct Dispatch {
    PFN_vkGetInstanceProcAddr next;
    PFN_vkDestroyInstance destroy;
    PFN_vkGetPhysicalDeviceProperties2 properties;
    PFN_vkGetPhysicalDeviceProperties2KHR properties_khr;
};

std::mutex mutex;
std::unordered_map<void*, Dispatch> instances;

// 同じインスタンスに属する物理デバイスは、先頭に同じ dispatch table を持つ。
template<class Handle>
void* key(Handle handle) {
    void* table;
    std::memcpy(&table, handle, sizeof(table));
    return table;
}

template<class Handle>
Dispatch dispatch(Handle handle) {
    std::lock_guard<std::mutex> lock(mutex);
    return instances.at(key(handle));
}

VkResult VKAPI_CALL create(const VkInstanceCreateInfo* info, const VkAllocationCallbacks* alloc, VkInstance* out) {
    auto* chain = (VkLayerInstanceCreateInfo*)info->pNext;
    while (chain && (chain->sType != VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO ||
                     chain->function != VK_LAYER_LINK_INFO))
        chain = (VkLayerInstanceCreateInfo*)chain->pNext;
    if (!chain || !chain->u.pLayerInfo) return VK_ERROR_INITIALIZATION_FAILED;
    auto next = chain->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    chain->u.pLayerInfo = chain->u.pLayerInfo->pNext;
    auto make = reinterpret_cast<PFN_vkCreateInstance>(next(nullptr, "vkCreateInstance"));
    if (!make) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult result = make(info, alloc, out);
    if (result != VK_SUCCESS) return result;
    // ローダーが転送表を完成させる前に下位の関数を保存し、再帰呼び出しを避ける。
    Dispatch table{
        next,
        reinterpret_cast<PFN_vkDestroyInstance>(next(*out, "vkDestroyInstance")),
        reinterpret_cast<PFN_vkGetPhysicalDeviceProperties2>(next(*out, "vkGetPhysicalDeviceProperties2")),
        reinterpret_cast<PFN_vkGetPhysicalDeviceProperties2KHR>(next(*out, "vkGetPhysicalDeviceProperties2KHR"))
    };
    std::lock_guard<std::mutex> lock(mutex);
    instances[key(*out)] = table;
    return result;
}

void VKAPI_CALL destroy(VkInstance instance, const VkAllocationCallbacks* alloc) {
    if (!instance) return;
    auto fn = dispatch(instance).destroy;
    {
        std::lock_guard<std::mutex> lock(mutex);
        instances.erase(key(instance));
    }
    fn(instance, alloc);
}

void adjust(VkPhysicalDeviceProperties2* props) {
    if (props->properties.vendorID != 0x10de) return;
    // 同じ上限が Vulkan 1.1 と Maintenance3 のどちらからでも取得できる。
    for (auto* item = static_cast<VkBaseOutStructure*>(props->pNext); item; item = item->pNext) {
        VkDeviceSize* limit = nullptr;
        if (item->sType == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MAINTENANCE_3_PROPERTIES)
            limit = &reinterpret_cast<VkPhysicalDeviceMaintenance3Properties*>(item)->maxMemoryAllocationSize;
        if (item->sType == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_PROPERTIES)
            limit = &reinterpret_cast<VkPhysicalDeviceVulkan11Properties*>(item)->maxMemoryAllocationSize;
        if (limit && *limit == UINT64_MAX) {
            *limit = 2ULL << 30;
            static std::once_flag once;
            std::call_once(once, [] {
                std::fprintf(stderr, "[Isaac RTX] Vulkan maxMemoryAllocationSize UINT64_MAX -> 2 GiB\n");
            });
        }
    }
}

template<bool khr>
void VKAPI_CALL properties(VkPhysicalDevice device, VkPhysicalDeviceProperties2* props) {
    auto table = dispatch(device);
    (khr ? table.properties_khr : table.properties)(device, props);
    adjust(props);
}
} // namespace

extern "C" __attribute__((visibility("default"))) PFN_vkVoidFunction VKAPI_CALL
vkGetInstanceProcAddr(VkInstance instance, const char* name) {
    if (!std::strcmp(name, "vkCreateInstance")) return reinterpret_cast<PFN_vkVoidFunction>(create);
    if (!instance) return nullptr;
    auto table = dispatch(instance);
    if (!std::strcmp(name, "vkDestroyInstance")) return reinterpret_cast<PFN_vkVoidFunction>(destroy);
    if (table.properties && !std::strcmp(name, "vkGetPhysicalDeviceProperties2"))
        return reinterpret_cast<PFN_vkVoidFunction>(properties<false>);
    if (table.properties_khr && !std::strcmp(name, "vkGetPhysicalDeviceProperties2KHR"))
        return reinterpret_cast<PFN_vkVoidFunction>(properties<true>);
    return table.next(instance, name);
}
