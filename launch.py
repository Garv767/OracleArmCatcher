"""
Oracle Cloud Infrastructure (OCI) Free Ampere A1 Auto-Provisioner
Designed for GitHub Actions - polls continuously for up to MAX_RUNTIME_MINUTES per run
(default ~5h40m), so back-to-back scheduled runs give near-continuous coverage.
"""

import os
import sys
import time
import requests
import oci
from oci.core import ComputeClient, VirtualNetworkClient
from oci.identity import IdentityClient
from oci.core.models import (
    LaunchInstanceDetails,
    LaunchInstanceShapeConfigDetails,
    CreateVnicDetails,
    InstanceSourceViaImageDetails,
)

# Configuration from Environment Variables (supports GitHub vars and secrets)
USER_OCID = os.environ.get("OCI_USER_OCID", "").strip()
TENANCY_OCID = os.environ.get("OCI_TENANCY_OCID", "").strip()
FINGERPRINT = os.environ.get("OCI_FINGERPRINT", "").strip()
PRIVATE_KEY = os.environ.get("OCI_PRIVATE_KEY", "").strip()
REGION = os.environ.get("OCI_REGION", "ap-hyderabad-1").strip()
SSH_PUBLIC_KEY = os.environ.get("SSH_PUBLIC_KEY", "").strip()
SUBNET_ID = os.environ.get("SUBNET_ID", "").strip()

# Format PEM private key if newlines got escaped
if "\\n" in PRIVATE_KEY and "\n" not in PRIVATE_KEY:
    PRIVATE_KEY = PRIVATE_KEY.replace("\\n", "\n")

# Target Machine Specs (Always Free Ampere A1)
SHAPE = "VM.Standard.A1.Flex"
OCPUS = 2.0
MEMORY_IN_GBS = 12.0
BOOT_VOLUME_SIZE_IN_GBS = 200
INSTANCE_NAME = "oracle-free-server"

# GitHub Context (for notifications and auto-disable)
GITHUB_REPOSITORY = os.environ.get("GITHUB_REPOSITORY")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN")
GITHUB_API_URL = os.environ.get("GITHUB_API_URL", "https://api.github.com")


def validate_config():
    missing = []
    if not USER_OCID: missing.append("OCI_USER_OCID")
    if not TENANCY_OCID: missing.append("OCI_TENANCY_OCID")
    if not FINGERPRINT: missing.append("OCI_FINGERPRINT")
    if not PRIVATE_KEY: missing.append("OCI_PRIVATE_KEY")
    if not SSH_PUBLIC_KEY: missing.append("SSH_PUBLIC_KEY")
    if missing:
        print(f"❌ Missing required environment variables/secrets: {', '.join(missing)}")
        sys.exit(1)


def get_oci_client():
    config = {
        "user": USER_OCID,
        "fingerprint": FINGERPRINT,
        "tenancy": TENANCY_OCID,
        "region": REGION,
        "key_content": PRIVATE_KEY,
    }
    oci.config.validate_config(config)
    compute_client = ComputeClient(config)
    network_client = VirtualNetworkClient(config)
    identity_client = IdentityClient(config)
    return compute_client, network_client, identity_client


def get_availability_domain(identity_client, compartment_id):
    ads = identity_client.list_availability_domains(compartment_id).data
    if not ads:
        raise RuntimeError("No availability domains found in region.")
    selected_ad = ads[0].name
    print(f"📍 Target Availability Domain: {selected_ad}")
    return selected_ad


def get_default_public_subnet(network_client, compartment_id):
    if SUBNET_ID:
        subnet = network_client.get_subnet(SUBNET_ID).data

        print("🌐 Using Configured Subnet:")
        print(f"   Subnet Name: {subnet.display_name}")
        print(f"   Subnet OCID: {subnet.id}")

        return subnet.id

    print("🔍 SUBNET_ID not provided. Auto-detecting subnet...")

    subnets = network_client.list_subnets(compartment_id).data

    if not subnets:
        raise RuntimeError("No subnets found.")

    # Prefer a subnet that allows public IP assignment
    for subnet in subnets:
        if not subnet.prohibit_public_ip_on_vnic:
            print("🌐 Using Auto-Detected Public Subnet:")
            print(f"   Subnet Name: {subnet.display_name}")
            print(f"   Subnet OCID: {subnet.id}")
            return subnet.id

    # Fall back to the first available subnet
    subnet = subnets[0]

    print("🌐 No public subnet found. Using first available subnet:")
    print(f"   Subnet Name: {subnet.display_name}")
    print(f"   Subnet OCID: {subnet.id}")

    return subnet.id


def get_ubuntu_arm_image(compute_client, compartment_id):
    images = compute_client.list_images(
        compartment_id,
        shape=SHAPE,
        operating_system="Canonical Ubuntu",
        sort_by="TIMECREATED",
        sort_order="DESC"
    ).data
    
    if not images:
        images = compute_client.list_images(
            compartment_id,
            shape=SHAPE,
            sort_by="TIMECREATED",
            sort_order="DESC"
        ).data

    arm_images = [img for img in images if "aarch64" in img.display_name.lower() or "arm" in img.display_name.lower()]
    selected = arm_images[0] if arm_images else images[0]
    print(f"🐧 Using Image: {selected.display_name} ({selected.id})")
    return selected.id


