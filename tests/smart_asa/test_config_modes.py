from dataclasses import replace

import pytest
from algokit_utils import (
    AlgoAmount,
    AlgorandClient,
    AppCallMethodCallParams,
    CommonAppCallParams,
    LogicError,
    SigningAccount,
)
from algosdk import abi
from algosdk.constants import ZERO_ADDRESS

import smart_contracts.enums as enums
import smart_contracts.errors as err
import smart_contracts.smart_asa.config as cfg
from smart_contracts.artifacts.smart_asa.smart_asa_client import (
    AppCreateArgs,
    AssetConfigArgs,
    AssetCreateArgs,
    AssetDestroyArgs,
    SmartAsaClient,
    SmartAsaFactory,
)
from tests.conftest import SmartASAConfig
from tests.support import (
    ALL_CONFIG_MODES,
    NOT_ROUTED,
    balance,
    circulating_supply,
    config_modes,
    transfer,
)

MIRRORED_DECIMALS = config_modes(enums.CONFIG_FIXED_DECIMALS, enums.CONFIG_ASA_LIKE)
FIXED_DECIMALS = config_modes(enums.CONFIG_FIXED_DECIMALS)
ASA_LIKE = config_modes(enums.CONFIG_ASA_LIKE)


def _asset_create(
    client: SmartAsaClient, asa_config: SmartASAConfig, fee: AlgoAmount
) -> int:
    asset_id = client.send.asset_create(
        AssetCreateArgs(**asa_config.dictify()),
        params=CommonAppCallParams(static_fee=fee),
    ).abi_return
    assert asset_id
    return asset_id


def _asset_config(
    client: SmartAsaClient,
    asset_id: int,
    manager: SigningAccount,
    asa_config: SmartASAConfig,
) -> None:
    client.send.asset_config(
        AssetConfigArgs(config_asset=asset_id, **asa_config.dictify()),
        params=CommonAppCallParams(sender=manager.address, signer=manager.signer),
    )


# ── App creation ──────────────────────────────────────────────────────────────
@ALL_CONFIG_MODES
def test_pass_app_create(
    smart_asa_client_no_asset: SmartAsaClient, config_mode: int
) -> None:
    assert smart_asa_client_no_asset.state.global_state.config_mode == config_mode


def test_fail_invalid_config_mode(
    algorand: AlgorandClient, creator: SigningAccount
) -> None:
    factory = algorand.client.get_typed_app_factory(
        SmartAsaFactory, default_sender=creator.address
    )
    with pytest.raises(LogicError, match=err.INVALID_CONFIG_MODE):
        factory.send.create.app_create(
            AppCreateArgs(config_mode=enums.CONFIG_ASA_LIKE + 1)
        )


def test_fail_config_mode_set_for_good(
    algorand: AlgorandClient,
    creator: SigningAccount,
    smart_asa_client_no_asset: SmartAsaClient,
) -> None:
    # `app_create` is routed on App creation only
    with pytest.raises(LogicError, match=NOT_ROUTED):
        algorand.send.app_call_method_call(
            AppCallMethodCallParams(
                sender=creator.address,
                app_id=smart_asa_client_no_asset.app_id,
                method=abi.Method.from_signature("app_create(uint8)void"),
                args=[enums.CONFIG_ASA_LIKE],
            )
        )
    state = smart_asa_client_no_asset.state.global_state
    assert state.config_mode == enums.CONFIG_FLEXIBLE


# ── Controlled ASA ────────────────────────────────────────────────────────────
@ALL_CONFIG_MODES
def test_pass_ctrl_asa_mirrors_locked_fields(
    min_fee_2x: AlgoAmount,
    smart_asa_client_no_asset: SmartAsaClient,
    asa_config: SmartASAConfig,
    config_mode: int,
) -> None:
    client = smart_asa_client_no_asset
    asa_config.decimals = cfg.MAX_DECIMALS
    ctrl_asset = client.algorand.asset.get_by_id(
        _asset_create(client, asa_config, min_fee_2x)
    )
    assert ctrl_asset.decimals == (
        asa_config.decimals
        if config_mode >= enums.CONFIG_FIXED_DECIMALS
        else cfg.DECIMALS
    )
    assert ctrl_asset.total == (
        asa_config.total if config_mode == enums.CONFIG_ASA_LIKE else cfg.TOTAL
    )
    assert ctrl_asset.default_frozen  # Never mirrored: required by ARC-20


def test_pass_unmirrored_decimals(
    min_fee_2x: AlgoAmount,
    smart_asa_client_no_asset: SmartAsaClient,
    asa_config: SmartASAConfig,
) -> None:
    # Flexible: the Smart ASA `decimals` are not bound by the protocol limit
    asa_config.decimals = cfg.MAX_DECIMALS + 1
    _asset_create(smart_asa_client_no_asset, asa_config, min_fee_2x)
    state = smart_asa_client_no_asset.state.global_state
    assert state.decimals == asa_config.decimals


