# Oracle Cloud Always-Free ARM Instance Auto-Catcher 🚀

Automated 24/7 background provisioner running via **GitHub Actions** to claim an Always Free **Ampere A1 Flex** (2 OCPUs, 12 GB RAM, 200 GB SSD) compute instance in Oracle Cloud Infrastructure (OCI).

## How it works
1. Runs on GitHub's cloud runners on a 6-hour cron. Each run polls continuously for up to
   ~5h40m (`MAX_RUNTIME_MINUTES`, default 340), so back-to-back runs give near-continuous
   coverage, while a `concurrency` guard keeps only one run active at a time.
2. Connects to your OCI Tenancy using your API key.
3. Auto-discovers your availability domain, public subnet, and latest Ubuntu ARM image.
4. Retries every `DELAY_SECONDS` (default 60s) to stay rate-limit friendly.
5. On "Out of host capacity" it keeps retrying until the run's time budget is up, then exits
   cleanly and the next scheduled run picks up.
6. When capacity frees up and the instance is launched:
   - Posts a **GitHub Issue** with the server's Public IP and login instructions.
   - GitHub dispatches an **email notification** to you immediately.

> ⚠️ **Make this repository public.** Private repos only get ~2,000 free Actions minutes/month
> (~1 h/day), and GitHub also silently drops most high-frequency scheduled triggers — which is
> why a frequent cron on a private repo ends up running only once or twice a day. Public repos
> get **unlimited free Actions minutes**, which is what makes the near-continuous polling above
> actually run. No credentials live in the code (all come from GitHub Secrets), so it is safe to
> make public.

### Optional tuning (repo *Variables*, Settings > Secrets and variables > Actions)
- `SUBNET_ID` — *(Optional)* OCID of a specific public subnet to launch the instance into (e.g. `ocid1.subnet.oc1.ap-hyderabad-1...`). If unset, the script auto-discovers the first available public subnet in your tenancy. Must be a public subnet in the same region/compartment that allows public IP assignment.
- `MAX_RUNTIME_MINUTES` — how long each run polls (default `340`; keep under the 350-min job timeout).
- `DELAY_SECONDS` — seconds between attempts (default `60`).

## Required GitHub Secrets
Under **Settings > Secrets and variables > Actions**:
- `OCI_USER_OCID`: User OCID from OCI Console
- `OCI_TENANCY_OCID`: Tenancy OCID from OCI Console
- `OCI_FINGERPRINT`: Fingerprint of your OCI API key
- `OCI_PRIVATE_KEY`: Content of the downloaded `.pem` API private key
- `SSH_PUBLIC_KEY`: Your laptop's SSH public key (`~/.ssh/oracle_arm.pub`)
