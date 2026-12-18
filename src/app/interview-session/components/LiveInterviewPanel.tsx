'use client';

import { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import {
  Square,
  Pause,
  Play,
  SkipForward,
  CheckCircle2,
  AlertCircle,
  Bot,
  Mic,
  MicOff,
  Loader2,
  Sparkles,
  ChevronDown,
  ChevronUp,
  Maximize2,
  Minimize2,
  Timer,
  CircleHelp,
} from 'lucide-react';
import { toast } from 'sonner';
import { toBackendAsrEngine } from '../types';
import type { AIState, PracticeSession } from '../types';
import LiveCameraFeed, { type MicrophoneStatus } from '@/components/LiveCameraFeed';
import LiveAgentCall from '@/components/LiveAgentCall';
import { answerInterviewRequest, startInterviewRequest } from '@/lib/ai/interview-client';
import type { ConversationTurn } from '@/lib/ai/interview-engine-types';
import { getTelemetryStore, resetTelemetryStore } from '@/lib/video-analysis';
import type { VideoFrameMetrics } from '@/lib/video-analysis';

interface LiveInterviewPanelProps {
  practice: PracticeSession;
  onEnd: (recordedVideoUrl?: string, telemetry?: PracticeSession['telemetry']) => void;
  /**
   * Stream Video credentials minted by the parent for this call. The panel
   * joins that call so the backend agent has a participant to talk to; the
   * camera stage itself is still rendered locally.
   */
  streamCredentials?: {
    token: string;
    apiKey: string;
    callId: string;
    userId: string;
  } | null;
  isFocusMode: boolean;
  onToggleFocusMode?: () => void;
}

interface LiveQuestion {
  text: string;
  category: string;
  hint?: string;
  questionNumber: number;
}

function displayQuestionCategory(category: string | undefined): string {
  const value = category?.trim();
  if (!value) return 'General';

  const normalized = value.toLowerCase();
  if (/\b(rag|retrieval|technical|system design|coding)\b/.test(normalized)) return 'Technical';
  if (/\b(behavioral|behavioural|leadership|culture)\b/.test(normalized)) return 'Behavioral';
  if (/\b(problem|case study)\b/.test(normalized)) return 'Problem solving';
  if (normalized === 'opening' || normalized === 'follow-up') return 'General';
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export default function LiveInterviewPanel({
  practice,
  onEnd,
  streamCredentials,
  isFocusMode,
  onToggleFocusMode,
}: LiveInterviewPanelProps) {
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [isPaused, setIsPaused] = useState(false);
  const [showEndConfirm, setShowEndConfirm] = useState(false);
  const [aiState, setAiState] = useState<AIState>('listening');
  const [showHint, setShowHint] = useState(false);
  const [answer, setAnswer] = useState('');
  const [currentQuestion, setCurrentQuestion] = useState<LiveQuestion | null>(null);
  const [conversationTurns, setConversationTurns] = useState<ConversationTurn[]>([]);
  const [isHistoryExpanded, setIsHistoryExpanded] = useState(false);
  const [isLoadingQuestion, setIsLoadingQuestion] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isSpeechListening, setIsSpeechListening] = useState(false);
  const [isSpeechFlushing, setIsSpeechFlushing] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const [speechError, setSpeechError] = useState<string | null>(null);
  const [microphoneStatus, setMicrophoneStatus] = useState<MicrophoneStatus>('unavailable');
  const [agentConnectionStatus, setAgentConnectionStatus] = useState<
    'connecting' | 'connected' | 'issue'
  >('connecting');
  /**
   * True while the server reports audio still waiting to be decoded. The panel
   * previously showed nothing at all during this window, so a normal decode
   * latency looked like the transcription had hung.
   */
  const [isSpeechCatchingUp, setIsSpeechCatchingUp] = useState(false);

  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const conversationRef = useRef<ConversationTurn[]>([]);
  const startedRef = useRef(false);
  const speechSocketRef = useRef<WebSocket | null>(null);
  const speechStreamRef = useRef<MediaStream | null>(null);
  const cameraStreamRef = useRef<MediaStream | null>(null);
  const speechStartInFlightRef = useRef(false);
  const speechContextRef = useRef<AudioContext | null>(null);
  const speechProcessorRef = useRef<AudioWorkletNode | null>(null);
  const speechSourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const committedSpeechRef = useRef('');
  const partialSpeechRef = useRef('');
  const lastCommittedSpeechRef = useRef('');
  const transcriptionFlushResolverRef = useRef<(() => void) | null>(null);

  // MediaRecorder for live camera mode
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const recordedChunksRef = useRef<Blob[]>([]);
  const recordingStartTimeRef = useRef<number | null>(null);

  // Published to the interview call so the backend agent can see and hear the
  // candidate. Held in state, not a ref, so the call republishes when the
  // camera stream is (re)created.
  const [agentMediaStream, setAgentMediaStream] = useState<MediaStream | null>(null);

  const agentCredentials = useMemo(
    () =>
      streamCredentials
        ? {
            callId: streamCredentials.callId,
            token: streamCredentials.token,
            apiKey: streamCredentials.apiKey,
            userId: streamCredentials.userId,
            userName: 'Candidate',
          }
        : null,
    [streamCredentials]
  );

  const asrEngine = practice.asrEngine ?? 'elevenlabs';
  useEffect(() => {
    console.info(`[LiveInterviewPanel] speech engine=${asrEngine} (captions=backend)`);
  }, [asrEngine]);

  /** Websocket origin of the FastAPI backend, derived from its HTTP URL. */
  const backendWsBase = () =>
    (import.meta.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8000')
      .replace(/^http/, 'ws')
      .replace(/\/+$/, '');

  // Custom events the agent pushes into the call, e.g. its transcription of the
  // candidate with filler-word and pace scores.
  const handleAgentEvent = useCallback((payload: Record<string, unknown>) => {
    if (payload?.type === 'transcript' && typeof payload.text === 'string') {
      getTelemetryStore().addTranscriptSegment(payload.text, 'candidate');
    }
  }, []);

  const handleAgentStatusChange = useCallback(
    (status: { isJoined: boolean; error: string | null }) => {
      setAgentConnectionStatus(status.error ? 'issue' : status.isJoined ? 'connected' : 'connecting');
    },
    [],
  );

  const interviewContext = useMemo(
    () => ({
      targetRole: practice.targetRole,
      company: practice.company || undefined,
      jobDescription: practice.jobDescription?.text || practice.jobDescription?.name,
      cv: practice.cv?.text || practice.cv?.name,
      interviewType: practice.interviewType,
      difficulty: practice.difficulty,
      totalQuestions: practice.questionCount,
    }),
    [practice]
  );

  // Handle stream ready from live camera feed
  const handleStreamReady = (stream: MediaStream) => {
    try {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.stop();
      }
      mediaRecorderRef.current = null;

      cameraStreamRef.current = stream;
      setAgentMediaStream(stream);
      recordedChunksRef.current = [];
      const preferredTypes = ['video/webm;codecs=vp8,opus', 'video/webm;codecs=vp8', 'video/webm'];
      const playbackProbe = document.createElement('video');
      const mimeType = preferredTypes.find(
        (type) => MediaRecorder.isTypeSupported(type) && playbackProbe.canPlayType(type).length > 0
      );
      const options: MediaRecorderOptions = {
        videoBitsPerSecond: 1800000,
      };
      if (mimeType) {
        options.mimeType = mimeType;
      }

      const recorder = new MediaRecorder(stream, options);
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          recordedChunksRef.current.push(event.data);
        }
      };
      recorder.start(1000);
      recordingStartTimeRef.current = Date.now();
      mediaRecorderRef.current = recorder;
    } catch (e) {
      console.warn('MediaRecorder initialization notice:', e);
    }
  };

  const handleStreamError = () => {
    if (speechSocketRef.current || speechStartInFlightRef.current) {
      stopLiveTranscription();
    }
    cameraStreamRef.current = null;
    setAgentMediaStream(null);
    setMicrophoneStatus('unavailable');
  };

  const handleVideoMetrics = useCallback((metrics: VideoFrameMetrics) => {
    getTelemetryStore().addSample(metrics);
  }, []);

  /** Tear down the microphone and socket without waiting for a final decode. */
  const stopLiveTranscription = useCallback(() => {
    const socket = speechSocketRef.current;
    transcriptionFlushResolverRef.current?.();
    transcriptionFlushResolverRef.current = null;
    try {
      socket?.close();
    } catch {
      // Already closed.
    }

    speechSocketRef.current = null;
    speechProcessorRef.current?.disconnect();
    speechProcessorRef.current = null;
    speechSourceRef.current?.disconnect();
    speechSourceRef.current = null;
    void speechContextRef.current?.close();
    speechContextRef.current = null;
    speechStreamRef.current?.getTracks().forEach((track) => track.stop());
    speechStreamRef.current = null;
    speechStartInFlightRef.current = false;
    setIsSpeechListening(false);
    setIsSpeechFlushing(false);
    setIsSpeechCatchingUp(false);
    setAiState('listening');
  }, []);

  const handleMicrophoneStatusChange = useCallback((status: MicrophoneStatus) => {
    if (
      status !== 'ready' &&
      status !== 'paused' &&
      (speechSocketRef.current || speechStartInFlightRef.current)
    ) {
      stopLiveTranscription();
    }
    setMicrophoneStatus(status);
  }, [stopLiveTranscription]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    setSpeechSupported(Boolean(navigator.mediaDevices && typeof WebSocket !== 'undefined'));
    return stopLiveTranscription;
  }, [stopLiveTranscription]);

  /** Stop capture, request a final decode, and return the available transcript. */
  const flushAndStopTranscription = async (): Promise<string> => {
    const socket = speechSocketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      stopLiveTranscription();
      return `${committedSpeechRef.current} ${partialSpeechRef.current}`.trim();
    }

    setIsSpeechFlushing(true);
    setIsSpeechCatchingUp(true);
    speechProcessorRef.current?.disconnect();
    speechProcessorRef.current = null;
    speechSourceRef.current?.disconnect();
    speechSourceRef.current = null;
    void speechContextRef.current?.close();
    speechContextRef.current = null;
    speechStreamRef.current?.getTracks().forEach((track) => track.stop());
    speechStreamRef.current = null;
    setIsSpeechListening(false);

    let flushTimedOut = false;
    let flushTimeout: ReturnType<typeof setTimeout> | null = null;
    const flushComplete = new Promise<void>((resolve) => {
      const finishFlush = () => {
        if (flushTimeout) clearTimeout(flushTimeout);
        if (transcriptionFlushResolverRef.current === finishFlush) {
          transcriptionFlushResolverRef.current = null;
        }
        resolve();
      };
      transcriptionFlushResolverRef.current = finishFlush;
      flushTimeout = setTimeout(() => {
        flushTimedOut = true;
        finishFlush();
      }, 10000);
    });

    try {
      if (asrEngine === 'elevenlabs') {
        socket.send(
          JSON.stringify({
            message_type: 'input_audio_chunk',
            audio_base_64: '',
            commit: true,
            sample_rate: 16000,
          })
        );
      } else {
        socket.send(JSON.stringify({ message_type: 'flush' }));
      }
      await flushComplete;
    } catch (error) {
      console.warn('[Live transcription] Could not flush the final audio:', error);
      setSpeechError('The final spoken words may be incomplete. Review the transcript before submitting.');
      transcriptionFlushResolverRef.current?.();
    }

    if (flushTimedOut) {
      setSpeechError('Voice input took too long to finish. Review the transcript before submitting.');
    }

    const transcript = `${committedSpeechRef.current} ${partialSpeechRef.current}`.trim();
    stopLiveTranscription();
    return transcript;
  };

  const toggleSpeechRecognition = () => {
    if (!speechSupported) {
      toast.error('Voice input is unavailable in this browser. Try a supported browser and allow microphone access.');
      return;
    }

    if (isSpeechListening) {
      toast.info('Finishing your transcript…');
      void flushAndStopTranscription().then((transcript) => {
        if (transcript) setAnswer(transcript);
        toast.info('Voice input stopped. Review your transcript before submitting.');
      });
    } else {
      void startLiveTranscription();
    }
  };

  const startLiveTranscription = async () => {
    if (
      speechStartInFlightRef.current ||
      speechSocketRef.current ||
      speechStreamRef.current ||
      isPaused
    ) {
      return;
    }
    speechStartInFlightRef.current = true;
    try {
      const cameraAudioTrack = cameraStreamRef.current?.getAudioTracks()[0];
      if (!cameraAudioTrack || !cameraAudioTrack.enabled) {
        const message = cameraAudioTrack
          ? 'Turn on the microphone below the camera before using voice input.'
          : 'Allow microphone access to use voice input, then try again.';
        setSpeechError(message);
        toast.error(message);
        speechStartInFlightRef.current = false;
        return;
      }
      const stream = new MediaStream([cameraAudioTrack.clone()]);
      speechStreamRef.current = stream;
      committedSpeechRef.current = answer.trim();
      partialSpeechRef.current = '';
      lastCommittedSpeechRef.current = '';
      setSpeechError(null);
      setIsSpeechCatchingUp(false);

      let socketUrl: string;
      if (asrEngine === 'elevenlabs') {
        const tokenResponse = await fetch('/api/transcribe/live-token', {
          cache: 'no-store',
        });
        const tokenResult = (await tokenResponse.json()) as {
          success?: boolean;
          token?: string;
          error?: string;
        };
        if (!tokenResponse.ok || !tokenResult.success || !tokenResult.token) {
          console.warn('[Live transcription] Could not obtain a voice input token:', tokenResult.error);
          throw new Error('Voice input is unavailable right now. Please try again.');
        }

        const params = new URLSearchParams({
          model_id: 'scribe_v2_realtime',
          audio_format: 'pcm_16000',
          commit_strategy: 'vad',
          token: tokenResult.token,
        });
        socketUrl = `wss://api.elevenlabs.io/v1/speech-to-text/realtime?${params.toString()}`;
      } else {
        const backend = backendWsBase();
        socketUrl = `${backend}/api/transcribe/live?engine=${encodeURIComponent(
          toBackendAsrEngine(asrEngine)
        )}`;
      }

      const socket = new WebSocket(socketUrl);
      const activeAsrEngine = asrEngine;
      speechSocketRef.current = socket;

      socket.onopen = async () => {
        // Ask the browser for a 16 kHz context. Chrome resamples the capture
        // device natively, which is both higher quality and cheaper than doing
        // it in the worklet, and it removes the aliasing risk entirely.
        const context = new AudioContext({ sampleRate: 16000 });
        const source = context.createMediaStreamSource(stream);
        speechContextRef.current = context;
        speechSourceRef.current = source;
        // Resampling happens here rather than in a per-quantum loop so that no
        // samples are dropped. The previous version recomputed
        // Math.floor(input.length * 16000 / sampleRate) for every 128-frame
        // quantum: at 48 kHz that is 42 output samples drawn from indices
        // 0,3,...,123, silently discarding 4 input samples (3.1%) every
        // quantum. It also had no anti-aliasing filter, so everything above
        // 8 kHz aliased straight down into the speech band.
        //
        // The capture rate is negotiated once on the main thread; browsers
        // resample the microphone to a requested AudioContext sample rate, so
        // in the common case this worklet only converts float to int16.
        const workletSource = `
          const TARGET_RATE = 16000;
          const FRAME_SAMPLES = 1024;

          // 63-tap windowed-sinc low-pass. Only used when the context rate is
          // not an integer multiple of the target rate.
          function buildLowPass(cutoff) {
            const taps = 63;
            const h = new Float32Array(taps);
            const mid = (taps - 1) / 2;
            for (let i = 0; i < taps; i++) {
              const n = i - mid;
              const sinc = n === 0 ? 2 * cutoff : Math.sin(2 * Math.PI * cutoff * n) / (Math.PI * n);
              const w = 0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (taps - 1));
              h[i] = sinc * w;
            }
            return h;
          }

          class PcmCaptureProcessor extends AudioWorkletProcessor {
            constructor(options) {
              super();
              const sourceRate = options.processorOptions.sourceRate;
              this.ratio = sourceRate / TARGET_RATE;
              // Filter whenever the signal is being decimated, including an
              // exact integer ratio such as 48 kHz -> 16 kHz. An integer ratio
              // only makes the decimation clean; it does not remove the energy
              // above 8 kHz that folds back down into the speech band.
              this.needsFilter = this.ratio > 1 + 1e-6;
              this.taps = this.needsFilter ? buildLowPass(0.45 / this.ratio) : null;
              this.history = new Float32Array(this.taps ? this.taps.length - 1 : 0);
              this.phase = 0;          // fractional read position, in input samples
              this.frame = new Int16Array(FRAME_SAMPLES);
              this.frameCount = 0;
            }

            process(inputs) {
              const input = inputs[0] && inputs[0][0];
              if (!input || !input.length) return true;

              let source = input;

              if (this.taps) {
                // Anti-alias: filter the native-rate signal before decimating.
                const n = input.length;
                const filtered = new Float32Array(n);
                const h = this.taps;
                const hist = this.history;
                for (let i = 0; i < n; i++) {
                  let acc = 0;
                  for (let k = 0; k < h.length; k++) {
                    const idx = i - k;
                    acc += h[k] * (idx < 0 ? hist[hist.length + idx] : input[idx]);
                  }
                  filtered[i] = acc;
                }
                hist.set(input.subarray(Math.max(0, n - hist.length)));
                source = filtered;
              }

              // Carry the fractional phase across render quanta. The previous
              // implementation reset this per call, which is what threw audio
              // away; a ratio of 3 with 128 input frames yields 42.67 output
              // samples, so the fraction has to survive to the next quantum.
              const n = source.length;
              while (this.phase < n) {
                const base = Math.floor(this.phase);
                const frac = this.phase - base;
                const a = source[base];
                const b = base + 1 < n ? source[base + 1] : a;
                const value = a + (b - a) * frac;

                const clamped = value < -1 ? -1 : value > 1 ? 1 : value;
                this.frame[this.frameCount++] = Math.round(clamped * 0x7fff);

                this.phase += this.ratio;
                if (this.frameCount === FRAME_SAMPLES) {
                  const out = this.frame;
                  this.frame = new Int16Array(FRAME_SAMPLES);
                  this.frameCount = 0;
                  this.port.postMessage(out.buffer, [out.buffer]);
                }
              }

              this.phase -= n;
              return true;
            }
          }
          registerProcessor('commio-pcm-capture', PcmCaptureProcessor);
        `;
        const workletUrl = URL.createObjectURL(
          new Blob([workletSource], { type: 'application/javascript' })
        );
        try {
          await context.audioWorklet.addModule(workletUrl);
        } finally {
          URL.revokeObjectURL(workletUrl);
        }
        const processor = new AudioWorkletNode(context, 'commio-pcm-capture', {
          processorOptions: { sourceRate: context.sampleRate },
        });
        speechProcessorRef.current = processor;
        source.connect(processor);
        // Keep the node active without routing microphone audio to speakers.
        const silentOutput = context.createGain();
        silentOutput.gain.value = 0;
        processor.connect(silentOutput);
        silentOutput.connect(context.destination);
        processor.port.onmessage = (event: MessageEvent<ArrayBuffer>) => {
          if (socket.readyState !== WebSocket.OPEN) return;
          // The worklet already batches into 1024-sample frames (64 ms), so
          // this handler runs about 15x per second instead of 375x. Building
          // the base64 string a chunk at a time also avoids the quadratic
          // re-allocation of appending byte by byte.
          const bytes = new Uint8Array(event.data);
          const CHUNK = 0x8000;
          let binary = '';
          for (let i = 0; i < bytes.length; i += CHUNK) {
            binary += String.fromCharCode.apply(
              null,
              bytes.subarray(i, i + CHUNK) as unknown as number[]
            );
          }
          socket.send(
            JSON.stringify({
              message_type: 'input_audio_chunk',
              audio_base_64: btoa(binary),
              commit: false,
              sample_rate: 16000,
            })
          );
        };
        setIsSpeechListening(true);
        setAiState('transcribing');
        toast.success('Voice input is ready');
      };

      socket.onmessage = (event) => {
        const message = JSON.parse(event.data) as {
          message_type?: string;
          text?: string;
          tentative?: string;
          error?: string;
          buffered_ms?: number;
        };
        if (message.message_type === 'ready') {
          setSpeechError(null);
        } else if (message.message_type === 'partial_transcript') {
          // Audar sends the agreed prefix in `text` and the still-changing tail
          // in `tentative`; ElevenLabs sends the whole hypothesis in `text`.
          const agreed = (message.text || '').trim();
          const tentative = (message.tentative || '').trim();
          if (!agreed && !tentative) return;
          partialSpeechRef.current = tentative || agreed;
          setAnswer(`${committedSpeechRef.current} ${partialSpeechRef.current}`.trim());
          setAiState('transcribing');
        } else if (message.message_type === 'committed_transcript' && message.text) {
          const committedText = message.text.trim().replace(/\s+/g, ' ');
          if (!committedText) return;
          if (committedText === lastCommittedSpeechRef.current) return;

          lastCommittedSpeechRef.current = committedText;
          committedSpeechRef.current = `${committedSpeechRef.current} ${committedText}`.trim();
          partialSpeechRef.current = '';
          setAnswer(committedSpeechRef.current);
          setIsSpeechCatchingUp(false);
          setAiState('transcribing');
          if (activeAsrEngine === 'elevenlabs') {
            transcriptionFlushResolverRef.current?.();
          }
        } else if (message.message_type === 'audio_buffered_ms') {
          setIsSpeechCatchingUp((message.buffered_ms ?? 0) > 0);
        } else if (message.error) {
          // A single failed decode is not fatal: the server keeps streaming.
          // Surfacing it as a hard error made the panel look broken when only
          // one window had failed.
          console.warn('[Live transcription]', message.error);
          setSpeechError('Voice input had a problem processing that audio. Check your microphone and try again.');
          transcriptionFlushResolverRef.current?.();
        } else if (message.message_type === 'transcription_complete') {
          transcriptionFlushResolverRef.current?.();
        }
      };
      socket.onerror = () => {
        // onerror always fires before onclose and carries no detail, so the
        // useful information is where the socket was trying to connect.
        setSpeechError(
          'Voice input could not connect. Check your connection and try again.'
        );
        transcriptionFlushResolverRef.current?.();
        stopLiveTranscription();
      };
      socket.onclose = (event) => {
        if (speechSocketRef.current === socket) {
          if (event.code === 1006 && !speechError) {
            setSpeechError('Voice input disconnected. Check your connection and try again.');
          }
          stopLiveTranscription();
        }
      };
    } catch (error) {
      const message =
        error instanceof DOMException && error.name === 'NotAllowedError'
          ? 'Microphone permission was denied. Allow microphone access and try again.'
          : error instanceof Error && error.message === 'The camera microphone is unavailable.'
            ? error.message
            : 'Voice input could not start. Check microphone permissions and try again.';
      console.warn('[Live transcription] Could not start voice input:', error);
      setSpeechError(message);
      setIsSpeechListening(false);
      speechStartInFlightRef.current = false;
      toast.error(message);
    }
  };

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;

    const store = getTelemetryStore();
    store.start();

    const start = async () => {
      setIsLoadingQuestion(true);
      setLoadError(null);
      try {
        // The live agent is started once by InterviewSessionScreen via
        // /api/start-live-session. Starting it here too spawned a second agent
        // session on a different call id, doubling LLM cost with no participant.
        const result = await startInterviewRequest(interviewContext);
        const question = result.response?.question?.trim();
        if (!question) {
          throw new Error('Groq returned an empty first question');
        }
        setCurrentQuestion({
          text: question,
          category: result.response?.category || 'Opening',
          hint: result.response?.purpose,
          questionNumber: result.response?.questionNumber || 1,
        });
        conversationRef.current = [{ role: 'interviewer', content: question }];
        setConversationTurns(conversationRef.current);
        getTelemetryStore().addTranscriptSegment(question, 'interviewer');
      } catch (err) {
        const message = err instanceof Error ? err.message : 'Failed to start interview';
        setLoadError(message);
        toast.error(message);
      } finally {
        setIsLoadingQuestion(false);
      }
    };

    void start();
  }, [interviewContext]);

  useEffect(() => {
    if (isPaused) return;
    timerRef.current = setInterval(() => {
      setElapsedSeconds((s) => s + 1);
    }, 1000);
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [isPaused]);

  const formatTime = (s: number) => {
    const m = Math.floor(s / 60)
      .toString()
      .padStart(2, '0');
    const sec = (s % 60).toString().padStart(2, '0');
    return `${m}:${sec}`;
  };

  const handlePauseToggle = () => {
    const recorder = mediaRecorderRef.current;
    try {
      if (isPaused) {
        if (recorder?.state === 'paused') recorder.resume();
      } else {
        if (isSpeechListening) {
          void flushAndStopTranscription().then((transcript) => {
            if (transcript) setAnswer(transcript);
          });
        }
        if (recorder?.state === 'recording') recorder.pause();
      }
    } catch (error) {
      console.error('[Live interview] Could not change recording pause state:', error);
      toast.error('The recording could not be paused or resumed. Please try again.');
      return;
    }

    setIsPaused((paused) => !paused);
    toast.info(isPaused ? 'Interview resumed' : 'Interview paused. Your progress is saved.');
  };

  const finishSessionWithVideo = async (finalAnswer = answer) => {
    const store = getTelemetryStore();
    if (finalAnswer.trim()) {
      store.addTranscriptSegment(finalAnswer.trim(), 'candidate');
    }
    store.stop();
    const telemetry = {
      ...store.getMetrics(),
      recordingStartTime: recordingStartTimeRef.current ?? undefined,
    };
    resetTelemetryStore();

    let finalVideoUrl = '';
    if (mediaRecorderRef.current) {
      const recorder = mediaRecorderRef.current;
      if (recorder.state !== 'inactive') {
        await new Promise<void>((resolve) => {
          const previousOnStop = recorder.onstop;
          recorder.addEventListener('stop', () => resolve(), { once: true });
          try {
            if (recorder.state === 'recording') recorder.requestData();
            recorder.stop();
          } catch (error) {
            console.warn('[Live interview] Could not stop the recording cleanly:', error);
            recorder.onstop = previousOnStop;
            resolve();
          }
        });
      }
      if (recordedChunksRef.current.length > 0) {
        try {
          const recordedType = recordedChunksRef.current[0]?.type || recorder.mimeType;
          const blob = new Blob(recordedChunksRef.current, {
            type: recordedType || 'video/webm',
          });
          if (blob.size === 0) {
            throw new Error('The recording contains no video data.');
          }
          finalVideoUrl = URL.createObjectURL(blob);
        } catch (e) {
          console.warn('Failed to create recorded video Blob URL:', e);
        }
      }
    }
    onEnd(finalVideoUrl, telemetry);
  };

  const submitAnswer = async (candidateAnswer: string) => {
    if (!currentQuestion || isSubmitting) return;

    setIsSubmitting(true);

    // Drain the server's audio buffer before submitting. The last second of an
    // answer usually has not been decoded yet, so submitting straight away
    // quietly dropped the closing words of every response. Anything the
    // candidate typed by hand is kept as a fallback.
    let answer = candidateAnswer;
    if (isSpeechListening) {
      const flushed = await flushAndStopTranscription();
      if (flushed.trim()) {
        answer = flushed.trim();
        setAnswer(answer);
      }
    }
    setAiState('processing');

    const submittedConversation = [
      ...conversationRef.current,
      { role: 'candidate' as const, content: answer },
    ];

    try {
      const result = await answerInterviewRequest(interviewContext, {
        currentQuestion: currentQuestion.text,
        answer,
        questionNumber: currentQuestion.questionNumber,
        conversation: submittedConversation,
      });

      if (result.response?.type === 'complete' || !result.response?.question) {
        conversationRef.current = submittedConversation;
        setConversationTurns(submittedConversation);
        toast.success('Interview complete. Preparing your recording and transcript…');
        setTimeout(() => finishSessionWithVideo(answer), 800);
        return;
      }

      const nextQuestion = result.response.question.trim();
      setCurrentQuestion({
        text: nextQuestion,
        category: result.response.category || 'Follow-up',
        hint: result.response.purpose,
        questionNumber: result.response.questionNumber || currentQuestion.questionNumber + 1,
      });
      conversationRef.current = [
        ...submittedConversation,
        { role: 'interviewer', content: nextQuestion },
      ];
      setConversationTurns(conversationRef.current);
      getTelemetryStore().addTranscriptSegment(answer, 'candidate');
      getTelemetryStore().addTranscriptSegment(nextQuestion, 'interviewer');
      setAnswer('');
      committedSpeechRef.current = '';
      partialSpeechRef.current = '';
      lastCommittedSpeechRef.current = '';
      setShowHint(false);
      setAiState('listening');
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Groq could not process that answer';
      toast.error(message);
      setAiState('listening');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleNextQuestion = () => {
    if (isPaused) {
      toast.info('Resume the interview before submitting your answer');
      return;
    }
    if (isSpeechFlushing) {
      toast.info('Wait for your transcript to finish before submitting');
      return;
    }
    const trimmed = answer.trim();
    if (!trimmed) {
      toast.error('Add an answer before submitting');
      return;
    }
    if (isSpeechListening) {
      toast.info('Stop and review your transcript before submitting');
      return;
    }
    void submitAnswer(trimmed);
  };

  const handleSkipQuestion = () => {
    if (isPaused) {
      toast.info('Resume the interview before skipping this question');
      return;
    }
    if (isSpeechFlushing) {
      toast.info('Wait for your transcript to finish before skipping');
      return;
    }
    if (isSpeechListening) {
      stopLiveTranscription();
    }
    toast.info('Skipping this question…');
    void submitAnswer('(Candidate skipped this question.)');
  };

  const handleEndSessionConfirmed = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    toast.success('Interview ended. Preparing your recording and transcript…');
    setTimeout(() => {
      void (async () => {
        const finalAnswer = isSpeechListening
          ? await flushAndStopTranscription()
          : answer;
        await finishSessionWithVideo(finalAnswer);
      })();
    }, 1000);
  };

  const progressQuestionCount = Math.max(1, practice.questionCount);
  const questionNumber = Math.min(
    Math.max(1, currentQuestion?.questionNumber ?? 1),
    progressQuestionCount,
  );
  const completedQuestions = questionNumber - 1;
  const remainingQuestions = Math.max(0, practice.questionCount - questionNumber);
  const questionCategory = displayQuestionCategory(currentQuestion?.category);
  const interviewerStatus =
    aiState === 'processing' || aiState === 'preparing_followup'
      ? 'Preparing the next question'
      : isSpeechFlushing
        ? 'Finalizing your transcript'
        : isSpeechListening
          ? 'Listening to your answer'
          : 'Ready when you are';
  const microphoneIndicator =
    isSpeechFlushing
      ? 'Finalizing transcript'
      : isSpeechListening
        ? 'Listening'
        : isPaused || microphoneStatus === 'paused'
          ? 'Microphone paused'
          : microphoneStatus === 'ready'
            ? 'Microphone ready'
            : microphoneStatus === 'muted'
              ? 'Microphone muted'
              : 'Microphone access needed';
  const lastConversationTurn = conversationTurns[conversationTurns.length - 1];
  const historyTurns =
    lastConversationTurn?.role === 'interviewer'
      ? conversationTurns.slice(0, -1)
      : conversationTurns;

  return (
    <div className="mx-auto w-full max-w-[1600px] space-y-3 animate-fade-in">
      <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 border-b border-border/80 pb-3 pt-2">
        <div className="min-w-[260px] flex-1">
          <div className="mb-1.5 flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 text-[10px] font-semibold text-teal-700">
              <span className={`h-1.5 w-1.5 rounded-full ${isPaused ? 'bg-amber-500' : 'animate-pulse bg-teal-600'}`} />
              {isPaused ? 'Interview Paused' : 'Live AI Interview'}
            </span>
            <span
              className="inline-flex items-center gap-1.5 rounded-full border border-teal-700/10 bg-teal-700/5 px-2 py-0.5 text-[9px] font-medium text-teal-800"
              title="Interviewer connection status"
            >
              <span className={`h-1.5 w-1.5 rounded-full ${
                agentConnectionStatus === 'connected'
                  ? 'bg-positive'
                  : agentConnectionStatus === 'issue'
                    ? 'bg-amber-500'
                    : 'animate-pulse bg-muted-foreground'
              }`} />
              {agentConnectionStatus === 'connected'
                ? 'Connected'
                : agentConnectionStatus === 'issue'
                  ? 'Connection issue'
                  : 'Connecting'}
            </span>
          </div>
          <h1 className="text-xl font-bold leading-tight tracking-tight text-foreground sm:text-2xl">
            {practice.targetRole} Interview
          </h1>
          <p className="mt-0.5 text-[10px] leading-4 capitalize text-muted-foreground sm:text-[11px]">
            {practice.difficulty} · {practice.interviewType.replace('-', ' ')} Interview ·{' '}
            {practice.company || 'Personal Practice'}
          </p>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-1.5 sm:gap-2">
          <div className="mr-1 flex shrink-0 items-center gap-2 rounded-lg px-1.5 py-1">
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-border bg-card text-muted-foreground">
              <Timer size={15} />
            </span>
            <span className="grid gap-0.5">
              <span className="font-mono-data text-sm font-bold leading-4 text-foreground">
                {formatTime(elapsedSeconds)}
              </span>
              <span className="whitespace-nowrap text-[9px] leading-3 text-muted-foreground">
                Elapsed · In progress
              </span>
            </span>
          </div>
          <button
            type="button"
            onClick={handlePauseToggle}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-semibold text-foreground transition-colors hover:bg-muted sm:text-xs"
          >
            {isPaused ? <Play size={13} className="text-positive" /> : <Pause size={13} />}
            {isPaused ? 'Resume interview' : 'Pause interview'}
          </button>
          {onToggleFocusMode && (
            <button
              type="button"
              onClick={onToggleFocusMode}
              aria-pressed={isFocusMode}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-semibold text-foreground transition-colors hover:bg-muted sm:text-xs"
            >
              {isFocusMode ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
              {isFocusMode ? 'Exit focus' : 'Focus mode'}
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              if (!currentQuestion?.hint) {
                toast.info('No help is available for this question yet.');
                return;
              }
              setShowHint((visible) => !visible);
            }}
            aria-pressed={showHint}
            className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-semibold text-foreground transition-colors hover:bg-muted sm:text-xs"
          >
            <CircleHelp size={13} />
            Get Help
          </button>
          <button
            type="button"
            onClick={() => setShowEndConfirm(true)}
            disabled={isSpeechFlushing}
            className="inline-flex items-center gap-1.5 rounded-lg bg-negative px-3 py-2 text-[11px] font-semibold text-white transition-colors hover:bg-negative/90 disabled:cursor-not-allowed disabled:opacity-50 sm:text-xs"
          >
            <Square size={12} />
            End interview
          </button>
        </div>
      </header>

      {/* Keeps the candidate joined to the call the backend agent is in, and
          plays the agent's voice. Renders no visible UI. */}
      <LiveAgentCall
        credentials={agentCredentials}
        mediaStream={agentMediaStream}
        onCustomEvent={handleAgentEvent}
        onStatusChange={handleAgentStatusChange}
      />

      <div className="live-interview-layout-container">
        <div
          className={`grid items-start gap-6 pt-6 live-interview-layout ${
            isFocusMode ? 'is-focus-mode' : ''
          }`}
        >
          <LiveCameraFeed
            className="w-full"
            isSessionPaused={isPaused}
            onStreamReady={handleStreamReady}
            onStreamError={handleStreamError}
            onVideoMetrics={handleVideoMetrics}
            onMicrophoneStatusChange={handleMicrophoneStatusChange}
          />

          <div className="flex min-w-0 flex-col gap-4">
          <section
            className="space-y-3 border-b border-border/80 pb-4 sm:space-y-3"
            aria-label="Current interview question"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-teal-700/10 text-teal-700">
                  <Bot size={16} />
                </span>
                <div className="grid gap-0.5">
                  <p className="text-sm font-bold leading-4 text-foreground">AI Interviewer</p>
                  <p className="text-[9px] font-semibold uppercase leading-3 tracking-wider text-muted-foreground">
                    {interviewerStatus}
                  </p>
                  </div>
                </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="rounded-full border border-border bg-card px-2.5 py-1 text-[9px] font-medium text-foreground">
                  Question {questionNumber} of {progressQuestionCount}
                </span>
                <span className="rounded-full border border-border bg-card px-2.5 py-1 text-[9px] font-medium text-foreground">
                  {questionCategory} Question
                </span>
              </div>
            </div>

            <div className="space-y-1.5">
              <div
                className="flex items-center"
                role="progressbar"
                aria-label="Interview progress"
                aria-valuemin={0}
                aria-valuemax={progressQuestionCount}
                aria-valuenow={questionNumber}
                aria-valuetext={`Question ${questionNumber} of ${progressQuestionCount}`}
              >
                {Array.from({ length: progressQuestionCount }, (_, index) => (
                  <span key={index} className="flex min-w-0 flex-1 items-center last:flex-none">
                    <span
                      className={`relative z-10 h-2.5 w-2.5 shrink-0 rounded-full ${
                        index < completedQuestions
                          ? 'bg-teal-700'
                          : index === completedQuestions
                            ? 'bg-teal-700 ring-4 ring-teal-700/10'
                            : 'bg-slate-300'
                      }`}
                    />
                    {index < progressQuestionCount - 1 && (
                      <span className="h-px flex-1 bg-border" />
                    )}
                  </span>
                ))}
              </div>
              <p className="text-[9px] text-muted-foreground">
                Step {questionNumber} of {progressQuestionCount} · {completedQuestions} completed ·{' '}
                {remainingQuestions} remaining
              </p>
            </div>

            {isLoadingQuestion ? (
              <div className="flex items-center gap-2 py-2 text-sm text-muted-foreground" role="status">
                <Loader2 size={16} className="animate-spin" />
                Generating your first question…
              </div>
            ) : loadError ? (
              <p className="text-sm leading-relaxed text-negative" role="alert">{loadError}</p>
            ) : (
              <h2
                id="live-current-question"
                className="font-serif text-[19px] font-medium leading-[1.45] text-foreground sm:text-[20px]"
              >
                {currentQuestion?.text}
              </h2>
            )}

            {!isLoadingQuestion && !loadError && (
              <p className="flex items-center gap-1.5 text-[9px] text-muted-foreground">
                <Sparkles size={11} className="text-teal-700" />
                AI-generated {questionCategory.toLowerCase()} question ·{' '}
                {practice.cv?.text || practice.cv?.name
                  ? 'Tailored to your resume'
                  : 'Tailored to your interview'}
              </p>
            )}

            {showHint && currentQuestion?.hint && (
              <div className="rounded-lg border border-amber-500/20 bg-amber-500/10 p-3 text-sm">
                <p className="text-muted-foreground">{currentQuestion.hint}</p>
              </div>
            )}
          </section>

          <section
            className="space-y-2 pt-0.5"
            aria-labelledby="live-answer-heading"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 id="live-answer-heading" className="text-sm font-bold text-foreground">
                  Your Response
                </h2>
                <p className="mt-0.5 text-[10px] text-muted-foreground">
                  Speak your answer, then review the transcript before submitting.
                </p>
              </div>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[9px] font-medium ${
                  microphoneStatus === 'ready' && !isPaused
                    ? 'border-teal-700/15 bg-teal-700/5 text-teal-800'
                    : 'border-amber-500/20 bg-amber-500/10 text-amber-700'
                }`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${
                  microphoneStatus === 'ready' && !isPaused ? 'bg-teal-600' : 'bg-amber-500'
                }`} />
                {microphoneIndicator}
              </span>
            </div>

            {speechError && (
              <p className="text-xs leading-relaxed text-negative" role="alert">{speechError}</p>
            )}

            <div className="flex rounded-lg bg-muted/60 p-1">
              <span className="inline-flex flex-1 items-center gap-2 rounded-md bg-card px-3 py-2 text-[10px] font-semibold text-foreground shadow-sm">
                <Mic size={13} className="text-teal-700" />
                Speak Answer (Recommended)
              </span>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 py-1">
              <div>
                <p className="text-[9px] text-muted-foreground">Voice input language:</p>
                <p className="text-[11px] font-medium text-foreground">
                  English / Arabic (auto-detect)
                </p>
              </div>
              <button
                type="button"
                onClick={toggleSpeechRecognition}
                disabled={
                  isSpeechFlushing ||
                  (!isSpeechListening &&
                    (!speechSupported || microphoneStatus !== 'ready' || isPaused || isSubmitting)) ||
                  isSubmitting
                }
                aria-pressed={isSpeechListening}
                className={`inline-flex items-center justify-center gap-2 rounded-lg border px-3 py-2 text-[10px] font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 sm:text-[11px] ${
                  isSpeechListening
                    ? 'border-negative/20 bg-negative/5 text-negative hover:bg-negative/10'
                    : 'border-teal-700/15 bg-card text-teal-800 hover:bg-teal-700/5'
                }`}
              >
                {isSpeechFlushing
                  ? 'Finalizing transcript…'
                  : isSpeechListening
                    ? 'Stop & Review Answer'
                    : 'Start Speaking & Answer'}
                {!isSpeechFlushing &&
                  (isSpeechListening ? <MicOff size={14} /> : <Mic size={14} />)}
              </button>
            </div>

            <div
              className="border-t border-border/80 pt-3"
              role="region"
              aria-label="Live transcript"
              aria-live="polite"
            >
              <div className="flex items-center justify-between gap-2">
                <p className="text-[9px] font-medium uppercase tracking-wide text-muted-foreground">
                  Live transcript
                  <span className="mx-1.5 text-border">·</span>
                  {isSpeechFlushing
                    ? 'Finalizing'
                    : isSpeechListening
                      ? isSpeechCatchingUp
                        ? 'Transcribing'
                        : 'Listening'
                      : 'Ready to transcribe'}
                </p>
              </div>
              <p className="mt-1 min-h-8 whitespace-pre-wrap text-[11px] leading-relaxed text-muted-foreground">
                {answer || 'Your spoken words will appear here in real time as you speak…'}
              </p>
              <div className="mt-2 flex h-5 items-center justify-center gap-[3px]" aria-hidden="true">
                {Array.from({ length: 28 }, (_, index) => {
                  const height = 3 + ((index * 7) % 13);
                  return (
                    <span
                      key={index}
                      className={`w-[2px] rounded-full ${
                        isSpeechListening ? 'animate-pulse bg-teal-700/45' : 'bg-teal-700/15'
                      }`}
                      style={{ height }}
                    />
                  );
                })}
              </div>
            </div>

            <p className="text-[9px] text-muted-foreground">
              {microphoneStatus === 'ready'
                ? 'Stop recording to review your transcript before submitting.'
                : microphoneStatus === 'muted'
                  ? 'Microphone muted. Turn it on in camera & mic settings to speak.'
                  : microphoneStatus === 'paused'
                    ? 'Microphone paused with the interview.'
                    : speechSupported
                      ? 'Having issues? Allow browser microphone access and try again.'
                      : 'Voice transcription is unavailable in this browser.'}
            </p>

            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                onClick={handleNextQuestion}
                disabled={
                  isLoadingQuestion ||
                  isPaused ||
                  isSpeechFlushing ||
                  isSubmitting ||
                  !answer.trim() ||
                  isSpeechListening
                }
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-teal-700 px-3 py-2 text-[11px] font-semibold text-white transition-colors hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isSubmitting ? (
                  <>
                    <Loader2 size={13} className="animate-spin" /> Submitting…
                  </>
                ) : (
                  <>
                    <CheckCircle2 size={13} /> Submit answer
                  </>
                )}
              </button>
              <button
                type="button"
                onClick={handleSkipQuestion}
                disabled={isPaused || isSpeechFlushing || isLoadingQuestion || isSubmitting}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-border bg-card px-3 py-2 text-[11px] font-semibold text-muted-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
              >
                <SkipForward size={13} /> Skip
              </button>
            </div>

            {isSubmitting && (
              <span className="flex items-center gap-1.5 text-xs text-muted-foreground" role="status">
                <Loader2 size={13} className="animate-spin" />
                Evaluating answer…
              </span>
            )}
          </section>
        </div>
      </div>
      </div>

      {historyTurns.length > 0 && (
        <section className="card border-border shadow-xs" aria-label="Previous interview exchanges">
          <button
            type="button"
            onClick={() => setIsHistoryExpanded((expanded) => !expanded)}
            aria-expanded={isHistoryExpanded}
            aria-controls="live-interview-history"
            className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
          >
            <span className="text-sm font-semibold text-foreground">
              Previous exchanges
              <span className="ml-2 text-xs font-normal text-muted-foreground">
                {Math.ceil(historyTurns.length / 2)}
              </span>
            </span>
            {isHistoryExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
          {isHistoryExpanded && (
            <div id="live-interview-history" className="space-y-3 border-t border-border p-4">
              {historyTurns.map((turn, index) => {
                const isInterviewer = turn.role === 'interviewer';
                const wasSkipped = turn.content === '(Candidate skipped this question.)';
                return (
                  <div
                    key={`${turn.role}-${index}`}
                    className={`flex ${isInterviewer ? 'justify-start' : 'justify-end'}`}
                  >
                    <article
                      className={`w-fit max-w-[88%] rounded-xl border px-4 py-3 ${
                        isInterviewer
                          ? 'border-border bg-muted/50'
                          : 'border-primary/20 bg-primary/10'
                      }`}
                    >
                      <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                        {isInterviewer ? 'Interviewer' : 'You'}
                      </p>
                      <p className="whitespace-pre-wrap text-sm leading-relaxed text-foreground">
                        {wasSkipped ? 'Skipped this question.' : turn.content}
                      </p>
                    </article>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Confirm End Modal */}
      {showEndConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-foreground/20 backdrop-blur-sm animate-fade-in">
          <div className="bg-card rounded-2xl border border-border shadow-modal p-6 w-full max-w-sm">
            <div className="w-12 h-12 rounded-full bg-amber-500/10 flex items-center justify-center mx-auto mb-4 text-amber-500">
              <AlertCircle size={24} />
            </div>
            <h3 className="text-base font-semibold text-foreground text-center mb-1">
              Complete AI Interview?
            </h3>
            <p className="text-xs text-muted-foreground text-center mb-6">
              End the live interview and review the transcript and recording captured in this
              session.
            </p>
            <div className="flex gap-3">
              <button
                onClick={() => setShowEndConfirm(false)}
                className="btn-secondary flex-1 text-xs py-2.5"
              >
                Continue Interview
              </button>
              <button
                onClick={() => {
                  setShowEndConfirm(false);
                  handleEndSessionConfirmed();
                }}
                className="btn-primary flex-1 text-xs py-2.5 bg-negative hover:bg-negative/90 text-white border-none"
              >
                End & View Report
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
