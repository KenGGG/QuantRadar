import pytest

from quantradar2.replay_compat import (
    DYNAMIC_ADAPTERS, PREVIOUS_RELEASE, RELEASE_ADAPTER, STATIC_ADAPTERS, matches_audited_build,
)


@pytest.mark.parametrize("dynamic", [False, True])
def test_only_audited_pairs_of_same_dataset_type_can_replay(dynamic):
    env = dict(adapter_fingerprint=RELEASE_ADAPTER, dependency_versions={"numpy": "test"},
               source_fingerprint="source", native_config_fingerprint="config", engine_sha256="engine")
    prior_release = env | {"adapter_fingerprint": PREVIOUS_RELEASE}
    assert matches_audited_build(prior_release, env, dynamic=dynamic)
    for key in env:
        assert not matches_audited_build(prior_release, env | {key: "changed"}, dynamic=dynamic)
    for fingerprint in DYNAMIC_ADAPTERS if dynamic else STATIC_ADAPTERS:
        prior = env | {"adapter_fingerprint": fingerprint}
        assert matches_audited_build(prior, env, dynamic=dynamic)
        assert not matches_audited_build(prior, env, dynamic=not dynamic)
        assert not matches_audited_build(prior | {"adapter_fingerprint": "unknown"}, env, dynamic=dynamic)
        for key in env:
            assert not matches_audited_build(prior, env | {key: "other"}, dynamic=dynamic)
            missing = {k: v for k, v in prior.items() if k != key}
            assert not matches_audited_build(missing, env, dynamic=dynamic)
