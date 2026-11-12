# Oracle Cloud Always-Free ARM Instance Auto-Catcher 🚀

Automated 24/7 background provisioner running via **GitHub Actions** to claim an Always Free **Ampere A1 Flex** (2 OCPUs, 12 GB RAM, 200 GB SSD) compute instance in Oracle Cloud Infrastructure (OCI).

## How it works
1. Runs automatically on a scheduled cron (`*/15 * * * *`) on GitHub's cloud runners.
2. Connects to your OCI Tenancy using your API key.
3. Auto-discovers your availability domain, public subnet, and latest Ubuntu ARM image.
4. Attempts provisioning without triggering rate limits.
5. If "Out of host capacity" occurs, it exits cleanly and waits for the next run.
6. When capacity frees up and the instance is launched:
   - Posts a **GitHub Issue** with the server's Public IP and login instructions.
   - GitHub dispatches an **email notification** to you immediately.

## Required GitHub Secrets
Under **Settings > Secrets and variables > Actions**:
- `OCI_USER_OCID`: User OCID from OCI Console
- `OCI_TENANCY_OCID`: Tenancy OCID from OCI Console
- `OCI_FINGERPRINT`: Fingerprint of your OCI API key
- `OCI_PRIVATE_KEY`: Content of the downloaded `.pem` API private key
- `SSH_PUBLIC_KEY`: Your laptop's SSH public key (`~/.ssh/oracle_arm.pub`)
