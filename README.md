# Demo Playground

Source and recovery guidance for the Observe demo environment. The repository
contains two independent projects:

| Project | Contents | Status |
| --- | --- | --- |
| [mainframe-simulator](mainframe-simulator/README.md) | Banking wire-transfer services, simulated mainframe, network simulator, traffic generator, CMDB reference data and deployment scripts | Source and examples committed; deployment scripts contain account-specific settings and need review before reuse |
| [security-sim](security-sim/README.md) | Offline fixtures and a dedicated ECS scenario coordinator for banking and otel-demo | ECS service deployed but paused; findings routing and application-to-finding joins remain unverified, not a real Falcon integration |

Start in the project directory when using its relative-path commands:

```bash
cd mainframe-simulator
docker compose config
```

From the repository root, generate offline security events with:

```bash
python3 security-sim/generate.py --start 2026-12-29T00:00:00Z
python3 -m unittest discover -s security-sim -p 'test_*.py'
```

See [RECOVERY.md](RECOVERY.md) for the reconstruction checklist and what is
not yet recoverable from Git. No credentials, Observe tokens or Terraform state
belong in the repository.