import { AbsoluteFill, Composition, registerRoot, useCurrentFrame } from "remotion";
import React from "react";

const MyVideo = () => {
  const frame = useCurrentFrame();
  return <AbsoluteFill style={{background: 'blue', color: 'white', justifyContent: 'center', alignItems: 'center', fontSize: 100}}>Hello {frame}</AbsoluteFill>;
};

export const RemotionRoot = () => {
    return <Composition id="FramebloomVideo" component={MyVideo} durationInFrames={60} fps={30} width={1280} height={720} />;
};

registerRoot(RemotionRoot);
