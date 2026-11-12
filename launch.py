"""
Oracle Cloud Infrastructure (OCI) Free Ampere A1 Auto-Provisioner
Designed for GitHub Actions - 24/7 background retry until capacity opens up.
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

# Configuration from Environment Variables
USER_OCID = os.environ.get("OCI_USER_OCID", "").strip()
TENANCY_OCID = os.environ.get("OCI_TENANCY_OCID", "").strip()
FINGERPRINT = os.environ.get("OCI_FINGERPRINT", "").strip()
PRIVATE_KEY = os.environ.get("OCI_PRIVATE_KEY", "").strip()
REGION = os.environ.get("OCI_REGION", "ap-hyderabad-1").strip()
SSH_PUBLIC_KEY = os.environ.get("SSH_PUBLIC_KEY", "").strip()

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
        print(f"❌ Missing required environment secrets: {', '.join(missing)}")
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
    # In 1-AD regions like Hyderabad, there is only one AD.
    selected_ad = ads[0].name
    print(f"📍 Target Availability Domain: {selected_ad}")
    return selected_ad


def get_default_public_subnet(network_client, compartment_id):
    subnets = network_client.list_subnets(compartment_id).data
    if not subnets:
        raise RuntimeError("No subnets found. Please ensure you have a Virtual Cloud Network (VCN) with a public subnet.")
    
    # Prefer public subnet
    for s in subnets:
        if not s.prohibit_public_ip_on_vnic:
            print(f"🌐 Using Public Subnet: {s.display_name} ({s.id})")
            return s.id
    
    print(f"🌐 Using Subnet: {subnets[0].display_name} ({subnets[0].id})")
    return subnets[0].id


def get_ubuntu_arm_image(compute_client, compartment_id):
    images = compute_client.list_images(
        compartment_id,
        shape=SHAPE,
        operating_system="Canonical Ubuntu",
        sort_by="TIMECREATED",
        sort_order="DESC"
    ).data
    
    if not images:
        # Fallback to any Ubuntu aarch64 image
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


def notify_github_success(public_ip, instance_id):
    if not (GITHUB_REPOSITORY and GITHUB_TOKEN):
        return

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    
    # 1. Create an issue to trigger email notification to the user
    issue_url = f"{GITHUB_API_URL}/repos/{GITHUB_REPOSITORY}/issues"
    body = (
        f"## 🎉 Your Always Free Oracle Cloud Server is Live!\n\n"
        f"- **Public IP Address:** `{public_ip}`\n"
        f"- **Instance ID:** `{instance_id}`\n"
        f"- **Shape:** `{SHAPE}` (2 OCPUs, 12 GB RAM, 200 GB Storage)\n"
        f"- **Default User:** `ubuntu`\n\n"
        f"### How to Connect:\n"
        f"Run this in PowerShell / Terminal:\n"
        f"```bash\n"
        f"ssh -i ~/.ssh/oracle_arm ubuntu@{public_ip}\n"
        f"```\n\n"
        f"*Note: Remember to disable this GitHub Actions workflow now so it stops scheduled runs.*"
    )
    try:
        res = requests.post(issue_url, headers=headers, json={"title": "🎉 Oracle Cloud Server Provisioned Successfully!", "body": body})
        if res.status_code == 201:
            print("📬 Notification issue created on GitHub (email dispatched to you)!")
    except Exception as e:
        print(f"Failed to post GitHub notification issue: {e}")


def try_launch_instance():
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

    print(f"🚀 Attempting to provision {SHAPE} ({OCPUS} OCPU, {MEMORY_IN_GBS} GB RAM)...")
    try:
        response = compute_client.launch_instance(launch_details)
        instance = response.data
        print(f"✅ Success! Instance created! State: {instance.lifecycle_state}, OCID: {instance.id}")
        
        # Wait a moment to fetch the public IP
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
        return True

    except oci.exceptions.ServiceError as e:
        if "Out of host capacity" in e.message or e.status == 500 or "InternalError" in e.code:
            print(f"⏳ Host out of capacity in {REGION} ({ad}). Will retry on schedule.")
            return False
        elif "LimitExceeded" in e.code or "TooManyRequests" in e.code:
            print(f"⚠️ Limit or rate reached: {e.message}")
            return False
        else:
            print(f"❌ OCI Service Error ({e.status} / {e.code}): {e.message}")
            return False
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return False


if __name__ == "__main__":
    # Attempt up to 3 times spaced 30 seconds apart in this workflow run
    for attempt in range(1, 4):
        print(f"\n--- Provision Attempt {attempt}/3 ---")
        success = try_launch_instance()
        if success:
            sys.exit(0)
        if attempt < 3:
            time.sleep(30)
    sys.exit(0)
