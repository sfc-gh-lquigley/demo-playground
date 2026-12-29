# Demo reconstruction inventory

This file describes what a fresh clone can and cannot reconstruct. It is not
a claim that the live AWS or Observe accounts are managed completely by Git.
Keep account credentials, ingest tokens, Terraform state and private data out
of this repository.

## Restore order

1. Read [README.md](README.md), [AWS_DEPLOYMENT.md](mainframe-simulator/AWS_DEPLOYMENT.md), and
   [DEPLOYMENT.md](mainframe-simulator/DEPLOYMENT.md). Set up an AWS profile, Docker, Terraform and
   a new Observe tenant/datastream before provisioning. Never paste tokens into
   task-definition JSON checked into Git.
2. Review [infrastructure/terraform](mainframe-simulator/infrastructure/terraform) and
   [deploy](mainframe-simulator/deploy) against the target account. Several scripts refer to
   account-specific subnets, roles, Cloud Map namespace IDs and security groups.
   Replace those identifiers in a reviewed configuration; do not run the
   scripts unchanged in an empty account.
3. Restore the wire-transfer services, traffic generator and OTel collector.
   Confirm application logs and spans reach the new tenant before importing
   additional data. Set host identity consistently with
   [deploy/set_host_attributes.sh](mainframe-simulator/deploy/set_host_attributes.sh).
4. Restore the network simulator from
   [network-sim](mainframe-simulator/network-sim) and [deploy/deploy_network_sim.sh](mainframe-simulator/deploy/deploy_network_sim.sh).
   Its topology file defines the simulated hosts and links. Do not treat the
   fake east-region host labels as proof that ECS tasks run in us-east-1.
5. Import the ServiceNow-style reference data from
   [observe/cmdb](mainframe-simulator/observe/cmdb) and recreate the transformations/datasets in
   the new tenant. The repository currently contains only a minimal
   [Observe Terraform file](mainframe-simulator/observe/terraform/main.tf), not a complete
   Observe export. Recheck all dataset IDs and correlation tags after import.
6. Restore otel-demo separately from its actual deployment repository; this
   demo-playground repository does not contain the EKS cluster manifests, ingress
   configuration or Observe agent configuration for that application.
7. Restore the standalone ECS simulator from [security-sim](security-sim),
   supplying new-account subnet and security-group IDs. It deploys paused and
   dry-run by default. Follow its README to set up a synthetic-event source and
   verify evidence links. The client-IP ingress configuration is recorded in
   [security-sim/INGRESS.md](security-sim/INGRESS.md). There is no Falcon sensor
   or automatic Observe dataset provisioning in this repo.
   The controlled banking path currently requires deploying the reviewed auth
   and orchestrator images with `SECURITY_DEMO_ENABLED=true` using
   [security-sim/deploy_banking_evidence.py](security-sim/deploy_banking_evidence.py).
   Create a shared signing key in Secrets Manager and inject its ARN into
   both banking task definitions and the security coordinator. Do not include
   the key in the repo or in plaintext task-definition environment variables.
   Replace plaintext legacy banking task-definition tokens with ECS secrets
   when rotating them; the rollout helper does not change that existing setup.
   In the current demo account the findings route has been verified against
   `Security/Crowdstrike Falcon` and the simulator is paused. The two example
   findings and their matching application/ingress logs are linked in
   [security-sim/README.md](security-sim/README.md). Recreate and verify the
   route before enabling scenarios in a restored tenant; it is not codified here.

## Before relying on GitHub as a backup

- Compare `git status` to the remote. Banking source, network simulation and
  CMDB sample files are committed, but ignored local state and account-side
  resources are **not** in a GitHub checkout. Never add
  `mainframe-simulator/observe/terraform/terraform.tfstate*`, `.env`,
  credentials, tokens or exports of production data.
- Make the environment-specific identifiers in deployment scripts parameters
  instead of copying values from the current account.
- Export or codify Observe datasets, resource links, and the investigation
  skill (subject to your tenant's supported deployment mechanism).
- Keep a separate backup of Terraform state and secrets in an approved secret
  manager. A source repository alone cannot restore either one.
- Run a clean-account rehearsal and record the exact versions, deploy order,
  validation checks and recovery time before calling this a DR procedure.