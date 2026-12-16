"""Backport connection-scoped monitors to the Selkies version in cached KDE bases."""
from pathlib import Path
import sys


def scoped_monitors(source):
    marker = "        # Connection-scoped Selkies monitors"
    if marker in source:
        return source
    if "def _selkies_gpu_stats_enabled():" not in source:
        raise ValueError("Please rebuild the Webtop base with Selkies GPU stats support")
    handler = source.index("    async def ws_handler(")
    start = source.index("        self._shared_stats_ws = {}", handler)
    end = source.index("        pulse = None\n        try:\n", start)
    cleanup = source.index('            if "_stats_sender_task_ws" in locals():', end)
    after = source.index("            if (\n                self._frame_backpressure_task", cleanup)
    for name in ("stats_sender", "system_monitor", "network_monitor", "gpu_monitor"):
        var = f"_{name}_task_ws"
        if source[start:end].count(f"self.{var} = asyncio.create_task(") != 1 or \
                f'locals()["{var}"]' not in source[cleanup:after]:
            raise ValueError(f"Unrecognized Selkies monitor: {var}")
    body = source[end:cleanup]
    before, rest = body.split("        finally:\n            self.last_start_video_request_times.pop(websocket, None)")
    # The GPU collector already checks for devices. Do not query twice on connect.
    result = source[:start] + marker + """
        stats = {}
        monitors = []
        pulse = None
        try:
            monitors.append(asyncio.create_task(_collect_system_stats_ws(stats)))
            if _selkies_gpu_stats_enabled():
                gpu_id = getattr(self.app, "gpu_id", GPU_ID_DEFAULT)
                monitors.append(asyncio.create_task(_collect_gpu_stats_ws(stats, gpu_id=gpu_id)))
            monitors.append(asyncio.create_task(_send_stats_periodically_ws(websocket, stats)))
            monitors.append(asyncio.create_task(_collect_network_stats_ws(stats, self)))
""" + before.split("        try:\n", 1)[1] + """        finally:
            for monitor in monitors:
                monitor.cancel()
            for outcome in await asyncio.gather(*monitors, return_exceptions=True):
                if isinstance(outcome, Exception):
                    data_logger.error("Selkies monitor failed: %r", outcome)
            self.last_start_video_request_times.pop(websocket, None)""" + rest + source[after:]
    for attr in ("_system_monitor_task_ws", "_gpu_monitor_task_ws", "_stats_sender_task_ws", "_shared_stats_ws"):
        initial = "{}" if attr == "_shared_stats_ws" else "None"
        result = result.replace(f"        self.{attr} = {initial}\n", "", 1)
    compile(result, "selkies.py", "exec")
    return result


if __name__ == "__main__":
    path = Path(sys.argv[1])
    original = path.read_text()
    fixed = scoped_monitors(original)
    if fixed != original:
        path.write_text(fixed)
