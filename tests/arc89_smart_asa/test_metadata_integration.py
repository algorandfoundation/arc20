import pytest
from algokit_utils import (
    AlgoAmount,
    AlgorandClient,
    AssetConfigParams,
    CommonAppCallParams,
    LogicError,
    PaymentParams,
    SigningAccount,
)
from algosdk.logic import get_application_address
from algosdk.transaction import Transaction
from asa_metadata_registry import (
    AsaMetadataRegistry,
    AssetMetadata,
    IrreversibleFlags,
    MetadataFlags,
    ReversibleFlags,
    WriteOptions,
)

import smart_contracts.errors as err
from helpers.metadata import call_asa_metadata_registry, destroy_smart_asa
from smart_contracts.artifacts.arc89_smart_asa.arc89_smart_asa_client import (
    Arc89SmartAsaClient,
    Arc89SmartAsaComposer,
    AsaMetadataRegistryInitArgs,
    GetCirculatingSupplyArgs,
)


def _rbac_reconfig(
    client: Arc89SmartAsaClient,
    asset_id: int,
    manager: SigningAccount,
    *,
    rekey_to: str | None = None,
) -> Transaction:
    return client.algorand.create_transaction.asset_config(
        AssetConfigParams(
            sender=manager.address,
            asset_id=asset_id,
            manager=client.app_address,
            reserve=client.app_address,
            freeze=client.app_address,
            clawback=client.app_address,
            rekey_to=rekey_to,
        )
    )


def _rekeying_group(
    client: Arc89SmartAsaClient,
    registry: AsaMetadataRegistry,
    asset_id: int,
    manager: SigningAccount,
    fee: AlgoAmount,
    *,
    rekey: str,
) -> Arc89SmartAsaComposer:
    """
    A valid group, with a payment before and after the interaction, where the `rekey`
    transaction rekeys the Manager to itself (a RekeyTo that changes nothing).
    """

    def rekey_to(txn: str) -> str | None:
        return manager.address if txn == rekey else None

    def payment(txn: str) -> Transaction:
        return client.algorand.create_transaction.payment(
            PaymentParams(
                sender=manager.address,
                receiver=manager.address,
                amount=AlgoAmount.from_micro_algo(0),
                note=txn.encode(),  # Unique in the group
                rekey_to=rekey_to(txn),
            )
        )

    registry_call = registry.write.client.create_transaction
    composer = client.new_group()
    composer.add_transaction(payment("Before the init"), manager.signer)
    composer.asa_metadata_registry_init(
        args=AsaMetadataRegistryInitArgs(asset=asset_id, calls=1, has_mbr_payment=True),
        params=CommonAppCallParams(
            sender=manager.address,
            signer=manager.signer,
            static_fee=fee,
            rekey_to=rekey_to("Init"),
        ),
    )
    composer.add_transaction(payment("MBR payment"), manager.signer)
    composer.add_transaction(
        registry_call.arc89_get_metadata_registry_parameters(
            params=CommonAppCallParams(
                sender=manager.address, rekey_to=rekey_to("Call")
            )
        ).transactions[0],
        manager.signer,
    )
    composer.add_transaction(
        _rbac_reconfig(client, asset_id, manager, rekey_to=rekey_to("RBAC reconfig")),
        manager.signer,
    )
    composer.add_transaction(payment("After the RBAC reconfig"), manager.signer)
    return composer


