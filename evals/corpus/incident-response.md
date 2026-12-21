# Incident Response Runbook

*Sample document for the Nexus evaluation corpus. Fictional company: Acme Robotics.*

## Severity levels

- SEV1: customer-facing outage or data exposure. Must be acknowledged by the on-call engineer within 15 minutes.
- SEV2: degraded service for some customers. Acknowledge within 1 hour.
- SEV3: internal impact only. Handle during business hours.

## Communication

The incident commander posts updates in the incidents channel every 30 minutes during a SEV1.

## Postmortems

A blameless postmortem is due within five business days of resolving any SEV1 or SEV2 incident.
