// 実 GPU のないビルド時にも、対象外のデバイスや既存の有限値を変更しないことを確認する。
#include "layer.cpp"
#include <cassert>

int main() {
    VkPhysicalDeviceProperties2 props{};
    VkPhysicalDeviceMaintenance3Properties maintenance{};
    VkPhysicalDeviceVulkan11Properties core{};
    maintenance.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MAINTENANCE_3_PROPERTIES;
    core.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_1_PROPERTIES;
    props.pNext = &maintenance;
    maintenance.pNext = &core;
    core.maxMemoryAllocationSize = maintenance.maxMemoryAllocationSize = UINT64_MAX;
    adjust(&props);
    assert(core.maxMemoryAllocationSize == UINT64_MAX && maintenance.maxMemoryAllocationSize == UINT64_MAX);
    props.properties.vendorID = 0x10de;
    adjust(&props);
    assert(core.maxMemoryAllocationSize == (2ULL << 30));
    assert(maintenance.maxMemoryAllocationSize == core.maxMemoryAllocationSize);
    core.maxMemoryAllocationSize = 8ULL << 30;
    maintenance.maxMemoryAllocationSize = 1ULL << 30;
    adjust(&props);
    assert(core.maxMemoryAllocationSize == (8ULL << 30));
    assert(maintenance.maxMemoryAllocationSize == (1ULL << 30));
}