# A short record and one spanning several registry calls
@pytest.mark.parametrize("padding", [0, 4000])
def test_registry_call(
    min_fee_2x: AlgoAmount,
    manager: SigningAccount,
    asa_metadata_registry: AsaMetadataRegistry,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
    padding: int,
) -> None:
    # ARC-20 and ARC-62 discovery: both flags, each declaring the Smart ASA App
    app_id = arc89_smart_asa_client.app_id
    smart_asa_metadata = AssetMetadata.from_json(
        asset_id=smart_asa_id,
        json_obj={
            "description": "X" * padding,
            "properties": {
                "arc-20": {"application-id": app_id},
                "arc-62": {"application-id": app_id},
            },
        },
        flags=MetadataFlags(
            irreversible=IrreversibleFlags(arc89_native=True),
            reversible=ReversibleFlags(arc20=True, arc62=True),
        ),
    )

    metadata_composer = asa_metadata_registry.write.build_create_metadata_group(
        asset_manager=manager,
        metadata=smart_asa_metadata,
        options=WriteOptions(fee_pool=0),  # sized by the helper
    )

    call_asa_metadata_registry(
        arc89_smart_asa_client=arc89_smart_asa_client,
        manager=manager,
        metadata_composer=metadata_composer,
        has_mbr_payment=True,
    )

    smart_asa_info = arc89_smart_asa_client.algorand.asset.get_by_id(
        asset_id=smart_asa_metadata.asset_id
    )
    assert smart_asa_info.manager == arc89_smart_asa_client.app_address
    assert smart_asa_info.reserve == arc89_smart_asa_client.app_address
    assert smart_asa_info.freeze == arc89_smart_asa_client.app_address
    assert smart_asa_info.clawback == arc89_smart_asa_client.app_address

    record = asa_metadata_registry.read.get_asset_metadata(asset_id=smart_asa_id)
    assert record.arc20_app_id == app_id
    assert record.arc62_app_id == app_id


def test_registry_call_independent_client(
    manager: SigningAccount,
    asa_metadata_registry: AsaMetadataRegistry,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
) -> None:
    # A Smart ASA client that knows no signer: the helper carries them
    independent_client = Arc89SmartAsaClient(
        algorand=AlgorandClient.default_localnet(),
        app_id=arc89_smart_asa_client.app_id,
    )
    metadata_composer = asa_metadata_registry.write.build_create_metadata_group(
        asset_manager=manager,
        metadata=AssetMetadata.from_json(asset_id=smart_asa_id, json_obj={}),
        options=WriteOptions(fee_pool=0),
    )
    call_asa_metadata_registry(
        arc89_smart_asa_client=independent_client,
        manager=manager,
        metadata_composer=metadata_composer,
        has_mbr_payment=True,
    )
    assert asa_metadata_registry.read.arc89_check_metadata_exists(
        asset_id=smart_asa_id
    ).metadata_exists


def test_destroy_deletes_metadata(
    manager: SigningAccount,
    asa_metadata_registry: AsaMetadataRegistry,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
) -> None:
    client, write = arc89_smart_asa_client, asa_metadata_registry.write
    account = client.algorand.account
    registry = get_application_address(asa_metadata_registry.config.app_id)

    # Immutable, as recommended: the Manager can't delete it while the Smart ASA exists
    metadata = AssetMetadata.from_json(
        asset_id=smart_asa_id,
        json_obj={"properties": {"arc-20": {"application-id": client.app_id}}},
        flags=MetadataFlags(
            irreversible=IrreversibleFlags(arc89_native=True, immutable=True),
            reversible=ReversibleFlags(arc20=True),
        ),
    )
    call_asa_metadata_registry(
        arc89_smart_asa_client=client,
        manager=manager,
        metadata_composer=write.build_create_metadata_group(
            asset_manager=manager, metadata=metadata, options=WriteOptions(fee_pool=0)
        ),
        has_mbr_payment=True,
    )
    app_balance = account.get_information(client.app_address).amount.micro_algo
    manager_balance = account.get_information(manager.address).amount.micro_algo
    registry_mbr = account.get_information(registry).min_balance.micro_algo

    # Once the Smart ASA is destroyed anyone could: the Manager does, in the same group
    result = destroy_smart_asa(
        arc89_smart_asa_client=client,
        manager=manager,
        metadata_composer=write.build_delete_metadata_group(
            asset_manager=manager,
            asset_id=smart_asa_id,
            options=WriteOptions(fee_pool=0),
        ),
    )
    assert not asa_metadata_registry.read.arc89_check_metadata_exists(
        asset_id=smart_asa_id
    ).metadata_exists

    # The Asset Metadata MBR goes to the Manager, with the App balance
    refund = registry_mbr - account.get_information(registry).min_balance.micro_algo
    fees = sum(txn.raw.fee for txn in result.transactions)
    assert refund > 0
    assert account.get_information(manager.address).amount.micro_algo == (
        manager_balance + app_balance + refund - fees
    )


