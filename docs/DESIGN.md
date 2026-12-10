# Recoverwatch design

Workers submit pages independently against stable page positions. Canonical ordering assigns each page a content digest. A worker receipt seals the contiguous page range and requires any subsequent repeat to refer to identical content. The intake audit checks persisted payloads and receipt lineage.

A trial is frozen with its scope definitions and worker receipt identities. Internal simulations and observations use that freeze. Scope selection operates on the original depot of each inference recovery episode. Overlaying cohorts in a common run is supported by their separate definitions and purposes.

The latency module assembles elapsed-time bins and exact fractions. The public workbench shows a durable bulletin record after publication. Permit records bind the chosen bulletin to the requested cohort and deployment purpose. Close actions record work completion against the same ticket.

The trial vault uses an advisory lock for coordinated readers and writers on a local POSIX filesystem. Each mutation saves to a temporary file and atomically replaces the trial book on commit. A failed command leaves the previous committed snapshot available. Use one shared vault directory when staff and recipient listeners need access to the same book. The recipient service exposes bulletin reads, verification, and manifests. The staff service is for use on the operational host.
