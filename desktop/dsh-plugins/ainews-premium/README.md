# ainews-premium DSH plugin

Native tools for the premium video director workspace.

## Build

```powershell
cd desktop/dsh-plugins/ainews-premium
pnpm install   # requires @deepseek-ai/dsh-tools from your DSH install or npm
pnpm run build
```

## Install profile

From repo root:

```powershell
.\desktop\scripts\setup-premium-dsh-profile.ps1
```

Then set `PREMIUM_DSH_PROFILE=ainews-premium` before starting AINews.

## Phase 1 vs 2

- **Phase 1** tools only touch files under the director `cwd` (`reply_to_user`, `update_plan`, …).
- **Phase 2** `premium_*` tools call `POST /api/premium-videos/{job_id}/dsh-invoke` using `drafts/bridge.json`.