def test_invalid_has_payment(
    min_fee_2x: AlgoAmount,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
) -> None:
    # Declares an MBR payment, but the next transaction is the RBAC reconfig
    composer = arc89_smart_asa_client.new_group().asa_metadata_registry_init(
        args=AsaMetadataRegistryInitArgs(
            asset=smart_asa_id,
            calls=0,
            has_mbr_payment=True,
        ),
        params=CommonAppCallParams(sender=manager.address, static_fee=min_fee_2x),
    )
    composer.add_transaction(
        _rbac_reconfig(arc89_smart_asa_client, smart_asa_id, manager)
    )
    with pytest.raises(LogicError, match=err.INVALID_ASA_METADATA_REGISTRY_MBR_PAYMENT):
        composer.send()


def test_invalid_calls(
    min_fee_2x: AlgoAmount,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
) -> None:
    # Declares one registry call, but the next transaction is a payment
    composer = arc89_smart_asa_client.new_group().asa_metadata_registry_init(
        args=AsaMetadataRegistryInitArgs(
            asset=smart_asa_id,
            calls=1,
            has_mbr_payment=False,
        ),
        params=CommonAppCallParams(sender=manager.address, static_fee=min_fee_2x),
    )
    composer.add_transaction(
        arc89_smart_asa_client.algorand.create_transaction.payment(
            PaymentParams(
                sender=manager.address,
                receiver=manager.address,
                amount=AlgoAmount.from_micro_algo(0),
            )
        )
    )
    composer.add_transaction(
        _rbac_reconfig(arc89_smart_asa_client, smart_asa_id, manager)
    )
    with pytest.raises(LogicError, match=err.INVALID_ASA_METADATA_REGISTRY_CALL):
        composer.send()


def test_invalid_call_app_id(
    min_fee_2x: AlgoAmount,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
) -> None:
    # Declares one registry call, but calls an app other than the ASA Metadata Registry
    composer = (
        arc89_smart_asa_client.new_group()
        .asa_metadata_registry_init(
            args=AsaMetadataRegistryInitArgs(
                asset=smart_asa_id, calls=1, has_mbr_payment=False
            ),
            params=CommonAppCallParams(sender=manager.address, static_fee=min_fee_2x),
        )
        .get_circulating_supply(
            args=GetCirculatingSupplyArgs(asset=smart_asa_id),
            params=CommonAppCallParams(sender=manager.address),
        )
    )
    composer.add_transaction(
        _rbac_reconfig(arc89_smart_asa_client, smart_asa_id, manager)
    )
    with pytest.raises(LogicError, match=err.INVALID_ASA_METADATA_REGISTRY_CALL):
        composer.send()


# The declared structure runs past the end of the group (here, the init alone): the
# missing transaction fails as an invalid one, with its ARC-65 error
@pytest.mark.parametrize(
    ("calls", "mbr_payments", "error"),
    [
        (0, 1, err.INVALID_ASA_METADATA_REGISTRY_MBR_PAYMENT),
        (1, 0, err.INVALID_ASA_METADATA_REGISTRY_CALL),
        (2**64 - 1, 0, err.INVALID_ASA_METADATA_REGISTRY_CALL),  # No overflow
        (0, 0, err.INVALID_CTRL_ASA_RBAC_RECONFIG),
    ],
    ids=["MBR payment", "Call", "Max calls", "RBAC reconfig"],
)
def test_invalid_missing_transaction(
    min_fee_2x: AlgoAmount,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    calls: int,
    mbr_payments: int,
    error: str,
) -> None:
    composer = arc89_smart_asa_client.new_group().asa_metadata_registry_init(
        args=AsaMetadataRegistryInitArgs(
            asset=smart_asa_id, calls=calls, has_mbr_payment=bool(mbr_payments)
        ),
        params=CommonAppCallParams(sender=manager.address, static_fee=min_fee_2x),
    )
    with pytest.raises(LogicError, match=error):
        composer.send()


