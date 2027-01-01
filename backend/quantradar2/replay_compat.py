"""Exact, reviewed adapter pairs for local, checksum-verified offline replay.

The fingerprint covers runner.py and all numerical adapters byte for byte.
Changing any of them invalidates this table, including the runner itself.
No compatibility substitution is made when creating data or cache keys.
"""

RELEASE_ADAPTER = "4c3acdec93789164e82d0712bb5662d48387f2492cac1259d8d155c7a27321a6"
# Both kinds of frozen input from the previous release bypass raw filing
# ingestion. The quantity audit observes the existing matching calculation.
PREVIOUS_RELEASE = "35cbca71325433aa5a7fe73edb4a7e02f9efbd19347e343e88dfec4857e1098b"
STATIC_ADAPTERS = frozenset({
    # Static prepared datasets never enter the quarterly sub-tick fill path.
    "43f0bae77c0da2848da4196caf6827929556b931148f0315b7a81fa85270dd75",
    "0a1a86e52af0c33b2bdf7bcd303959fa3c08e5dd7b597c2c19484f290df3c213",
})
DYNAMIC_ADAPTERS = frozenset({
    # Capital-file parsing and the online directory fix affect ingestion only.
    "a9d39a6fa042b7764ddb2e305ffe37768cf004c51a232b5ab2c7491ff6836596",
    "a790b35e812e9c89db45ef21bb1d98624ce1644dd1e777cfcff04abbf6c3027b",
})


def matches_audited_build(prior, current, *, dynamic):
    allowed = (DYNAMIC_ADAPTERS if dynamic else STATIC_ADAPTERS) | {PREVIOUS_RELEASE}
    return (current.get("adapter_fingerprint") == RELEASE_ADAPTER
            and prior.get("adapter_fingerprint") in allowed
            and all(prior.get(k) and current.get(k) == prior[k] for k in (
                "source_fingerprint", "native_config_fingerprint", "dependency_versions", "engine_sha256"
            )))
