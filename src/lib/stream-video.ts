'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { SfuModels, StreamVideoClient } from '@stream-io/video-react-sdk';
import type { Call } from '@stream-io/video-client';

export interface AgentCallCredentials {
  callId: string;
  token: string;
  apiKey: string;
  userId: string;
  userName?: string;
}

export interface AgentCallHandlers {
  /** Payload of a custom event sent by the agent, e.g. `{ type: 'transcript', ... }`. */
  onCustomEvent?: (payload: Record<string, unknown>) => void;
  onCallEnded?: () => void;
}

export interface AgentCallState {
  client: StreamVideoClient | null;
  call: Call | null;
  isJoined: boolean;
  error: string | null;
  /** Publishes the candidate's camera/microphone tracks to the call. */
  publishStream: (stream: MediaStream | null) => Promise<void>;
}

/**
 * Joins the candidate to the Stream call that the backend vision agent is in.
 *
 * The agent only reacts to participants that actually publish media, so the
 * candidate has to join the SFU and send camera + microphone tracks. This hook
 * owns that transport: it connects a client, joins the call, and leaves again
 * on unmount. It renders nothing.
 */
export function useAgentCall(
  credentials: AgentCallCredentials | null,
  handlers: AgentCallHandlers = {}
): AgentCallState {
  const [client, setClient] = useState<StreamVideoClient | null>(null);
  const [call, setCall] = useState<Call | null>(null);
  const [isJoined, setIsJoined] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const callRef = useRef<Call | null>(null);
  const joinPromiseRef = useRef<Promise<void> | null>(null);
  // The parent re-creates its callbacks on every render; depending on them here
  // would tear down and re-join the call each time.
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;

  const { callId, token, apiKey, userId, userName } = credentials ?? {};
  const resolvedName = userName || 'Candidate';

  useEffect(() => {
    if (!callId || !token || !apiKey || !userId) return;

    let disposed = false;
    let activeCall: Call | null = null;
    let activeClient: StreamVideoClient | null = null;

    const start = async () => {
      try {
        setError(null);
        // getOrCreateInstance reuses the instance registered for this
        // apiKey + user, which is what we want across re-renders; a brand new
        // client is created when the previous session disconnected cleanly.
        activeClient = StreamVideoClient.getOrCreateInstance({
          apiKey,
          user: { id: userId, name: resolvedName },
          token,
        });
        activeCall = activeClient.call('default', callId);
        callRef.current = activeCall;
        setClient(activeClient);
        setCall(activeCall);

        activeCall.on('custom', (event) => {
          handlersRef.current.onCustomEvent?.(event.custom ?? {});
        });
        activeCall.on('call.ended', () => {
          handlersRef.current.onCallEnded?.();
        });

        const joinPromise = activeCall.join({ create: true });
        joinPromiseRef.current = joinPromise;
        await joinPromise;

        if (disposed) {
          await activeCall.leave().catch(() => undefined);
          return;
        }
        setIsJoined(true);
      } catch (err) {
        if (disposed) return;
        console.error('Stream Video join failed:', err);
        setError(err instanceof Error ? err.message : 'Failed to join the interview call');
      }
    };

    void start();

    return () => {
      disposed = true;
      setIsJoined(false);
      if (callRef.current === activeCall) {
        callRef.current = null;
        joinPromiseRef.current = null;
      }
      const leaving = activeCall;
      const disconnecting = activeClient;
      void leaving?.leave().catch(() => undefined);
      // disconnectUser also deregisters the client instance, so the next
      // session does not collide with this one.
      void disconnecting?.disconnectUser().catch(() => undefined);
    };
  }, [callId, token, apiKey, userId, resolvedName]);

  const publishStream = useCallback(async (stream: MediaStream | null) => {
    const active = callRef.current;
    const joinPromise = joinPromiseRef.current;
    if (!active || !stream || !joinPromise) return;

    // React state can briefly describe the previous call during credential
    // changes or Fast Refresh. Await the join belonging to this exact call.
    await joinPromise;
    if (active !== callRef.current) return;

    const publish = async () => {
      const videoTrack = stream.getVideoTracks()[0];
      if (videoTrack) {
        await active.publish(new MediaStream([videoTrack]), SfuModels.TrackType.VIDEO);
      }
      const audioTrack = stream.getAudioTracks()[0];
      if (audioTrack) {
        await active.publish(new MediaStream([audioTrack]), SfuModels.TrackType.AUDIO);
      }
    };

    try {
      await publish();
    } catch (err) {
      if (err instanceof Error && /not joined yet/i.test(err.message)) {
        await new Promise((resolve) => setTimeout(resolve, 350));
        if (active !== callRef.current) return;
        await publish();
        return;
      }
      throw err;
    }
  }, []);

  return { client, call, isJoined, error, publishStream };
}
