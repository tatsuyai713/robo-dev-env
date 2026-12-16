// SPDX-License-Identifier: MPL-2.0
import { RobotLayout } from "./RobotLayout";
import { useEffect, useRef } from "react";
import { useMessagePipeline } from "@lichtblick/suite-base/components/MessagePipeline";
import { McapPortalShell as Navigator } from "../../../packages/mcap-portal/src/McapPortalShell";

// Run below PlayerManager so playback follows the selected recording, including cloud sources.
const logical = (name: string) => name.replace(/^\/(?:sim|s1_[\w]+|duck_[\w]+)\//, "/");
const isS1 = (topics: readonly { name: string }[]) =>
  topics.some((t) => ["/sdk/wheels", "/sdk/raw", "/sdk/encoders", "/s1/state", "/vision/bright_region"].includes(logical(t.name))) ||
  (topics.some((t) => logical(t.name) === "/rl/goal") && topics.some((t) => logical(t.name) === "/rl/cmd_vel"));

export function McapPortalShell({ children }: { children: React.JSX.Element }) {
  const play = useMessagePipeline((ctx) => ctx.startPlayback);
  const start = useRef(play);
  useEffect(() => { start.current = play; }, [play]);
  const canPlay = play != null;
  const playerId = useMessagePipeline(({ playerState }) => {
    const data = playerState.activeData;
    if (!data || data.isPlaying || playerState.presence !== "PRESENT") return undefined;
    // A sparse S1 recording can remain exactly at startTime until playback.
    if (!isS1(data.topics) && data.currentTime.sec === data.startTime.sec && data.currentTime.nsec === data.startTime.nsec) {
      return undefined;
    }
    return isS1(data.topics) || data.topics.some((t) => logical(t.name) === "/microduck/imu") ? playerState.playerId : undefined;
  });
  // Restoring a saved layout may seek back to frame zero after startPlayback.
  // Retry only at startup, and always honor an explicit pause or seek.
  const atStart = useMessagePipeline(({ playerState: { activeData: d } }) =>
    d != null && (d.currentTime.sec - d.startTime.sec) * 1e9 +
      d.currentTime.nsec - d.startTime.nsec < 250_000_000);
  const id = useMessagePipeline(({ playerState }) => playerState.playerId);
  const attempts = useRef(0);
  useEffect(() => {
    attempts.current = 0;
    const cancel = () => { attempts.current = 2; };
    window.addEventListener("pointerdown", cancel, true);
    window.addEventListener("keydown", cancel, true);
    return () => {
      window.removeEventListener("pointerdown", cancel, true);
      window.removeEventListener("keydown", cancel, true);
    };
  }, [id]);
  useEffect(() => {
    if (!canPlay || !playerId || (attempts.current > 0 && !atStart)) return;
    const timer = window.setTimeout(() => {
      if (attempts.current >= 2) return;
      attempts.current++;
      start.current?.();
    }, 450);
    return () => window.clearTimeout(timer);
  }, [playerId, canPlay, atStart]);

  const robotd = useMessagePipeline(({ playerState }) =>
    playerState.activeData?.topics.some((t) => logical(t.name) === "/microduck/robot_state") ?? false);
  const s1 = useMessagePipeline(({ playerState }) => isS1(playerState.activeData?.topics ?? []));
  return <RobotLayout robotd={robotd} s1={s1} playback><Navigator>{children}</Navigator></RobotLayout>;
}
