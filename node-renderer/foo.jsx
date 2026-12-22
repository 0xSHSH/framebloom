import React from "react";
import { AbsoluteFill, Composition, registerRoot, useCurrentFrame, useVideoConfig } from "remotion";

const MyVideo = () => {
    return (
        <AbsoluteFill style={{ backgroundColor: "#141428", color: "white", justifyContent: "center", alignItems: "center", fontSize: 100 }}>
            <h1 >Framebloom Project</h1>
        </AbsoluteFill>
    );
};

export const RemotionRoot = () => {
    return <Composition id="FramebloomVideo" component={MyVideo} durationInFrames={150} fps={30} width={1920} height={1080} />;
};

registerRoot(RemotionRoot);
