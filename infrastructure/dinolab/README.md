# DinoLab NAS Integration

This directory contains the Dinosaur NAS integration
for DinoLab Hub running on PiHome.

## Architecture

- Dinosaur NAS: 192.168.100.50
- PiHome: 192.168.100.33
- Restricted SSH user: dinosaur-control
- Prometheus telemetry over HTTPS
- Dedicated telemetry Basic Auth credentials

## Installed files

    /usr/local/bin/dinosaur-control
    /usr/local/sbin/dinosaur-power-guard
    /etc/sudoers.d/dinosaur-control

## External secrets

The following files and credentials must be provisioned
separately and must never be committed to Git:

- /etc/dinosaur-control/jellyfin-api-key
- DinoLab SSH private key on PiHome
- NAS SSH host keys and trusted host key information
- Prometheus authentication credentials

The Jellyfin API key file must be owned by root
with permissions 0600 or 0400.

The Kubernetes Secret dinolab-hub-auth must exist
in the monitoring namespace.

## Installation and recovery

Restore the NAS Kubernetes infrastructure first,
including Downloader, Jellyfin, Prometheus and TLS.

Provision the required external credentials.

Install the restricted SSH account and management scripts:

    make bootstrap-dinolab DINOLAB_PUBLIC_KEY=/secure/path/dinolab.pub

Only the public SSH key is required on the NAS.

If the restricted authorized_keys file already exists,
the bootstrap preserves it and validates its restrictions.

Deploy the telemetry endpoint:

    make deploy-dinolab-telemetry

Validate the complete integration:

    make validate-dinolab
    make status-dinolab
    make test-dinolab

Verify NAS connectivity and Wake-on-LAN from PiHome.

If NAS SSH host keys changed during recovery, verify the
new fingerprint before updating the PiHome known_hosts Secret.

## Restricted SSH commands

- status
- check
- poweroff
- reboot

All other commands are rejected.

SSH access is restricted to the PiHome IP address.
The account password is locked and authorized_keys
is owned by root.

## Power Guard

Shutdown and restart are blocked when:

- Downloads are queued or running.
- Completed downloads are waiting for import or scanning.
- Jellyfin has active playback, including paused sessions.
- A required health check fails.

The guard checks service state immediately before requesting
shutdown or reboot.

The guard is not a transactional workload lock. A workload
could start between the final check and shutdown.

## Testing

The automated tests do not shut down or restart the NAS.

Functional testing of remote SSH, Wake-on-LAN, restart,
shutdown and active workload protection must be performed
separately from PiHome.

A complete disaster recovery exercise is still pending.