# No transaction can rekey its sender while the Manager holds the Controlled ASA Manager
# role, nor before: an application signing for it could reconfigure the Controlled ASA
@pytest.mark.parametrize(
    "rekey", ["Before the init", "Init", "MBR payment", "Call", "RBAC reconfig"]
)
def test_invalid_rekey(
    min_fee_2x: AlgoAmount,
    manager: SigningAccount,
    asa_metadata_registry: AsaMetadataRegistry,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
    rekey: str,
) -> None:
    composer = _rekeying_group(
        arc89_smart_asa_client,
        asa_metadata_registry,
        smart_asa_id,
        manager,
        min_fee_2x,
        rekey=rekey,
    )
    with pytest.raises(LogicError, match=err.ASA_METADATA_REGISTRY_GROUP_REKEY):
        composer.send()


def test_rekey_after_reconfig(
    min_fee_2x: AlgoAmount,
    manager: SigningAccount,
    asa_metadata_registry: AsaMetadataRegistry,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
) -> None:
    # The roles are back: the same group is valid, and can rekey again
    client = arc89_smart_asa_client
    _rekeying_group(
        client,
        asa_metadata_registry,
        smart_asa_id,
        manager,
        min_fee_2x,
        rekey="After the RBAC reconfig",
    ).send()
    smart_asa_info = client.algorand.asset.get_by_id(asset_id=smart_asa_id)
    assert smart_asa_info.manager == client.app_address
    assert smart_asa_info.reserve == client.app_address
    assert smart_asa_info.freeze == client.app_address
    assert smart_asa_info.clawback == client.app_address


def test_invalid_reconfig(
    min_fee_2x: AlgoAmount,
    arc89_smart_asa_client: Arc89SmartAsaClient,
    smart_asa_id: int,
    manager: SigningAccount,
    dummy_asa: int,
) -> None:

    ctrl_asa_reconfig = arc89_smart_asa_client.algorand.create_transaction.asset_config(
        AssetConfigParams(
            sender=manager.address,
            asset_id=smart_asa_id,
            manager=manager.address,
            reserve=arc89_smart_asa_client.app_address,
            freeze=arc89_smart_asa_client.app_address,
            clawback=arc89_smart_asa_client.app_address,
        )
    )

    composer = arc89_smart_asa_client.new_group()
    composer.asa_metadata_registry_init(
        args=AsaMetadataRegistryInitArgs(
            asset=smart_asa_id, calls=0, has_mbr_payment=False
        ),
        params=CommonAppCallParams(
            sender=manager.address,
            static_fee=min_fee_2x,
        ),
    )
    composer.add_transaction(ctrl_asa_reconfig)

    with pytest.raises(LogicError, match=err.INVALID_CTRL_ASA_RBAC_RECONFIG):
        composer.send()

    ctrl_asa_reconfig = arc89_smart_asa_client.algorand.create_transaction.asset_config(
        AssetConfigParams(
            sender=manager.address,
            asset_id=dummy_asa,
            manager=arc89_smart_asa_client.app_address,
            reserve=arc89_smart_asa_client.app_address,
            freeze=arc89_smart_asa_client.app_address,
            clawback=arc89_smart_asa_client.app_address,
        )
    )

    composer = arc89_smart_asa_client.new_group()
    composer.asa_metadata_registry_init(
        args=AsaMetadataRegistryInitArgs(
            asset=smart_asa_id, calls=0, has_mbr_payment=False
        ),
        params=CommonAppCallParams(
            sender=manager.address,
            static_fee=min_fee_2x,
        ),
    )
    composer.add_transaction(ctrl_asa_reconfig)

    with pytest.raises(LogicError, match=err.INVALID_CTRL_ASA_RBAC_RECONFIG):
        composer.send()
