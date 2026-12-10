# Recoverwatch design

Workers submit pages independently against stable page positions. Canonical ordering assigns each page a content digest. A worker receipt seals the contiguous page range and requires any subsequent repeat to refer to identical content. The intake audit checks persisted payloads and receipt lineage.

A trial is frozen with its scope definitions and worker receipt identities. Internal simulations and observations use that freeze. Scope selection operates on the original depot of each inference recovery episode. Overlaying cohorts in a common run is supported by their separate definitions and purposes.

The latency module assembles elapsed-time bins and exact fractions. The public workbench shows a durable bulletin record after publication. Permit records bind the chosen bulletin to the requested cohort and deployment purpose. Close actions record work completion against the same ticket.

The trial vault uses an advisory lock for coordinated readers and writers on a local POSIX filesystem. Each mutation saves to a temporary file and atomically replaces the trial book on commit. A failed command leaves the previous committed snapshot available. Use one shared vault directory when staff and recipient listeners need access to the same book. The recipient service exposes bulletin reads, verification, and manifests. The staff service is for use on the operational host.

The v2 `survival` module computes a product-limit curve from relative elapsed times, retaining exact fractions and the full risk table. Simultaneous recoveries and censorings share the same at-risk denominator before either group leaves the set; censor-only minutes carry a factor of one, so expiry without further observation never reads as a permanent failure. Reports live in separate `report_previews`, `report_published` and `report_permits` sections, which are created lazily so books written by the original registry and existing v1 credentials keep working.

Publication protection runs inside the same locked transaction as the write. Every candidate scope is resolved to its actual frozen member set and compared against both the current plan and the durable history of external reports for that freeze. A strict containment with a one-trace difference withholds the larger candidate; the ordering by set size then scope name makes the outcome independent of request ordering, sharding and worker partition. Membership identities never cross the staff boundary: previews keep them privately while external reports, catalogs and permits carry aggregates only.
