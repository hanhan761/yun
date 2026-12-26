"""Conservative producer-side sizing. Never reprice existing queue contracts."""


def pilot_mib(base, cpus, platforms, reference=None):
    """Use verified [release, case, peak MiB, runtime, threads] rows per placement.

    A missing platform, a conflicting sample or an incomplete comparison is
    a veto. The producer proves the workload identity and verification state.
    """
    if not platforms or type(base) is not int or base <= 0 or type(cpus) is not int or cpus <= 0:
        return base
    if reference is not None and set(reference) != set(platforms):
        return base
    peak = 0
    seen = set()
    for host, rows in platforms.items():
        if not isinstance(rows, list) or len(rows) < 5:
            return base
        limit = base if reference is None else reference[host]
        if type(limit) is not int or not 0 < limit <= base:
            return base
        runtime = None
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) != 5:
                return base
            release, case, mib, version, threads = row
            if not all(isinstance(s, str) and s for s in (release, case, version)):
                return base
            if (release, case) in seen or runtime not in (None, version):
                return base
            if type(threads) is not int or threads != cpus or type(mib) is not int or mib <= 0:
                return base
            if reference is not None and 4*mib > 3*limit:
                return base
            seen.add((release, case))
            runtime = version
            peak = max(peak, mib)
    # 25% safety headroom, rounded up to 256 MiB. Cut at most 25% per pilot.
    return min(base, max((3*base+3)//4, ((5*peak+1023)//1024)*256))