@MIRRORED_DECIMALS
def test_fail_invalid_decimals(
    min_fee_2x: AlgoAmount,
    smart_asa_client_no_asset: SmartAsaClient,
    asa_config: SmartASAConfig,
) -> None:
    asa_config.decimals = cfg.MAX_DECIMALS + 1
    with pytest.raises(LogicError, match=err.INVALID_DECIMALS):
        _asset_create(smart_asa_client_no_asset, asa_config, min_fee_2x)


# ── Configuration ─────────────────────────────────────────────────────────────
@MIRRORED_DECIMALS
def test_fail_locked_decimals(
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    asa_config: SmartASAConfig,
) -> None:
    asa_config.decimals += 1
    with pytest.raises(LogicError, match=err.LOCKED_DECIMALS):
        _asset_config(smart_asa_client, smart_asa_id, manager, asa_config)


@FIXED_DECIMALS
def test_pass_fixed_decimals_config(
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    asa_config: SmartASAConfig,
) -> None:
    # Everything but the `decimals` is configurable
    new_config = replace(
        asa_config,
        total=asa_config.total + 1,
        unit_name="FOO",
        name="Foo Asset",
        url="ipfs://<new-asa-metadata-uri>",
        metadata_hash=(420).to_bytes(length=32),
        reserve_addr=ZERO_ADDRESS,
    )
    _asset_config(smart_asa_client, smart_asa_id, manager, new_config)
    state = smart_asa_client.state.global_state
    assert state.total == new_config.total
    assert state.decimals == asa_config.decimals
    assert state.unit_name == new_config.unit_name
    assert state.name == new_config.name
    assert state.url == new_config.url
    assert state.metadata_hash == new_config.metadata_hash
    assert state.reserve_addr == ZERO_ADDRESS


@ASA_LIKE
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("total", 101),
        ("unit_name", "FOO"),
        ("name", "Foo Asset"),
        ("url", "ipfs://<new-asa-metadata-uri>"),
        ("metadata_hash", (420).to_bytes(length=32)),
    ],
)
def test_fail_locked_config(
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    asa_config: SmartASAConfig,
    field: str,
    value: int | str | bytes,
) -> None:
    assert getattr(asa_config, field) != value
    with pytest.raises(LogicError, match=err.LOCKED_CONFIG):
        _asset_config(
            smart_asa_client,
            smart_asa_id,
            manager,
            replace(asa_config, **{field: value}),  # type: ignore[arg-type]
        )


@ASA_LIKE
def test_pass_asa_like_roles(
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    eve: SigningAccount,
    asa_config: SmartASAConfig,
) -> None:
    # As for native ASA: the roles are configurable, and can be disabled for good
    new_config = replace(
        asa_config,
        manager_addr=eve.address,
        reserve_addr=eve.address,
        freeze_addr=ZERO_ADDRESS,
        clawback_addr=ZERO_ADDRESS,
        default_frozen=not asa_config.default_frozen,  # Ignored, as in any mode
    )
    _asset_config(smart_asa_client, smart_asa_id, manager, new_config)
    state = smart_asa_client.state.global_state
    assert state.manager_addr == eve.address
    assert state.reserve_addr == eve.address
    assert state.freeze_addr == ZERO_ADDRESS
    assert state.clawback_addr == ZERO_ADDRESS
    assert state.default_frozen == asa_config.default_frozen


# ── Supply ────────────────────────────────────────────────────────────────────
@ALL_CONFIG_MODES
def test_pass_supply(
    min_fee_2x: AlgoAmount,
    min_fee_3x: AlgoAmount,
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    reserve_with_supply: SigningAccount,  # Issues the whole total
    asa_config: SmartASAConfig,
) -> None:
    # The issued supply is the same whatever the Controlled ASA total
    client, reserve = smart_asa_client, reserve_with_supply
    ctrl_total = client.algorand.asset.get_by_id(smart_asa_id).total
    assert circulating_supply(client, smart_asa_id) == asa_config.total
    assert (
        balance(client, smart_asa_id, client.app_address)
        == ctrl_total - asa_config.total
    )

    with pytest.raises(LogicError, match=err.OVER_ISSUE):
        transfer(
            client,
            smart_asa_id,
            signer=reserve,
            asset_sender=client.app_address,
            asset_receiver=reserve.address,
            asset_amount=1,
            fee=min_fee_2x,
        )
    with pytest.raises(LogicError, match=err.UNITS_ISSUED):
        client.send.delete.asset_destroy(
            AssetDestroyArgs(destroy_asset=smart_asa_id),
            params=CommonAppCallParams(
                static_fee=min_fee_3x, signer=manager.signer, sender=manager.address
            ),
        )

    transfer(
        client,
        smart_asa_id,
        signer=reserve,
        asset_sender=reserve.address,
        asset_receiver=client.app_address,
        asset_amount=asa_config.total,
        fee=min_fee_2x,
    )
    assert circulating_supply(client, smart_asa_id) == 0
    client.send.delete.asset_destroy(
        AssetDestroyArgs(destroy_asset=smart_asa_id),
        params=CommonAppCallParams(
            static_fee=min_fee_3x, signer=manager.signer, sender=manager.address
        ),
    )
