#pragma once

// One atomic pipe write. The parent rejects stale or unrelated companions.
#ifndef ROBOT_RELAY_CONTRACT
#define ROBOT_RELAY_CONTRACT "isolated-test"
#endif
inline constexpr char relay_ready[] = "R1:" ROBOT_RELAY_CONTRACT;
