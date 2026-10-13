# pgvector zip for embedded PostgreSQL 16 (Windows x64)

Place a zip at:

`pgvector-v0.8.0-pg16-windows-amd64.zip`

Unofficial builds that match EDB portable PG 16 are commonly from:

- https://github.com/andreiramani/pgvector_pgsql_windows/releases (pick PostgreSQL 16)
- https://github.com/portalcorp/pgvector_compiled/releases (Windows zip)

After download, ensure the archive contains:

- `lib/vector.dll` (or root `vector.dll` — `stage-pgvector.ps1` searches recursively)
- `share/extension/vector.control`
- `share/extension/vector--*.sql`

Then run:

```powershell
.\desktop\scripts\stage-pgvector.ps1
.\desktop\scripts\smoke-pgvector.ps1
```
