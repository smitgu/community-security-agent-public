# Orrery's web app

Orrery uses React, TypeScript and Vite for its screens and three.js for the globe.
The web app needs Node.js 22.12+ (22, 24, or 26 and later). `python start.py` at the repository root installs and runs it
for you: `npm install`, then `npm run dev` on http://localhost:5173, which passes `/api` to Orrery's server on
http://127.0.0.1:8787 (`ORRERY_API` names another).

- `npm test` renders the screens in jsdom against a scripted server (`test/server.ts`).
- `npm run lint`: oxlint, with the rules in `.oxlintrc.json`.
- `npm run build`: the type check, then the build in `dist/`.