def set_github_output(name, value):
    """Expose a result to later workflow steps via $GITHUB_OUTPUT (no-op locally)."""
    out_path = os.environ.get("GITHUB_OUTPUT")
    if not out_path:
        return
    try:
        with open(out_path, "a", encoding="utf-8") as fh:
            fh.write(f"{name}={value}\n")
    except Exception as e:
        print(f"Could not write GITHUB_OUTPUT: {e}")


def notify_github_success(public_ip, instance_id):
    if not (GITHUB_REPOSITORY and GITHUB_TOKEN):
        return

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    
    issue_url = f"{GITHUB_API_URL}/repos/{GITHUB_REPOSITORY}/issues"
    body = (
        f"## 🎉 Your Always Free Oracle Cloud Server is Live!\n\n"
        f"- **Public IP Address:** `{public_ip}`\n"
        f"- **Instance ID:** `{instance_id}`\n"
        f"- **Shape:** `{SHAPE}` (2 OCPUs, 12 GB RAM, 200 GB Storage)\n"
        f"- **Default User:** `ubuntu`\n\n"
        f"### How to Connect:\n"
        f"Run this in PowerShell / Terminal on your laptop:\n"
        f"```bash\n"
        f"ssh -i ~/.ssh/oracle_arm ubuntu@{public_ip}\n"
        f"```\n\n"
        f"*Note: You can now disable this GitHub Actions workflow under the Actions tab.*"
    )
    try:
        res = requests.post(issue_url, headers=headers, json={"title": "🎉 Oracle Cloud Server Provisioned Successfully!", "body": body})
        if res.status_code == 201:
            print("📬 Notification issue created on GitHub (email dispatched to your email)!")
    except Exception as e:
        print(f"Failed to post GitHub notification issue: {e}")


def run_batch(max_runtime_seconds=340 * 60, delay_seconds=60):
    validate_config()
    compute_client, network_client, identity_client = get_oci_client()
    compartment_id = TENANCY_OCID

    ad = get_availability_domain(identity_client, compartment_id)
    subnet_id = get_default_public_subnet(network_client, compartment_id)
    image_id = get_ubuntu_arm_image(compute_client, compartment_id)

    launch_details = LaunchInstanceDetails(
        compartment_id=compartment_id,
        availability_domain=ad,
        display_name=INSTANCE_NAME,
        shape=SHAPE,
        shape_config=LaunchInstanceShapeConfigDetails(
            ocpus=OCPUS,
            memory_in_gbs=MEMORY_IN_GBS,
        ),
        create_vnic_details=CreateVnicDetails(
            subnet_id=subnet_id,
            assign_public_ip=True,
        ),
        source_details=InstanceSourceViaImageDetails(
            image_id=image_id,
            boot_volume_size_in_gbs=BOOT_VOLUME_SIZE_IN_GBS,
        ),
        metadata={
            "ssh_authorized_keys": SSH_PUBLIC_KEY,
        },
    )

    start_time = time.monotonic()
    deadline = start_time + max_runtime_seconds
    minutes = max_runtime_seconds / 60
    print(f"🚀 Polling for {SHAPE} for up to {minutes:.0f} min (every {delay_seconds}s)...")

    attempt = 0
    while True:
        attempt += 1
        timestamp = time.strftime("%X")
        print(f"[{timestamp}] Attempt #{attempt}: Requesting {SHAPE}...", end=" ", flush=True)
        try:
            response = compute_client.launch_instance(launch_details)
            instance = response.data
            print(f"\n✅ SUCCESS! Instance created! State: {instance.lifecycle_state}, OCID: {instance.id}")

            time.sleep(15)
            public_ip = "Pending (check OCI Console)"
            try:
                vnics = compute_client.list_vnic_attachments(compartment_id, instance_id=instance.id).data
                if vnics:
                    vnic = network_client.get_vnic(vnics[0].vnic_id).data
                    if vnic.public_ip:
                        public_ip = vnic.public_ip
            except Exception as e:
                print(f"Could not immediately read public IP: {e}")

            print(f"🎉 Instance Public IP: {public_ip}")
            notify_github_success(public_ip, instance.id)
            set_github_output("provisioned", "true")
            return True

        except oci.exceptions.ServiceError as e:
            if "Out of host capacity" in e.message or e.status == 500 or "InternalError" in e.code:
                print(f"⏳ Host full. Retrying in {delay_seconds}s...")
            elif "LimitExceeded" in e.code or "TooManyRequests" in e.code:
                print(f"⚠️ Rate limit. Backing off {delay_seconds * 2}s...")
                time.sleep(delay_seconds)
            else:
                print(f"\n❌ OCI Service Error ({e.status} / {e.code}): {e.message}")
        except Exception as e:
            print(f"\n❌ Unexpected error: {e}")

        # Stop if the next attempt (plus its delay) would run past our budget.
        if time.monotonic() + delay_seconds >= deadline:
            break
        time.sleep(delay_seconds)

    elapsed_min = (time.monotonic() - start_time) / 60
    print(f"\nCompleted {attempt} attempts in {elapsed_min:.0f} min. Exiting cleanly until next run.")
    set_github_output("provisioned", "false")
    return False


if __name__ == "__main__":
    try:
        max_minutes = float(os.environ.get("MAX_RUNTIME_MINUTES", "340"))
    except ValueError:
        max_minutes = 340.0
    try:
        delay = int(os.environ.get("DELAY_SECONDS", "60"))
    except ValueError:
        delay = 60
    run_batch(max_runtime_seconds=int(max_minutes * 60), delay_seconds=delay)
