# Commio React Frontend

React + TypeScript + Vite frontend with the Commio interview services bundled in this project. The original `Commio` folder is not needed to run this copy and remains unchanged.

## Run locally

Prerequisites: Node.js, npm, Python 3.12 or 3.13, `uv`, and FFmpeg on `PATH`.

1. Install the frontend and API gateway packages:

   ```powershell
   npm install
   ```

2. Create a local environment file and add any provider credentials needed for live-interview features:

   ```powershell
   Copy-Item .env.example .env
   ```

3. Create and synchronize the Python environment for both backend services:

    ```powershell
    npm run setup:backend
    uv pip install --python .\backend\.venv\Scripts\python.exe -r .\backend-tips\requirements.txt
    ```

4. Start the frontend, API gateway, interview backend, and TIPS backend together:

   ```powershell
   npm run dev:all
   ```

Open the Vite URL printed in the terminal (normally `http://127.0.0.1:5173`). Use `Ctrl+C` to stop the services. The gateway is available on port `3000`, the interview API on `8000`, and TIPS on `8002`.

The recorded-interview flow needs all services running. If a service is unavailable or a document cannot be read, the page reports the error instead of substituting placeholder CV or job-description text.

If the frontend and API gateway are already running but role-play reports that its backend is unavailable, start just the interview backend in another PowerShell window:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Wait for the server to start, then retry. The `/api/role-play` endpoint runs on this interview backend; the TIPS service on port `8002` does not serve role-play requests.

## Start a personal live interview

From the personal dashboard, open **Interview**, choose **Live Interview**, enter the target role, upload your CV and the job description, then choose **Start live interview**. The live room connects the camera and microphone, joins the Stream call, and generates questions and feedback through the interview backend. Allow camera and microphone access when prompted.

Live sessions require `STREAM_API_KEY`, `STREAM_API_SECRET`, and `GROQ_API_KEY` in `.env`. If these are missing, the room reports the backend setup error instead of silently returning to the dashboard.

## Use the organization account

Choose the organization account on **Sign in** or register an organization at `/register-org`. The organization workspace is available from `/org/dashboard` and includes job pipelines, candidate stages and reports, applications with AI CV scoring, interview sessions, process calibration, hiring analytics, and organization settings. Create or open a job to configure its application form; once published, candidates can apply at `/join/<job-id>`. Start an interview from the Interviews page to open the live interview room with the selected candidate and job context.

The organization hiring data currently uses the seeded in-browser demo store, matching the organization implementation in `Commio`; changes are not persisted to a server and reset when the app is reloaded. Live interviews still require the configured Stream, Groq, and interview backend services described above.

## Configuration

`.env.example` contains local service URLs and placeholders for Stream, Groq, and ElevenLabs credentials. Personal live interviews need `STREAM_API_KEY`, `STREAM_API_SECRET`, and `GROQ_API_KEY` in `.env`; Stream connects the live voice interviewer, and Groq generates interview questions and feedback. TIPS defaults to CPU mode for machines without CUDA; set `TIPS_DEVICE=cuda` if CUDA is available. Add any other credentials required by the backend features you use. Do not commit `.env`.

## Deployment

Set `VITE_COMMIO_API_BASE` at build time to the public origin of the deployed API gateway (for example, `https://commio.example.com`). The gateway must allow browser requests from the deployed frontend origin. When this value is empty, the app uses same-origin `/api` paths; Vite proxies those paths only during development.

## Other scripts

```powershell
npm run build
npm run lint
npm run dev:cpu
```
