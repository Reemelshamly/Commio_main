'use client';

import { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import {
  Square,
  Pause,
  Play,
  Lightbulb,
  SkipForward,
  CheckCircle2,
  AlertCircle,
  Bot,
  Eye,
  Gauge,
  Radio,
  Loader2,
  Sparkles,
  Camera,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import { toast } from 'sonner';
import { ASR_ENGINE_LABELS, toBackendAsrEngine } from '../types';
import type { AIState, PracticeSession } from '../types';
import LiveCameraFeed from '@/components/LiveCameraFeed';
import LiveAgentCall from '@/components/LiveAgentCall';
import { answerInterviewRequest, startInterviewRequest } from '@/lib/ai/interview-client';
import type { ConversationTurn } from '@/lib/ai/interview-engine-types';
import { getTelemetryStore, resetTelemetryStore } from '@/lib/video-analysis';
import type { VideoFrameMetrics } from '@/lib/video-analysis';
import type { LiveBodyLanguageMetrics } from '../types';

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
}

interface LiveQuestion {
  text: string;
  category: string;
  hint?: string;
  questionNumber: number;
}

export default function LiveInterviewPanel({
  practice,
  onEnd,
  streamCredentials,
}: LiveInterviewPanelProps) {
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [isPaused, setIsPaused] = useState(false);
  const [showEndConfirm, setShowEndConfirm] = useState(false);
  const [aiState, setAiState] = useState<AIState>('listening');
  const [showHint, setShowHint] = useState(false);
  const [answer, setAnswer] = useState('');
  const [currentQuestion, setCurrentQuestion] = useState<LiveQuestion | null>(null);
  const [conversationTurns, setConversationTurns] = useState<ConversationTurn[]>([]);
  const [isCameraCollapsed, setIsCameraCollapsed] = useState(false);
  const [isHistoryExpanded, setIsHistoryExpanded] = useState(false);
  const [isLoadingQuestion, setIsLoadingQuestion] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isSpeechListening, setIsSpeechListening] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const [speechError, setSpeechError] = useState<string | null>(null);
  const [cameraStreamReady, setCameraStreamReady] = useState(false);
  /**
   * True while the server reports audio still waiting to be decoded. The panel
   * previously showed nothing at all during this window, so a normal decode
   * latency looked like the transcription had hung.
   */
  const [isSpeechCatchingUp, setIsSpeechCatchingUp] = useState(false);

  // Measured straight off the camera. `null` until the first analysed frame so
  // the UI can say "analysing" instead of showing a fake reading.
  const [videoTelemetry, setVideoTelemetry] = useState<LiveBodyLanguageMetrics | null>(null);

  // Frame analysis runs on the camera's own cadence, so raw values change many
  // times per second. Rendering them straight into the tree re-renders the whole
  // panel (including the answer textarea) at that rate; publishing a throttled
  // copy keeps the live view readable without slowing the analysis down.
  const lastPublishRef = useRef(0);

  const lastNudgeRef = useRef<number>(0);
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
  /** Resolved when the server reports `transcription_complete` after a flush. */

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
  const speechEngineLabel = ASR_ENGINE_LABELS[asrEngine] ?? 'Speech engine';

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
      setCameraStreamReady(true);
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

  // Video Frame Telemetry Handler & Real-time AI Nudge Engine
  const handleVideoMetrics = useCallback((metrics: VideoFrameMetrics) => {
    getTelemetryStore().addSample(metrics);

    const now = Date.now();
    // Publish at ~4 Hz; nudges stay on the faster cadence.
    if (now - lastPublishRef.current < 250) return;
    lastPublishRef.current = now;

    setVideoTelemetry({
      eyeContactScore: metrics.eyeContactScore,
      postureScore: metrics.postureScore,
      confidenceScore: metrics.confidenceScore,
      engagementScore: metrics.engagementScore,
      faceVisible: metrics.faceVisible,
      faceConfidence: metrics.faceConfidence,
      luma: metrics.luma,
    });

    if (now - lastNudgeRef.current > 14000) {
      if (!metrics.faceVisible) {
        toast.warning('AI Observation: Centre your face in the camera frame to enable scoring');
        lastNudgeRef.current = now;
      } else if (metrics.postureScore < 55) {
        toast.warning('AI Observation: Sit upright and move into the centre of the frame');
        lastNudgeRef.current = now;
      } else if (metrics.eyeContactScore < 55) {
        toast.warning('AI Observation: Eye contact is off camera — look at the lens');
        lastNudgeRef.current = now;
      }
    }
  }, []);

  // Prepare and auto-start live transcription for the selected engine.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const supported = Boolean(navigator.mediaDevices && typeof WebSocket !== 'undefined');
    setSpeechSupported(supported);

    if (supported && cameraStreamReady) {
      void startLiveTranscription();
    }

    return () => {
      stopLiveTranscription();
    };
  }, [cameraStreamReady]);

  /** Tear down the microphone and socket without waiting for a final decode. */
  const stopLiveTranscription = () => {
    const socket = speechSocketRef.current;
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
    setAiState('listening');
  };

  /** Stop the microphone and return the transcript committed so far. */
  const flushAndStopTranscription = async (): Promise<string> => {
    const socket = speechSocketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      stopLiveTranscription();
      return committedSpeechRef.current;
    }

    // Stop capturing first so no new audio arrives after the flush request.
    speechProcessorRef.current?.disconnect();
    speechProcessorRef.current = null;
    speechSourceRef.current?.disconnect();
    speechSourceRef.current = null;
    void speechContextRef.current?.close();
    speechContextRef.current = null;
    speechStreamRef.current?.getTracks().forEach((track) => track.stop());
    speechStreamRef.current = null;
    setIsSpeechListening(false);

    try {
      // The local backend decodes each buffered window as audio arrives.
    } catch {
      // Socket already gone; fall through and collect what we have.
    }

    stopLiveTranscription();
    return committedSpeechRef.current;
  };

  const toggleSpeechRecognition = () => {
    if (!speechSupported) {
      toast.error(
        'Live transcription is not supported in this browser. Use a browser with microphone and MediaRecorder support.'
      );
      return;
    }

    if (isSpeechListening) {
      stopLiveTranscription();
      toast.info(`${speechEngineLabel} live transcription stopped`);
    } else {
      void startLiveTranscription();
    }
  };

  const startLiveTranscription = async () => {
    if (
      speechStartInFlightRef.current ||
      speechSocketRef.current ||
      speechStreamRef.current ||
      !cameraStreamRef.current?.getAudioTracks().length
    ) {
      return;
    }
    speechStartInFlightRef.current = true;
    try {
      const cameraAudioTrack = cameraStreamRef.current?.getAudioTracks()[0];
      if (!cameraAudioTrack) {
        throw new Error('The camera microphone is unavailable.');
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
          throw new Error(
            tokenResult.error || 'Could not authorize ElevenLabs live transcription.'
          );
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
              sample_rate: 16000,
            })
          );
        };
        setIsSpeechListening(true);
        setAiState('transcribing');
        toast.success(`${speechEngineLabel} live transcription active`);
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
        } else if (message.message_type === 'audio_buffered_ms') {
          setIsSpeechCatchingUp((message.buffered_ms ?? 0) > 0);
        } else if (message.message_type === 'error' && message.error) {
          // A single failed decode is not fatal: the server keeps streaming.
          // Surfacing it as a hard error made the panel look broken when only
          // one window had failed.
          console.warn('[Live transcription]', message.error);
          setSpeechError(message.error);
        } else if (message.message_type === 'transcription_complete') {
          // Kept for compatibility with older transcription servers.
        }
      };
      socket.onerror = () => {
        // onerror always fires before onclose and carries no detail, so the
        // useful information is where the socket was trying to connect.
        setSpeechError(
          asrEngine === 'elevenlabs'
            ? 'Could not reach ElevenLabs live transcription. Check the API key and try again.'
            : `Could not reach the ${speechEngineLabel} service on the backend. Make sure it is running, or type your answer below.`
        );
        stopLiveTranscription();
      };
      socket.onclose = (event) => {
        if (speechSocketRef.current === socket) {
          if (event.code === 1006 && !speechError) {
            setSpeechError(`${speechEngineLabel} live transcription closed unexpectedly.`);
          }
          stopLiveTranscription();
        }
      };
    } catch (error) {
      const message =
        error instanceof DOMException && error.name === 'NotAllowedError'
          ? 'Microphone permission was denied. Allow microphone access and try again.'
          : error instanceof Error
            ? error.message
            : 'Could not start live transcription.';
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
    lastPublishRef.current = 0;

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
            recorder.requestData();
            recorder.stop();
          } catch (_) {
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
    setAiState('processing');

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
    const trimmed = answer.trim();
    if (!trimmed) {
      toast.error('Type or speak your answer before continuing');
      return;
    }
    void submitAnswer(trimmed);
  };

  const handleSkipQuestion = () => {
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

  const aiStateBadgeConfig: Record<AIState, { label: string; cls: string }> = {
    listening: {
      label: 'Waiting for your answer…',
      cls: 'bg-positive/10 text-positive border-positive/20',
    },
    transcribing: {
      label: 'Transcribing speech…',
      cls: 'bg-accent/10 text-accent border-accent/20',
    },
    processing: {
      label: 'preparing next question…',
      cls: 'bg-amber-500/10 text-amber-500 border-amber-500/20',
    },
    preparing_followup: {
      label: 'Preparing follow-up question…',
      cls: 'bg-primary/10 text-primary border-primary/20',
    },
  };

  const eyeContactScore = videoTelemetry?.eyeContactScore ?? 0;
  const eyeContactLabel = videoTelemetry
    ? eyeContactScore >= 70
      ? 'Good'
      : eyeContactScore >= 55
        ? 'Moderate'
        : 'Off camera'
    : 'Analysing';

  const postureScore = videoTelemetry?.postureScore ?? 0;
  const postureLabel = videoTelemetry
    ? postureScore >= 70
      ? 'Upright'
      : postureScore >= 55
        ? 'Leaning'
        : 'Slouching'
    : 'Analysing';

  const faceDetected = videoTelemetry?.faceVisible ?? false;
  const questionNumber = currentQuestion?.questionNumber ?? 1;
  const progressPercent =
    practice.questionCount > 0
      ? Math.min(100, (questionNumber / practice.questionCount) * 100)
      : 0;
  const lastConversationTurn = conversationTurns[conversationTurns.length - 1];
  const historyTurns =
    lastConversationTurn?.role === 'interviewer'
      ? conversationTurns.slice(0, -1)
      : conversationTurns;

  return (
    <div className="space-y-4 animate-fade-in max-w-[1440px] mx-auto">
      <header className="card px-5 py-3 flex flex-wrap items-center justify-between gap-3 border-border shadow-xs">
        <div className="flex flex-wrap items-center gap-3 sm:gap-4">
          <div className="flex items-center gap-2">
            <span className="w-2.5 h-2.5 rounded-full bg-negative animate-ping" />
            <span className="font-mono-data text-sm font-bold text-foreground">
              {formatTime(elapsedSeconds)}
            </span>
            <span className="text-xs text-muted-foreground">Elapsed</span>
          </div>
          <span className="badge-info text-xs capitalize">
            {practice.interviewType.replace('-', ' ')} interview
          </span>
          <span className="max-w-[280px] truncate rounded-full border border-border px-2.5 py-1 text-xs font-medium text-muted-foreground">
            {practice.targetRole}
            {practice.company ? ` · ${practice.company}` : ''}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setIsPaused((p) => !p)}
            className="btn-ghost gap-1.5 text-xs py-1.5 px-3"
          >
            {isPaused ? <Play size={14} className="text-positive" /> : <Pause size={14} />}
            {isPaused ? 'Resume' : 'Pause'}
          </button>

          <button
            type="button"
            onClick={() => setShowEndConfirm(true)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-negative/10 border border-negative/20 text-negative text-xs font-semibold hover:bg-negative/20 transition-colors"
          >
            <Square size={13} />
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
      />

      <section className="card space-y-4 border-border p-5 shadow-xs" aria-label="Current interview question">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-primary">
            <Bot size={16} />
            Current question
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-muted-foreground">
              Question {questionNumber} of {practice.questionCount}
            </span>
            {currentQuestion && <span className="badge-info text-[10px]">{currentQuestion.category}</span>}
            <button
              type="button"
              onClick={() => setShowHint((hint) => !hint)}
              disabled={!currentQuestion?.hint}
              className="btn-ghost gap-1 px-2 py-1 text-xs disabled:opacity-50"
            >
              <Lightbulb size={13} className="text-amber-500" />
              {showHint ? 'Hide hint' : 'Hint'}
            </button>
          </div>
        </div>

        <div
          className="h-1.5 overflow-hidden rounded-full bg-muted"
          role="progressbar"
          aria-label="Interview progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(progressPercent)}
        >
          <div
            className="h-full rounded-full bg-primary transition-all duration-300"
            style={{ width: `${progressPercent}%` }}
          />
        </div>

        {isLoadingQuestion ? (
          <div className="flex items-center gap-2 py-2 text-sm text-muted-foreground" role="status">
            <Loader2 size={16} className="animate-spin" />
            Generating your first question…
          </div>
        ) : loadError ? (
          <p className="text-sm leading-relaxed text-negative" role="alert">{loadError}</p>
        ) : (
          <h1 id="live-current-question" className="text-xl font-semibold leading-snug text-foreground sm:text-2xl">
            {currentQuestion?.text}
          </h1>
        )}

        {showHint && currentQuestion?.hint && (
          <div className="rounded-lg border border-amber-500/20 bg-amber-500/10 p-3 text-sm">
            <p className="text-muted-foreground">{currentQuestion.hint}</p>
          </div>
        )}
      </section>

      <div className="grid items-stretch gap-4 lg:grid-cols-2 lg:gap-5">
        <section
          className="live-speech-card card space-y-4 border-border p-5 shadow-xs"
          aria-labelledby="live-answer-heading"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 id="live-answer-heading" className="text-base font-semibold text-foreground">
                Your answer
              </h2>
              <p className="mt-1 text-xs text-muted-foreground">
                Speak naturally or type your response.
              </p>
            </div>
            <span
              className={`rounded-full border px-2.5 py-1 text-[11px] font-medium ${aiStateBadgeConfig[aiState].cls}`}
            >
              {aiStateBadgeConfig[aiState].label}
            </span>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-muted/40 p-2.5">
            <div className="flex items-center gap-2 text-xs">
              <span
                className={`h-2 w-2 rounded-full ${isSpeechListening ? 'animate-ping bg-positive' : 'bg-muted-foreground'}`}
              />
              <span className="font-medium text-foreground">
                {isSpeechListening
                  ? isSpeechCatchingUp
                    ? `${speechEngineLabel} catching up…`
                    : `${speechEngineLabel} listening…`
                  : `${speechEngineLabel} off`}
              </span>
            </div>
            <button
              type="button"
              onClick={toggleSpeechRecognition}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition-all ${
                isSpeechListening
                  ? 'bg-negative text-white shadow-xs'
                  : 'bg-primary text-white shadow-xs hover:bg-primary/90'
              }`}
            >
              <Sparkles size={12} />
              {isSpeechListening ? `Stop ${speechEngineLabel}` : `Start ${speechEngineLabel}`}
            </button>
          </div>
          {speechError && (
            <p className="text-xs leading-relaxed text-negative" role="alert">{speechError}</p>
          )}
          {!speechSupported && (
            <p className="text-xs leading-relaxed text-muted-foreground">
              Live transcription needs microphone permission and a reachable {speechEngineLabel} service.
              You can still type your answer.
            </p>
          )}

          <textarea
            aria-label="Your interview answer"
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
            disabled={isLoadingQuestion || isSubmitting || !currentQuestion}
            placeholder={
              isSpeechListening
                ? 'Speak into your mic — your words will appear here…'
                : 'Type your answer here…'
            }
            className="input-field min-h-[180px] resize-y text-sm leading-relaxed font-sans"
          />

          <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleSkipQuestion}
                disabled={isLoadingQuestion || isSubmitting}
                className="btn-ghost py-2 text-xs text-muted-foreground hover:text-foreground"
              >
                <SkipForward size={13} /> Skip question
              </button>
              {isSubmitting && (
                <span className="flex items-center gap-1.5 text-xs text-muted-foreground" role="status">
                  <Loader2 size={13} className="animate-spin" />
                  Evaluating answer…
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={handleNextQuestion}
              disabled={isLoadingQuestion || isSubmitting || !answer.trim()}
              className="btn-primary w-full py-2.5 text-sm font-semibold shadow-xs disabled:opacity-50 sm:w-auto"
            >
              {isSubmitting ? (
                <>
                  <Loader2 size={14} className="animate-spin" /> Evaluating…
                </>
              ) : (
                <>
                  <CheckCircle2 size={14} /> Submit answer
                </>
              )}
            </button>
          </div>
        </section>

        <section
          className={`card flex w-full flex-col overflow-hidden border-border shadow-xs ${
            isCameraCollapsed ? 'md:self-start' : 'md:self-stretch'
          }`}
          aria-label="Camera preview"
        >
          <div className="flex items-center justify-between gap-2 p-3">
            <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
              <Camera size={14} />
              Camera
            </div>
            <button
              type="button"
              onClick={() => setIsCameraCollapsed((collapsed) => !collapsed)}
              aria-expanded={!isCameraCollapsed}
              aria-controls="live-camera-preview"
              className="btn-ghost gap-1 px-2 py-1 text-[11px]"
            >
              {isCameraCollapsed ? 'Show' : 'Hide'}
              {isCameraCollapsed ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
            </button>
          </div>

          <div
            id="live-camera-preview"
            className={isCameraCollapsed ? 'hidden' : 'flex min-h-0 flex-1 flex-col'}
          >
            <div className="relative min-h-[220px] flex-1 overflow-hidden bg-slate-950">
              <LiveCameraFeed
                className="absolute inset-0 h-full w-full rounded-none border-0 shadow-none"
                overlayLabel="LIVE"
                showTimer={false}
                onStreamReady={handleStreamReady}
                onVideoMetrics={handleVideoMetrics}
              />
            </div>
            <div className="grid grid-cols-3 gap-1 border-t border-border px-2 py-2 text-[10px] text-muted-foreground">
              <span className="flex min-w-0 items-center gap-1 truncate" title={`Eye contact: ${eyeContactLabel}`}>
                <Eye size={11} className={faceDetected && eyeContactScore >= 55 ? 'text-positive' : 'text-muted-foreground'} />
                {eyeContactLabel}
              </span>
              <span className="flex min-w-0 items-center gap-1 truncate" title={`Posture: ${postureLabel}`}>
                <Gauge size={11} className={faceDetected && postureScore >= 70 ? 'text-positive' : 'text-muted-foreground'} />
                {postureLabel}
              </span>
              <span
                className="flex min-w-0 items-center gap-1 truncate"
                title={isSpeechCatchingUp ? 'Transcription is catching up' : speechEngineLabel}
              >
                <Radio size={11} className={isSpeechListening ? 'animate-pulse text-positive' : 'text-muted-foreground'} />
                {isSpeechListening ? (isSpeechCatchingUp ? 'Catching up' : 'Listening') : 'Mic off'}
              </span>
            </div>
          </div>
        </section>
      </div>

      {historyTurns.length > 0 && (
        <section className="card border-border shadow-xs" aria-label="Previous interview exchanges">
          <button
            type="button"
            onClick={() => setIsHistoryExpanded((expanded) => !expanded)}
            aria-expanded={isHistoryExpanded}
            aria-controls="live-interview-history"
            className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left"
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
            <div id="live-interview-history" className="space-y-4 border-t border-border p-5">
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
