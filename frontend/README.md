# ORBITGUARD Step 25. React operator dashboard

Frontend-only local development demo for `DEMO-001`, built for the Step 22 and Step 23 backend endpoints.

## Required

- Node.js 20.19+ or 22.12+ (newer supported releases are fine)
- FastAPI running at http://127.0.0.1:8000 with both `ORBITGUARD_OPERATOR_A_KEY` and `ORBITGUARD_OPERATOR_B_KEY` configured
- From the `ORBITGUARD` root, the folder should be `frontend` alongside `backend`

## Windows PowerShell

1. Open a terminal for the FastAPI server in `backend`. Keep it running.
2. Open another terminal:

```powershell
cd "D:\angaan ML\btech-project\ORBITGUARD\frontend"
node --version
npm --version
npm install
npm run dev
```

3. Open http://127.0.0.1:5173 in your browser.
4. Select Operator A. Paste the local development API key for Operator A. Press Connect.
5. Select Operator B. Paste the key for Operator B. Press Connect.
6. Each view polls the shared event every 3 seconds. Analysis and intents are fetched only when the event version changes.

## Notes

- The dashboard uses `/api` with the Vite development proxy to FastAPI. No CORS edits required for this workflow.
- Credentials are entered in the local browser session. They are not bundled in source code or written to browser storage. This remains a local-only demo, not production credential storage.
- Both operators observe the same synthetic analysis, but the backend enforces individual ownership. No intent creation/editing buttons appear in this first read-only dashboard step.
- Orbital visual in the dashboard is a decorative representation, not a true position visualization.
- The source simulation is geometric screening without collision probability and may have TCAs at the evaluation-window boundary.
