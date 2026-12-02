from typing import Any

from algokit_utils import AlgoAmount, CommonAppCallParams, SigningAccount

import smart_contracts.enums as enums
from smart_contracts.artifacts.smart_asa.smart_asa_client import (
    AccountFreezeArgs,
    AssetConfigArgs,
    AssetCreateArgs,
    AssetDestroyArgs,
    AssetFreezeArgs,
    SmartAsaClient,
)
from tests.conftest import SmartASAConfig
from tests.support import add_transfer, box_deposit, events


def _event(
    client: SmartAsaClient, confirmation: dict[str, Any], name: str, asset_id: int
) -> list[Any]:
    """The fields of the only event of the call, after the common ones."""
    [(event_name, fields)] = events(client, confirmation)
    confirmed_round = confirmation["confirmed-round"]
    # `latest_timestamp` is the timestamp of the previous block
    block = client.algorand.client.algod.block_info(confirmed_round - 1)["block"]
    assert event_name == name
    assert fields[:3] == [asset_id, confirmed_round, block["ts"]]
    return fields[3:]


def _config(asa_config: SmartASAConfig) -> list[Any]:
    cfg = asa_config
    return [
        cfg.total,
        cfg.decimals,
        cfg.default_frozen,
        cfg.unit_name,
        cfg.name,
        cfg.url,
        list(cfg.metadata_hash),
        cfg.manager_addr,
        cfg.reserve_addr,
        cfg.freeze_addr,
        cfg.clawback_addr,
    ]


def test_asset_configured_on_create(
    min_fee_2x: AlgoAmount,
    smart_asa_client_no_asset: SmartAsaClient,
    asa_config: SmartASAConfig,
) -> None:
    client = smart_asa_client_no_asset
    result = client.send.asset_create(
        AssetCreateArgs(**asa_config.dictify()),
        params=CommonAppCallParams(static_fee=min_fee_2x),
    )
    assert result.abi_return
    assert _event(
        client, result.confirmation, "Arc20AssetConfigured", result.abi_return
    ) == [_config(asa_config)]


def test_asset_configured_on_config(
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    asa_config: SmartASAConfig,
) -> None:
    asa_config.name = "Renamed"
    result = smart_asa_client.send.asset_config(
        AssetConfigArgs(config_asset=smart_asa_id, **asa_config.dictify()),
        params=CommonAppCallParams(signer=manager.signer, sender=manager.address),
    )
    assert _event(
        smart_asa_client, result.confirmation, "Arc20AssetConfigured", smart_asa_id
    ) == [_config(asa_config)]


def test_asset_transferred(
    min_fee_2x: AlgoAmount,
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    reserve: SigningAccount,
    clawback: SigningAccount,
    receiver: SigningAccount,
) -> None:
    app = smart_asa_client.app_address
    transfers = [
        (enums.TRANSFER_ISSUE, reserve, app, reserve.address),
        (enums.TRANSFER_REGULAR, reserve, reserve.address, receiver.address),
        (enums.TRANSFER_CLAWBACK, clawback, receiver.address, reserve.address),
        (enums.TRANSFER_REDEEM, reserve, reserve.address, app),
    ]
    for kind, signer, asset_sender, asset_receiver in transfers:
        result = add_transfer(
            smart_asa_client.new_group(),
            smart_asa_id,
            signer=signer,
            asset_sender=asset_sender,
            asset_receiver=asset_receiver,
            asset_amount=10,
            fee=min_fee_2x,
        ).send()
        assert _event(
            smart_asa_client,
            result.confirmations[0],
            "Arc20AssetTransferred",
            smart_asa_id,
        ) == [kind, asset_sender, asset_receiver, 10]


def test_asset_frozen(
    smart_asa_client: SmartAsaClient, smart_asa_id: int, freeze: SigningAccount
) -> None:
    for frozen in (True, False):
        result = smart_asa_client.send.asset_freeze(
            AssetFreezeArgs(freeze_asset=smart_asa_id, asset_frozen=frozen),
            params=CommonAppCallParams(signer=freeze.signer, sender=freeze.address),
        )
        assert _event(
            smart_asa_client, result.confirmation, "Arc20AssetFrozen", smart_asa_id
        ) == [frozen]


def test_account_frozen(
    min_fee_2x: AlgoAmount,
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    freeze: SigningAccount,
    receiver: SigningAccount,
) -> None:
    for frozen in (True, False):
        group = smart_asa_client.new_group()
        if frozen:  # Not default frozen: freezing creates the box
            group.add_transaction(
                box_deposit(smart_asa_client, freeze), signer=freeze.signer
            )
        result = group.account_freeze(
            AccountFreezeArgs(
                freeze_asset=smart_asa_id,
                freeze_account=receiver.address,
                asset_frozen=frozen,
            ),
            params=CommonAppCallParams(
                static_fee=min_fee_2x, signer=freeze.signer, sender=freeze.address
            ),
        ).send()
        assert _event(
            smart_asa_client,
            result.confirmations[-1],
            "Arc20AccountFrozen",
            smart_asa_id,
        ) == [receiver.address, frozen]


def test_asset_destroyed(
    min_fee_3x: AlgoAmount,
    smart_asa_client: SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
) -> None:
    result = smart_asa_client.send.delete.asset_destroy(
        AssetDestroyArgs(destroy_asset=smart_asa_id),
        params=CommonAppCallParams(
            static_fee=min_fee_3x, signer=manager.signer, sender=manager.address
        ),
    )
    assert (
        _event(
            smart_asa_client, result.confirmation, "Arc20AssetDestroyed", smart_asa_id
        )
        == []
    )
