'use client';

import { useEffect, useRef } from 'react';
import { Audio, StreamCall, useCallStateHooks } from '@stream-io/video-react-sdk';
import { useAgentCall, type AgentCallCredentials } from '@/lib/stream-video';

/**
 * Plays the audio of every remote participant (the backend agent). Rendering
 * this is what makes the agent's voice audible in the browser.
 */
function RemoteParticipantAudio() {
  const { useRemoteParticipants } = useCallStateHooks();
  const participants = useRemoteParticipants();
  return (
    <>
      {participants.map((participant) => (
        <Audio key={participant.sessionId} participant={participant} />
      ))}
    </>
  );
}

interface LiveAgentCallProps {
  credentials: AgentCallCredentials | null;
  /** Candidate camera/microphone stream, published so the agent can see and hear them. */
  mediaStream?: MediaStream | null;
  onCustomEvent?: (payload: Record<string, unknown>) => void;
  onStatusChange?: (status: { isJoined: boolean; error: string | null }) => void;
}

/**
 * Connects the candidate to the interview call that the backend vision agent
 * joined. Renders no visible UI: it only binds the remote audio elements and
 * keeps the call alive for as long as the panel is mounted.
 */
export default function LiveAgentCall({
  credentials,
  mediaStream,
  onCustomEvent,
  onStatusChange,
}: LiveAgentCallProps) {
  const { client, call, isJoined, error, publishStream } = useAgentCall(credentials, {
    onCustomEvent,
  });
  const statusRef = useRef(onStatusChange);
  statusRef.current = onStatusChange;

  useEffect(() => {
    statusRef.current?.({ isJoined, error });
  }, [isJoined, error]);

  useEffect(() => {
    if (!isJoined || !mediaStream) return;
    publishStream(mediaStream).catch((err) => {
      if (err instanceof Error && /not joined yet/i.test(err.message)) return;
      console.warn('Publishing candidate media to the interview call failed:', err);
    });
  }, [isJoined, mediaStream, publishStream]);

  useEffect(() => {
    if (!call) return;
    // Browsers block autoplay until the user interacts with the page, which
    // would otherwise leave the agent silent for the rest of the session.
    const resume = () => {
      void call.resumeAudio().catch(() => undefined);
    };
    document.addEventListener('pointerdown', resume, { once: true });
    return () => document.removeEventListener('pointerdown', resume);
  }, [call]);

  if (!credentials || !client || !call) return null;

  return (
    <StreamCall call={call}>
      <RemoteParticipantAudio />
    </StreamCall>
  );
}
