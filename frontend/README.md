# Probelab: website (Next.js)

Probelab is the product name shown in the UI. The backend package is still `agent_tester`.

See `../docs/chunk-11-frontend.md` for the pages and API calls, and `../docs/frontend-3d.md` for the
redesign: design tokens, the 3D robots, the Live Agent Arena, motion and performance.

```powershell
copy env.local.example .env.local   # then fill in NEXT_PUBLIC_FIREBASE_API_KEY
npm install                          # also installs three, @react-three/fiber, drei, motion, lucide-react
npm run dev                          # http://localhost:3000
npm run typecheck                    # TypeScript check
npm run build                        # production build
```
The backend must be running too (`cd ../backend; uv run agent-tester`).
